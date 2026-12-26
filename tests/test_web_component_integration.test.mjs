import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

const theme = readFileSync(new URL('../apps/web/theme.css', import.meta.url), 'utf8');
const foundation = readFileSync(new URL('../packages/design/components.css', import.meta.url), 'utf8');

test('Web theme imports the shared component foundation', () => {
  assert.match(theme, /@import url\("\.\.\/\.\.\/packages\/design\/components\.css"\)/);
  assert.match(theme, /--surface-radius:\s*var\(--tk-radius-md\)/);
});

test('existing status surfaces use shared radius and accessible focus semantics', () => {
  assert.match(theme, /:where\(#summary, \.identity, \.detail, \.readings\)/);
  assert.match(theme, /:where\(button, select, input\):focus-visible/);
  assert.match(foundation, /\.tk-surface--mist/);
});
