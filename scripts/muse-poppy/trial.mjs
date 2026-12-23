import {createServer} from 'node:http';
import {readFileSync} from 'node:fs';
import {createSocketTrial, MUSE_AGENT, museRoots} from './probe.mjs';

function fail() {
  process.stdout.write('trial unavailable\n');
  process.exitCode = 2;
}

const [origin, socketPath, ...extra] = process.argv.slice(2);
if (!origin || !socketPath || extra.length) {
  fail();
} else {
  try {
    const input = readFileSync(0);
    if (input.length > 65536) throw new Error('snapshot too large');
    const snapshot = JSON.parse(input.toString('utf8'));
    const {keys} = await museRoots(snapshot);
    if (snapshot.client_id !== MUSE_AGENT) throw new Error('invalid snapshot');
    let deadline;
    const server = createServer();
    const stop = () => {
      clearTimeout(deadline);
      if (server.listening) server.close();
    };
    server.on('request', createSocketTrial({
      origin,
      clientId:MUSE_AGENT,
      jwks:{keys},
      socketPath,
      report:event => process.stdout.write(`${JSON.stringify(event)}\n`),
      stop
    }));
    server.on('error', () => {
      stop();
      fail();
    });
    deadline = setTimeout(stop, 30 * 60 * 1000);
    deadline.unref();
    server.listen(socketPath);
  } catch {
    fail();
  }
}
