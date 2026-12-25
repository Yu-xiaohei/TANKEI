// Signed requests are synthetic. No Muse identity, credentials or TCP listener.
import assert from 'node:assert/strict';
import {execFileSync, spawn} from 'node:child_process';
import {createHash, randomBytes} from 'node:crypto';
import {EventEmitter, once} from 'node:events';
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

function finalCheck(snapshot) {
  assert.equal(snapshot.closed, true);
  assert.equal(snapshot.working, false);
  const end = snapshot.events.at(-1);
  assert.equal(end.type, 'state');
  assert.equal(end.closed, true);
  assert.equal(end.id, snapshot.cursor);
  assert.equal(snapshot.events.filter(e => e.closed).length, 1);
  const reply = snapshot.events.at(-2).message;
  assert.equal(reply.role, 'company');
  assert.equal(reply.data.state, 'checked');
  return reply;
}

async function conversationLab(t, paired = false, core, manual = false) {
  assert.equal(typeof conversations.createConversationTrial, 'function');
  const agent = await syntheticAgent();
  const socketPath = process.platform === 'win32' ? `\\\\.\\pipe\\tmp_tankei_${id()}` :
    `./tmp_tankei_${id()}.sock`;
  const sid = id(), reports = [], stops = [], notices = new EventEmitter();
  let elapsed = 0;
  const config = {origin, clientId, jwks:agent.jwks, socketPath, paired, core, manual, now:() => elapsed,
    report:r => { reports.push(r); notices.emit(r.phase); }, stop:reason => stops.push(reason)};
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
  const send = async (path, body, sub = 'sample', stream = false) => {
    const method = body ? 'POST' : 'GET';
    const headers = {Host:new URL(origin).host};
    if (path !== discovery && sub) {
      headers['Poppy-Version'] = '1.0';
      headers['Poppy-Session'] = await agent.sign(sid, method, path.split('?')[0], sub);
    }
    if (body) headers['Content-Type'] = 'application/json';
    if (stream) headers.Accept = 'text/event-stream';
    return new Promise((resolve, reject) => {
      // The Core worker enforces its own 12 s deadline. Allow its failure response to arrive.
      const req = request({socketPath, method, path, headers, agent:false, timeout:core ? 15000 : 4000}, res => {
        let raw = '';
        res.setEncoding('utf8').on('data', chunk => { raw += chunk; });
        res.on('end', () => resolve({status:res.statusCode, body:stream ? raw : JSON.parse(raw)}));
      });
      req.on('timeout', () => req.destroy(new Error(`${method} ${path === discovery ? 'discovery' : 'trial'} timeout`)));
      req.on('error', reject);
      req.end(body ? JSON.stringify(body) : undefined);
    });
  };
  return {send, reports, stops, sid, notice:phase => once(notices, phase), advance:ms => { elapsed += ms; }};
}

test('paired Core: wait for commit and share the pending submission across retries', async t => {
  const gate = Promise.withResolvers(), entered = Promise.withResolvers();
  const submitted = [];
  const {send, reports} = await conversationLab(t, true, {
    submit(name) { submitted.push(name); entered.resolve(); return gate.promise; },
    finish() { assert.fail('missing peer'); }
  });
  const request = sample('sample-b');
  const first = send(base + '?wait=1', request);
  await Promise.race([entered.promise, first]);
  assert.deepEqual(submitted, ['sample-b']);
  assert.deepEqual(reports, []);
  const retry = send(base + '?wait=1', request);
  await send(discovery);
  assert.equal(reports.some(r => r.phase === 'accepted'), false);
  gate.resolve();
  const result = await first;
  assert.equal(result.status, 201);
  assert.equal(result.body.events.at(-1).message.data.state, 'accepted');
  assert.deepEqual(await retry, result);
  assert.deepEqual(submitted, ['sample-b']);
  assert.equal(reports.filter(r => r.phase === 'accepted').length, 1);
});

test('paired Core: failed submission never advertises acceptance or retries', async t => {
  const {send, reports, stops} = await conversationLab(t, true, {
    async submit() { throw new Error('private diagnostic'); },
    finish() { assert.fail('not accepted'); }
  });
  const request = sample('sample-a');
  assert.deepEqual(await send(base + '?wait=1', request), {status:503, body:{error:'unavailable'}});
  assert.deepEqual(reports, []);
  assert.deepEqual(stops, ['core_unavailable']);
  assert.equal((await send(base, request)).status, 410);
});

