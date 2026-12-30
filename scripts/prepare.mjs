import { readFileSync, existsSync, readdirSync, writeFileSync } from 'node:fs';
import { sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';
import { lists, renderBoard, renderLists } from './work.mjs';
import { reference } from './reference.mjs';
import { theme } from './theme.mjs';
import { checkMarkdown } from './markdown.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
process.chdir(root);
const read = path => readFileSync(path, 'utf8').replaceAll('\r\n', '\n');
const write = process.argv[2] === '--write';
if (process.argv.length > (write ? 3 : 2)) throw new Error('用法：node scripts/prepare.mjs [--write]');
const work = JSON.parse(read('docs/work/tasks.json'));
const outputs = new Map([
  ...renderLists(work,root),
  ['docs/work/index.html', renderBoard(work, root,
    read('scripts/board.html').replace('/*PALETTE*/', theme))],
  // A local file:// preview cannot rely on fetch() to read its sibling JSON.
  ['apps/web/alpha/status-data.js', '// Generated from packages/design/status.json by scripts/prepare.mjs\n' +
    `const statusExamples = ${read('packages/design/status.json').trim()};\n`]
]);
const source = 'outputs/open-source-docs/README.md';
if (existsSync(source)) {
  outputs.set('docs/work/reference.local.md', reference(read(source)));
  console.log('参考资料：223 项，44 项起步');
} else {
  console.log('未附带私有参考资料，跳过原表对照');
}

function checkLinks() {
  const files = ['README.md','CONTRIBUTING.md','CODE_OF_CONDUCT.md','SECURITY.md','scripts/README.md',
    'contracts/README.md','assets/brand/README.md','apps/web/README.md','apps/controller/README.md',
    'apps/controlled/README.md','services/core/README.md'];
  for (const path of readdirSync('docs', {recursive:true})) {
    if (!path.endsWith('.md') || path.startsWith(`archive${sep}notion-`) ||
        (!existsSync(source) && path.endsWith('.local.md'))) continue;
    files.push('docs/' + path.replaceAll('\\','/'));
  }
  for (const path of outputs.keys()) if (path.endsWith('.md') && !files.includes(path)) files.push(path);
  const documents = new Map(files.map(file => [file, outputs.get(file) ?? read(file)]));
  const { total, anchors, tables } = checkMarkdown(documents, path => outputs.has(path) || existsSync(path));
  console.log(`文档：${files.length} 份，${total} 条相对文件链接，${anchors} 个标题锚点，${tables} 张表格`);
}

function checkExclusions() {
  if (!existsSync('.git')) return console.log('未初始化 Git，跳过私有目录排除检查');
  const probes = ['private/contacts/example.xlsx','docs/architecture/local.md','docs/log.md',
    '.codex-attachments/example.txt','archive/preview-20261217/README.md','tools/tag-map/index.html',
    'outputs/open-source-docs/templates.md','docs/work/reference.local.md','contracts/.env','tests/fixture.key',
    'tests/owner.sealed','tests/owner.cred','tests/backup.custody',
    'apps/controller/local.properties','apps/controller/build/example.xml','apps/controller/.gradle/cache',
    'apps/controlled/local.properties','apps/controlled/build/example.xml','apps/controlled/.gradle/cache',
    'apps/controlled/src/main/assets/pairing.json','tools/site/build.mjs',
    'apps/web/.env','packages/design/.env','output/test_a01/example.apk',
    'services/core/.env','services/core/.venv/pyvenv.cfg','services/core/data/PG_VERSION',
    'services/core/tankei_core/.env','output/test_a03/pg16/package/native/bin/postgres.exe',
    '.agent-tmp/tmp_a03_cluster_example/data/pg_hba.conf'];
  const git = args => execFileSync('git', args, {encoding:'utf8'}).trim();
  const ignored = git(['check-ignore','--no-index','--',...probes]).split(/\r?\n/);
  if (ignored.length !== probes.length) throw new Error('存在未排除的私有路径，请检查 .gitignore');
  execFileSync(process.execPath, ['scripts/check-index.mjs'], {stdio:'inherit'});
  console.log(`Git：${probes.length} 项路径检查通过`);
}

checkLinks();
checkExclusions();
const tests = readdirSync('tests').filter(f => /^test_\w+\.test\.mjs$/.test(f)).sort();
if (!tests.length) throw new Error('未找到工程测试');
for (const name of tests) {
  if (!read('docs/agent-files.md').includes(`tests/${name}`)) throw new Error(`未登记测试 ${name}`);
}
execFileSync(process.execPath, ['--test', ...tests.map(name => 'tests/' + name)], {stdio:'inherit'});
for (const [file, contents] of outputs) {
  if (existsSync(file) && read(file) === contents) continue;
  if (!write) throw new Error(`${file} 与源文件不符，核对源文件后运行 node scripts/prepare.mjs --write`);
  writeFileSync(file, contents);
  console.log(`已生成 ${file}`);
}
const counts = Object.entries(lists).map(([id,name]) =>
  `${name} ${work[id].filter(r => r.state === 'done').length}/${work[id].length}`);
console.log(`工程检查通过：${work.tasks.length} 个工作节点。记录：${counts.join('，')}。浏览器、主控和产品联测另行验证。`);
