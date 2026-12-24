// Signed requests are synthetic. No Muse identity, credentials or TCP listener.
import assert from 'node:assert/strict';
import {execFileSync, spawn} from 'node:child_process';
import {createHash, randomBytes} from 'node:crypto';
import {once} from 'node:events';
import {chmodSync, existsSync, lstatSync, mkdirSync, mkdtempSync, rmSync, writeFileSync} from 'node:fs';
import {createServer, request} from 'node:http';
import {createRequire} from 'node:module';
import {tmpdir} from 'node:os';
import {dirname, join} from 'node:path';
import {test} from 'node:test';
import {fileURLToPath, pathToFileURL} from 'node:url';
import * as probe from '../scripts/muse-poppy/probe.mjs';
import * as conversations from '../scripts/muse-poppy/conversations.mjs';

const require = createRequire(new URL('../scripts/muse-poppy/package.json', import.meta.url));
const {SignJWT, exportJWK, generateKeyPair, calculateJwkThumbprint} =
  await import(pathToFileURL(require.resolve('jose')));
const origin = 'https://service.example.invalid';
const clientId = 'https://agent.example.invalid/test/agent.json';
const operation = '/probe/v1/continuity';
const discovery = '/.well-known/poppy.json';
const id = () => randomBytes(16).toString('base64url');

async function syntheticAgent(agentClientId = clientId, agentOrigin = origin) {
  const root = await generateKeyPair('ES256');
  const signing = await generateKeyPair('ES256');
  const jwk = await exportJWK(signing.publicKey);
  const kid = await calculateJwkThumbprint(jwk);
  const jwks = {keys:[{...await exportJWK(root.publicKey), kid:'local', alg:'ES256', use:'sig'}]};
  const delegation = await new SignJWT({cnf:{jwk}})
    .setProtectedHeader({typ:'poppy-delegation+jwt', alg:'ES256', kid:'local'})
    .setIssuer(agentClientId).setIssuedAt().setExpirationTime('5m').setJti(id()).sign(root.privateKey);
  const sign = (sid, htm = 'GET', path = operation, sub = 'sample') =>
    new SignJWT({sid, htm, htu:agentOrigin + path})
    .setProtectedHeader({alg:'ES256', typ:'poppy-session+jwt', kid, poppy_dlg:delegation})
    .setSubject(sub).setIssuer(agentClientId).setAudience(agentOrigin).setIssuedAt().setJti(id())
    .sign(signing.privateKey);
  return {sign, jwks};
}

const base = '/poppy/conversations';
const sample = text => ({id:id(), message:{author:{type:'agent'}, text}});

async function conversationLab(t, paired = false) {
  assert.equal(typeof conversations.createConversationTrial, 'function');
  const agent = await syntheticAgent();
  const socketPath = process.platform === 'win32' ? `\\\\.\\pipe\\tmp_tankei_${id()}` :
    `./tmp_tankei_${id()}.sock`;
  const sid = id(), reports = [], stops = [];
  let elapsed = 0;
  const config = {origin, clientId, jwks:agent.jwks, socketPath, paired, now:() => elapsed,
    report:r => reports.push(r), stop:reason => stops.push(reason)};
  assert.throws(() => conversations.createConversationTrial({...config, socketPath:'8888'}));
  assert.throws(() => conversations.createConversationTrial({...config, origin:'https://example.com'}));
  const server = createServer(conversations.createConversationTrial(config));
  server.listen(socketPath);
  await once(server, 'listening');
  t.after(async () => {
    const closed = once(server, 'close');
    server.close();
    server.closeAllConnections();
    await closed;
  });
  const send = async (path, body, sub = 'sample') => {
    const method = body ? 'POST' : 'GET';
    const headers = {Host:new URL(origin).host};
    if (path !== discovery && sub) {
      headers['Poppy-Version'] = '1.0';
      headers['Poppy-Session'] = await agent.sign(sid, method, path.split('?')[0], sub);
    }
    if (body) headers['Content-Type'] = 'application/json';
    return new Promise((resolve, reject) => {
      const req = request({socketPath, method, path, headers, agent:false, timeout:4000}, res => {
        let raw = '';
        res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
        res.on('end', () => resolve({status:res.statusCode, body:JSON.parse(raw)}));
      });
      req.on('timeout', () => req.destroy(new Error('timeout')));
      req.on('error', reject);
      req.end(body ? JSON.stringify(body) : undefined);
    });
  };
  return {send, reports, stops, sid, advance:ms => { elapsed += ms; }};
}

