// Private SELF-11 rehearsal only. The subprocess owns its disposable database and pairings.
import {spawn} from 'node:child_process';
import {join, resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {clearTimeout, setTimeout} from 'node:timers';

const root = resolve(import.meta.dirname, '../..');
const cwd = join(root, 'services/core');
const python = join(cwd, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python');

const stages = new Set(['startup','command','pair','submit','readback','execute','prepare','audit']);
const isBinding = value => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value);

export async function openSampleCore(report = () => {}) {
  const child = spawn(python, ['-B', join(root, 'tests/test_muse_poppy_core.py'), '--paired'],
    {cwd, stdio:['pipe','pipe','ignore'], windowsHide:true});
  const exited = new Promise(resolve => {
    child.once('error', () => resolve(false));
    child.once('close', code => resolve(code === 0));
  });
  const lines = createInterface({input:child.stdout})[Symbol.asyncIterator]();
  const unavailable = () => new Error('disposable Core unavailable');
  let failed = false, closing, tail = Promise.resolve();
  const stop = () => {
    failed = true;
    if (child.stdin.writable) child.stdin.end();
  };
  child.stdin.on('error', stop);
  async function read(timeout, action, sample) {
    let timer, stage = 'pipe', tasks = null;
    try {
      const line = await Promise.race([lines.next(), new Promise((_, reject) => {
        timer = setTimeout(() => { stage = 'timeout'; reject(unavailable()); }, timeout);
      })]);
      if (line.done) throw unavailable();
      stage = 'protocol';
      if (line.value.length > 1024) throw unavailable();
      const response = JSON.parse(line.value);
      if ('failed' in response) {
        if (stages.has(response.failed)) stage = response.failed;
        if ([0,1,2].includes(response.tasks)) tasks = response.tasks;
        throw unavailable();
      }
      return response;
    } catch {
      stop();
      report({phase:'core_error', action, sample, stage, tasks, backend:'isolated_core'});
      throw unavailable();
    } finally {
      clearTimeout(timer);
    }
  }
  try {
    if ((await read(80000, 'open')).ready !== true) throw unavailable();
  } catch {
    stop();
    await exited;
    throw unavailable();
  }

  // One outstanding command per pipe. No protocol IDs, goals or HTTP fields cross this boundary.
  function command(action, sample, binding) {
    if (closing || !['sample-a','sample-b'].includes(sample) || !isBinding(binding)) {
      return Promise.reject(unavailable());
    }
    const result = tail.then(async () => {
      if (failed || !child.stdin.writable) throw unavailable();
      child.stdin.write(`${action} ${sample} ${binding}\n`);
      const response = await read(12000, action, sample);
      if (action === 'submit' && response.queued === sample && response.binding === binding) return;
      if (action !== 'submit' && response.sample === sample && response.binding === binding) {
        const field = action === 'query' ? 'check' : 'verification';
        if (typeof response[field] === 'string' && /^[0-9a-f]{20}$/.test(response[field])) {
          return {place:response.place, [field]:response[field]};
        }
      }
      throw unavailable();
    });
    tail = result.catch(stop);
    return result;
  }
  return {
    submit:(sample, binding) => command('submit', sample, binding),
    finish:(sample, binding) => command('finish', sample, binding),
    query:(sample, binding) => command('query', sample, binding),
    close() {
      return closing ??= tail.then(async () => {
        if (child.stdin.writable) child.stdin.end();
        try {
          if (failed) throw unavailable();
          const summary = await read(30000, 'close');
          if (!await exited || ![0,1,2].includes(summary.tasks) || ![0,1,2].includes(summary.pending) ||
              summary.pending > summary.tasks || summary.phone_requests !== 0 ||
              [summary.tool_calls, summary.wrong_origin, summary.unconfirmed,
                Object.keys(summary.digests).length].some(n => n !== summary.pending)) throw unavailable();
          return summary;
        } finally {
          await exited;
        }
      });
    }
  };
}
