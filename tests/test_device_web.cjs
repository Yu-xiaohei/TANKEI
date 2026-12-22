const assert = require('node:assert/strict');
const { existsSync, mkdirSync } = require('node:fs');
const { resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const { samples, messages } = require('../packages/design/status.json');

async function check(browser) {
  const page = await browser.newPage({ offline: true, colorScheme: 'light', viewport: { width: 1440, height: 900 } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', req => { if (!req.url().startsWith('file:')) errors.push(req.url()); });
  const entry = resolve('apps/web/alpha/status.html');
  assert.ok(existsSync(entry), '缺少 A-02 离线页面');
  await page.goto(pathToFileURL(entry).href);
  const dir = resolve('output/playwright/test_a02');
  mkdirSync(dir, { recursive: true });
  const capture = name => page.screenshot({ path: `${dir}/test_device_web_${name}.png`, fullPage: true });
  const summary = page.locator('#summary');
  const select = page.getByRole('combobox', { name: '模拟场景' });
  const radio = name => page.getByRole('radio', { name, exact: true });
  const scheme = () => page.evaluate(() => getComputedStyle(document.documentElement).colorScheme);
  await page.emulateMedia({ colorScheme: 'dark' });
  assert.equal(await scheme(), 'dark');
  await page.keyboard.press('Tab');
  assert.ok(await radio('系统').evaluate(el => el.matches(':focus-visible')));
  await page.keyboard.press('ArrowRight');
  assert.equal(await scheme(), 'light');
  await page.keyboard.press('Tab');
  await page.keyboard.press('Tab');
  assert.ok(await radio(samples[0].label).evaluate(el => el.matches(':focus-visible')));
  await page.keyboard.press('ArrowDown');
  assert.match(await summary.innerText(), /20:31:00/);
  await page.keyboard.press('ArrowUp');
  const tree = await summary.ariaSnapshot();
  assert.match(tree, /备用机.*在线.*最近上报.*20:30:12.*执行条件.*暂不可执行.*执行许可已过期.*最近任务.*等待许可.*尚未执行/s);

  for (const item of samples) {
    await radio(item.label).check();
    const text = await summary.innerText();
    if (!item.device) {
      assert.equal(text.trim(), messages[item.id]);
    } else {
      const { alias, model, link, reported, permit, reason, task, metrics } = item.device;
      const fields = [alias, model, link, reported, permit, reason,
        ...(task ? [task.title, task.stage, task.outcome] : [messages.idle]),
        ...metrics.flatMap(m => [m.value || messages.missing, m.sampled || '', m.stale ? messages.stale : ''])];
      for (const value of fields) assert.ok(text.includes(value), `${item.id}: ${value}`);
    }
    assert.equal(await summary.locator('a,button,input,select,[tabindex]').count(), 0);
    if (item.id === 'expired' || item.id === 'missingReceipt') await capture(item.id);
  }
  await page.emulateMedia({ contrast: 'more', reducedMotion: 'reduce' });
  assert.equal(await page.locator('header').evaluate(el => getComputedStyle(el).backdropFilter), 'none');
  await page.emulateMedia({ contrast: 'no-preference', reducedMotion: 'no-preference' });
  let runs = 0;
  for (const label of ['浅色', '深色']) {
    await radio(label).check();
    for (const zoom of [100, 200]) {
      await page.getByRole('combobox', { name: '字号缩放' }).selectOption(String(zoom));
      for (const [width, height] of [[320, 640], [390, 844], [800, 900], [801, 900], [844, 390], [1440, 900]]) {
        await page.setViewportSize({ width, height });
        for (const id of ['saving', 'missingReceipt', 'partial']) {
          if (await select.isVisible()) await select.selectOption(id);
          else await radio(samples.find(s => s.id === id).label).check();
          const issues = await page.evaluate(() => {
            const issues = [];
            if (document.documentElement.scrollWidth > innerWidth) issues.push('水平溢出');
            if (!document.querySelector('header img')?.naturalWidth) issues.push('缺少品牌图');
            for (const el of document.querySelectorAll('label,select,h1,h2,h3,p,dd,dt,strong,small,footer')) {
              const { width, height } = el.getBoundingClientRect();
              if (!width || !height) continue;
              if (el.matches('label,select') && (width < 48 || height < 48)) issues.push('触控范围不足');
              if (el.scrollWidth > el.clientWidth + 1) issues.push(el.textContent);
            }
            return issues;
          });
          assert.deepEqual(issues, [], `${width} ${label} ${zoom}% ${id}: ${issues.join(', ')}`);
          if (id === 'partial' && width === 390 && zoom === 100 && label === '深色') await capture('mobile');
          if (id === 'saving' && width === 320 && zoom === 200 && label === '浅色') await capture('large');
          if (id === 'missingReceipt' && width === 1440 && zoom === 100 && label === '深色') await capture('dark');
          runs++;
        }
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(`Chrome ${browser.version()}：${samples.length} 场景，${runs} 组布局，离线、键盘、无障碍树与高对比检查通过`);
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try { await check(browser); } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
