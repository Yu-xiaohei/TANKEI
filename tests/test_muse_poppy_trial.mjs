// Signed requests are synthetic. No Muse identity, credentials or TCP listener.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createHash, randomBytes} from 'node:crypto';
import {once} from 'node:events';
import {existsSync} from 'node:fs';
import {createServer, request} from 'node:http';
import {createRequire} from 'node:module';
import {test} from 'node:test';
import {fileURLToPath, pathToFileURL} from 'node:url';
import * as probe from '../scripts/muse-poppy/probe.mjs';

const require = createRequire(new URL('../scripts/muse-poppy/package.json', import.meta.url));
const {SignJWT, exportJWK, generateKeyPair, calculateJwkThumbprint} =
  await import(pathToFileURL(require.resolve('jose')));
const origin = 'https://service.example.invalid';
const clientId = 'https://agent.example.invalid/test/agent.json';
const operation = '/probe/v1/continuity';
const discovery = '/.well-known/poppy.json';
const id = () => randomBytes(16).toString('base64url');

async function syntheticAgent() {
  const root = await generateKeyPair('ES256');
  const signing = await generateKeyPair('ES256');
  const jwk = await exportJWK(signing.publicKey);
  const kid = await calculateJwkThumbprint(jwk);
  const jwks = {keys:[{...await exportJWK(root.publicKey), kid:'local', alg:'ES256', use:'sig'}]};
  const delegation = await new SignJWT({cnf:{jwk}})
    .setProtectedHeader({typ:'poppy-delegation+jwt', alg:'ES256', kid:'local'})
    .setIssuer(clientId).setIssuedAt().setExpirationTime('5m').setJti(id()).sign(root.privateKey);
  const sign = sid => new SignJWT({sid, htm:'GET', htu:origin + operation})
    .setProtectedHeader({alg:'ES256', typ:'poppy-session+jwt', kid, poppy_dlg:delegation})
    .setSubject('sample').setIssuer(clientId).setAudience(origin).setIssuedAt().setJti(id())
    .sign(signing.privateKey);
  return {sign, jwks};
}

async function setup(t) {
  assert.equal(typeof probe.createSocketTrial, 'function');
  const agent = await syntheticAgent();
  const socketPath = process.platform === 'win32' ? `\\\\.\\pipe\\tmp_tankei_${id()}` :
    `./tmp_tankei_${id()}.sock`;
  const events = [];
  const stops = [];
  let elapsed = 0;
  const config = {origin, clientId, jwks:agent.jwks, socketPath, now:() => elapsed,
    report:event => events.push(event), stop:reason => stops.push(reason)};
  const server = createServer(probe.createSocketTrial(config));
  server.listen(socketPath);
  await once(server, 'listening');
  t.after(async () => {
    const closed = once(server, 'close');
    server.close();
    server.closeAllConnections();
    await closed;
  });
  const read = async (path, sid) => {
    const headers = {Host:new URL(origin).host};
    if (sid) {
      headers['Poppy-Session'] = await agent.sign(sid);
      headers['Poppy-Version'] = '1.0';
    }
    return new Promise((resolve, reject) => {
      const req = request({socketPath, path, headers, agent:false, timeout:4000}, res => {
        let raw = '';
        res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
        res.on('end', () => resolve({status:res.statusCode, body:JSON.parse(raw)}));
      });
      req.on('timeout', () => req.destroy(new Error('socket timeout')));
      req.on('error', reject);
      req.end();
    });
  };
  return {read, events, stops, advance:ms => { elapsed += ms; }, config};
}

test('trial: exactly four reads; a signed fifth and all metadata are closed', async t => {
  const {read, events, stops} = await setup(t);
  const a = id(), b = id();
  for (const path of [discovery, '/openapi.json']) assert.equal((await read(path)).status, 200);
  for (const sid of [a,b,b,a]) {
    const {status, body} = await read(operation, sid);
    assert.equal(status, 200);
    assert.deepEqual(Object.keys(body).sort(), ['request_marker','session_marker']);
    assert.equal(events.at(-1).digest, createHash('sha256')
      .update(`${body.session_marker}:${body.request_marker}`).digest('hex'));
    for (const value of [a, b, ...Object.values(body)]) assert.ok(!JSON.stringify(events).includes(value));
  }
  assert.deepEqual(events.map(e => e.group), [1,2,2,1]);
  assert.deepEqual(events.map(e => e.index), [1,2,3,4]);
  assert.equal((await read(operation, a)).status, 410);
  assert.equal((await read(discovery)).status, 410);
  assert.equal(events.length, 4);
  assert.deepEqual(stops, ['complete']);
});

