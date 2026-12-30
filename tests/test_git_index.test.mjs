import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { copyFileSync, mkdirSync, mkdtempSync, realpathSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const check = join(root, 'scripts/check-index.mjs');
const history = join(root, 'scripts/check-history.mjs');

function fixture(t) {
  const base = resolve(root, '.agent-tmp');
  mkdirSync(base, {recursive: true});
  assert.equal(realpathSync(base), join(realpathSync(root), '.agent-tmp'));
  const cwd = mkdtempSync(join(base, `tmp_git_index_${new Date().toISOString()
    .slice(0, 19).replaceAll(/[-:]/g, '').replace('T', '_')}_`));
  t.after(() => {
    const target = realpathSync(cwd);
    assert.equal(dirname(target), base);
    assert.equal(target, cwd);
    rmSync(target, {recursive: true});
  });
  const env = {...process.env};
  for (const key of Object.keys(env)) if (key.startsWith('GIT_')) delete env[key];
  const git = (...args) => execFileSync('git', args, {cwd, env, encoding:'utf8', input:''}).trim();
  git('init', '--quiet');
  copyFileSync(join(root, '.gitignore'), join(cwd, '.gitignore'));
  const blob = git('hash-object', '-w', '--stdin');
  return {
    ignored: paths => git('check-ignore', '--no-index', '--', ...paths).split(/\r?\n/),
    stage: path => git('update-index', '--add', '--cacheinfo', `100644,${blob},${path}`),
    unstage: path => git('update-index', '--force-remove', '--', path),
    commit: (...parents) => git('-c', 'user.name=fixture', '-c', 'user.email=test@example.invalid',
      'commit-tree', git('write-tree'), ...parents.flatMap(id => ['-p', id]), '-m', 'fixture'),
    inspect: input => spawnSync(process.execPath, [history, '--pre-push'], {cwd, env, encoding:'utf8', input}),
    run: () => spawnSync(process.execPath, [check], {cwd, env, encoding:'utf8'}),
  };
}

test('独立被控端只放行源码与工程文件', t => {
  const repo = fixture(t);
  const allowed = ['README.md', 'build.gradle', 'gradle.properties', 'settings.gradle',
    'src/main/AndroidManifest.xml', 'src/main/java/com/example/Node.java',
    'src/debug/res/values/strings.xml', 'src/androidTest/java/com/example/test_sample.java'];
  const denied = ['local.properties', '.gradle/cache', 'build/generated/example.java',
    'src/main/private.key', 'src/main/assets/pairing.json', 'unreviewed.txt'];
  const paths = names => names.map(name => `apps/controlled/${name}`);
  assert.deepEqual(repo.ignored(paths([...allowed, ...denied])), paths(denied));
});

const zero = '0'.repeat(40);
const update = (oid, ref='work', previous=zero) => `refs/heads/${ref} ${oid} refs/heads/${ref} ${previous}\n`;

test('隔离身份密封文件在源码目录也不进入索引或历史', t => {
  const repo = fixture(t);
  const path = 'tests/owner.sealed';
  assert.deepEqual(repo.ignored(['tests/fixture.key', path]), ['tests/fixture.key', path]);
  repo.stage(path);
  assert.equal(repo.run().status, 1);
  assert.equal(repo.inspect(update(repo.commit())).status, 1);
});

test('宿主凭据和恢复核对单不能随源码提交或推送', t => {
  const repo = fixture(t);
  const paths = ['tests/tankei-owner-a.key', 'tests/tankei-recovery-b.key',
    'tests/owner.cred', 'tests/backup.custody'];
  assert.deepEqual(repo.ignored(paths), paths);
  for (const path of paths) {
    repo.stage(path);
    assert.equal(repo.run().status, 1);
    assert.equal(repo.inspect(update(repo.commit())).status, 1);
    repo.unstage(path);
  }
});

test('历史检查按所有待推送引用核验，删除工作树中的私有文件不能抹去旧提交', t => {
  const repo = fixture(t);
  repo.stage('README.md');
  const clean = repo.commit();
  assert.equal(repo.inspect(update(clean)).status, 0);
  repo.stage('docs/log.md');
  const exposed = repo.commit(clean);
  repo.unstage('docs/log.md');
  const removed = repo.commit(exposed);
  assert.equal(repo.run().status, 0);
  const result = repo.inspect(update(clean) + update(removed, 'other', exposed));
  assert.equal(result.status, 1);
  assert.match(result.stderr, /历史含私有路径/);
  assert.ok(!result.stderr.includes('docs/log.md'));
  assert.equal(repo.inspect(update(repo.commit(clean, removed))).status, 1);
});

test('历史检查覆盖首个提交、合并新增及被忽略的构建文件，无法核实时拒绝', t => {
  const repo = fixture(t);
  repo.stage('README.md');
  const clean = repo.commit();
  repo.stage('CONTRIBUTING.md');
  const other = repo.commit();
  repo.stage('apps/controlled/build/reports/example.txt');
  assert.equal(repo.inspect(update(repo.commit())).status, 1);
  assert.equal(repo.inspect(update(repo.commit(clean, other))).status, 1);
  assert.equal(repo.inspect(update(zero, 'removed', clean)).status, 0);
  assert.equal(repo.inspect(update('1'.repeat(40))).status, 2);
  assert.equal(repo.inspect('unrecognized input\n').status, 2);
});

test('索引检查拒绝强制加入的本地资料，不依赖文件是否存在于工作树', t => {
  const repo = fixture(t);
  repo.stage('README.md');
  assert.equal(repo.run().status, 0);
  for (const path of ['docs/log.md', 'tools/site/build.mjs', 'apps/controlled/build/example.java',
                      'apps/controller/local.properties', 'services/core/tankei_core/.env']) {
    const isolated = fixture(t);
    isolated.stage(path);
    const result = isolated.run();
    assert.equal(result.status, 1);
    assert.match(result.stderr, /已跟踪私有资料/);
    assert.ok(!result.stderr.includes(path));
  }
});