test('paired Core: same protocol owner receives a distinct Core binding per message', async t => {
  const submitted = [];
  const core = {
    async submit(sampleName, binding) {
      submitted.push([sampleName, binding]);
    },
    async finish() {
      return {place:'样例地点 A', verification:randomBytes(10).toString('hex')};
    }
  };
  const {send} = await conversationLab(t, true, core);
  const first = await send(base + '?wait=1', sample('sample-a'));
  assert.equal(first.status, 201, JSON.stringify(first));
  const second = await send(base + '?wait=1', sample('sample-b'));
  assert.equal(second.status, 201, JSON.stringify(second));
  assert.deepEqual(submitted.map(([name]) => name), ['sample-a','sample-b']);
  assert.match(submitted[0][1], /^[a-f0-9]{64}$/);
  assert.match(submitted[1][1], /^[a-f0-9]{64}$/);
  assert.notEqual(submitted[0][1], submitted[1][1]);
});

test('paired Core: verify an empty worker and report only the failing stage and stored count',
  {skip:process.env.TANKEI_POPPY_CORE !== '1', timeout:90000}, async t => {
    const {openSampleCore} = await import('../scripts/muse-poppy/sample-core.mjs');
    const events = [];
    const core = await openSampleCore(entry => events.push(entry));
    t.after(() => core.close().catch(() => {}));
    await core.submit('sample-b', 'a'.repeat(64));
    assert.deepEqual(events, []);
    // This exercises the private pipe only. The HTTP layer rejects duplicates before this point.
    await assert.rejects(core.submit('sample-b', 'a'.repeat(64)), /disposable Core unavailable/);
    await assert.rejects(core.submit('sample-a', 'b'.repeat(64)), /disposable Core unavailable/);
    await assert.rejects(core.close(), /disposable Core unavailable/);
    assert.deepEqual(events, [{phase:'core_error', action:'submit', sample:'sample-b',
      stage:'command', tasks:1, backend:'isolated_core'}]);
  });

for (const action of ['submit', 'finish']) {
  test(`paired Core: reject sample B with A's binding on ${action}`,
    {skip:process.env.TANKEI_POPPY_CORE !== '1', timeout:90000}, async t => {
      const {openSampleCore} = await import('../scripts/muse-poppy/sample-core.mjs');
      const events = [];
      const core = await openSampleCore(entry => events.push(entry));
      t.after(() => core.close().catch(() => {}));
      const a = 'a'.repeat(64), b = 'b'.repeat(64);
      await core.submit('sample-a', a);
      if (action === 'finish') await core.submit('sample-b', b);
      await assert.rejects(core[action]('sample-b', a), /disposable Core unavailable/);
      await assert.rejects(core.close(), /disposable Core unavailable/);
      assert.deepEqual(events, [{phase:'core_error', action, sample:'sample-b', stage:'command',
        tasks:action === 'submit' ? 1 : 2, backend:'isolated_core'}]);
    });
}

test('paired Core: no timer-generated result on missing proof or execution failure', async t => {
  const finished = [];
  const {send, reports} = await conversationLab(t, true, {
    async submit() {},
    async finish(name) {
      finished.push(name);
      if (name === 'sample-b') return {place:'样例地点 B'};
      throw new Error('private diagnostic');
    }
  });
  t.mock.timers.enable({apis:['setTimeout']});
  const a = await send(base + '?wait=1', sample('sample-a'));
  const b = await send(base + '?wait=1', sample('sample-b'));
  t.mock.timers.tick(180000);
  for (const {body} of [b, a]) {
    const result = await send(`${base}/${body.conversation_id}/events?cursor=${body.cursor}`);
    assert.deepEqual(result.body.events.at(-1).message.data, {state:'unknown'});
    assert.doesNotMatch(JSON.stringify(result), /private diagnostic|样例地点/);
  }
  assert.deepEqual(finished, ['sample-b', 'sample-a']);
  assert.equal(reports.some(r => r.phase === 'completed'), false);
});

