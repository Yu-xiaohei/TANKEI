// Optional browser acceptance test. The offline Node suite needs no browser dependency.
const assert = require('node:assert/strict');
const { mkdirSync } = require('node:fs');
const { resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const tokens = require('../packages/design/tokens.json');

async function check(browser) {
  const page = await browser.newPage({ colorScheme: 'light', offline: true });
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  page.on('request', req => { if (!req.url().startsWith('file:')) errors.push(req.url()); });
  const dir = resolve('output/playwright/test_a01');
  mkdirSync(dir, { recursive: true });
  const capture = name => page.screenshot({ path: `${dir}/test_theme_web_${name}.png`, fullPage: true });
  await page.goto(pathToFileURL(resolve('apps/web/alpha/baseline.html')).href);
  const radio = mode => page.getByRole('radio', { name: mode });
  const scale = page.getByRole('combobox', { name: '字号缩放' });
  const accent = () => page.locator('[data-color="accent"] code').textContent();
  const scheme = () => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);
  assert.equal(await radio('跟随系统').isChecked(), true);
  assert.equal(await scheme(), 'light');
  await page.emulateMedia({ colorScheme: 'dark' });
  assert.equal(await scheme(), 'dark');
  await page.keyboard.press('Tab');
  assert.ok(await radio('跟随系统').evaluate(el => el.matches(':focus-visible')));
  await page.keyboard.press('ArrowRight');
  assert.equal(await scheme(), 'light');
  await page.keyboard.press('Tab');
  assert.ok(await scale.evaluate(el => el.matches(':focus-visible')));
  await page.emulateMedia({ contrast: 'more' });
  assert.equal(await page.locator('header').evaluate(el => getComputedStyle(el).backdropFilter), 'none');
  await page.emulateMedia({ contrast: 'no-preference', colorScheme: 'light' });

  let runs = 0;
  for (const [mode, label] of [['light', '浅色'], ['dark', '深色']]) {
    await radio(label).check();
    assert.equal(await scheme(), mode);
    assert.equal((await accent()).toLowerCase(), tokens.colors[mode].accent);
    const swatches = await page.locator('[data-color]').evaluateAll(nodes =>
      Object.fromEntries(nodes.map(el => [el.dataset.color, el.querySelector('code').textContent.toLowerCase()])));
    const roles = ['bg', 'paper', 'accent', 'ink', 'muted', 'action-text'];
    assert.deepEqual(swatches, Object.fromEntries(roles.map(key => [key, tokens.colors[mode][key]])));
    for (const zoom of [100, 125, 150, 175, 200]) {
      await scale.selectOption(String(zoom));
      const sizes = await page.locator('[data-type] > :first-child').evaluateAll(nodes =>
        nodes.map(el => [parseFloat(getComputedStyle(el).fontSize), parseFloat(getComputedStyle(el).lineHeight)]));
      assert.deepEqual(sizes, Object.values(tokens.type).map(t => [t.size * zoom / 100, t.line * zoom / 100]));
      assert.deepEqual(await page.locator('[data-space] i').evaluateAll(nodes =>
        nodes.map(el => el.getBoundingClientRect().width)), Object.values(tokens.space));
      for (const [width, height] of [[320, 640], [390, 844], [800, 900], [801, 900], [844, 390], [1440, 960]]) {
        await page.setViewportSize({ width, height });
        const problems = await page.evaluate(() => {
          const issues = [];
          if (document.documentElement.scrollWidth > innerWidth) issues.push('horizontal overflow');
          if (!document.querySelector('header img')?.naturalWidth) issues.push('TK missing');
          for (const el of document.querySelectorAll('label, select')) {
            const rect = el.getBoundingClientRect();
            if (rect.height < 48 || rect.width < 48) issues.push('small target');
          }
          for (const el of document.querySelectorAll('h1,h2,code,small,[data-type],[data-space],[data-color]')) {
            if (el.scrollWidth > el.clientWidth + 1) issues.push(el.textContent);
          }
          for (const el of document.querySelectorAll('[data-color] code')) {
            if (el.offsetHeight > parseFloat(getComputedStyle(el).lineHeight) + 1) issues.push(`split ${el.textContent}`);
          }
          return issues;
        });
        assert.deepEqual(problems, [], `${mode} ${zoom}% ${width}: ${problems.join(', ')}`);
        if (width === 1440 && zoom === 100) await capture(mode);
        if (width === 390 && zoom === 100 && mode === 'dark') await capture('mobile');
        if (width === 320 && zoom === 200 && mode === 'light') await capture('large');
        if (width === 801 && zoom === 200 && mode === 'dark') await capture('breakpoint');
        runs++;
      }
    }
  }
  await radio('跟随系统').check();
  assert.equal(await scheme(), 'light');
  assert.deepEqual(errors, []);
  console.log(`Chrome ${browser.version()}：${runs} 组视口/明暗/字号，系统切换、键盘、高对比、离线通过`);
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try { await check(browser); } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
