const assert = require('node:assert/strict');
const { mkdirSync } = require('node:fs');
const { resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

async function verify(browser) {
  const errors = [];
  const page = await browser.newPage({
    offline: true, colorScheme: 'light', viewport: { width: 1366, height: 860 }
  });
  page.setDefaultTimeout(4000);
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (!request.url().startsWith('file:')) errors.push(request.url());
  });
  await page.goto(pathToFileURL(resolve('apps/web/alpha/pairing.html')).href);
  const out = resolve('output/playwright/test_a11');
  mkdirSync(out, { recursive: true });
  const capture = name => page.screenshot({
    path: `${out}/test_pairing_${name}.png`, fullPage: true, animations: 'disabled'
  });
  const text = id => page.locator(`#${id}`).innerText();
  const choose = state => page.getByRole('combobox', { name: '模拟场景' }).selectOption(state);
  const click = id => page.locator(`#${id}`).click();
  const stateIs = async (state, link) => {
    assert.equal(await text('state-badge'), state);
    assert.equal(await text('link-state'), link);
    assert.equal(await text('permission'), '未授予');
  };
  assert.equal(await text('device-name'), 'N8P');
  await stateIs('待确认', '未连接');
  assert.ok(await page.locator('#confirm').isDisabled());
  await capture('pending');
  await page.keyboard.press('Tab');
  assert.ok(await page.evaluate(() => document.activeElement.matches(':focus-visible')));
  await page.locator('#matched').focus();
  await page.keyboard.press('Space');
  assert.ok(await page.locator('#confirm').isEnabled());
  await click('confirm');
  await stateIs('已确认', '未连接');
  assert.equal(await text('reported'), '未获取');
  assert.equal(await text('fingerprint'), '');
  await click('advance');
  await stateIs('已绑定', '未连接');
  await click('advance');
  await stateIs('已绑定', '连接中');
  assert.equal(await text('battery'), '未获取');
  await click('advance');
  await stateIs('已绑定', '在线');
  const received = await text('reported');
  assert.match(received, /\d\d:\d\d:\d\d/);
  assert.match(await text('battery'), /\d+%/);
  await capture('online');
  await choose('disconnected');
  await stateIs('已绑定', '连接中断');
  assert.equal(await text('reported'), received);
  assert.match(await text('battery'), /上次/);
  await click('advance');
  await stateIs('已绑定', '连接中');
  assert.match(await text('battery'), /上次/);
  await click('advance');
  await stateIs('已绑定', '在线');
  assert.ok((await text('reported')) > received);
  const times = await page.locator('#timeline time').allTextContents();
  assert.ok(times.every((time, i) => !i || time < times[i - 1]));
  await click('stop');
  await stateIs('暂停未确认', '上报已阻断');
  assert.equal(await text('battery'), '未获取');
  await click('advance');
  await stateIs('已暂停', '上报已阻断');
  await click('revoke');
  await page.keyboard.press('Escape');
  await stateIs('已暂停', '上报已阻断');
  await click('revoke');
  await click('accept-revoke');
  await stateIs('已撤销', '不可用');
  assert.equal(await text('reported'), '未获取');
  assert.equal(await page.locator('#fingerprint').textContent(), '');
  assert.ok(await page.locator('#confirm').isHidden());
  await choose('pending');
  assert.equal(await page.locator('#matched').isChecked(), false);
  await click('reject');
  await stateIs('已拒绝', '不可用');
  await choose('issued');
  await click('cancel');
  await stateIs('已取消', '不可用');
  await choose('expired');
  await stateIs('已过期', '不可用');
  await choose('frozen');
  await stateIs('已冻结', '上报已阻断');
  assert.ok(await page.locator('#advance').isHidden());
  await page.goto(pathToFileURL(resolve('apps/web/alpha/pairing.html')).href + '?theme=dark');
  assert.ok(await page.evaluate(() => window.__ready && document.documentElement.dataset.theme === 'dark'));
  await page.emulateMedia({ contrast: 'more', reducedMotion: 'reduce' });
  assert.equal(await page.locator('header').evaluate(el => getComputedStyle(el).backdropFilter), 'none');
  await page.emulateMedia({ contrast: 'no-preference', reducedMotion: 'no-preference' });

  let layouts = 0;
  for (const theme of ['浅色', '深色']) {
    await page.getByRole('radio', { name: theme }).check();
    for (const zoom of ['100', '200']) {
      await page.locator('#scale').selectOption(zoom);
      for (const [width, height] of [[320, 640], [390, 844], [800, 900], [844, 390], [1366, 860]]) {
        await page.setViewportSize({ width, height });
        for (const state of ['pending', 'confirmed', 'online', 'stale', 'stop_requested', 'frozen']) {
          await choose(state);
          const issues = await page.evaluate(() => {
            const issues = [];
            if (document.documentElement.scrollWidth > innerWidth) issues.push('页面溢出');
            for (const node of document.querySelectorAll('label,button,select,h1,h2,h3,p,dd,dt,b,li,footer,img')) {
              const { width, height } = node.getBoundingClientRect();
              if (!width || !height) continue;
              if (node.matches('button,select,label') && (width < 48 || height < 48)) issues.push('触控范围过小');
              if (node.matches('img') && !node.naturalWidth) issues.push('图像未加载');
              if (node.clientWidth && node.scrollWidth > node.clientWidth + 1) issues.push(node.textContent);
            }
            return issues;
          });
          assert.deepEqual(issues, [], `${width} ${theme} ${zoom}% ${state}: ${issues.join(', ')}`);
          if (theme === '深色' && width === 390 && zoom === '100' && state === 'online') await capture('mobile');
          if (theme === '浅色' && width === 320 && zoom === '200' && state === 'pending') await capture('large');
          if (theme === '深色' && width === 1366 && zoom === '100' && state === 'stop_requested') await capture('stop');
          layouts++;
        }
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(`Chrome ${browser.version()}：离线配对与急停状态、键盘操作、${layouts} 组布局通过`);
}

(async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try { await verify(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