test('paired Core: the worker cannot attach to a single-sample or public trial', async () => {
  const config = {origin, clientId, jwks:(await syntheticAgent()).jwks, paired:true,
    socketPath:process.platform === 'win32' ? `\\\\.\\pipe\\tmp_tankei_${id()}` : `./tmp_tankei_${id()}.sock`,
    stop() {}, report() {}, core:{submit() {}, finish() {}}};
  for (const invalid of [{paired:false}, {core:null}, {core:{submit() {}}},
    {origin:'https://dev.tankei.yunobase.com', clientId:probe.MUSE_AGENT,
      socketPath:'/run/tankei-muse-poppy/trial.sock'}]) {
    assert.throws(() => conversations.createConversationTrial({...config, ...invalid}), /private paired Core/);
  }
});

test('paired Core: the live launcher accepts only the fixed Linux Muse target', async () => {
  const config = {origin:'https://dev.tankei.yunobase.com', clientId:probe.MUSE_AGENT,
    socketPath:'/run/tankei-muse-poppy/trial.sock'};
  assert.equal(typeof conversations.openPairedCoreTrial, 'function');
  assert.equal(conversations.trialTarget(config), process.platform === 'linux' ? 'live' : null);
  for (const mismatch of [{origin}, {clientId}, {socketPath:'./tmp_tankei_trial.sock'},
    {origin:'http://dev.tankei.yunobase.com'}, {origin:'https://tankei.yunobase.com'}]) {
    assert.equal(conversations.trialTarget({...config, ...mismatch}), null);
  }
  const local = {origin, clientId:probe.MUSE_AGENT, socketPath:process.platform === 'win32'
    ? `\\\\.\\pipe\\tmp_tankei_${id()}` : `./tmp_tankei_${id()}.sock`};
  assert.equal(conversations.trialTarget(local), 'private');
  const options = {jwks:(await syntheticAgent()).jwks, report() {}, stop() {}};
  for (const [target, mode] of [[local, 'live'], [config, 'private'], [config, 'other'],
    [{...local, core:{}}, 'private'], [{...config, dispatch() {}}, 'live']]) {
    await assert.rejects(conversations.openPairedCoreTrial({...target, ...options}, mode), /invalid Core trial/);
  }
});

test('paired Core: report the commit interval and distinguish worker results from timer samples', async t => {
  const {send, reports, advance} = await conversationLab(t, true, {
    async submit() { advance(17); },
    async finish(sample) {
      return {place:sample === 'sample-a' ? '样例地点 A' : '样例地点 B',
        verification:randomBytes(10).toString('hex')};
    }
  });
  t.mock.timers.enable({apis:['setTimeout']});
  const left = await send(base + '?wait=1', sample('sample-a'));
  await send(base + '?wait=1', sample('sample-b'));
  t.mock.timers.tick(180000);
  await send(`${base}/${left.body.conversation_id}/events?cursor=${left.body.cursor}`);
  const log = reports.filter(r => r.sample === 'sample-a');
  assert.deepEqual(log.map(r => r.phase), ['accepted', 'completed', 'read', 'offered']);
  assert.equal(log[0].commit_ms, 17);
  assert.ok(log.every(r => r.backend === 'isolated_core'));
  assert.equal(log[1].digest, log[3].digest);
  assert.match(log[1].digest, /^[a-f0-9]{64}$/);
});

