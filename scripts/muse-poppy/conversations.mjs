// SELF-11: the lab and the bounded socket trial never authenticate a native chat.
import {createHash, createHmac, randomBytes} from 'node:crypto';
import {isDeepStrictEqual} from 'node:util';
import {MAX_TRIAL_MS, MUSE_AGENT, sessionVerifier} from './probe.mjs';

const endpoint = '/poppy/conversations';
const route = /^\/poppy\/conversations\/([A-Za-z0-9_-]{1,256})\/(messages|events|close|handoff|handoff\/cancel)$/;
const id = () => randomBytes(16).toString('base64url');
const validId = value => typeof value === 'string' && /^[A-Za-z0-9_-]{1,256}$/.test(value);
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const samples = new Map([['sample-a', '样例地点 A'], ['sample-b', '样例地点 B']]);

// Only the paired synthetic trial recognizes these two complete Muse greetings.
// Never extract a target from an arbitrary sentence that mentions a sample.
function trialSample(text, paired) {
  if (samples.has(text)) return text;
  if (!paired || typeof text !== 'string') return null;
  const phrase = text.trim().replaceAll('\u2019', "'").replace(/[ \r\n\t]+/g, ' ');
  for (const name of samples.keys()) {
    if (phrase === `Hello, I'm Muse. I'm writing about ${name}. Could you help with that?` ||
        phrase === `Hi, I'm Muse. I'm looking into ${name} and would like your help. Could you tell me more about it?`) {
      return name;
    }
  }
  return null;
}

function send(res, status, value) {
  res.writeHead(status, {'Content-Type':'application/json', 'Cache-Control':'no-store'});
  res.end(JSON.stringify(value));
}

async function bodyOf(req) {
  if (req.headersDistinct['content-type']?.length !== 1 ||
      !/^application\/json(?:;\s*charset=utf-8)?$/i.test(req.headers['content-type']) ||
      req.headers['content-encoding'] || Number(req.headers['content-length']) > 16384) return null;
  const chunks = [];
  let size = 0;
  for await (const chunk of req.iterator({destroyOnReturn:false})) {
    size += chunk.length;
    if (size > 16384) {
      req.resume();
      return null;
    }
    chunks.push(chunk);
  }
  return JSON.parse(new TextDecoder('utf8', {fatal:true}).decode(Buffer.concat(chunks)));
}

function validMessage(m) {
  return object(m) && ['agent','human'].includes(m.author?.type) &&
    !['role','id','as_of_request','extensions'].some(k => k in m) &&
    (!('as_of_cursor' in m) || (m.author.type === 'agent' && validId(m.as_of_cursor))) &&
    (!('text' in m) || typeof m.text === 'string') &&
    (!('context' in m) || object(m.context)) && (!('data' in m) || object(m.data)) &&
    Boolean(m.text?.trim() || m.context || m.data);
}

function append(conversation, ...events) {
  if (conversation.closed) return;
  // A waiting reader must see the final reply and its terminal state together.
  const entries = events.map(event => ({id:id(), created_at:new Date().toISOString(), ...event}));
  conversation.events.push(...entries);
  const last = entries.at(-1);
  if (last.type === 'state') conversation.closed = last.closed;
  for (const notify of conversation.listeners) notify(entries);
}

const closedState = {type:'state', handoff:'none', responder:'agent', closed:true};

function reply(conversation, request, text, state, verification) {
  if (conversation.closed || conversation.trial?.expired()) return;
  const data = {state};
  // Created only after completion, stable on reread. Never used for routing or access.
  if (state === 'completed') {
    data.verification = verification ?? randomBytes(10).toString('hex');
    if (conversation.trial) {
      text += `，核对码 ${data.verification}`;
      conversation.trial.record(conversation, 'completed', data.verification);
    }
  }
  append(conversation, {type:'message', message:{id:id(), role:'company', author:{type:'agent'},
    as_of_request:request, text, data}});
}

