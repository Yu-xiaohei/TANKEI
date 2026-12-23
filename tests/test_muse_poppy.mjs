// Opt-in only. Use a clean checkout of the pinned Poppy Company validator.
import assert from 'node:assert/strict';
import {execFile, execFileSync} from 'node:child_process';
import {createHash, randomBytes} from 'node:crypto';
import {once} from 'node:events';
import {mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync} from 'node:fs';
import {createServer, request} from 'node:https';
import {dirname, join, resolve} from 'node:path';
import {test} from 'node:test';
import {pathToFileURL} from 'node:url';
import {promisify} from 'node:util';

const root = dirname(import.meta.dirname);
assert.ok(process.env.TANKEI_POPPY_KIT, 'Set TANKEI_POPPY_KIT to the pinned Poppy checkout');
const checkout = resolve(process.env.TANKEI_POPPY_KIT);
const kit = join(checkout, 'kit/company/validate');
// All runtime TS/JSON files in the official kit, before the first dynamic import.
const manifest = createHash('sha256');
const files = ['validate', 'schemas'].flatMap(dir =>
  readdirSync(join(checkout, 'kit/company', dir), {recursive:true})
    .map(file => `kit/company/${dir}/${file.replaceAll('\\','/')}`)
    .filter(file => !file.includes('/test/') && /\.(ts|json)$/.test(file)));
for (const name of files.sort()) {
  manifest.update(name + '\0').update(readFileSync(join(checkout, name))).update('\0');
}
assert.equal(manifest.digest('hex'), 'aa9bd41f424022754d659d27b36cf9d79dda10759649f9ce6af7aa35b69ce104',
  'Use unmodified Poppy kit 1eef4ecc, including original line endings');
const load = name => import(pathToFileURL(join(kit, name)));
const {keygen, loadIdentity} = await load('identity.ts');
const {sessionJwt, newDelegatedKey} = await load('agent.ts');
const tmp = join(root, '.agent-tmp');
const path = '/probe/v1/continuity';