test('paired Core: an opt-in status query reads each original event once without executing again',
  {skip:process.env.TANKEI_POPPY_CORE !== '1', timeout:90000}, async t => {
    const {openSampleCore} = await import('../scripts/muse-poppy/sample-core.mjs');
    const core = await openSampleCore();
    t.after(() => core.close().catch(() => {}));
    const {send, reports} = await conversationLab(t, true, core, true);
    t.mock.timers.enable({apis:['setTimeout']});
    const {body:a} = await send(base + '?wait=1', sample('sample-a'));
    const {body:b} = await send(base + '?wait=1', sample('sample-b'));
    const checks = {};
    for (const [delay, chat, label] of [[120000, b, 'B'], [60000, a, 'A']]) {
      const path = `${base}/${chat.conversation_id}`;
      t.mock.timers.tick(delay);
      const {body:done} = await send(`${path}/events?cursor=${chat.cursor}&wait=2`);
      const status = sample('status');
      status.message.as_of_cursor = done.cursor;
      const query = () => send(`${path}/messages?wait=1&cursor=${done.cursor}`, status);
      const [first, retry] = await Promise.all([query(), query()]);
      assert.equal(first.status, 202);
      assert.deepEqual(first, retry);
      const response = finalCheck(first.body);
      assert.equal(response.as_of_request, status.id);
      assert.equal(response.data.state, 'checked');
      assert.match(response.data.check, /^[0-9a-f]{20}$/);
      const original = done.events[0].message.data.verification;
      assert.notEqual(response.data.check, original);
      assert.equal(response.data.verification, original);
      assert.equal(response.text, `样例地点 ${label}，查回码 ${response.data.check}，完成核对码 ${original}`);
      checks[`sample-${label.toLowerCase()}`] = createHash('sha256').update(response.data.check).digest('hex');
      assert.equal(JSON.stringify(reports).includes(response.data.check), false);
    }
    const summary = await core.close();
    assert.equal(summary.tasks, 2);
    assert.equal(summary.tool_calls, 2);
    assert.equal(summary.unconfirmed, 2);
    assert.equal(summary.pending, 2);
    assert.deepEqual(summary.checks, checks);
    assert.deepEqual(reports.filter(r => r.phase === 'checked').map(r => r.digest), Object.values(checks));
    const {reconcileTrial} = await import('../scripts/muse-reconcile.mjs');
    const log = ['trial ready', ...reports.map(r => JSON.stringify(r)), JSON.stringify({core:summary}),
      'trial stopped: sigterm'].join('\n');
    const result = reconcileTrial(log);
    assert.equal(result.checked, 2);
    assert.equal(result.checks_offered, 2);
    assert.equal(result.closed_after_check, 2);
    assert.equal(result.closures_offered, 2);
    assert.equal(result.displayed, 0);
    assert.equal(result.samples['sample-a'].first_offer, 'before_check');
  });

test('paired Core: status retrieves a missed completion without prior GET, including an accepted cursor', async t => {
  const reads = [], originals = new Map();
  const {send, reports, stops} = await conversationLab(t, true, {
    async submit() {},
    async finish(name) {
      const verification = randomBytes(10).toString('hex');
      originals.set(name, verification);
      return {place:`样例地点 ${name.at(-1).toUpperCase()}`, verification};
    },
    async query(name) {
      reads.push(name);
      return {place:`样例地点 ${name.at(-1).toUpperCase()}`, check:randomBytes(10).toString('hex')};
    }
  }, true);
  t.mock.timers.enable({apis:['setTimeout']});
  const {body:a} = await send(base + '?wait=1', sample('sample-a'));
  const {body:b} = await send(base + '?wait=1', sample('sample-b'));
  const url = c => `${base}/${c.conversation_id}/messages?wait=1&cursor=${c.cursor}`;
  const early = sample('status');
  assert.equal((await send(url(a), early)).status, 409);
  assert.deepEqual(stops, []);
  t.mock.timers.tick(180000);
  const checks = {};
  for (const [chat, name] of [[b,'sample-b'], [a,'sample-a']]) {
    const req = sample('status');
    if (chat === b) req.message.as_of_cursor = chat.cursor;
    const reply = await send(url(chat), req);
    assert.equal(reply.status, 202);
    const last = finalCheck(reply.body);
    assert.equal(last.as_of_request, req.id);
    assert.equal(last.data.state, 'checked');
    assert.ok(last.text.includes(originals.get(name)));
    assert.ok(last.text.includes(last.data.check));
    assert.notEqual(last.data.check, originals.get(name));
    checks[name] = createHash('sha256').update(last.data.check).digest('hex');
    assert.deepEqual(await send(url(chat), req), reply);
    assert.equal((await send(url(chat), sample('status'))).status, 409);
    assert.deepEqual(stops, []);
  }
  assert.deepEqual(reads, ['sample-b','sample-a']);
  assert.equal(reports.filter(r => r.phase === 'offered').length, 2);
  assert.deepEqual(reports.filter(r => r.phase === 'check_offered').map(r => r.digest), Object.values(checks));
  const digests = Object.fromEntries([...originals].map(([k,v]) => [k,createHash('sha256').update(v).digest('hex')]));
  const core = {tasks:2, pending:2, tool_calls:2, phone_requests:0, wrong_origin:2, unconfirmed:2, digests, checks};
  const {reconcileTrial} = await import('../scripts/muse-reconcile.mjs');
  const log = ['trial ready', ...reports.map(r => JSON.stringify(r)), JSON.stringify({core}),
    'trial stopped: sigterm'].join('\n');
  const result = reconcileTrial(log);
  assert.equal(result.checked, 2);
  assert.equal(result.checks_offered, 2);
  assert.equal(result.samples['sample-b'].first_offer, 'after_check');
  assert.equal(result.displayed, 0);
  assert.equal(result.checks_displayed, 0);
});