function receive(conversation, body, dispatch, sample) {
  append(conversation, {type:'message', message:{...body.message, role:'user', id:body.id}});
  if (!samples.has(sample)) {
    reply(conversation, body.id, '仅支持两项测试样例，未提交任务。', 'unsupported');
    return;
  }
  const core = conversation.trial?.core;
  reply(conversation, body.id, core ? '隔离 Core 已受理，结果将另行返回。' :
    '测试代理已接收，结果将另行返回。', 'accepted');
  const job = {conversationId:conversation.id, requestId:body.id, sample};
  Promise.resolve().then(() => conversation.trial ? dispatch(job, conversation) : dispatch(job)).then(result => {
    const place = core ? result.place : result;
    if (place !== samples.get(sample)) throw new Error('unexpected sample result');
    if (core && (typeof result.verification !== 'string' || !/^[0-9a-f]{20}$/.test(result.verification))) {
      throw new Error('missing Core proof');
    }
    reply(conversation, body.id, place, 'completed', core ? result.verification : undefined);
  }).catch(() => reply(conversation, body.id, '结果未确认，未重试。', 'unknown'));
}

function snapshot(c, start) {
  return {conversation_id:c.id, events:c.events.slice(start), cursor:c.events.at(-1).id,
    has_more:false, working:false, handoff:'none', responder:'agent', closed:c.closed};
}

// A query response and a concurrent events reader can carry the same event.
// Count the first offer only. Neither path is an acknowledgement.
function offered(c, event) {
  if (!c.trial) return;
  if (event.type === 'state' && event.closed && c.finalQuery && !c.closureOffered) {
    c.closureOffered = true;
    c.trial.record(c, 'closure_offered');
  }
  if (event.message?.role !== 'company') return;
  const {verification, check} = event.message.data;
  if (verification && !c.offered) {
    c.offered = true;
    c.trial.record(c, 'offered', verification);
  }
  if (check && !c.checkOffered) {
    c.checkOffered = true;
    c.trial.record(c, 'check_offered', check);
  }
}

function readEvents(res, c, start, stream, wait) {
  const frame = e => {
    offered(c, e);
    return `id: ${e.id}\ndata: ${JSON.stringify(e)}\n\n`;
  };
  const json = () => {
    const data = snapshot(c, start);
    data.events.forEach(e => offered(c, e));
    send(res, 200, data);
  };
  if (stream) {
    res.writeHead(200, {'Content-Type':'text/event-stream', 'Cache-Control':'no-store'});
    for (const event of c.events.slice(start)) res.write(frame(event));
    res.write('event: working\ndata: {"working":false}\n\n');
    if (c.closed) return res.end();
  } else if (start < c.events.length || !wait || c.closed) {
    return json();
  }
  const dispose = () => {
    c.listeners.delete(notify);
    clearTimeout(timer);
  };
  const finish = () => {
    dispose();
    if (stream) res.end();
    else json();
  };
  const notify = entries => {
    if (stream) for (const event of entries) res.write(frame(event));
    if (!stream || c.closed) finish();
  };
  const cap = c.trial ? 25 : 5;
  const timer = setTimeout(finish, stream ? (c.trial ? 25000 : 8000) : Math.min(wait, cap) * 1000);
  c.listeners.add(notify);
  res.once('close', dispose);
}

export function createConversations({origin, clientId, jwks, dispatch}) {
  const {host, hostname, port} = new URL(origin);
  if (hostname !== '127.0.0.1' || !port || origin !== `https://${host}` ||
      clientId !== `${origin}/test-agent/agent.json` || !jwks?.keys?.length ||
      typeof dispatch !== 'function') throw new Error('loopback test only');
  return handler({origin, clientId, jwks, dispatch}, socket => socket.encrypted &&
    socket.localAddress === hostname && socket.localPort === +port && socket.remoteAddress === hostname);
}

export function trialTarget({origin, clientId, socketPath}) {
  const local = process.platform === 'win32' ? /^\\\\\.\\pipe\\tmp_tankei_[0-9A-Za-z_-]+$/ :
    /^\.\/tmp_tankei_[0-9A-Za-z_-]+\.sock$/;
  const test = origin === 'https://service.example.invalid' &&
    [MUSE_AGENT, 'https://agent.example.invalid/test/agent.json'].includes(clientId) && local.test(socketPath);
  const live = origin === 'https://dev.tankei.yunobase.com' && clientId === MUSE_AGENT &&
    socketPath === '/run/tankei-muse-poppy/trial.sock' && process.platform === 'linux';
  return live ? 'live' : test ? 'private' : null;
}

export function createConversationTrial(options) {
  return boundedTrial(options, false);
}

