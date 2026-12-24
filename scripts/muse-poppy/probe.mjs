// A-09 only. Never delegates to Core or looks up user data.
import {createHash, createHmac, randomBytes} from 'node:crypto';
import {calculateJwkThumbprint, createLocalJWKSet, decodeProtectedHeader, importJWK, jwtVerify} from 'jose';

const path = '/probe/v1/continuity';
const windowSeconds = 60;

function text(value, min = 1) {
  return typeof value === 'string' && value.length >= min && value.length <= 512 && !!value.trim();
}

// Pin the test agent at startup. Never resolve URLs or keys supplied by the caller.
async function verifySession(token, roots, clientId, origin, method, pathname) {
  const header = decodeProtectedHeader(token);
  const now = Math.floor(Date.now() / 1000);
  const delegation = await jwtVerify(header.poppy_dlg, roots, {
    algorithms:['ES256','PS384'], issuer:clientId, typ:'poppy-delegation+jwt',
    requiredClaims:['iat','exp','jti','cnf']
  });
  const {payload:grant, protectedHeader:signer} = delegation;
  if (signer.typ !== 'poppy-delegation+jwt' || !text(signer.kid) || !text(grant.jti, 22) ||
      !Number.isSafeInteger(grant.iat) || !Number.isSafeInteger(grant.exp) ||
      grant.iat > now || grant.exp <= grant.iat || grant.exp - grant.iat > 86400 ||
      ['sub','aud','agent_id'].some(k => k in grant)) return null;
  const jwk = grant.cnf?.jwk;
  if (jwk?.kty !== 'EC' || jwk.crv !== 'P-256' ||
      ['d','p','q','dp','dq','qi','oth','k'].some(k => k in jwk) ||
      header.kid !== await calculateJwkThumbprint(jwk)) return null;
  const key = await importJWK(jwk, 'ES256');
  const {payload} = await jwtVerify(token, key, {
    algorithms:['ES256'], issuer:clientId, audience:origin, typ:'poppy-session+jwt',
    requiredClaims:['sub','sid','iat','jti','htm','htu']
  });
  if (header.typ !== 'poppy-session+jwt' || payload.aud !== origin ||
      payload.htm !== method || payload.htu !== origin + pathname || 'ath' in payload ||
      !Number.isSafeInteger(payload.iat) || Math.abs(now - payload.iat) > windowSeconds ||
      payload.iat >= grant.exp || !text(payload.jti, 22) || !text(payload.sub) ||
      !text(payload.sid) || !/^[A-Za-z0-9_-]{22,256}$/.test(payload.sid) ||
      ('agent_id' in payload && !text(payload.agent_id))) return null;
  return payload;
}

export function sessionVerifier({origin, clientId, jwks}) {
  const roots = createLocalJWKSet(jwks);
  const runKey = randomBytes(32);
  const marker = (...parts) => createHmac('sha256', runKey).update(JSON.stringify(parts))
    .digest('hex').slice(0, 32);
  const seen = new Map();
  return async (req, method, pathname) => {
    if (req.headersDistinct['poppy-session']?.length !== 1) return null;
    const claims = await verifySession(req.headers['poppy-session'], roots, clientId, origin,
      method, pathname).catch(() => null);
    if (!claims) return null;
    // No await between checking and recording. This scope is a single test process.
    const now = Math.floor(Date.now() / 1000);
    for (const [id, until] of seen) if (until < now) seen.delete(id);
    const id = marker('request', clientId, claims.jti);
    if (seen.has(id)) return null;
    if (seen.size >= 512) return {limited:true};
    seen.set(id, claims.iat + windowSeconds);
    return {owner:marker('owner', clientId, claims.sub),
      session:marker('session', clientId, claims.sub, claims.sid)};
  };
}

function send(res, status, body) {
  res.writeHead(status, {'Content-Type':'application/json', 'Cache-Control':'no-store'});
  res.end(JSON.stringify(body));
}

