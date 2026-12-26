import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

const read = file => readFileSync(file, 'utf8').replaceAll('\r\n', '\n');
const source = 'packages/design/tokens.json';
const res = 'apps/controller/src/main/res';
const tokens = () => JSON.parse(read(source));

test('A-01：浅色与深色来自同一份可校验的跨端设计数据', () => {
  assert.ok(existsSync(source), '缺少跨端设计源');
  assert.deepEqual(Object.keys(tokens().colors), ['light', 'dark']);
});

for (const [name, change, reason] of [
  ['浅底低对比正文', t => t.colors.light.ink = '#bbbbbb', /light.*ink.*4\.5/],
  ['深色低对比选中项', t => t.colors.dark['action-text'] = '#777777', /dark.*action-text.*4\.5/],
  ['第二强调色', t => t.colors.dark.accent = '#74b8ff', /dark.*accent.*#74b9ff/],
  ['绿色悬停态', t => t.colors.dark['accent-hover'] = '#88ff88', /dark.*accent-hover/],
  ['偏色交互文字', t => t.colors.light['action-text'] = '#006622', /light.*action-text/],
  ['未使用指定强调底文字', t => t.colors.dark['on-accent'] = '#202020', /dark.*on-accent/],
  ['缺少悬停态', t => delete t.colors.light['accent-hover'], /light.*accent-hover/],
  ['缺少深色主题', t => delete t.colors.dark, /dark/],
  ['非灰阶底色', t => t.colors.dark.bg = '#141415', /dark.*bg/],
  ['正文行高不足', t => t.type.body.line = 12, /body/],
  ['缺少间距档位', t => delete t.space.md, /md/],
  ['缺少圆角档位', t => delete t.radius.md, /radius.*md/],
  ['触控区域太小', t => t.touch = 36, /touch/],
]) {
  test(`A-01：拒绝${name}`, async () => {
    const data = tokens();
    change(data);
    const { designOutputs } = await import('../scripts/design.mjs');
    assert.throws(() => designOutputs(data), reason);
  });
}

test('A-01：Web 高对比时工具栏退回实色', () => {
  assert.match(read('apps/web/theme.css'), /prefers-contrast: more[^{}]*\{\s*html \.frost \{[^}]*background: var\(--paper\);[^}]*backdrop-filter: none/);
});

test('A-01：工程色表、Web 和主控日夜资源与源文件完全一致', async () => {
  const { designOutputs } = await import('../scripts/design.mjs');
  const data = tokens();
  for (const [path, text] of designOutputs(data)) assert.equal(read(path), text, `${path} 请重新生成`);
  const web = read('apps/web/theme.css');
  const dimensions = read(`${res}/values/tk_dimensions.xml`);
  for (const [mode, colors] of Object.entries(data.colors)) {
    const xml = read(`${res}/values${mode === 'dark' ? '-night' : ''}/tk_colors.xml`);
    const css = web.split(`:root[data-theme="${mode}"] {`)[1].split('}')[0];
    for (const [key, value] of Object.entries(colors)) {
      assert.ok(css.includes(`--${key}: ${value};`), `${mode} Web ${key}`);
      assert.ok(xml.includes(`<color name="tk_${key.replaceAll('-', '_')}">${value}</color>`), `${mode} 主控 ${key}`);
    }
  }
  for (const [key, { size, line, weight }] of Object.entries(data.type)) {
    assert.ok(web.includes(`--size-${key}: ${size / 16}rem;`));
    assert.ok(web.includes(`--line-${key}: ${line / size};`));
    assert.ok(web.includes(`--weight-${key}: ${weight};`));
    assert.ok(dimensions.includes(`name="tk_size_${key}">${size}sp</dimen>`));
    assert.ok(dimensions.includes(`name="tk_line_${key}">${line}sp</dimen>`));
    assert.ok(dimensions.includes(`name="tk_weight_${key}">${weight}</integer>`));
  }
  for (const [key, value] of Object.entries(data.space)) {
    assert.ok(web.includes(`--space-${key}: ${value}px;`));
    assert.ok(dimensions.includes(`name="tk_space_${key}">${value}dp</dimen>`));
  }
  for (const [key, value] of Object.entries(data.radius)) {
    assert.ok(web.includes(`--radius-${key}: ${value}px;`));
    assert.ok(dimensions.includes(`name="tk_radius_${key}">${value}dp</dimen>`));
  }
  assert.ok(web.includes(`--touch: ${data.touch}px;`));
  assert.ok(dimensions.includes(`name="tk_touch">${data.touch}dp</dimen>`));
});