// Only this factory may attach a worker to the live socket. It cannot take a caller's executor.
export async function openPairedCoreTrial(options, target, manual = false) {
  if (!['private','live'].includes(target) || target !== trialTarget(options) ||
      typeof manual !== 'boolean' ||
      options.clientId !== MUSE_AGENT || !options.jwks?.keys?.length ||
      Object.keys(options).some(k => !['origin','clientId','socketPath','jwks','stop','report'].includes(k))) {
    throw new Error('invalid Core trial');
  }
  const core = await (await import('./sample-core.mjs')).openSampleCore(options.report);
  try {
    return {core, handle:boundedTrial({...options, paired:true, core, manual}, target === 'live')};
  } catch (error) {
    await core.close();
    throw error;
  }
}

function boundedTrial({origin, clientId, jwks, socketPath, report, stop, paired = false, manual = false,
  core, now = () => performance.now()}, allowLiveCore) {
  const target = trialTarget({origin, clientId, socketPath});
  if (core !== undefined && ((target !== 'private' && !allowLiveCore) || !paired || typeof core?.submit !== 'function' ||
      typeof core.finish !== 'function')) throw new Error('private paired Core only');
  if (typeof manual !== 'boolean' || (manual && typeof core?.query !== 'function')) {
    throw new Error('manual queries require paired Core');
  }
  if (!target || !jwks?.keys?.length || typeof report !== 'function' ||
      typeof stop !== 'function') throw new Error('invalid conversation trial');
  const started = now(), timers = new Set(), used = new Set(), bindingKey = randomBytes(32);
  let stopped = false, calls = 0, owner, first;
  function close(reason) {
    if (stopped) return;
    stopped = true;
    first = undefined;
    for (const timer of timers) clearTimeout(timer);
    stop(reason);
  }
  const trial = {
    core,
    manual,
    now,
    close,
    sampleFor:text => trialSample(text, paired),
    expired() {
      const age = now() - started;
      if (!Number.isFinite(age) || age < 0 || age >= MAX_TRIAL_MS) close('expired');
      return stopped;
    },
    allow() { return ++calls <= 128; },
    binding(ownerValue, requestId) {
      return createHmac('sha256', bindingKey).update(JSON.stringify([ownerValue, requestId])).digest('hex');
    },
    matches(value) { return !owner || value === owner; },
    take(value, sample) {
      if (used.has(sample) || !this.matches(value)) return false;
      owner = value;
      used.add(sample);
      return true;
    },
    record(c, phase, code, submittedAt) {
      const entry = {phase, sample:c.sample, elapsed_ms:Math.round(now() - started)};
      if (core) entry.backend = 'isolated_core';
      if (submittedAt !== undefined) entry.commit_ms = Math.round(now() - submittedAt);
      if (code) entry.digest = createHash('sha256').update(code).digest('hex');
      report(entry);
    }
  };
  const dispatch = ({sample}, conversation) => new Promise((resolve, reject) => {
    if (trial.expired()) return;
    const schedule = delay => {
      const timer = setTimeout(() => {
        timers.delete(timer);
        if (trial.expired() || conversation.closed) return;
        if (!core) return resolve(samples.get(sample));
        Promise.resolve().then(() => core.finish(sample, conversation.binding)).then(resolve, reject);
      }, delay);
      timer.unref?.();
      timers.add(timer);
    };
    if (!paired) return schedule(sample === 'sample-a' ? 180000 : 120000);
    // Both samples must be in flight, even when the second approval is delayed.
    if (!first) {
      first = schedule;
      return;
    }
    first(180000);
    first = undefined;
    schedule(120000);
  });
  return handler({origin, clientId, jwks, dispatch}, socket =>
    typeof socket.server.address() === 'string' && socket.server.address() === socketPath, trial);
}