test('paired Core: a completed read is not proof of display; status recovers both codes after the cursor', async t => {
  const verification = randomBytes(10).toString('hex'), check = randomBytes(10).toString('hex');
  const calls = [];
  const {send, reports, advance} = await conversationLab(t, true, {
    async submit() {},
    async finish(name) { calls.push(['finish', name]); return {place:'样例地点 B', verification}; },
    async query(name) { calls.push(['query', name]); advance(17); return {place:'样例地点 B', check}; }
  }, true);
  t.mock.timers.enable({apis:['setTimeout']});
  await send(base + '?wait=1', sample('sample-a'));
  const {body:b} = await send(base + '?wait=1', sample('sample-b'));
  const path = `${base}/${b.conversation_id}`;
  t.mock.timers.tick(120000);
  const {body:{cursor}} = await send(`${path}/events?cursor=${b.cursor}`);
  advance(300000);
  const status = sample('status');
  status.message.as_of_cursor = cursor;
  const query = () => send(`${path}/messages?wait=1&cursor=${cursor}`, status);
  const response = await query();
  assert.equal(response.status, 202);
  assert.deepEqual(finalCheck(response.body).data, {state:'checked', check, verification});
  assert.deepEqual(await query(), response);
  assert.deepEqual(calls, [['finish','sample-b'], ['query','sample-b']]);
  assert.deepEqual(reports.filter(r => r.phase.startsWith('check')).map(r => [r.phase, r.elapsed_ms]),
    [['check_started',300000], ['checked',300017], ['check_offered',300017]]);
  assert.deepEqual(reports.filter(r => r.phase.endsWith('offered')).map(r => r.phase),
    ['offered','check_offered','closure_offered']);
  assert.equal(JSON.stringify(reports).includes(verification), false);
});

test('paired Core: a final status ends only its conversation and remains readable without a second query', async t => {
  const reads = [];
  const {send, reports, stops} = await conversationLab(t, true, {
    async submit() {},
    async finish(name) {
      return {place:`样例地点 ${name.at(-1).toUpperCase()}`, verification:randomBytes(10).toString('hex')};
    },
    async query(name) {
      reads.push(name);
      return {place:`样例地点 ${name.at(-1).toUpperCase()}`, check:randomBytes(10).toString('hex')};
    }
  }, true);
  t.mock.timers.enable({apis:['setTimeout']});
  const {body:a} = await send(base + '?wait=1', sample('sample-a'));
  const {body:b} = await send(base + '?wait=1', sample('sample-b'));
  t.mock.timers.tick(180000);
  const path = `${base}/${b.conversation_id}`;
  const {body:done} = await send(`${path}/events?cursor=${b.cursor}`);
  assert.equal(done.closed, false);
  const query = sample('status');
  const submit = () => send(`${path}/messages`, query);
  const response = await submit();
  assert.deepEqual(response, {status:202, body:{conversation_id:b.conversation_id}});
  assert.equal(reports.some(r => r.phase === 'closure_offered'), false);
  const read = () => send(`${path}/events?cursor=${done.cursor}`);
  const {body:result} = await read();
  assert.equal(finalCheck(result).as_of_request, query.id);
  assert.deepEqual((await read()).body, result);
  assert.deepEqual(await submit(), response);
  assert.deepEqual(await send(`${path}/messages`, sample('status')),
    {status:409, body:{error:'conversation_closed'}});
  assert.equal((await send(`${path}/close`, {id:id()})).status, 202);
  const tail = await send(`${path}/events?cursor=${result.cursor}&wait=2`);
  assert.deepEqual(tail.body.events, []);
  assert.equal(tail.body.closed, true);
  assert.equal(reports.filter(r => r.phase === 'query_closed').length, 1);
  assert.equal(reports.filter(r => r.phase === 'closure_offered').length, 1);
  assert.equal(reports.filter(r => r.phase === 'closed').length, 0);
  assert.equal((await send(`${base}/${a.conversation_id}/events`)).body.closed, false);
  finalCheck((await send(`${base}/${a.conversation_id}/messages?wait=1`, sample('status'))).body);
  assert.deepEqual(reads, ['sample-b','sample-a']);
  assert.deepEqual(stops, []);
});

