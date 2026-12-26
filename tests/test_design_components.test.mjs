import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const css = readFileSync('packages/design/components.css', 'utf8');
const spec = JSON.parse(readFileSync('packages/design/components.json', 'utf8'));

test('组件库基础层声明品牌底色和灰阶', () => {
  assert.equal(spec.status, 'foundation');
  assert.equal(spec.tokens.brand.carbon, '#242424');
  assert.equal(spec.tokens.brand.warmWhite, '#F5F3EE');
  for (const key of ['50', '100', '200', '400', '600', '800', '900']) {
    assert.match(spec.tokens.gray[key], /^#[0-9A-F]{6}$/);
  }
});

test('组件库基础层包含可访问的交互与状态原语', () => {
  for (const selector of ['.tk-surface', '.tk-surface--mist', '.tk-button', '.tk-field',
    '.tk-status', '.tk-metric', ':focus-visible']) {
    assert.match(css, new RegExp(selector.replace('.', '\\.')));
  }
  assert.match(css, /min-height: var\(--touch, 48px\)/);
  assert.match(css, /prefers-reduced-transparency: reduce/);
});
