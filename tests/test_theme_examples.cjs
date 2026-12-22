// A-01 design comparison. Run separately from the dependency-free Node suite.
const assert = require('node:assert/strict');
const { mkdirSync, readFileSync } = require('node:fs');
const { resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

const source = resolve('apps/web/alpha/examples.html');
const url = pathToFileURL(source).href;
const output = resolve('output/playwright/test_a01_opal');
const rgb = css => css.match(/\d+/g).slice(0, 3).map(Number);
function luminance([r, g, b]) {
  const linear = [r, g, b].map(c => c <= 10 ? c / 3294.6 : ((c / 255 + .055) / 1.055) ** 2.4);
  return linear[0] * .2126 + linear[1] * .7152 + linear[2] * .0722;
}

// Hide only the glyphs to sample the real background, including the blurred image.
async function contrast(page) {
  const labels = await page.locator('[data-contrast]').evaluateAll(nodes => nodes.map(node => {
    const { x, y, width, height } = node.getBoundingClientRect();
    return { x, y, width, height, ink: getComputedStyle(node).color, text: node.textContent };
  }));
  const hide = await page.addStyleTag({ content: '[data-contrast]{visibility:hidden!important}' });
  const png = await page.screenshot({ fullPage: true });
  await hide.evaluate(el => el.remove());
  const extremes = await page.evaluate(async ({ data, labels }) => {
    const image = new Image();
    image.src = `data:image/png;base64,${data}`;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.width;
    canvas.height = image.height;
    const ctx = canvas.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(image, 0, 0);
    return labels.map(({ x, y, width, height }) => {
      const pixels = ctx.getImageData(Math.floor(x), Math.floor(y), Math.ceil(width), Math.ceil(height)).data;
      const min = [255, 255, 255], max = [0, 0, 0];
      for (let i = 0; i < pixels.length; i += 4) {
        for (let k = 0; k < 3; k++) {
          min[k] = Math.min(min[k], pixels[i + k]);
          max[k] = Math.max(max[k], pixels[i + k]);
        }
      }
      return [min, max];
    });
  }, { data: png.toString('base64'), labels });
  assert.ok(labels.length >= 15);
  return Math.min(...labels.map(({ ink, text }, i) => {
    const fg = luminance(rgb(ink));
    const [low, high] = extremes[i].map(luminance);
    const ratio = fg > high ? (fg + .05) / (high + .05) : (low + .05) / (fg + .05);
    assert.ok(ratio >= 4.5, `${text} ${ratio.toFixed(2)}:1`);
    return ratio;
  }));
}

// Sample the actual frosted surface above the slider track, away from text/icons.
async function lightSamples(page) {
  const strip = await page.locator('article').nth(1).locator('.glass').screenshot();
  return page.evaluate(async data => {
    const image = new Image();
    image.src = `data:image/png;base64,${data}`;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.width;
    canvas.height = image.height;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(image, 0, 0);
    return [.16, .5, .84].map(x =>
      [...ctx.getImageData(Math.round(x * image.width), 9, 1, 1).data].slice(0, 3));
  }, strip.toString('base64'));
}

async function run(browser) {
  const html = readFileSync(source, 'utf8');
  const logo = readFileSync('assets/brand/03-web/tankei-web-auto-theme.svg', 'utf8');
  for (const [path] of logo.matchAll(/<path d="[^"]+"/g)) assert.ok(html.includes(path));
  const page = await browser.newPage({ offline: true, viewport: { width: 1240, height: 800 } });
  const errors = [];
  page.on('pageerror', err => errors.push(err.message));
  page.on('request', req => { if (!/^(file|data):/.test(req.url())) errors.push(req.url()); });
  const load = async query => {
    await page.goto(url + query);
    assert.ok(await page.evaluate(() => window.__ready), errors.join('\n'));
  };
  await load('?state=rest&t=0');
  mkdirSync(output, { recursive: true });
  const save = name => page.screenshot({ path: `${output}/test_theme_examples_${name}.png`, fullPage: true });
  const cards = page.locator('article');
  const filters = () => page.locator('.glass').evaluateAll(nodes => nodes.map(n => getComputedStyle(n).backdropFilter));
  assert.equal(await cards.count(), 3);
  const tones = (await page.locator('#tones label').evaluateAll(nodes =>
    nodes.map(n => getComputedStyle(n).backgroundColor))).map(rgb);
  assert.equal(tones.length, 16);
  assert.ok(tones.every(([r, g, b], i) => r === g && r === b && (!i || r > tones[i - 1][0])));
  assert.ok(tones.some(([r]) => r === 36));
  await page.locator('#tones input').last().check();
  assert.match(await page.locator('#tone').textContent(), /#FFFFFF/);
  const minima = [];
  for (const [scheme, name, base] of [['dark', '碳岩灰', [36,36,36]], ['light', '暖白', [245,243,238]]]) {
    await load('?t=2');
    await page.getByRole('radio', { name, exact: true }).check();
    await page.mouse.move(0, 0);
    assert.deepEqual(rgb(await page.locator('body').evaluate(n => getComputedStyle(n).backgroundColor)), base);
    const light = page.getByRole('slider', { name: '彩光强度' });
    assert.equal(await light.count(), 1);
    assert.deepEqual(await filters().then(fs => fs.map(f => f.includes('blur('))), [true, true, true]);
    await save(scheme);
    minima.push(await contrast(page));
    const hues = await lightSamples(page);
    assert.ok(hues[0][2] - hues[0][0] > 5 && hues[2][0] - hues[2][2] > 5, `冷暖透色 ${JSON.stringify(hues)}`);
    assert.ok(hues.every(c => Math.max(...c) - Math.min(...c) < 50), `默认光感过强 ${JSON.stringify(hues)}`);
    await light.press('Home');
    assert.ok((await lightSamples(page)).every(c => Math.max(...c) - Math.min(...c) <= 8));
    assert.ok((await filters()).every(f => f.includes('blur(')));
    await light.press('End');
    await contrast(page);
    const first = cards.first();
    await first.getByRole('switch', { name: '局部磨砂' }).uncheck();
    assert.equal((await filters())[0], 'none');
    await first.getByRole('switch', { name: '局部磨砂' }).check();
    assert.match((await filters())[0], /blur/);
    await first.getByRole('switch', { name: '增强对比度' }).check();
    assert.equal((await filters())[0], 'none');
    await first.getByRole('switch', { name: '加粗文字' }).check();
    await first.getByRole('slider').press('End');
    assert.equal(await first.locator('output').textContent(), '20 px');
    assert.equal(await cards.nth(1).locator('output').textContent(), '16 px');
    const measured = () => first.locator('.screen').evaluate(n => getComputedStyle(n).fontSize);
    assert.equal(await measured(), '20px');
    await page.getByRole('button', { name: '重置示例' }).click();
    assert.equal(await light.inputValue(), '30');
    assert.equal(await first.locator('output').textContent(), '16 px');
    assert.equal(await measured(), '16px');
    assert.equal(await first.getByRole('slider').getAttribute('aria-valuetext'), '16 px');
    assert.equal(await page.getByRole('radio', { name: '碳岩灰', exact: true }).isChecked(), true);
    assert.deepEqual(rgb(await page.locator('body').evaluate(n => getComputedStyle(n).backgroundColor)), [36,36,36]);
    await page.getByRole('radio', { name, exact: true }).check();
    for (const width of [320, 390, 768, 960, 1024, 1240]) {
      await page.setViewportSize({ width, height: 800 });
      for (const scale of [100, 200]) {
        await page.evaluate(s => document.documentElement.style.fontSize = `${s}%`, scale);
        const issues = await page.evaluate(() => {
          const issues = [];
          if (document.documentElement.scrollWidth > innerWidth) issues.push('page');
          for (const el of document.querySelectorAll('article,header,fieldset,label,h1,h2,output,button,.glass,.row')) {
            if (!el.offsetWidth) continue;
            if (el.scrollWidth > el.clientWidth + 1) issues.push(el.outerHTML.slice(0, 80));
            if (el.matches('label,button') && Math.min(el.offsetWidth, el.offsetHeight) < 48) issues.push('target');
          }
          return issues;
        });
        assert.deepEqual(issues, [], `${width}/${scale}: ${issues.join(', ')}`);
        if (width === 390 && scale === 100 && scheme === 'dark') await save('mobile');
      }
    }
    await page.evaluate(() => document.documentElement.style.removeProperty('font-size'));
  }
  await load('?state=hover&t=2');
  await save('hover');
  await load('?reduced=1');
  assert.deepEqual(await filters(), ['none', 'none', 'none']);
  assert.ok(await page.getByRole('slider', { name: '彩光强度' }).isDisabled());
  await save('solid');
  await load('');
  await page.emulateMedia({ contrast: 'more', reducedMotion: 'reduce' });
  assert.deepEqual(await filters(), ['none', 'none', 'none']);
  await page.keyboard.press('Tab');
  assert.ok(await page.evaluate(() => document.activeElement.matches(':focus-visible')));
  assert.deepEqual(errors, []);
  console.log(`Chrome ${browser.version()}：3 版 × 明暗 × 6 视口 × 2 字号；取样最低对比度（暗/亮）${minima.map(n => n.toFixed(2)).join('/')}。`);
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try { await run(browser); } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