function handler({origin, clientId, jwks, dispatch}, accepts, trial) {
  const {host} = new URL(origin);
  const verify = sessionVerifier({origin, clientId, jwks});
  const conversations = new Map(), requests = new Map();
  const discovery = {protocol_version:'1.0', organization:{name:'TANKEI', domain:host},
    web:{disabled:true}, agent:{protocols:[{type:'poppy', endpoint:origin + endpoint,
      description:'TANKEI test agent. Start one new conversation with exact text sample-a or sample-b. No private data. A later message carries the result and verification code.'}]}};

  return async (req, res) => {
    const fail = (error, status = 400, diagnostic = error) => {
      send(res, status, {error});
      trial?.close(diagnostic);
    };
    const invalid = stage => fail('invalid_request', 400, `invalid_request:${stage}`);
    const h = req.headersDistinct;
    if (trial?.expired()) return fail('closed', 410);
    if (trial && !trial.allow()) return fail('limit', 429);
    if (!accepts(req.socket) || h.host?.length !== 1 || req.headers.host !== host) {
      return fail('denied', 403);
    }
    if (h.cookie || h.authorization || (req.method === 'GET' &&
        (h['transfer-encoding'] || Number(req.headers['content-length'] ?? 0) !== 0))) return invalid('headers');
    if (req.method === 'GET' && req.url === '/.well-known/poppy.json') {
      trial?.record({}, 'discovery');
      return send(res, 200, discovery);
    }
    const pathname = req.url.split('?')[0];
    const match = route.exec(pathname);
    if (pathname !== endpoint && !match) return fail('not_found', 404);
    const action = match?.[2] ?? 'start';
    const checking = trial?.manual && action === 'messages';
    if (trial && !checking && !['start','events','close'].includes(action)) return fail('method', 405);
    if (req.method !== (action === 'events' ? 'GET' : 'POST')) return fail('method', 405);
    if (h['poppy-version']?.length !== 1 || !/^1\.\d+$/.test(req.headers['poppy-version'])) {
      return fail('version_unsupported');
    }
    const identity = await verify(req, req.method, pathname);
    if (trial?.expired()) return fail('closed', 410);
    if (!identity) return fail('invalid_session');
    if (identity.limited) return fail('limit', 429);
    const query = new URL(req.url, origin).searchParams;
    if ([...query.keys()].some(k => !['wait','cursor'].includes(k) || query.getAll(k).length !== 1) ||
        (query.has('wait') && !/^\d+$/.test(query.get('wait'))) ||
        h['last-event-id']?.length > 1) return invalid('query');
    const stream = action === 'events' && req.headers.accept === 'text/event-stream';
    const cursor = (stream ? req.headers['last-event-id'] : null) ?? query.get('cursor');
    const owner = identity.owner;
    const missing = () => fail('conversation_not_found', 404);
    if (trial && !trial.matches(owner)) return missing();
    const closed = () => fail('conversation_closed', 409);
    let c = match && conversations.get(match[1]);
    if (match && c?.owner !== owner) return missing();
    const start = cursor === null ? 0 : (c ? c.events.findIndex(e => e.id === cursor) + 1 : 0);
    if (cursor !== null && !start) return fail('invalid_cursor');
    if (action === 'events') {
      if (c.listeners.size >= 8) return fail('limit', 429);
      trial?.record(c, stream ? 'stream' : query.has('wait') ? 'wait' : 'read');
      return readEvents(res, c, start, stream, Number(query.get('wait')));
    }
    const body = await bodyOf(req).catch(() => null);
    if (trial?.expired()) return fail('closed', 410);
    if (trial && !trial.matches(owner)) return missing();
    if (!object(body)) return invalid('body');
    if (!validId(body.id)) return invalid('request_id');
    // Session JWT replay is rejected above. A fresh JWT with the same logical request is a retry.
    const key = `${owner}:${body.id}`;
    const prior = requests.get(key);
    // A successful final query can be replayed by request id. An interrupted one cannot.
    if (checking && c.closed && body.id !== c.finalQuery) {
      return send(res, 409, {error:'conversation_closed'});
    }
    if (prior) {
      if (pathname !== prior.pathname || !isDeepStrictEqual(body, prior.body)) {
        return fail('request_id_conflict', 409);
      }
      if (prior.pending) {
        const result = await prior.pending;
        return send(res, result.status, result.response);
      }
      if (trial?.expired()) return fail('closed', 410);
      return send(res, prior.status, prior.response);
    }
    if (requests.size >= 64) return fail('limit', 429);
    if (c?.closed && action !== 'close') return closed();
    if ('parent_conversation_id' in body) {
      if (action !== 'start' || !validId(body.parent_conversation_id)) return invalid('parent');
      const parent = conversations.get(body.parent_conversation_id);
      if (parent?.owner !== owner) return missing();
      return parent.closed ? closed() : invalid('parent'); // No Direct Conversations in the lab.
    }
    if (action === 'start' || action === 'messages') {
      if (Object.keys(body).some(k => k !== 'id' && k !== 'message') || !validMessage(body.message)) {
        return invalid('message_shape');
      }
      const m = body.message;
      const sample = trial ? trial.sampleFor(m.text) : m.text;
      if (trial) {
        if (Object.keys(m).some(k => !['author','text','context'].includes(k) && !(checking && k === 'as_of_cursor')) ||
            Object.keys(m.author).some(k => k !== 'type') ||
            Object.keys(m.context ?? {}).some(k => !['locale','time_zone','user_available'].includes(k))) {
          return invalid('message_fields');
        }
        if (checking) {
          if (m.text !== 'status' || m.author.type !== 'agent') return invalid('query_text');
          if (m.as_of_cursor !== undefined && !c.events.some(e => e.id === m.as_of_cursor &&
              e.message?.role === 'company' && ['accepted','completed'].includes(e.message.data.state))) {
            return invalid('query_cursor');
          }
          const completion = c.events.find(e => e.message?.role === 'company' && e.message.data.state === 'completed');
          if (!completion || c.queried) {
            const response = {error:c.queried ? 'query_used' : 'query_not_ready'};
            trial.record(c, response.error);
            requests.set(key, {pathname, body, status:409, response});
            return send(res, 409, response);
          }
          c.queried = true;
          const pending = recheck(c, body, query.has('wait'), start, completion.message.data.verification);
          requests.set(key, {pathname, body, pending});
          const result = await pending;
          return send(res, result.status, result.response);
        }
        if (!sample) return invalid('sample_text');
        if (!trial.take(owner, sample)) return fail('sample_used', 409);
      }
      const binding = trial?.core ? trial.binding(owner, body.id) : undefined;
      const accept = submittedAt => {
        if (!c) {
          c = {id:id(), owner, events:[], closed:false, listeners:new Set(), trial, sample, binding};
          conversations.set(c.id, c);
        }
        trial?.record(c, 'accepted', undefined, submittedAt);
        receive(c, body, dispatch, sample);
      };
      if (trial?.core) {
        // Reserve the request before waiting for Core. Retries share this exact response.
        const submittedAt = trial.now();
        const pending = Promise.resolve().then(() => trial.core.submit(sample, binding)).then(() => {
          if (trial.expired()) return {status:410, response:{error:'closed'}};
          accept(submittedAt);
          return {status:201, response:query.has('wait') ? snapshot(c, start) : {conversation_id:c.id}};
        }).catch(() => {
          trial.close('core_unavailable');
          return {status:503, response:{error:'unavailable'}};
        });
        requests.set(key, {pathname, body, pending});
        const result = await pending;
        return send(res, result.status, result.response);
      }
      accept();
    } else {
      if (Object.keys(body).length !== 1) return invalid('action_fields');
      if (action === 'close' && !c.closed) {
        trial?.record(c, 'closed');
        append(c, closedState);
      }
      if (action === 'handoff') reply(c, body.id, '测试期间无人工接入。', 'unsupported');
    }
    const status = action === 'start' ? 201 : 202;
    const response = query.has('wait') ? snapshot(c, start) : {conversation_id:c.id};
    if (action === 'close') response.events?.forEach(e => offered(c, e));
    requests.set(key, {pathname, body, status, response});
    return send(res, status, response);
  };
}

