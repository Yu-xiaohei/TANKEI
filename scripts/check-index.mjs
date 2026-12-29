import { execFileSync } from 'node:child_process';

const tracked = (...args) => execFileSync('git', ['ls-files', '--cached', '-z', ...args]);
// Also check the index: a forced add leaves check-ignore --no-index unchanged.
if (tracked('--ignored', '--exclude-per-directory=.gitignore').length ||
    tracked('--', 'private', 'archive', '.codex-attachments', 'outputs', 'output', 'tools',
            '.agent-tmp', 'docs/archive', 'docs/log.md', 'docs/work/reference.local.md',
            'docs/architecture/*', ':!docs/architecture/map.md').length) {
  console.error('已跟踪私有资料，请停止提交并核对索引');
  process.exitCode = 1;
}
