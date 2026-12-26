import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../', import.meta.url));
const read = name => readFileSync(new URL(`../packages/design/${name}`, import.meta.url), 'utf8').replaceAll('\r\n', '\n');

function keys(obj, names, scope) {
  for (const key of names) if (obj?.[key] == null) throw new Error(`${scope} 缺少 ${key}`);
  for (const key of Object.keys(obj)) if (!names.includes(key)) throw new Error(`${scope} 未知变量 ${key}`);
}

function luminance(hex) {
  const [r, g, b] = hex.slice(1).match(/../g).map(s => parseInt(s, 16) / 255)
    .map(c => c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  return r * 0.2126 + g * 0.7152 + b * 0.0722;
}

function validate({ colors, type, space, radius, touch }) {
  keys(colors, ['light', 'dark'], 'colors');
  const neutrals = ['bg', 'paper', 'ink', 'muted', 'line', 'bar', 'on-accent'];
  for (const [mode, values] of Object.entries(colors)) {
    keys(values, [...neutrals, 'accent', 'accent-hover', 'action-text', 'soft'], mode);
    for (const [key, hex] of Object.entries(values)) {
      if (!/^#[a-f\d]{6}$/.test(hex)) throw new Error(`${mode}.${key} 色值无效`);
      if (neutrals.includes(key) && new Set(hex.slice(1).match(/../g)).size !== 1)
        throw new Error(`${mode}.${key} 须为中性灰阶`);
    }
    if (values.accent !== '#74b9ff') throw new Error(`${mode}.accent 须为 #74b9ff`);
    const pairs = [['on-accent', 'accent'], ['on-accent', 'accent-hover'], ['ink', 'bar']];
    for (const bg of ['bg', 'paper', 'soft']) for (const fg of ['ink', 'muted', 'action-text']) pairs.push([fg, bg]);
    for (const [fg, bg] of pairs) {
      const a = luminance(values[fg]), b = luminance(values[bg]);
      const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      if (ratio < 4.5) throw new Error(`${mode}.${fg}/${bg} 对比度 ${ratio.toFixed(2)}:1 低于 4.5:1`);
    }
    if (values['on-accent'] !== '#111111') throw new Error(`${mode}.on-accent 须为 #111111`);
    // The approved blue and its tints have green halfway between red and blue.
    for (const key of ['accent-hover', 'action-text', 'soft']) {
      const [r, g, b] = values[key].slice(1).match(/../g).map(s => parseInt(s, 16));
      if (b <= r || Math.abs((g - r) / (b - r) - 0.5) > 0.1)
        throw new Error(`${mode}.${key} 须沿用强调色的蓝色色相`);
    }
  }
  keys(type, ['display', 'title', 'section', 'subhead', 'body', 'label', 'caption'], 'type');
  for (const [key, { size, line, weight }] of Object.entries(type)) {
    if (![size, line, weight].every(Number.isInteger) || size < 12 || line < size * 1.375 ||
        weight < 100 || weight > 900) throw new Error(`type.${key} 字号、行高或字重无效`);
  }
  keys(space, ['xs', 'sm', 'md', 'lg', 'xl', 'xxl'], 'space');
  for (const [key, value] of Object.entries(space))
    if (!Number.isInteger(value) || value <= 0) throw new Error(`space.${key} 须为正整数`);
  keys(radius, ['sm', 'md', 'pill'], 'radius');
  for (const [key, value] of Object.entries(radius))
    if (!Number.isInteger(value) || value <= 0) throw new Error(`radius.${key} 须为正整数`);
  if (!Number.isInteger(touch) || touch < 48) throw new Error('touch 须至少为 48');
}

function palette(colors, manual) {
  const block = (mode, selector, indent = '', extras = []) => {
    const properties = Object.entries(colors[mode]).map(([key, value]) => `--${key}: ${value};`);
    return [`${selector} {`, `  color-scheme: ${mode};`, ...properties.map(p => `  ${p}`),
      ...extras.map(p => `  ${p}`), '}']
      .map(line => `${indent}${line}\n`).join('');
  };
  const extras = manual ? ['--surface-radius: var(--tk-radius-md);'] : [];
  return block('light', manual ? ':root, :root[data-theme="light"]' : ':root', '', extras) +
    '@media (prefers-color-scheme: dark) {\n' +
    block('dark', manual ? ':root:not([data-theme])' : ':root', '  ', extras) + '}\n' +
    (manual ? block('dark', ':root[data-theme="dark"]', '', extras) : '') + read('frost.css');
}

export function designOutputs({ colors, type, space, radius, touch }) {
  validate({ colors, type, space, radius, touch });
  const outputs = new Map([['docs/design/palette.css', palette(colors, false)]]);
  const res = 'apps/controller/src/main/res';
  const xml = rows => `<resources>\n${rows.map(row => `    ${row}\n`).join('')}</resources>\n`;
  for (const [mode, values] of Object.entries(colors)) {
    const rows = Object.entries(values).map(([key, value]) =>
      `<color name="tk_${key.replaceAll('-', '_')}">${value}</color>`);
    outputs.set(`${res}/values${mode === 'dark' ? '-night' : ''}/tk_colors.xml`, xml(rows));
  }

  const css = [], android = [];
  function pair(key, web, native, tag = 'dimen') {
    css.push(`  --${key}: ${web};`);
    android.push(`<${tag} name="tk_${key.replaceAll('-', '_')}">${native}</${tag}>`);
  }
  for (const [name, { size, line, weight }] of Object.entries(type)) {
    pair(`size-${name}`, `${size / 16}rem`, `${size}sp`);
    pair(`line-${name}`, line / size, `${line}sp`);
    pair(`weight-${name}`, weight, weight, 'integer');
  }
  for (const [name, gap] of Object.entries(space)) pair(`space-${name}`, `${gap}px`, `${gap}dp`);
  for (const [name, value] of Object.entries(radius)) pair(`radius-${name}`, `${value}px`, `${value}dp`);
  pair('touch', `${touch}px`, `${touch}dp`);
  outputs.set(`${res}/values/tk_dimensions.xml`, xml(android));
  const contrast = `@media (prefers-contrast: more) and (forced-colors: none) {
  html .frost { background: var(--paper); backdrop-filter: none; }
}
`;
  const componentBridge = `/* Existing status views consume the shared component foundation without changing their data contract. */
:where(#summary, .identity, .detail, .readings) {
  border-radius: var(--surface-radius);
}

:where(.identity, .detail, .readings) {
  border: 1px solid color-mix(in srgb, var(--line) 72%, transparent);
  background: color-mix(in srgb, var(--paper) 88%, transparent);
}

:where(button, select, input):focus-visible {
  outline-color: color-mix(in srgb, var(--accent) 52%, transparent);
}
`;
  outputs.set('apps/web/theme.css',
    `@import url("../../packages/design/components.css");\n\n${palette(colors, true)}${contrast}${componentBridge}:root {\n${css.join('\n')}\n}\n`);
  return outputs;
}

if (import.meta.main) {
  process.chdir(root);
  if (process.argv.length !== 3 || process.argv[2] !== '--write') throw new Error('用法：node scripts/design.mjs --write');
  for (const [file, content] of designOutputs(JSON.parse(read('tokens.json')))) {
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, content);
    console.log(`已生成 ${file}`);
  }
}
