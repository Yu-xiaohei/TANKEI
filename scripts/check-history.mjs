import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

function git(args, input = '', allowed = [0]) {
  const result = spawnSync('git', ['--no-replace-objects', '--no-lazy-fetch', ...args], {
    input, maxBuffer: 32 * 1024 * 1024, windowsHide: true
  });
  if (result.error || !allowed.includes(result.status)) throw new Error('git');
  return result.stdout;
}

function tips() {
  if (process.argv.length === 2) return ['HEAD'];
  if (process.argv.length !== 3 || process.argv[2] !== '--pre-push') throw new Error('mode');
  const result = new Set();
  for (const line of readFileSync(0, 'utf8').split(/\r?\n/)) {
    if (!line) continue;
    const fields = line.split(' ');
    const oid = /^(?:[a-f0-9]{40}|[a-f0-9]{64})$/;
    if (fields.length !== 4 || !oid.test(fields[1]) || !oid.test(fields[3])) throw new Error('ref');
    if (!/^0+$/.test(fields[1])) result.add(fields[1]);
  }
  return [...result];
}

function check(refs) {
  if (!refs.length) return;
  if (git(['rev-parse', '--is-shallow-repository']).toString().trim() !== 'false') throw new Error('shallow');
  // Check all parents, including already-published ones and merge-only additions.
  const commits = git(['rev-list', '--stdin'], refs.map(ref => `${ref}^{commit}\n`).join(''));
  if (!commits.length) throw new Error('empty');
  const raw = git(['diff-tree', '--stdin', '--root', '-r', '-m', '-z', '--no-renames',
    '--no-commit-id', '--name-only', '--no-ext-diff', '--no-textconv'], commits);
  if (!raw.length) return;
  const names = new Set(new TextDecoder('utf-8', {fatal:true}).decode(raw).split('\0'));
  names.delete('');
  const reserved = /^(?:(?:private|archive|\.codex-attachments|outputs?|tools|\.agent-tmp|docs\/archive)\/|docs\/(?:log\.md|work\/reference\.local\.md)$|docs\/architecture\/(?!map\.md$))/i;
  if ([...names].some(path => reserved.test(path)) ||
      git(['check-ignore', '--no-index', '-z', '--stdin'], [...names].join('\0') + '\0', [0, 1]).length) {
    console.error('历史含私有路径，停止推送并联系项目所有者。');
    process.exitCode = 1;
  }
}

try {
  check(tips());
} catch {
  console.error('无法完整核验提交历史，停止推送。');
  process.exitCode = 2;
}