for (const order of [['sample-a', 'sample-b'], ['sample-b', 'sample-a']]) {
  test(`paired trial: ${order.join(' then ')} overlap and finish in reverse`, async t => {
    const {send, reports, stops} = await conversationLab(t, true);
    t.mock.timers.enable({apis:['setTimeout']});
    const [first, second] = order.map(sample);
    const start = request => send(base + '?wait=1', request);
    const read = ({body}) => send(`${base}/${body.conversation_id}/events?cursor=${body.cursor}`);
    const early = await start(first);
    assert.equal(early.status, 201);
    t.mock.timers.tick(240000);
    assert.deepEqual(await start(first), early);
    assert.deepEqual((await read(early)).body.events, []);
    const late = await start(second);
    assert.equal(late.status, 201);
    assert.notEqual(early.body.conversation_id, late.body.conversation_id);
    t.mock.timers.tick(120000);
    const lastReply = (await read(late)).body.events[0].message;
    assert.equal(lastReply.as_of_request, second.id);
    assert.deepEqual((await read(early)).body.events, []);
    t.mock.timers.tick(60000);
    const firstReply = (await read(early)).body.events[0].message;
    assert.equal(firstReply.as_of_request, first.id);
    assert.notEqual(firstReply.data.verification, lastReply.data.verification);
    assert.deepEqual(reports.filter(r => r.phase === 'accepted').map(r => r.sample), order);
    assert.deepEqual(reports.filter(r => r.phase === 'completed').map(r => r.sample), order.toReversed());
    assert.deepEqual(stops, []);
  });
}

const greetings = [
  "Hello, I'm Muse. I'm writing about sample-a. Could you help with that?",
  "Hi, I'm Muse. I'm looking into sample-b and would like your help. Could you tell me more about it?"
];

for (const [i, text] of greetings.entries()) {
  test(`paired trial: Muse greeting ${i + 1} selects only its fixed sample`, async t => {
    const {send, reports, stops} = await conversationLab(t, true);
    const request = sample(text);
    const first = await send(base + '?wait=1', request);
    assert.equal(first.status, 201, JSON.stringify({body:first.body, stops}));
    assert.equal(first.body.events[0].message.text, text);
    assert.equal(first.body.events[1].message.data.state, 'accepted');
    assert.deepEqual(await send(base, request), first);
    const name = i === 0 ? 'sample-a' : 'sample-b';
    assert.deepEqual(reports.map(r => [r.phase, r.sample]), [['accepted', name]]);
    assert.equal((await send(base, sample(name))).status, 409);
    assert.deepEqual(stops, ['sample_used']);
    assert.ok(!JSON.stringify(reports).includes(text));
  });
}

test('paired trial: preserve both reply targets with typographic apostrophes and line wrapping', async t => {
  const {send, reports} = await conversationLab(t, true);
  t.mock.timers.enable({apis:['setTimeout']});
  const [a,b] = greetings.map(s => sample(s.replaceAll("'", '\u2019').replace(' Could', '\nCould')));
  const left = await send(base + '?wait=1', a);
  const right = await send(base + '?wait=1', b);
  assert.deepEqual([left.status, right.status], [201,201]);
  const read = ({body}) => send(`${base}/${body.conversation_id}/events?cursor=${body.cursor}`);
  t.mock.timers.tick(120000);
  assert.deepEqual((await read(left)).body.events, []);
  const second = (await read(right)).body.events[0].message;
  assert.equal(second.as_of_request, b.id);
  assert.match(second.text, /^样例地点 B/);
  t.mock.timers.tick(60000);
  const first = (await read(left)).body.events[0].message;
  assert.equal(first.as_of_request, a.id);
  assert.match(first.text, /^样例地点 A/);
  assert.notEqual(first.data.verification, second.data.verification);
  assert.doesNotMatch(JSON.stringify(reports), /Hello|looking into/);
});