test('paired Core: concurrent poll and stream receive the same final reply before closure',
  {timeout:10000}, async t => {
    const {send, reports, notice} = await conversationLab(t, true, {
      async submit() {},
      async finish() { return {place:'样例地点 B', verification:randomBytes(10).toString('hex')}; },
      async query() { return {place:'样例地点 B', check:randomBytes(10).toString('hex')}; }
    }, true);
    t.mock.timers.enable({apis:['setTimeout']});
    await send(base + '?wait=1', sample('sample-a'));
    const {body:b} = await send(base + '?wait=1', sample('sample-b'));
    t.mock.timers.tick(120000);
    const path = `${base}/${b.conversation_id}`;
    const {body:{cursor}} = await send(`${path}/events?cursor=${b.cursor}`);
    const listening = Promise.all([notice('wait'), notice('stream')]);
    const poll = send(`${path}/events?cursor=${cursor}&wait=5`);
    const stream = send(`${path}/events?cursor=${cursor}`, undefined, 'sample', true);
    await listening;
    const query = sample('status');
    const {body:posted} = await send(`${path}/messages?cursor=${cursor}&wait=1`, query);
    assert.equal(finalCheck(posted).as_of_request, query.id);
    assert.deepEqual((await poll).body, posted);
    const frames = (await stream).body.split('\n\n').filter(frame => frame.startsWith('id: '));
    assert.deepEqual(frames.map(frame => JSON.parse(frame.split('\ndata: ')[1])), posted.events);
    assert.equal(reports.filter(r => r.phase === 'check_offered').length, 1);
    assert.equal(reports.filter(r => r.phase === 'closure_offered').length, 1);
  });

test('paired Core: stop a query closed in flight, including a retry with the same request id', async t => {
  const started = Promise.withResolvers(), gate = Promise.withResolvers();
  const {send, reports} = await conversationLab(t, true, {
    async submit() {},
    async finish(name) {
      return {place:`样例地点 ${name.at(-1).toUpperCase()}`, verification:randomBytes(10).toString('hex')};
    },
    query() { started.resolve(); return gate.promise; }
  }, true);
  t.mock.timers.enable({apis:['setTimeout']});
  const {body:a} = await send(base + '?wait=1', sample('sample-a'));
  await send(base + '?wait=1', sample('sample-b'));
  t.mock.timers.tick(180000);
  const path = `${base}/${a.conversation_id}`;
  await send(`${path}/events?cursor=${a.cursor}`);
  const message = sample('status');
  const query = send(`${path}/messages?wait=1`, message);
  await Promise.race([started.promise, query]);
  await send(`${path}/close`, {id:id()});
  gate.resolve({place:'样例地点 A', check:randomBytes(10).toString('hex')});
  assert.equal((await query).status, 410);
  assert.equal((await send(`${path}/messages?wait=1`, message)).status, 409);
  assert.ok(!reports.some(r => r.phase === 'checked'));
});

