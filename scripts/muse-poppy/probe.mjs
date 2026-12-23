// A-09 only. The test harness owns the TLS listener and disposable agent.
import {createHmac, randomBytes} from 'node:crypto';
import {calculateJwkThumbprint, createLocalJWKSet, decodeProtectedHeader, importJWK, jwtVerify} from 'jose';

const path = '/probe/v1/continuity';
const windowSeconds = 60;

function text(value, min = 1) {
  return typeof value === 'string' && value.length >= min && value.length <= 512 && !!value.trim();
}

// Pin the test agent at startup. Never resolve URLs or keys supplied by the caller.
async function verifySession(token, roots, clientId, origin) {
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
      payload.htm !== 'GET' || payload.htu !== origin + path || 'ath' in payload ||
      !Number.isSafeInteger(payload.iat) || Math.abs(now - payload.iat) > windowSeconds ||
      payload.iat >= grant.exp || !text(payload.jti, 22) || !text(payload.sub) ||
      !text(payload.sid) || !/^[A-Za-z0-9_-]{22,256}$/.test(payload.sid) ||
      ('agent_id' in payload && !text(payload.agent_id))) return null;
  return payload;
}

function send(res, status, body) {
  res.writeHead(status, {'Content-Type':'application/json', 'Cache-Control':'no-store'});
  res.end(JSON.stringify(body));
}

export function createProbe({origin, clientId, jwks}) {
  const {host, hostname, port} = new URL(origin);
  if (hostname !== '127.0.0.1' || !port || origin !== `https://${host}` ||
      clientId !== `${origin}/test-agent/agent.json`) throw new Error('loopback test only');
  const roots = createLocalJWKSet(jwks);
  const runKey = randomBytes(32);
  const marker = (...parts) => createHmac('sha256', runKey).update(JSON.stringify(parts))
    .digest('hex').slice(0, 32);
  const seen = new Map();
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
    if (!req.socket.encrypted || req.socket.remoteAddress !== hostname ||
        req.socket.localAddress !== hostname || req.socket.localPort !== Number(port) ||
        req.headersDistinct.host?.length !== 1 || req.headers.host !== host) {
      return send(res, 403, {error:'denied'});
    }
    if (req.method !== 'GET') {
      res.setHeader('Allow', 'GET');
      return send(res, 405, {error:'method'});
    }
    const headers = req.headersDistinct;
    if (req.url.includes('?') || headers.cookie || headers.authorization || headers['transfer-encoding'] ||
        (headers['content-length'] && req.headers['content-length'] !== '0')) {
      return send(res, 400, {error:'invalid'});
    }
    if (req.url === '/.well-known/poppy.json') return send(res, 200, discovery);
    if (req.url === '/openapi.json') return send(res, 200, api);
    if (req.url !== path) return send(res, 404, {error:'not_found'});
    if (headers['poppy-version']?.length !== 1 || !/^1\.\d+$/.test(req.headers['poppy-version'])) {
      return send(res, 400, {error:'version_unsupported'});
    }
    const invalid = () => send(res, 400, {error:'invalid_session'});
    if (headers['poppy-session']?.length !== 1) return invalid();
    const claims = await verifySession(req.headers['poppy-session'], roots, clientId, origin)
      .catch(() => null);
    if (!claims) return invalid();
    // No await between checking and recording. This scope is a single test process.
    const now = Math.floor(Date.now() / 1000);
    for (const [id, until] of seen) if (until < now) seen.delete(id);
    const id = marker('request', clientId, claims.jti);
    if (seen.has(id)) return invalid();
    if (seen.size >= 512) return send(res, 429, {error:'limit'});
    seen.set(id, claims.iat + windowSeconds);
    const result = {
      session_marker:marker('session', clientId, claims.sub, claims.sid),
      request_marker:randomBytes(16).toString('hex')
    };
    // Keep four digests and a possible overflow witness, never the raw claims or headers.
    if (observations.length < 5) {
      observations.push(marker('response', result.session_marker, result.request_marker));
    }
    return send(res, 200, result);
  };
  // Local operator only, never a remote lookup. This classifies observations, not chats.
  handle.compare = replies => {
    if (!Array.isArray(replies) || replies.length !== 4 || observations.length !== 4) return 'inconclusive';
    for (const [i, expected] of observations.entries()) {
      const reply = replies[i];
      if (!text(reply?.session_marker) || !text(reply.request_marker) ||
          marker('response', reply.session_marker, reply.request_marker) !== expected) return 'inconclusive';
    }
    if (new Set(replies.map(r => r.request_marker)).size !== 4) return 'inconclusive';
    const [a, b, b2, a2] = replies.map(r => r.session_marker);
    if (a !== a2 || b !== b2) return 'changed';
    return a === b ? 'shared' : 'separate';
  };
  return handle;
}
