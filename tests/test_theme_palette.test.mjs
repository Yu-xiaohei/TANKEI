import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { theme as sharedTheme } from '../scripts/theme.mjs';

const read = file => readFileSync(file, 'utf8').replaceAll('\r\n','\n');
const css = read('docs/design/palette.css').trim();
const themes = [...css.matchAll(/:root\s*\{([^}]+)\}/g)].map(([,rules]) =>
  Object.fromEntries([...rules.matchAll(/--([\w-]+):\s*(#[\da-f]{6});/gi)].map(([,key,value]) => [key,value])));

function luminance(hex) {
  const [r,g,b] = hex.slice(1).match(/../g).map(s => parseInt(s,16)/255)
    .map(c => c <= 0.04045 ? c/12.92 : ((c+0.055)/1.055)**2.4);
  return r*0.2126 + g*0.7152 + b*0.0722;
}

test('配色：明暗主题正文、提示、选中态与主按钮文字均满足 4.5:1', () => {
  assert.equal(themes.length,2);
  for (const theme of themes) {
    assert.equal(theme.accent, '#74b9ff');
    for (const key of ['bg','ink','paper','muted','line','bar','on-accent']) {
      assert.equal(new Set(theme[key].slice(1).match(/../g)).size, 1, `${key} 必须使用中性灰阶`);
    }
    const pairs = [['on-accent','accent'],['on-accent','accent-hover'],['ink','bar']];
    for (const bg of ['paper','bg','soft']) for (const fg of ['ink','muted','action-text']) pairs.push([fg,bg]);
    for (const [fg,bg] of pairs) {
      const a = luminance(theme[fg]), b = luminance(theme[bg]);
      const ratio = (Math.max(a,b)+0.05)/(Math.min(a,b)+0.05);
      assert.ok(ratio >= 4.5, `${fg}/${bg} 仅 ${ratio.toFixed(2)}:1`);
    }
  }
});

test('配色：设计基线与色表一致，磨砂光感随全局强调色变化', () => {
  const guide = read('docs/design/README.md');
  for (const token of ['bg', 'paper', 'accent', 'ink', 'muted', 'action-text', 'soft', 'accent-hover']) {
    const row = guide.split('\n').find(line => line.includes('`--' + token + '`'));
    assert.ok(row, `缺少色表说明：${token}`);
    assert.deepEqual(row.split('|')[2].match(/#[\da-f]{6}/gi), themes.map(t => t[token]), token);
  }
  assert.match(css, /linear-gradient\([^;]+var\(--accent\)/);
});

test('品牌：网页原标保留母版的两条路径，独立工具同步内嵌', () => {
  const paths = text => [...text.matchAll(/<path d="([^"]+)"/g)].map(match => match[1]);
  const original = paths(read('assets/brand/00-master/TANKEI-original.svg'));
  const webLogo = read('assets/brand/03-web/tankei-web-auto-theme.svg');
  assert.equal(original.length, 2);
  assert.deepEqual(paths(webLogo), original);
  assert.ok(sharedTheme.includes(encodeURIComponent(webLogo)));
  assert.ok(sharedTheme.includes(css));
  for (const tool of ['permission-matrix/index.html','sensitive-permissions/index.html',
    'embedding-policy/index.html','tag-map/template.html','tag-map/index.html']) {
    const file = `tools/${tool}`;
    if (existsSync(file)) assert.ok(read(file).includes(sharedTheme), `${tool} 品牌或配色未同步`);
  }
});

test('品牌：Alpha 启动图标保留 TK 母版和右下角斜幅，正式入口不带角标', () => {
  const src = 'apps/controller/src';
  const debug = read(`${src}/debug/AndroidManifest.xml`);
  assert.match(debug, /android:icon="@mipmap\/launcher_alpha"/);
  assert.match(debug, /android:roundIcon="@mipmap\/launcher_alpha"/);
  assert.doesNotMatch(read(`${src}/main/AndroidManifest.xml`), /launcher_alpha/);
  const icon = read(`${src}/debug/res/mipmap-anydpi/launcher_alpha.xml`);
  for (const layer of ['foreground', 'monochrome']) {
    assert.ok(icon.includes(`<${layer} android:drawable="@drawable/launcher_alpha_foreground"`));
  }
  const vector = read(`${src}/debug/res/drawable/launcher_alpha_foreground.xml`);
  const mark = read('assets/brand/00-master/TANKEI-original.svg');
  for (const [, path] of mark.matchAll(/<path d="([^"]+)"/g)) {
    assert.ok(vector.includes(`android:pathData="${path}"`));
  }
  assert.match(vector, /android:name="alpha"[^>]+android:rotation="-45"/);
  assert.match(vector, /android:fillType="evenOdd"/);
});