for (const reason of ['disabled', 'early', 'selector', 'other cursor', 'second query', 'other owner', 'closed']) {
  test(`paired Core: reject status query with ${reason}`, async t => {
    const reads = [];
    const core = {
      async submit() {},
      async finish(name) {
        return {place:`样例地点 ${name.at(-1).toUpperCase()}`, verification:randomBytes(10).toString('hex')};
      },
      async query(name) {
        reads.push(name);
        return {place:'样例地点 A', check:randomBytes(10).toString('hex')};
      }
    };
    const {send} = await conversationLab(t, true, core, reason !== 'disabled');
    t.mock.timers.enable({apis:['setTimeout']});
    const {body:a} = await send(base + '?wait=1', sample('sample-a'));
    const {body:b} = await send(base + '?wait=1', sample('sample-b'));
    if (reason !== 'early') t.mock.timers.tick(180000);
    const path = `${base}/${a.conversation_id}`;
    const result = await send(`${path}/events?cursor=${a.cursor}`);
    if (reason === 'closed') await send(`${path}/close`, {id:id()});
    if (reason === 'second query') {
      assert.equal((await send(`${path}/messages?wait=1`, sample('status'))).status, 202);
    }
    const request = sample(reason === 'selector' ? 'status sample-b' : 'status');
    request.message.as_of_cursor = reason === 'other cursor' ? b.cursor : result.body.cursor;
    const response = await send(`${path}/messages?wait=1`, request, reason === 'other owner' ? 'other' : 'sample');
    assert.equal(response.status, reason === 'disabled' ? 405 : reason === 'other owner' ? 404 :
      ['early', 'closed', 'second query'].includes(reason) ? 409 : 400);
    assert.deepEqual(reads, reason === 'second query' ? ['sample-a'] : []);
    assert.equal(response.body.events, undefined);
  });
}

test('paired Core: expiry during submission cannot publish a late acceptance', async t => {
  const gate = Promise.withResolvers(), entered = Promise.withResolvers();
  const {send, advance, reports, stops} = await conversationLab(t, true, {
    submit() { entered.resolve(); return gate.promise; },
    finish() { assert.fail('expired'); }
  });
  const result = send(base + '?wait=1', sample('sample-a'));
  await entered.promise;
  advance(probe.MAX_TRIAL_MS);
  gate.resolve();
  assert.equal((await result).status, 410);
  assert.deepEqual(stops, ['expired']);
  assert.deepEqual(reports, []);
});

test('paired Core: closing the later chat before execution does not discard its peer',
  {skip:process.env.TANKEI_POPPY_CORE !== '1', timeout:90000}, async t => {
    const {openSampleCore} = await import('../scripts/muse-poppy/sample-core.mjs');
    const core = await openSampleCore();
    t.after(() => core.close().catch(() => {}));
    const {send, reports} = await conversationLab(t, true, core);
    t.mock.timers.enable({apis:['setTimeout']});
    const {status:left, body:a} = await send(base + '?wait=1', sample('sample-a'));
    assert.equal(left, 201);
    const {status:right, body:b} = await send(base + '?wait=1', sample('sample-b'));
    assert.equal(right, 201);
    assert.equal((await send(`${base}/${b.conversation_id}/close`, {id:id()})).status, 202);
    t.mock.timers.tick(180000);
    const result = await send(`${base}/${a.conversation_id}/events?cursor=${a.cursor}&wait=2`);
    assert.equal(result.body.events.at(-1).message.data.state, 'completed');
    assert.deepEqual(reports.filter(r => r.phase === 'completed').map(r => r.sample), ['sample-a']);
    const summary = await core.close();
    assert.equal(summary.tasks, 2);
    assert.equal(summary.tool_calls, 1);
    assert.equal(summary.pending, 1);
  });

