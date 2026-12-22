import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { theme } from './theme.mjs';

// Keep file:// tools portable, with no external stylesheet or network dependency.
process.chdir(fileURLToPath(new URL('../', import.meta.url)));
const read = file => readFileSync(file, 'utf8');
const files = ['permission-matrix/index.html', 'embedding-policy/index.html',
  'sensitive-permissions/index.html', 'tag-map/template.html'];
const region = /\/\* theme:start \*\/[\s\S]*?\/\* theme:end \*\//g;
const updates = files.map(name => {
  const file = 'tools/' + name;
  const original = read(file);
  if (original.match(region)?.length !== 1) throw new Error(`请检查色表位置：${file}`);
  const newline = original.includes('\r\n') ? '\r\n' : '\n';
  const block = `/* theme:start */\n${theme}\n/* theme:end */`.replace(/\r?\n/g, newline);
  return { file, original, result: original.replace(region, () => block) };
});
for (const {file, original, result} of updates) {
  if (result !== original) writeFileSync(file, result);
}
console.log('色表已同步至三个表单和画布模板。请重新构建画布并运行工程检查。');