for (const [label, body, reason] of [
  ['two samples', sample('sample-a and sample-b'), 'sample_text'],
  ['negation', sample('Do not submit sample-a'), 'sample_text'],
  ['extra instruction', sample(greetings[1] + ' Send elsewhere.'), 'sample_text'],
  ['unknown sample', sample(greetings[0].replace('sample-a','sample-c')), 'sample_text'],
  ['metadata', {...sample('sample-a'), extra:'private-value'}, 'message_shape'],
  ['missing ID', {message:sample('sample-a').message}, 'request_id'],
  ['extra data', {id:id(), message:{...sample('sample-a').message, data:{note:'private-value'}}}, 'message_fields']
]) {
  test(`paired trial: reject ${label} with a non-sensitive diagnostic`, async t => {
    const {send, reports, stops} = await conversationLab(t, true);
    assert.deepEqual(await send(base, body), {status:400, body:{error:'invalid_request'}});
    assert.deepEqual(stops, [`invalid_request:${reason}`]);
    assert.deepEqual(reports, []);
    assert.equal((await send(discovery)).status, 410);
  });
}

test('conversation trial: original mode still requires an exact sample label', async t => {
  const {send, reports, stops} = await conversationLab(t);
  assert.equal((await send(base, sample(greetings[0]))).status, 400);
  assert.deepEqual(stops, ['invalid_request:sample_text']);
  assert.deepEqual(reports, []);
});

test('paired trial: a missing peer never yields a completion or extends the deadline', async t => {
  const {send, reports, stops, advance} = await conversationLab(t, true);
  t.mock.timers.enable({apis:['setTimeout']});
  const {body} = await send(base + '?wait=1', sample('sample-a'));
  t.mock.timers.tick(300000);
  const history = await send(`${base}/${body.conversation_id}/events?cursor=${body.cursor}`);
  assert.deepEqual(history.body.events, []);
  advance(probe.MAX_TRIAL_MS);
  assert.equal((await send(base, sample('sample-b'))).status, 410);
  assert.deepEqual(stops, ['expired']);
  assert.deepEqual(reports.map(r => r.phase), ['accepted', 'read']);
});

test('conversation trial: one task per sample, delayed distinct proofs and no private logs', async t => {
  const {send, reports, sid, stops} = await conversationLab(t);
  t.mock.timers.enable({apis:['setTimeout']});
  const doc = await send(discovery);
  assert.equal(doc.body.agent.protocols[0].endpoint, origin + base);
  assert.equal(doc.body.apis, undefined);
  const a = sample('sample-a'), b = sample('sample-b');
  const left = await send(base + '?wait=1', a);
  assert.equal(left.status, 201);
  assert.deepEqual(await send(base, a), left);
  const right = await send(base + '?wait=1', b);
  assert.notEqual(left.body.conversation_id, right.body.conversation_id);
  for (const {body} of [left, right]) {
    assert.deepEqual(body.events.at(-1).message.data, {state:'accepted'});
    assert.equal(body.working, false);
  }
  const read = ({body}) => send(`${base}/${body.conversation_id}/events?cursor=${body.cursor}`);
  t.mock.timers.tick(120000);
  const resultB = (await read(right)).body.events[0].message;
  assert.equal(resultB.as_of_request, b.id);
  assert.deepEqual((await read(left)).body.events, []);
  t.mock.timers.tick(60000);
  const resultA = (await read(left)).body.events[0].message;
  assert.equal(resultA.as_of_request, a.id);
  assert.deepEqual((await read(left)).body.events[0].message, resultA);
  assert.notEqual(resultA.data.verification, resultB.data.verification);
  for (const result of [resultA, resultB]) {
    const code = result.data.verification;
    assert.ok(result.text.includes(code));
    const proof = createHash('sha256').update(code).digest('hex');
    assert.ok(reports.some(r => r.phase === 'completed' && r.digest === proof));
    assert.ok(reports.some(r => r.phase === 'offered' && r.digest === proof));
    assert.ok(!JSON.stringify(reports).includes(code));
  }
  for (const value of [a.id, b.id, sid, left.body.conversation_id, right.body.conversation_id]) {
    assert.ok(!JSON.stringify(reports).includes(value));
  }
  assert.deepEqual(stops, []);
  assert.equal((await send(base, sample('sample-b'))).status, 409);
  assert.equal(stops.length, 1);
  assert.equal((await send(discovery)).status, 410);
});