export function createProbe({origin, clientId, jwks, addresses = ['127.0.0.1'], socketGuard}) {
  const {host, hostname, port} = new URL(origin);
  if (!Array.isArray(addresses) || addresses.some(a => a !== '127.0.0.1' && a !== '::1') ||
      !addresses.includes(hostname) || !port || origin !== `https://${host}` ||
      clientId !== `${origin}/test-agent/agent.json` || !Array.isArray(jwks?.keys)) {
    throw new Error('loopback test only');
  }
  const accepts = socket => socket.encrypted && addresses.includes(socket.localAddress) &&
    (!socketGuard || socketGuard(socket));
  return endpoint({host, origin, clientId, jwks}, accepts);
}

export const MAX_TRIAL_MS = 30 * 60 * 1000;
export const MUSE_AGENT = 'https://muse.ai/poppy/agent.json';

// Only the operator fetches the public metadata, never a request to the trial.
export async function museRoots({checked, client_id, jwks_uri, versions, jwks}) {
  const age = Date.now() - checked;
  if (!Number.isSafeInteger(checked) || age < 0 || age > 300000 || client_id !== MUSE_AGENT ||
      jwks_uri !== 'https://muse.ai/poppy/jwks.json' || !Array.isArray(versions) ||
      !versions.includes('1.0') || !Array.isArray(jwks?.keys) ||
      !jwks.keys.length || jwks.keys.length > 16) throw new Error('invalid operator snapshot');
  const ids = new Set();
  for (const key of jwks.keys) {
    if (key.kty !== 'EC' || key.crv !== 'P-256' || key.use !== 'sig' || key.alg !== 'ES256' ||
        !text(key.kid) || ids.has(key.kid) ||
        Object.keys(key).some(k => !['kty','crv','x','y','kid','use','alg'].includes(k))) {
      throw new Error('unexpected key');
    }
    const imported = await importJWK(key, 'ES256');
    if (imported.type !== 'public' || !imported.usages.includes('verify')) throw new Error('invalid key');
    ids.add(key.kid);
  }
  return {keys:structuredClone(jwks.keys)};
}

// A dedicated local socket behind the TLS terminator, never a TCP service.
export function createSocketTrial({origin, clientId, jwks, socketPath, report, stop = () => {},
  now = () => performance.now()}) {
  const parsedOrigin = new URL(origin);
  const {host} = parsedOrigin;
  if (parsedOrigin.protocol !== 'https:' || parsedOrigin.username || parsedOrigin.password ||
      parsedOrigin.pathname !== '/' || parsedOrigin.search || parsedOrigin.hash ||
      origin !== parsedOrigin.origin || !text(socketPath) || typeof report !== 'function') {
    throw new Error('invalid trial config');
  }
  const started = now();
  const groups = new Map();
  let metadataCount = 0, reads = 0, closed = false;
  function close(reason) {
    if (closed) return;
    closed = true;
    stop(reason);
  }
  const trial = {
    expired() {
      const elapsed = now() - started;
      if (!Number.isFinite(elapsed) || elapsed < 0 || elapsed >= MAX_TRIAL_MS) close('expired');
      return closed;
    },
    metadata() {
      if (++metadataCount <= 32) return true;
      close('metadata_limit');
      return false;
    },
    reject() { close('unverified'); },
    close(reason = 'operator') { close(reason); },
    accept({session_marker:session, request_marker:request}) {
      if (!groups.has(session)) groups.set(session, groups.size + 1);
      const digest = createHash('sha256').update(`${session}:${request}`).digest('hex');
      report({index:++reads, group:groups.get(session), digest});
      if (reads === 4) close('complete');
    },
    status() { return {closed, reads, metadata:metadataCount}; }
  };
  const validSocket = process.platform === 'win32'
    ? /^\\\\\.\\pipe\\tmp_tankei_[0-9A-Za-z_-]+$/.test(socketPath)
    : /^\.\/tmp_tankei_[0-9A-Za-z_-]+\.sock$/.test(socketPath) ||
      socketPath === '/run/tankei-muse-poppy/trial.sock';
  if (!validSocket) {
    throw new Error('invalid trial socket');
  }
  return endpoint({host, origin, clientId, jwks}, socket =>
    typeof socket.server.address() === 'string' && socket.server.address() === socketPath, trial);
}

const discoveryPath = '/.well-known/poppy.json';

