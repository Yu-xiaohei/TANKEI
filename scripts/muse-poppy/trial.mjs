import {createServer} from 'node:http';
import {chmodSync, lstatSync, readFileSync, unlinkSync} from 'node:fs';
import {createSocketTrial, MUSE_AGENT, museRoots} from './probe.mjs';

function fail() {
  process.stdout.write('trial unavailable\n');
  process.exitCode = 2;
}

const [origin, socketPath, mode, ...extra] = process.argv.slice(2);
const manual = ['--paired-core-query','--paired-core-query-live'].includes(mode);
const target = ['--paired-core','--paired-core-query'].includes(mode) ? 'private' :
  ['--paired-core-live','--paired-core-query-live'].includes(mode) ? 'live' : null;
if (!origin || !socketPath || extra.length || (!target && ![undefined, '--conversations', '--paired'].includes(mode))) {
  fail();
} else {
  let core;
  try {
    const input = readFileSync(0);
    if (input.length > 65536) throw new Error('snapshot too large');
    const snapshot = JSON.parse(input.toString('utf8'));
    const {keys} = await museRoots(snapshot);
    if (snapshot.client_id !== MUSE_AGENT) throw new Error('invalid snapshot');
    let deadline, socketIdentity, stopping = false;
    const server = createServer();
    const cleanupSocket = () => {
      if (process.platform === 'win32' || !socketIdentity) return;
      try {
        const current = lstatSync(socketPath);
        if (current.isSocket() && current.uid === socketIdentity.uid &&
            current.dev === socketIdentity.dev && current.ino === socketIdentity.ino) {
          unlinkSync(socketPath);
        }
      } catch (error) {
        if (error.code !== 'ENOENT') process.stderr.write('socket cleanup failed\n');
      }
      socketIdentity = undefined;
    };
    const stop = reason => {
      if (stopping) return;
      stopping = true;
      clearTimeout(deadline);
      const finish = async () => {
        cleanupSocket();
        if (core) {
          try {
            process.stdout.write(`${JSON.stringify({core:await core.close()})}\n`);
          } catch {
            fail();
          }
        }
        process.stdout.write(`trial stopped: ${reason}\n`);
      };
      if (server.listening) {
        server.close(finish);
        if (mode) setTimeout(() => server.closeAllConnections(), 250).unref();
      } else finish();
    };
    const options = {
      origin,
      clientId:MUSE_AGENT,
      jwks:{keys},
      socketPath,
      report:event => process.stdout.write(`${JSON.stringify(event)}\n`),
      stop
    };
    let handle;
    if (!mode) handle = createSocketTrial(options);
    else {
      const {createConversationTrial, openPairedCoreTrial} = await import('./conversations.mjs');
      if (target) ({handle, core} = await openPairedCoreTrial(options, target, manual));
      else handle = createConversationTrial({...options, paired:mode === '--paired'});
    }
    server.on('request', (req, res) => {
      handle(req, res).catch(() => {
        res.destroy();
        stop('handler_error');
      });
    });
    if (mode) {
      server.maxConnections = 12;
      server.requestTimeout = 10000;
      server.headersTimeout = 5000;
      server.keepAliveTimeout = 2000;
    }
    server.on('error', () => {
      stop('server_error');
      fail();
    });
    server.once('listening', () => {
      try {
        if (process.platform !== 'win32') {
          const socket = lstatSync(socketPath);
          if (!socket.isSocket() || socket.uid !== process.getuid()) throw new Error('invalid socket');
          socketIdentity = {uid:socket.uid, dev:socket.dev, ino:socket.ino};
          chmodSync(socketPath, 0o660);
          if ((lstatSync(socketPath).mode & 0o777) !== 0o660) throw new Error('invalid socket mode');
        }
        process.stdout.write('trial ready\n');
      } catch {
        fail();
        stop('startup_failed');
      }
    });
    process.once('SIGINT', () => stop('sigint'));
    process.once('SIGTERM', () => stop('sigterm'));
    process.once('exit', cleanupSocket);
    if (process.platform !== 'win32') process.umask(0o077);
    deadline = setTimeout(() => stop('expired'), 30 * 60 * 1000);
    deadline.unref();
    server.listen(socketPath);
  } catch {
    if (core) await core.close().catch(() => {});
    fail();
  }
}