test('Poppy 1.0: signed-out HTTPS, disposable test agent, no Core', async t => {
  mkdirSync(tmp, {recursive:true});
  const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, '').replace('T', '_');
  const cwd = mkdtempSync(join(tmp, `tmp_a09_poppytest_${stamp}_`));
  const cert = join(cwd, 'server.crt'), key = join(cwd, 'server.key');
  let server;
  t.after(async () => {
    if (server?.listening) {
      const closed = once(server, 'close');
      server.close();
      server.closeAllConnections();
      await closed;
    }
    assert.equal(dirname(realpathSync(cwd)), realpathSync(tmp));
    rmSync(cwd, {recursive:true, force:true, maxRetries:3});
  });
  execFileSync('openssl', ['req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
    '-noenc', '-days', '1', '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1',
    '-keyout', key, '-out', cert], {stdio:'pipe', timeout:15000});
  const ca = readFileSync(cert);
  server = createServer({cert:ca, key:readFileSync(key)});
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const origin = `https://127.0.0.1:${server.address().port}`;
  await keygen(`${origin}/test-agent`, {cwd});
  const identity = await loadIdentity(cwd);
  assert.ok(!identity.missing);
  const ctx = {identity, discovered:{audience:origin}, session:{}};
  const sign = options => sessionJwt(ctx, 'GET', origin + path, options);
  const {createProbe} = await import('../scripts/muse-poppy/probe.mjs');
  const start = () => createProbe({origin, clientId:identity.clientId, jwks:identity.jwks});
  let handler = start();
  server.on('request', (req, res) => {
    // The kit checks its own public identity documents. Never serve the working directory.
    if (req.method === 'GET' && ['/test-agent/agent.json', '/test-agent/jwks.json'].includes(req.url)) {
      res.writeHead(200, {'Content-Type':'application/json'});
      res.end(JSON.stringify(req.url.endsWith('/jwks.json') ? identity.jwks : identity.agent));
    } else {
      handler(req, res);
    }
  });
  const read = (jwt, url = path, extra = {}, method = 'GET') => new Promise((resolve, reject) => {
    const headers = {'Poppy-Version':'1.0', ...extra};
    if (jwt) headers['Poppy-Session'] = jwt;
    const req = request(origin + url, {method, headers, ca, timeout:5000}, res => {
      let raw = '';
      res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
      res.on('end', () => resolve({status:res.statusCode, headers:res.headers, raw}));
    });
    req.on('timeout', () => req.destroy(new Error('loopback timeout')));
    req.on('error', reject);
    req.end();
  });
  const observe = async options => {
    const response = await read(await sign(options));
    assert.equal(response.status, 200);
    assert.equal(response.headers['cache-control'], 'no-store');
    const result = JSON.parse(response.raw);
    assert.deepEqual(Object.keys(result).sort(), ['request_marker', 'session_marker']);
    for (const marker of Object.values(result)) assert.match(marker, /^[0-9a-f]{32}$/);
    return result;
  };
  await t.test('only the read-only operation is advertised', async () => {
    assert.throws(() => createProbe({origin:'https://example.invalid', clientId:identity.clientId,
      jwks:identity.jwks}), /loopback test only/);
    await assert.rejects(read(null, path, {Host:'example.invalid'}), {code:'ERR_TLS_CERT_ALTNAME_INVALID'});
    // Same certificate name but without the required port: TLS succeeds, HTTP must refuse.
    assert.equal((await read(null, path, {Host:'127.0.0.1'})).status, 403);
    const discovery = await read(null, '/.well-known/poppy.json');
    assert.equal(discovery.status, 200);
    const doc = JSON.parse(discovery.raw);
    assert.equal(doc.organization.domain, new URL(origin).host);
    assert.equal(doc.protocol_version, '1.0');
    assert.equal(doc.apis.length, 1);
    assert.equal(doc.apis[0].url, origin + '/openapi.json');
    const api = JSON.parse((await read(null, '/openapi.json')).raw);
    assert.deepEqual(Object.keys(api.paths), [path]);
    assert.deepEqual(Object.keys(api.paths[path]), ['get']);
  });
  await t.test('A B B A: fresh requests, stable per-session markers across a key change', async () => {
    const sid = randomBytes(16).toString('base64url');
    const responses = [];
    for (const options of [{}, {sid}, {sid, ...await newDelegatedKey(ctx)}, {}]) {
      responses.push(await observe(options));
    }
    const [a,b,c,d] = responses.map(r => r.session_marker);
    assert.notEqual(a, b);
    assert.equal(b, c);
    assert.equal(a, d);
    assert.equal(new Set(responses.map(r => r.request_marker)).size, 4);
    assert.equal(typeof handler.compare, 'function');
    assert.equal(handler.compare(responses), 'separate');
    assert.equal(handler.compare(responses.slice(0,3)), 'inconclusive');
    assert.equal(handler.compare([responses[0],responses[2],responses[1],responses[3]]), 'inconclusive');
    assert.equal(handler.compare(responses.map(r => ({...r, request_marker:'0'.repeat(32)}))), 'inconclusive');
    assert.equal(start().compare(responses), 'inconclusive');
    await observe();
    assert.equal(handler.compare(responses), 'inconclusive');
  });
  await t.test('same Session across calls and changes in user or session do not prove chat identity', async () => {
    const a = await observe();
    const b = await observe({sub:'different-test-user', ...await newDelegatedKey(ctx)});
    assert.notEqual(a.session_marker, b.session_marker);
    assert.equal(typeof handler.compare, 'function');
    for (const [expected, ids] of [
      ['shared', ['a','a','a','a']], ['changed', ['a','b','c','a']], ['changed', ['a','b','a','b']]
    ]) {
      handler = start();
      const replies = [];
      for (const id of ids) {
        const sid = id.repeat(22);
        replies.push(await observe({sid}));
      }
      assert.equal(handler.compare(replies), expected);
    }
  });
  await t.test('no selector, ambient login, write or private lookup', async () => {
    for (const header of [{'Cookie':'none'}, {'Authorization':'none'}, {'Poppy-Version':['1.0','1.0']}]) {
      assert.equal((await read(await sign(), path, header)).status, 400);
    }
    assert.equal((await read(await sign(), path + '?chat_id=a')).status, 400);
    assert.equal((await read(await sign(), path, {}, 'POST')).status, 405);
    for (const route of ['/v1/tasks','/probe/v1/result','/v1/inbox','/.poppy/config.json']) {
      assert.equal((await read(null, route)).status, 404);
    }
  });
  await t.test('same signed request is accepted only once, including concurrent arrival', async () => {
    const signed = await sign();
    const results = await Promise.all([read(signed), read(signed)]);
    assert.deepEqual(results.map(r => r.status).sort(), [200, 400]);
    assert.deepEqual(JSON.parse(results.find(r => r.status === 400).raw), {error:'invalid_session'});
  });
  await t.test('official validator: discovery, OpenAPI and signed-out Session', async () => {
    const {stdout, code = 0} = await promisify(execFile)(process.execPath, [
      join(kit, 'index.ts'), 'check', origin, '--allow-private-addresses',
      '--probe', origin + path, '--probe-session', '--milestone', 'interfaces',
      '--only', 'discovery.', '--only', 'openapi.', '--only', 'session.', '--json'
    ], {cwd, env:{...process.env, NODE_EXTRA_CA_CERTS:cert}, timeout:40000, maxBuffer:2**20})
      .catch(error => {
        if (error.code === 1 && error.stdout) return {stdout:error.stdout, code:1};
        throw new Error(`validator did not run: ${error.code}`);
      });
    const {results} = JSON.parse(stdout);
    const list = status => results.filter(r => r.status === status).map(r => r.id);
    t.diagnostic(`${list('pass').length} official checks passed; skipped: ${list('skip').join(', ')}`);
    assert.deepEqual(results.filter(r => !['pass','skip'].includes(r.status)).map(r => r.id), []);
    assert.equal(code, 0);
    assert.equal(new Set(list('pass')).size, 37);
    assert.deepEqual(list('skip').sort(), ['discovery.extension-names','discovery.supported-versions',
      'discovery.versions-same-company','session.invalid-everywhere']);
    for (const id of ['discovery.https', 'discovery.schema', 'openapi.loads', 'openapi.version',
      'session.start', 'session.continue', 'session.new-key', 'session.new-session',
      'session.delegation-ps384', 'session.missing', 'session.aud', 'session.htm', 'session.htu',
      'session.delegation-signature', 'session.version-unsupported']) {
      assert.ok(list('pass').includes(id), `missing pass for ${id}`);
    }
  });
});