for (const [label, attempt, status] of [
  ['unauthenticated', lab => lab.send(base, sample('sample-a'), null), 400],
  ['free text', lab => lab.send(base, sample('not a sample')), 400],
  ['another owner', lab => lab.send(base, sample('sample-b'), 'other'), 404],
  ['follow-up', (lab, conv) => lab.send(`${base}/${conv}/messages`, sample('sample-b')), 405],
  ['timeout', lab => { lab.advance(1800000); return lab.send(discovery); }, 410]
]) {
  test(`conversation trial: stop on ${label}`, async t => {
    const lab = await conversationLab(t);
    const first = await lab.send(base, sample('sample-a'));
    assert.equal(first.status, 201);
    assert.equal((await attempt(lab, first.body.conversation_id)).status, status);
    assert.equal(lab.stops.length, 1);
    assert.equal((await lab.send(discovery)).status, 410);
    assert.equal(lab.reports.filter(r => r.phase === 'accepted').length, 1);
  });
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

async function launchLinuxTrial(t, {socketGroup, trialOrigin = origin} = {}) {
  const directory = mkdtempSync(join(tmpdir(), 'tmp_tankei_poppy_runtime_'));
  if (socketGroup) {
    const [, , gid] = execFileSync('getent', ['group', socketGroup], {encoding:'utf8'})
      .trim().split(':');
    assert.match(gid, /^\d+$/);
    execFileSync('sudo', [
      '-n','chown',`${process.getuid()}:${Number(gid)}`,directory
    ]);
    execFileSync('sudo', ['-n','chmod','2750',directory]);
  }
  const socketPath = `./tmp_tankei_${id()}.sock`;
  const socketFile = join(directory, socketPath.slice(2));
  const program = fileURLToPath(new URL('../scripts/muse-poppy/trial.mjs', import.meta.url));
  const agent = await syntheticAgent('https://muse.ai/poppy/agent.json', trialOrigin);
  const child = spawn(process.execPath, [program, trialOrigin, socketPath], {
    cwd:directory, stdio:['pipe','pipe','pipe']
  });
  t.after(async () => {
    if (child.exitCode === null && child.signalCode === null) {
      const closed = once(child, 'close');
      child.kill('SIGKILL');
      await closed;
    }
    rmSync(directory, {recursive:true, force:true});
  });
  const ready = once(child.stdout, 'data', {signal:AbortSignal.timeout(6000)});
  child.stdin.end(JSON.stringify({
    checked:Date.now(), client_id:'https://muse.ai/poppy/agent.json',
    jwks_uri:'https://muse.ai/poppy/jwks.json', versions:['1.0'], jwks:agent.jwks
  }));
  // The socket exists briefly before the launcher has applied and verified its mode.
  const [notice] = await ready;
  assert.equal(notice.toString().trim(), 'trial ready');
  assert.ok(lstatSync(socketFile).isSocket(), 'trial should create its local socket');
  return {child, socketFile, agent};
}

function signedRead(socketPath, agent, sid, requestOrigin = origin) {
  return agent.sign(sid).then(token => new Promise((resolve, reject) => {
    const req = request({
      socketPath, path:operation, agent:false, timeout:4000,
      headers:{Host:new URL(requestOrigin).host, 'Poppy-Version':'1.0', 'Poppy-Session':token}
    }, res => {
      let raw = '';
      res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
      res.on('end', () => resolve({status:res.statusCode, body:JSON.parse(raw)}));
    });
    req.on('timeout', () => req.destroy(new Error('socket timeout')));
    req.on('error', reject);
    req.end();
  }));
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

async function checkLauncher(t, mode) {
  const cwd = mkdtempSync(join(tmpdir(), 'tmp_tankei_conversations_'));
  t.after(() => rmSync(cwd, {recursive:true, force:true}));
  const socketPath = process.platform === 'win32' ? `\\\\.\\pipe\\tmp_tankei_${id()}` :
    `./tmp_tankei_${id()}.sock`;
  const agent = await syntheticAgent();
  const program = fileURLToPath(new URL('../scripts/muse-poppy/trial.mjs', import.meta.url));
  const child = spawn(process.execPath, [program, origin, socketPath, mode],
    {cwd, stdio:['pipe','pipe','pipe'], timeout:6000, windowsHide:true});
  const closed = once(child, 'close');
  let output = '';
  child.stdout.on('data', chunk => {
    output += chunk;
    if (output.includes('trial ready') && !child.killed) child.kill('SIGTERM');
  });
  child.stdin.end(JSON.stringify({checked:Date.now(), client_id:probe.MUSE_AGENT,
    jwks_uri:'https://muse.ai/poppy/jwks.json', versions:['1.0'], jwks:agent.jwks}));
  await closed;
  assert.match(output, /trial ready/);
  if (process.platform !== 'win32') {
    assert.match(output, /trial stopped: sigterm/);
    assert.equal(existsSync(join(cwd, socketPath)), false);
  }
}

for (const mode of ['--conversations','--paired']) {
  test(`conversation trial: launcher accepts ${mode} on the fixed test socket`, t => checkLauncher(t, mode));
}

test('trial: Linux socket is private to its owner and Nginx group', {skip:process.platform !== 'linux'}, async t => {
  const {child, socketFile} = await launchLinuxTrial(t);
  assert.equal(lstatSync(socketFile).mode & 0o777, 0o660);
});

test('trial: SIGTERM closes and removes the Linux socket', {skip:process.platform !== 'linux'}, async t => {
  const {child, socketFile} = await launchLinuxTrial(t);
  const closed = once(child, 'close');
  child.kill('SIGTERM');
  await closed;
  assert.equal(existsSync(socketFile), false);
});

test('trial: four signed reads remove the Linux socket after shutdown', {skip:process.platform !== 'linux'}, async t => {
  const {child, socketFile, agent} = await launchLinuxTrial(t);
  const closed = once(child, 'close');
  for (const sid of [id(), id(), id(), id()]) {
    assert.equal((await signedRead(socketFile, agent, sid)).status, 200);
  }
  await closed;
  assert.equal(existsSync(socketFile), false);
});

test('trial: Nginx worker group can reach discovery through the private socket', {
  skip:process.platform !== 'linux' || !process.env.TANKEI_TEST_POPPY_SOCKET_GROUP
}, async t => {
  const group = process.env.TANKEI_TEST_POPPY_SOCKET_GROUP;
  const {child, socketFile, agent} = await launchLinuxTrial(t, {
    socketGroup:group, trialOrigin:'https://dev.tankei.yunobase.com'
  });
  const socket = lstatSync(socketFile);
  const directory = lstatSync(dirname(socketFile));
  const [, , gid] = execFileSync('getent', ['group', group], {encoding:'utf8'}).trim().split(':');
  assert.equal(directory.gid, Number(gid));
  assert.equal(directory.mode & 0o7777, 0o2750);
  assert.equal(socket.gid, Number(gid));
  assert.equal(socket.mode & 0o777, 0o660);
  const script = `
    const {request}=require('node:http');
    const req=request({
      socketPath:${JSON.stringify(socketFile)},
      path:'/.well-known/poppy.json',
      headers:{Host:'dev.tankei.yunobase.com'}
    }, res => {
      let body='';
      res.setEncoding('utf8').on('data', chunk => body += chunk);
      res.on('end', () => {
        if (res.statusCode !== 200 ||
            JSON.parse(body).organization.domain !== 'dev.tankei.yunobase.com') process.exitCode=1;
      });
    });
    req.on('error', error => {
      process.stderr.write(error.code || 'socket request failed');
      process.exitCode=1;
    });
    req.end();
  `;
  const body = execFileSync('sudo', [
    '-n','-u',group,'/usr/bin/node','-e',script
  ], {encoding:'utf8', timeout:5000});
  assert.equal(body, '');
  const closed = once(child, 'close');
  child.kill('SIGTERM');
  await closed;
});

test('trial: Nginx proxy preserves Host and path over the private socket', {
  skip:process.platform !== 'linux' || !process.env.TANKEI_TEST_POPPY_SOCKET_GROUP
}, async t => {
  const group = process.env.TANKEI_TEST_POPPY_SOCKET_GROUP;
  const {child, socketFile, agent} = await launchLinuxTrial(t, {
    socketGroup:group, trialOrigin:'https://dev.tankei.yunobase.com'
  });
  const direct = await signedRead(socketFile, agent, id(), 'https://dev.tankei.yunobase.com');
  assert.equal(direct.status, 200, JSON.stringify(direct.body));
  const root = dirname(socketFile);
  const nginxDir = join(root, 'nginx');
  const previewSocket = join(nginxDir, 'preview.sock');
  const nginxBin = execFileSync('which', ['nginx'], {encoding:'utf8'}).trim();
  mkdirSync(join(nginxDir, 'temp/body'), {recursive:true});
  mkdirSync(join(nginxDir, 'temp/proxy'), {recursive:true});
  chmodSync(join(nginxDir, 'temp'), 0o750);
  for (const dir of ['body', 'proxy']) chmodSync(join(nginxDir, 'temp', dir), 0o770);
  const config = `
worker_processes 1;
pid nginx.pid;
error_log stderr;
events { worker_connections 16; }
http {
  access_log off;
  client_body_temp_path temp/body;
  proxy_temp_path temp/proxy;
  server {
    listen unix:${previewSocket};
    server_name _;
${[
  '/.well-known/poppy.json',
  '/openapi.json',
  operation
].map(path => `    location = ${path} {
      limit_except GET { deny all; }
      client_max_body_size 1k;
      proxy_pass http://unix:${socketFile}:${path};
      proxy_http_version 1.1;
      proxy_set_header Host dev.tankei.yunobase.com;
      proxy_set_header Connection "";
      proxy_connect_timeout 2s;
      proxy_send_timeout 5s;
      proxy_read_timeout 5s;
      proxy_buffering off;
    }`).join('\n')}
  }
}
`;
  writeFileSync(join(nginxDir, 'preview.conf'), config, {mode:0o640});
  // A restrictive operator umask must not remove the preview worker's read bit.
  chmodSync(join(nginxDir, 'preview.conf'), 0o640);
  const [, , gid] = execFileSync('getent', ['group', group], {encoding:'utf8'})
    .trim().split(':');
  execFileSync('sudo', ['-n','chown','-R',`${process.getuid()}:${Number(gid)}`,nginxDir]);
  execFileSync('sudo', ['-n','chmod','2770',nginxDir]);
  const nginx = spawn('sudo', [
    '-n','-u',group,nginxBin,'-e','stderr','-p',`${nginxDir}/`,
    '-c','preview.conf','-g','daemon off;'
  ], {stdio:['ignore','pipe','pipe']});
  let nginxOutput = '';
  for (const stream of [nginx.stdout, nginx.stderr]) {
    stream.setEncoding('utf8').on('data', chunk => { nginxOutput += chunk; });
  }
  try {
    const end = Date.now() + 5000;
    while (Date.now() < end && nginx.exitCode === null && nginx.signalCode === null) {
      try {
        if (lstatSync(previewSocket).isSocket()) break;
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
      }
      await new Promise(resolve => setTimeout(resolve, 10));
    }
    assert.ok(existsSync(previewSocket), `private Nginx did not start: ${nginxOutput}`);
    const response = await new Promise((resolve, reject) => {
      const req = request({
        socketPath:previewSocket, path:'/.well-known/poppy.json',
        headers:{Host:'dev.tankei.yunobase.com'}, agent:false, timeout:4000
      }, res => {
        let raw = '';
        res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
        res.on('end', () => resolve({status:res.statusCode, body:JSON.parse(raw)}));
      });
      req.on('timeout', () => req.destroy(new Error('Nginx preview timeout')));
      req.on('error', reject);
      req.end();
    });
    assert.equal(response.status, 200);
    assert.equal(response.body.organization.domain, 'dev.tankei.yunobase.com');
    const session = await agent.sign(id());
    const signed = await new Promise((resolve, reject) => {
      const req = request({
        socketPath:previewSocket, path:operation,
        headers:{
          Host:'dev.tankei.yunobase.com',
          'Poppy-Version':'1.0',
          'Poppy-Session':session
        },
        agent:false, timeout:4000
      }, res => {
        let raw = '';
        res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
        res.on('end', () => resolve({status:res.statusCode, body:JSON.parse(raw)}));
      });
      req.on('timeout', () => req.destroy(new Error('Nginx Poppy preview timeout')));
      req.on('error', reject);
      req.end();
    });
    assert.equal(signed.status, 200, JSON.stringify(signed.body));
    assert.deepEqual(Object.keys(signed.body).sort(), ['request_marker','session_marker']);
  } finally {
    if (nginx.exitCode === null && nginx.signalCode === null) {
      try {
        execFileSync('sudo', [
          '-n','-u',group,nginxBin,'-s','quit','-p',`${nginxDir}/`,'-c','preview.conf'
        ], {timeout:3000});
      } catch {
        nginx.kill('SIGTERM');
      }
      await Promise.race([
        once(nginx, 'close'),
        new Promise(resolve => setTimeout(resolve, 3000))
      ]);
    }
  }
});