test('trial: simultaneous requests cannot spend the last slot twice', async t => {
  const {read, events} = await setup(t);
  const sid = id();
  for (let n = 0; n < 3; n++) assert.equal((await read(operation, sid)).status, 200);
  const tail = await Promise.all([read(operation, sid), read(operation, sid)]);
  assert.deepEqual(tail.map(r => r.status).sort(), [200,410]);
  assert.equal(events.length, 4);
});

test('trial: deadline at 30 minutes; a clock rollback cannot reopen it', async t => {
  const {read, advance, events, stops} = await setup(t);
  advance(1799999);
  assert.equal((await read(operation, id())).status, 200);
  advance(1);
  assert.equal((await read(operation, id())).status, 410);
  advance(-2000);
  assert.equal((await read(discovery)).status, 410);
  assert.equal(events.length, 1);
  assert.deepEqual(stops, ['expired']);
});

test('trial: missing signed session stops the experiment without a success', async t => {
  const {read, events} = await setup(t);
  assert.equal((await read(operation)).status, 400);
  assert.equal((await read(operation, id())).status, 410);
  assert.deepEqual(events, []);
});

test('trial: metadata requests are bounded separately and cannot serve a fourth path', async t => {
  const {read, events, stops} = await setup(t);
  assert.equal((await read('/v1/inbox')).status, 404);
  for (let i = 0; i < 32; i++) assert.equal((await read(discovery)).status, 200);
  assert.equal((await read(discovery)).status, 429);
  assert.deepEqual(events, []);
  assert.deepEqual(stops, ['metadata_limit']);
});

test('trial: refuses non-HTTPS origins and arbitrary socket paths', () => {
  const socketPath = process.platform === 'win32' ? `\\\\.\\pipe\\tmp_tankei_${id()}` :
    `./tmp_tankei_${id()}.sock`;
  assert.throws(() => probe.createSocketTrial({
    origin:'http://service.example.invalid', clientId, jwks:{keys:[]}, socketPath, report:() => {}
  }), /invalid trial config/);
  assert.throws(() => probe.createSocketTrial({
    origin, clientId, jwks:{keys:[]}, socketPath:'./unexpected.sock', report:() => {}
  }), /invalid trial socket/);
});

test('trial: only a fresh operator snapshot of Muse public verification keys is eligible', async () => {
  assert.equal(typeof probe.museRoots, 'function');
  const {jwks} = await syntheticAgent();
  const issued = Date.now();
  const snapshot = {
    checked:issued, client_id:'https://muse.ai/poppy/agent.json',
    jwks_uri:'https://muse.ai/poppy/jwks.json', versions:['1.0'], jwks
  };
  const {keys} = await probe.museRoots(snapshot);
  assert.deepEqual(keys, jwks.keys);
  for (const bad of [
    {checked:issued - 301000}, {checked:issued + 60000}, {versions:['0.4']},
    {client_id:clientId}, {jwks_uri:'https://agent.example.invalid/keys'},
    {jwks:{keys:[]}}, {jwks:{keys:[...keys, ...keys]}},
    {jwks:{keys:[{...keys[0], use:'enc'}]}}, {jwks:{keys:[{...keys[0], d:'invalid'}]}}
  ]) await assert.rejects(probe.museRoots({...snapshot, ...bad}));
});

test('trial: launcher refuses untrusted metadata without opening a listener', async () => {
  const program = fileURLToPath(new URL('../scripts/muse-poppy/trial.mjs', import.meta.url));
  assert.ok(existsSync(program));
  const child = spawn(process.execPath, [program, origin, '2'], {stdio:['pipe','pipe','pipe'], timeout:6000});
  const done = once(child, 'close');
  let output = '';
  for (const stream of [child.stdout, child.stderr]) stream.on('data', chunk => { output += chunk; });
  child.stdin.end(JSON.stringify({client_id:clientId}));
  const [status] = await done;
  assert.equal(status, 2);
  assert.equal(output.trim(), 'trial unavailable');
});
