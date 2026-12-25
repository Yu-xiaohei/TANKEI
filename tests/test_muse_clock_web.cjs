const assert = require('node:assert/strict');
const {existsSync, mkdirSync} = require('node:fs');
const {resolve} = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const file = resolve('apps/web/alpha/a09.html');
const directory = resolve('output/playwright/test_muse_clock');

async function verify(browser) {
  const page = await browser.newPage({offline:true, colorScheme:'light', viewport:{width:1200,height:800}});
  const issues = [];
  page.on('pageerror', e => issues.push(e.message));
  page.on('request', r => { if (!r.url().startsWith('file:')) issues.push(r.url()); });
  page.setDefaultTimeout(3000);
  await page.clock.install({time:new Date('2026-12-25T09:00:00Z')});
  await page.clock.pauseAt(new Date('2026-12-25T09:00:02Z'));
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {
    configurable:true, value:{writeText:async text => { window.copied = text; }}
  }));
  await page.goto(pathToFileURL(file).href);
  mkdirSync(directory, {recursive:true});
  const shot = stage => page.screenshot({path:`${directory}/test_muse_clock_${stage}.png`,fullPage:true});
  const action = (lane, key) => page.locator(`#${lane} [data-mark="${key}"]`);
  const click = (lane, key) => action(lane, key).click();
  const step = ms => page.clock.fastForward(ms);
  const copied = () => page.evaluate(() => window.copied);
  const report = page.locator('#report');
  const ready = page.getByRole('checkbox', {name:'已确认 A、B 均执行完成'});
  const checkWidth = async () => assert.equal(await page.evaluate(() =>
    document.documentElement.scrollWidth <= innerWidth &&
    [...document.querySelectorAll('button:not([hidden])')].every(b => b.scrollWidth <= b.clientWidth + 1)), true);
  assert.equal(await page.locator('h1').innerText(), '双聊计时');
  assert.equal(await page.locator('img').evaluate(n => n.naturalWidth > 0), true);
  assert.equal(await action('b','copy').isDisabled(), true);
  assert.equal(await report.isDisabled(), true);
  await shot('start');
  await click('a','copy');
  assert.match(await copied(), /sample-a/);
  assert.match(await copied(), /旧对话未结束或状态不明.*停止/);
  assert.doesNotMatch(await copied(), /sample-b/);
  await step(500);
  await click('a','sent');
  assert.equal(await action('b','copy').isDisabled(), true);
  assert.equal(await action('a','auto').isDisabled(), true);
  await click('a','accepted');
  await click('b','copy');
  assert.equal(await page.locator('#a [data-undo]').isDisabled(), true);
  assert.match(await copied(), /sample-b/);
  await step(500);
  await click('b','sent');
  assert.equal(await ready.isDisabled(), true);
  await click('b','accepted');
  assert.equal(await action('b','ask').isDisabled(), true);
  await step(215000);
  await click('a','auto');
  await page.locator('#a [data-undo]').click();
  assert.equal(await action('a','auto').isEnabled(), true);
  await step(1000);
  await click('a','auto');
  assert.equal(await action('a','ask').isDisabled(), true);
  await step(30000);
  assert.equal(await action('a','auto').getAttribute('aria-pressed'), 'true');
  assert.equal(await action('b','auto').getAttribute('aria-pressed'), 'false');
  // A long approval delay can outlast the old timer.
  assert.equal(await action('b','ask').isDisabled(), true);
  await ready.check();
  await click('b','ask');
  assert.equal(await ready.isDisabled(), true);
  assert.match(await copied(), /status/);
  assert.match(await copied(), /结束状态未知/);
  assert.match(await copied(), /不另发关闭请求/);
  assert.doesNotMatch(await copied(), /sample-|https:/);
  await step(500);
  await click('b','asked');
  assert.equal(await action('a','ask').isDisabled(), true);
  await step(5000);
  await click('b','seen');
  await shot('mid');
  assert.equal(await report.isDisabled(), true);
  await click('a','ask');
  assert.equal(await page.locator('#b [data-undo]').isDisabled(), true);
  await step(600);
  await click('a','asked');
  await step(7000);
  await click('a','seen');
  await report.click();
  const data = JSON.parse(await copied());
  assert.deepEqual(data, {
    'sample-a':{copy:0, sent:500, accepted:500, auto:217000, ask:252500, asked:253100, seen:260100},
    'sample-b':{copy:500, sent:1000, accepted:1000, ask:247000, asked:247500, seen:252500}
  });
  assert.equal(await page.evaluate(() => localStorage.length + sessionStorage.length), 0);
  await page.evaluate(() => Object.defineProperty(navigator,'clipboard',{value:undefined}));
  await report.click();
  const fallback = page.locator('#text');
  assert.equal(await fallback.inputValue(), JSON.stringify(data));
  assert.ok(await fallback.evaluate(e => e.selectionEnd === e.value.length));
  for (const colorScheme of ['dark','light']) {
    await page.emulateMedia({colorScheme, reducedMotion:'reduce'});
    for (const width of [320,390,768,1200]) {
      await page.setViewportSize({width,height:820});
      await checkWidth();
      if (colorScheme === 'dark' && width === 390) await shot('mobile');
      await page.evaluate(() => document.documentElement.style.fontSize = '200%');
      await checkWidth();
      await page.evaluate(() => document.documentElement.style.removeProperty('font-size'));
    }
  }
  await page.locator('#a [data-undo]').click();
  assert.equal(await report.isDisabled(), true);
  assert.equal(await fallback.inputValue(), '');
  await step(1800001);
  assert.equal(await action('a','seen').isDisabled(), true);
  assert.match(await page.locator('#notice').innerText(), /超时/);
  await page.reload();
  await click('a','copy');
  await click('a','sent');
  assert.equal(await ready.isDisabled(), true);
  await step(250000);
  assert.equal(await action('b','copy').isDisabled(), true);
  await click('a','accepted');
  await click('b','copy');
  await click('b','sent');
  await click('b','accepted');
  await ready.check();
  await page.locator('#b [data-undo]').click();
  assert.equal(await ready.isChecked(), false);
  await click('b','accepted');
  await click('b','auto');
  assert.equal(await action('b','ask').isDisabled(), true);
  await click('a','auto');
  assert.equal(await action('b','ask').isEnabled(), true);
  assert.equal(await action('a','ask').isDisabled(), true);
  await page.locator('#a [data-undo]').click();
  assert.equal(await action('b','ask').isDisabled(), true);
  await click('a','auto');
  await click('b','ask');
  await click('b','asked');
  await click('b','seen');
  await page.locator('#a [data-undo]').click();
  assert.equal(await action('a','ask').isDisabled(), true);
  await ready.check();
  assert.equal(await action('a','ask').isEnabled(), true);
  await page.reload();
  await click('a','copy');
  await page.clock.setSystemTime(new Date('2026-12-26T09:00:00Z'));
  await step(500);
  assert.match(await page.locator('#notice').innerText(), /中断/);
  assert.equal(await action('a','sent').isDisabled(), true);
  assert.equal(await report.isDisabled(), true);
  assert.deepEqual(issues, []);
  console.log(`Chrome ${browser.version()}: paired timing, reverse lookup, offline, undo, expiry and 16 layouts passed`);
}

(async () => {
  assert.ok(existsSync(file), 'missing offline A-09 clock');
  const browser = await chromium.launch({channel:'chrome'});
  try { await verify(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