function endpoint({host, origin, clientId, jwks}, accepts, trial, socketOptions = {}) {
  const verify = sessionVerifier({origin, clientId, jwks});
  const runKey = randomBytes(32);
  const digest = result => createHmac('sha256', runKey)
    .update(JSON.stringify([result.session_marker, result.request_marker])).digest('hex');
  const observations = [];
  const discovery = {
    protocol_version:'1.0', organization:{name:'TANKEI', domain:host},
    web:{disabled:true},
    apis:[{type:'openapi', url:`${origin}/openapi.json`,
      description:'Check signed-out Poppy continuity. No account or task operations.'}]
  };
  const schema = {
    type:'object', additionalProperties:false, required:['request_marker', 'session_marker'],
    properties:{
      request_marker:{type:'string', pattern:'^[0-9a-f]{32}$', description:'New for each request.'},
      session_marker:{type:'string', pattern:'^[0-9a-f]{32}$', description:'Temporary diagnostic, not a chat ID.'}
    }
  };
  const api = {
    openapi:'3.1.0', info:{title:'TANKEI Poppy lab', version:'1.0.0'}, servers:[{url:origin}],
    paths:{[path]:{get:{
      operationId:'checkContinuity', summary:'Check the current signed-out Poppy Session',
      responses:{
        200:{description:'Non-secret markers', content:{'application/json':{schema}}},
        400:{description:'Invalid request, Session or version'}
      }
    }}}
  };
  const handle = async (req, res) => {
    if (!accepts(req.socket) || req.headersDistinct.host?.length !== 1 || req.headers.host !== host) {
      return send(res, 403, {error:'denied'});
    }
    if (trial?.expired()) return send(res, 410, {error:'closed'});
    if (req.method !== 'GET') {
      res.setHeader('Allow', 'GET');
      return send(res, 405, {error:'method'});
    }
    const headers = req.headersDistinct;
    if (req.url.includes('?') || headers.cookie || headers.authorization || headers['transfer-encoding'] ||
        (headers['content-length'] && req.headers['content-length'] !== '0')) {
      return send(res, 400, {error:'invalid'});
    }
    if (trial && (req.url === '/.well-known/poppy.json' || req.url === '/openapi.json') &&
        (req.headersDistinct['poppy-session'] || req.headersDistinct['poppy-version'])) {
      trial.reject();
      return send(res, 400, {error:'invalid'});
    }
    if (req.url === '/.well-known/poppy.json' || req.url === '/openapi.json') {
      if (trial && !trial.metadata()) return send(res, 429, {error:'limit'});
      return send(res, 200, req.url === '/openapi.json' ? api : discovery);
    }
    if (req.url !== path) return send(res, 404, {error:'not_found'});
    if (headers['poppy-version']?.length !== 1 || !/^1\.\d+$/.test(req.headers['poppy-version'])) {
      trial?.reject();
      return send(res, 400, {error:'version_unsupported'});
    }
    const invalid = () => {
      trial?.reject();
      return send(res, 400, {error:'invalid_session'});
    };
    const claims = await verify(req, 'GET', path);
    if (trial?.expired()) return send(res, 410, {error:'closed'});
    if (!claims) return invalid();
    if (claims.limited) return send(res, 429, {error:'limit'});
    const result = {
      session_marker:claims.session,
      request_marker:randomBytes(16).toString('hex')
    };
    trial?.accept(result);
    // Keep four digests and a possible overflow witness, never the raw claims or headers.
    if (observations.length < 5) {
      observations.push(digest(result));
    }
    return send(res, 200, result);
  };
  // Local operator only, never a remote lookup. This classifies observations, not chats.
  handle.compare = replies => {
    if (!Array.isArray(replies) || replies.length !== 4 || observations.length !== 4) return 'inconclusive';
    for (const [i, expected] of observations.entries()) {
      const reply = replies[i];
      if (!text(reply?.session_marker) || !text(reply.request_marker) ||
          digest(reply) !== expected) return 'inconclusive';
    }
    if (new Set(replies.map(r => r.request_marker)).size !== 4) return 'inconclusive';
    const [a, b, b2, a2] = replies.map(r => r.session_marker);
    if (a !== a2 || b !== b2) return 'changed';
    return a === b ? 'shared' : 'separate';
  };
  if (trial) {
    handle.close = () => trial.close();
    handle.status = () => trial.status();
  }
  return handle;
}