test('paired Core: B then A through the socket, persisted acceptance, reverse results, zero ACKs',
  {skip:process.env.TANKEI_POPPY_CORE !== '1', timeout:90000}, async t => {
    assert.ok(existsSync(new URL('../scripts/muse-poppy/sample-core.mjs', import.meta.url)),
      'missing disposable Core adapter');
    const {openSampleCore} = await import('../scripts/muse-poppy/sample-core.mjs');
    const core = await openSampleCore();
    t.after(() => core.close().catch(() => {}));
    const {send, reports, stops} = await conversationLab(t, true, core);
    t.mock.timers.enable({apis:['setTimeout']});
    const first = sample('sample-b'), second = sample('sample-a');
    const start = body => send(base + '?wait=1', body);
    const [b, duplicate] = await Promise.all([start(first), start(first)]);
    assert.deepEqual(duplicate, b);
    const a = await start(second);
    for (const {status, body} of [b, a]) {
      assert.equal(status, 201);
      assert.match(body.events.at(-1).message.text, /Core 已受理/);
    }
    const digests = {};
    for (const [delay, {body}, req, label] of [[120000,a,second,'A'], [60000,b,first,'B']]) {
      const path = `${base}/${body.conversation_id}/events?cursor=${body.cursor}`;
      t.mock.timers.tick(delay);
      const reply = await send(path + '&wait=2');
      const [event] = reply.body.events;
      assert.equal(reply.body.events.length, 1);
      assert.equal(event.message.as_of_request, req.id);
      const {state, verification} = event.message.data;
      assert.equal(state, 'completed');
      assert.equal(event.message.text, `样例地点 ${label}，核对码 ${verification}`);
      assert.deepEqual((await send(path)).body.events, [event]);
      const digest = createHash('sha256').update(verification).digest('hex');
      digests[req.message.text] = digest;
      assert.equal(reports.find(r => r.sample === req.message.text && r.phase === 'completed').digest, digest);
      assert.equal(JSON.stringify(reports).includes(verification), false);
    }
    assert.notEqual(digests['sample-a'], digests['sample-b']);
    assert.deepEqual(reports.filter(r => r.phase === 'accepted').map(r => r.sample), ['sample-b','sample-a']);
    assert.deepEqual(reports.filter(r => r.phase === 'completed').map(r => r.sample), ['sample-a','sample-b']);
    assert.deepEqual(await core.close(), {tasks:2, pending:2, wrong_origin:2, unconfirmed:2,
      tool_calls:2, phone_requests:0, digests});
    assert.deepEqual(stops, []);
  });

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

test('paired Core: launch privately, submit one sample, stop without executing it', {
  skip:process.env.TANKEI_POPPY_CORE !== '1', timeout:100000
}, async t => {
  const cwd = mkdtempSync(join(tmpdir(), 'tmp_tankei_conversations_'));
  t.after(() => rmSync(cwd, {recursive:true, force:true}));
  const socketPath = process.platform === 'win32' ? `\\\\.\\pipe\\tmp_tankei_${id()}` : `./tmp_tankei_${id()}.sock`;
  const agent = await syntheticAgent(probe.MUSE_AGENT);
  const program = fileURLToPath(new URL('../scripts/muse-poppy/trial.mjs', import.meta.url));
  const child = spawn(process.execPath, [program, origin, socketPath, '--paired-core'],
    {cwd, stdio:['pipe','pipe','pipe'], windowsHide:true});
  const closed = once(child, 'close');
  t.after(async () => {
    if (child.exitCode === null && child.signalCode === null) child.kill('SIGTERM');
    await closed;
  });
  let output = '';
  child.stdout.setEncoding('utf8').on('data', chunk => { output += chunk; });
  const notice = once(child.stdout, 'data');
  child.stdin.end(JSON.stringify({checked:Date.now(), client_id:probe.MUSE_AGENT,
    jwks_uri:'https://muse.ai/poppy/jwks.json', versions:['1.0'], jwks:agent.jwks}));
  const [ready] = await Promise.race([notice, closed]);
  assert.equal(String(ready).trim(), 'trial ready');
  const socket = process.platform === 'win32' ? socketPath : join(cwd, socketPath);
  const req = sample('sample-a');
  const submit = async body => {
    const token = await agent.sign(id(), 'POST', base);
    return new Promise((resolve, reject) => {
      const client = request({socketPath:socket, method:'POST', path:base, agent:false, timeout:15000,
        headers:{Host:new URL(origin).host, 'Poppy-Version':'1.0', 'Poppy-Session':token,
          'Content-Type':'application/json'}}, res => {
        res.resume();
        res.on('end', () => resolve(res.statusCode));
      });
      client.on('timeout', () => client.destroy(new Error('private trial timeout')));
      client.on('error', reject);
      client.end(JSON.stringify(body));
    });
  };
  assert.equal(await submit(req), 201);
  assert.equal(await submit(sample('sample-a')), 409);
  assert.equal((await closed)[0], 0);
  assert.match(output, /trial stopped: sample_used/);
  const summary = JSON.parse(output.split('\n').find(line => line.startsWith('{"core":'))).core;
  assert.deepEqual(summary, {tasks:1, pending:0, wrong_origin:0, unconfirmed:0, tool_calls:0,
    phone_requests:0, digests:{}});
  assert.equal(output.includes(req.id), false);
  assert.equal(existsSync(socket), false);
});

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
