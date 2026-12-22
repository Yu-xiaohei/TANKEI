import { readFileSync } from 'node:fs';

const read = path => readFileSync(new URL('../' + path, import.meta.url), 'utf8').replaceAll('\r\n', '\n');
const palette = read('docs/design/palette.css').trim();
const logo = read('assets/brand/03-web/tankei-web-auto-theme.svg');
export const image = 'data:' + 'image/svg+xml,' + encodeURIComponent(logo);

// Keep each page self-contained while using the original theme-aware brand mark.
export const theme = `${palette}
.tk-logo{display:inline-block;flex:none;width:32px;height:32px;background:url("${image}") center/contain no-repeat}`;
