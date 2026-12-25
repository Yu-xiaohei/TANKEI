// Opt-in only. Use a clean checkout of the pinned Poppy Company validator.
import assert from 'node:assert/strict';
import {execFile, execFileSync, spawn} from 'node:child_process';
import {createHash, randomBytes} from 'node:crypto';
import {once} from 'node:events';
import {mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync} from 'node:fs';
import {createServer, request} from 'node:https';
import {dirname, join, resolve} from 'node:path';
import {createInterface} from 'node:readline';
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

async function lab(t) {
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
  let handler;
  server.on('request', (req, res) => {
    // The kit checks its own public identity documents. Never serve the working directory.
    if (req.method === 'GET' && ['/test-agent/agent.json', '/test-agent/jwks.json'].includes(req.url)) {
      res.writeHead(200, {'Content-Type':'application/json'});
      res.end(JSON.stringify(req.url.endsWith('/jwks.json') ? identity.jwks : identity.agent));
    } else {
      handler(req, res);
    }
  });
  const read = (jwt, url = path, extra = {}, method = 'GET', body) => new Promise((resolve, reject) => {
    const headers = {'Poppy-Version':'1.0', ...extra};
    if (jwt) headers['Poppy-Session'] = jwt;
    const req = request(origin + url, {method, headers, ca, timeout:10000}, res => {
      if (res.headers['content-type']?.startsWith('text/event-stream')) return resolve(res);
      let raw = '';
      res.on('error', reject);
      res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
      res.on('end', () => resolve({status:res.statusCode, headers:res.headers, raw}));
    });
    req.on('timeout', () => req.destroy(new Error('loopback timeout')));
    req.on('error', reject);
    req.end(body);
  });
  const validate = async args => {
    const {stdout, code = 0} = await promisify(execFile)(process.execPath, [
      join(kit, 'index.ts'), 'check', origin, '--allow-private-addresses',
      '--milestone', 'interfaces', ...args, '--json'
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
    return list;
  };
  return {ctx, origin, read, validate, config:{origin, clientId:identity.clientId, jwks:identity.jwks},
    mount(value) { handler = value; return handler; }};
}

test('Poppy 1.0: signed-out HTTPS, disposable test agent, no Core', async t => {
  const {ctx, origin, read, validate, config, mount} = await lab(t);
  const {identity} = ctx;
  const sign = options => sessionJwt(ctx, 'GET', origin + path, options);
  const {createProbe} = await import('../scripts/muse-poppy/probe.mjs');
  const start = () => mount(createProbe(config));
  let handler = start();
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
    assert.equal(createProbe(config).compare(responses), 'inconclusive');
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
    const list = await validate(['--probe', origin + path, '--probe-session',
      '--only', 'discovery.', '--only', 'openapi.', '--only', 'session.']);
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

const endpoint = '/poppy/conversations';
const message = (id, text) => ({id, message:{author:{type:'agent'}, text}});
const events = id => `${endpoint}/${id}/events`;

async function conversations(t, dispatch) {
  const {createConversations} = await import('../scripts/muse-poppy/conversations.mjs');
  const {ctx, origin, read, config, mount, validate} = await lab(t);
  assert.throws(() => createConversations({...config, origin:'https://example.invalid', dispatch}),
    /loopback test only/);
  mount(createConversations({...config, dispatch}));
  const sign = (method, url, options) => sessionJwt(ctx, method, origin + url, options);
  const send = async (url, body, status = 200, options) => {
    const method = body ? 'POST' : 'GET';
    const response = await read(await sign(method, url, options), url,
      body ? {'Content-Type':'application/json'} : {}, method, body ? JSON.stringify(body) : undefined);
    assert.equal(response.status, status, `${method} ${url}: ${response.status}`);
    assert.equal(response.headers['cache-control'], 'no-store');
    return JSON.parse(response.raw);
  };
  const stream = async (url, last) => {
    const res = await read(await sign('GET', url), url, {Accept:'text/event-stream', 'Last-Event-ID':last});
    assert.equal(res.statusCode, 200);
    t.after(() => res.destroy());
    const lines = createInterface({input:res})[Symbol.asyncIterator]();
    return {close:() => res.destroy(), async next({allowCleanEnd = false} = {}) {
      const frame = {};
      for (;;) {
        const {done, value} = await lines.next();
        if (done && allowCleanEnd && res.complete && !Object.keys(frame).length) return null;
        assert.ok(!done, 'unexpected end of stream');
        if (!value) return frame;
        const i = value.indexOf(':');
        const name = value.slice(0, i), content = value.slice(i + 1).trim();
        frame[name] = name === 'data' ? JSON.parse(content) : content;
      }
    }};
  };
  return {validate, send, stream, read, sign};
}

test('Poppy Conversations: official signed-out interfaces', async t => {
  const {validate} = await conversations(t, () => assert.fail('not a sample'));
  const list = await validate(['--only', 'discovery.', '--only', 'session.', '--only', 'conversations.']);
  assert.equal(new Set(list('pass')).size, 76);
  assert.deepEqual(list('skip').sort(), ['discovery.extension-names', 'discovery.supported-versions',
    'discovery.versions-same-company']);
  assert.equal(new Set(list('pass').filter(id => id.startsWith('conversations.'))).size, 40);
  for (const id of ['discovery.schema', 'session.start', 'session.htm', 'session.htu']) {
    assert.ok(list('pass').includes(id), `missing pass for ${id}`);
  }
});

test('Poppy Conversations: same Session, reverse completion, stream and reconnect', async t => {
  const jobs = [];
  const {send, stream} = await conversations(t, job => {
    const pending = Promise.withResolvers();
    jobs.push({...job, ...pending});
    return pending.promise;
  });
  const a = message('first', 'sample-a');
  const [left, retry] = await Promise.all([send(endpoint, a, 201), send(endpoint, a, 201)]);
  assert.deepEqual(left, retry);
  const right = await send(endpoint, message('second', 'sample-b'), 201);
  assert.notEqual(left.conversation_id, right.conversation_id);
  const [urlA, urlB] = [left, right].map(r => events(r.conversation_id));
  const [first, second] = await Promise.all([send(urlA), send(urlB)]);
  for (const response of [first, second]) {
    assert.equal(response.working, false);
    assert.deepEqual(response.events.map(e => e.message.role), ['user', 'company']);
    assert.equal(response.events[1].message.data.state, 'accepted');
  }
  assert.deepEqual(jobs.map(j => [j.conversationId, j.requestId, j.sample]),
    [[left.conversation_id, 'first', 'sample-a'], [right.conversation_id, 'second', 'sample-b']]);
  const disconnected = await stream(urlA, first.cursor);
  assert.deepEqual(await disconnected.next(), {event:'working', data:{working:false}});
  disconnected.close();
  const open = await stream(urlB, second.cursor);
  assert.equal((await open.next()).event, 'working');
  jobs[1].resolve('样例地点 B');
  const b = await open.next();
  assert.equal(b.id, b.data.id);
  assert.equal(b.data.message.as_of_request, 'second');
  assert.equal(b.data.message.text, '样例地点 B');
  const codeB = b.data.message.data.verification;
  assert.match(codeB, /^[a-f0-9]{20}$/);
  assert.ok(!JSON.stringify(second).includes(codeB));
  open.close();
  assert.deepEqual((await send(`${urlA}?cursor=${first.cursor}`)).events, []);
  jobs[0].resolve('样例地点 A');
  const resume = await stream(`${urlA}?cursor=${second.cursor}`, first.cursor);
  const result = await resume.next();
  assert.equal(result.data.message.as_of_request, 'first');
  assert.equal(result.data.message.text, '样例地点 A');
  const codeA = result.data.message.data.verification;
  assert.match(codeA, /^[a-f0-9]{20}$/);
  assert.notEqual(codeA, codeB);
  assert.ok(!JSON.stringify(first).includes(codeA));
  assert.deepEqual((await send(urlA)).events.at(-1), result.data);
  resume.close();
  assert.deepEqual((await send(`${urlA}?cursor=${result.id}`)).events, []);
  assert.deepEqual(await send(endpoint, a, 201), left);
  assert.equal(jobs.length, 2);
  assert.equal((await send(urlA, null, 200, {sid:randomBytes(16).toString('base64url')})).cursor, result.id);
  assert.equal((await send(urlA, null, 404, {sub:'different-test-user'})).error, 'conversation_not_found');
});

test('Poppy Conversations: reject replay, late writes and untrusted task selectors', async t => {
  const pending = Promise.withResolvers();
  let count = 0;
  const {send, read, sign} = await conversations(t, () => { count++; return pending.promise; });
  const req = message('req', 'sample-a');
  const raw = JSON.stringify(req);
  const post = token => read(token, endpoint, {'Content-Type':'application/json'}, 'POST', raw);
  assert.equal((await post(await sign('GET', endpoint))).status, 400);
  const signed = await sign('POST', endpoint);
  const pair = await Promise.all([post(signed), post(signed)]);
  assert.deepEqual(pair.map(r => r.status).sort(), [201, 400]);
  const {conversation_id:id} = JSON.parse(pair.find(r => r.status === 201).raw);
  const url = events(id);
  assert.equal((await send(`${url}?chat_id=a`, null, 400)).error, 'invalid_request');
  assert.equal((await read(await sign('GET', url), url, {Authorization:'none'})).status, 400);
  await send(endpoint, message('req', 'sample-b'), 409);
  await send(endpoint, message('other', 'arbitrary task'), 201);
  await send(`${endpoint}/${id}/close`, {id:'close'}, 202);
  const before = await send(url);
  assert.equal(before.closed, true);
  pending.resolve('样例地点 A');
  assert.deepEqual(await send(url), before);
  assert.equal(count, 1);
});

test('Poppy Conversations: wrong or missing results remain unknown and are never forwarded', async t => {
  const {send} = await conversations(t, async ({sample}) => {
    if (sample === 'sample-a') return '样例地点 B';
    throw new Error('test-only transport detail');
  });
  for (const sample of ['sample-a','sample-b']) {
    const body = message(sample, sample);
    const initial = await send(`${endpoint}?wait=1`, body, 201);
    const {events:history} = await send(events(initial.conversation_id));
    assert.deepEqual(history.at(-1).message.data, {state:'unknown'});
    assert.doesNotMatch(JSON.stringify(history), /样例地点|transport detail/);
    assert.deepEqual(await send(endpoint, body, 201), initial);
  }
});

test('Poppy Conversations: identical samples in two conversations do not share completion', async t => {
  const jobs = new Map();
  const {send} = await conversations(t, ({conversationId}) => {
    const job = Promise.withResolvers();
    jobs.set(conversationId, job);
    return job.promise;
  });
  const start = requestId => send(`${endpoint}?wait=1`, message(requestId, 'sample-a'), 201);
  const [a, b] = await Promise.all([start('one'), start('two')]);
  const after = c => send(`${events(c.conversation_id)}?cursor=${c.cursor}`);
  jobs.get(b.conversation_id).resolve('样例地点 A');
  assert.deepEqual((await after(a)).events, []);
  const resultB = (await after(b)).events[0].message;
  jobs.get(a.conversation_id).resolve('样例地点 A');
  const resultA = (await after(a)).events[0].message;
  assert.deepEqual([resultA.as_of_request, resultB.as_of_request], ['one', 'two']);
  assert.notEqual(resultA.data.verification, resultB.data.verification);
});

test('Poppy Conversations: oversized and malformed inputs are rejected before dispatch', async t => {
  let count = 0;
  const {send, read, sign} = await conversations(t, () => { count++; });
  for (const raw of ['{', JSON.stringify(message('big', '文'.repeat(6000)))]) {
    for (const extra of [{}, {'Transfer-Encoding':'chunked'}]) {
      const response = await read(await sign('POST', endpoint), endpoint,
        {'Content-Type':'application/json', ...extra}, 'POST', raw);
      assert.equal(response.status, 400);
      assert.deepEqual(JSON.parse(response.raw), {error:'invalid_request'});
    }
  }
  const req = message('test', 'sample-a');
  await send(endpoint, {...req, chat_id:'other'}, 400);
  await send(endpoint, {...req, message:{...req.message, role:'company'}}, 400);
  assert.equal(count, 0);
});

test('Poppy Conversations: isolated Core runs B then A; stream and reads never ACK',
  {skip:process.env.TANKEI_POPPY_CORE !== '1', timeout:90000}, async t => {
    const core = join(root, 'services/core');
    const python = join(core, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');
    const worker = spawn(python, ['-B', join(root, 'tests/test_muse_poppy_core.py')],
      {cwd:core, stdio:['pipe', 'pipe', 'inherit'], windowsHide:true});
    const exit = once(worker, 'exit');
    // A failing after-hook would prevent the HTTPS fixture from closing.
    t.after(async () => {
      if (worker.stdin.writable) worker.stdin.end();
      await exit;
    });
    const lines = createInterface({input:worker.stdout})[Symbol.asyncIterator]();
    const next = async () => {
      const {done, value} = await lines.next();
      assert.ok(!done, 'Core fixture stopped early');
      return JSON.parse(value);
    };
    assert.deepEqual(await next(), {ready:true});
    const jobs = new Map();
    const {send, stream} = await conversations(t, job => {
      const pending = Promise.withResolvers();
      jobs.set(job.conversationId, {...pending, requestId:job.requestId});
      worker.stdin.write(JSON.stringify(job) + '\n');
      return pending.promise;
    });
    const left = await send(`${endpoint}?wait=1`, message('a', 'sample-a'), 201);
    assert.deepEqual(await next(), {queued:left.conversation_id});
    assert.deepEqual(await send(endpoint, message('a', 'sample-a'), 201), left);
    let a = await stream(events(left.conversation_id), left.cursor);
    assert.equal((await a.next()).event, 'working');
    const right = await send(`${endpoint}?wait=1`, message('b', 'sample-b'), 201);
    assert.deepEqual(await next(), {queued:right.conversation_id});
    assert.notEqual(left.conversation_id, right.conversation_id);
    const b = send(`${events(right.conversation_id)}?cursor=${right.cursor}&wait=5`);
    for (const expected of [right, left]) {
      const {conversationId, requestId, place} = await next();
      assert.equal(conversationId, expected.conversation_id);
      const job = jobs.get(conversationId);
      assert.equal(job.requestId, requestId);
      job.resolve(place);
    }
    const resultB = await b;
    assert.equal(resultB.events.length, 1);
    assert.equal(resultB.events[0].message.text, '样例地点 B');
    assert.equal(resultB.events[0].message.as_of_request, 'b');
    // A clean eight-second stream rotation can precede Core on a busy machine.
    // Resume only the read, preserving the last cursor and both original submissions.
    let resultA = await a.next({allowCleanEnd:true});
    if (resultA === null) {
      a = await stream(events(left.conversation_id), left.cursor);
      resultA = await a.next();
    }
    assert.equal(resultA.data.message.text, '样例地点 A');
    assert.equal(resultA.data.message.as_of_request, 'a');
    a.close();
    for (const c of [left, right]) {
      const history = await send(events(c.conversation_id));
      assert.deepEqual(history.events.slice(1).map(e => e.message.data.state), ['accepted','completed']);
    }
    worker.stdin.end();
    assert.deepEqual(await next(), {
      pending:2, tasks:2, tool_calls:2, phone_requests:0, wrong_origin:2, unconfirmed:2
    });
    assert.equal((await exit)[0], 0, 'Core fixture failed');
  });