// There is no user-supplied task selector. The original conversation owns the lookup.
async function recheck(c, body, wait, start, verification) {
  try {
    c.trial.record(c, 'check_started');
    const {place, check} = await c.trial.core.query(c.sample, c.binding);
    if (c.trial.expired() || c.closed) return {status:410, response:{error:'closed'}};
    if (place !== samples.get(c.sample) || typeof check !== 'string' || !/^[0-9a-f]{20}$/.test(check) ||
        check === verification) throw new Error('invalid check');
    // A previous read may never have reached the chat. Keep the lookup self-contained.
    const data = {state:'checked', check, verification};
    const text = `${place}，查回码 ${check}，完成核对码 ${verification}`;
    c.trial.record(c, 'checked', check);
    c.finalQuery = body.id;
    c.trial.record(c, 'query_closed');
    append(c,
      {type:'message', message:{...body.message, role:'user', id:body.id}},
      {type:'message', message:{id:id(), role:'company', author:{type:'agent'},
        as_of_request:body.id, text, data}},
      closedState);
    const response = wait ? snapshot(c, start) : {conversation_id:c.id};
    response.events?.forEach(e => offered(c, e));
    return {status:202, response};
  } catch {
    c.trial.close('core_unavailable');
    return {status:503, response:{error:'unavailable'}};
  }
}
