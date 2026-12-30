// Only the disposable Python console fixture supplies input to this test.
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const { mkdirSync } = require('node:fs');
const { resolve } = require('node:path');
const { chromium } = require('playwright');
const lines = require('node:readline').createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const receive = async () => {
  const { done, value } = await lines.next();
  if (done) throw new DOMException('Test driver disconnected', 'AbortError');
  return JSON.parse(value);
};
async function step(action, data = {}) {
  process.stdout.write(JSON.stringify({ action, ...data }) + '\n');
  return receive();
}

async function run() {
  const { origin, password, native } = await receive();
  assert.match(origin, /^https:\/\/127\.0\.0\.1:\d{5}$/);
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 850 } });
    page.setDefaultTimeout(8000);
    let error = false;
    const requests = [];
    let dropped = false;
    const output = resolve('output/playwright/test_a11');
    mkdirSync(output, {recursive:true});
    const capture = async name => {
      assert.ok(await page.evaluate(() => [...document.querySelectorAll('input[type=password]')].every(el => !el.value) &&
        !document.querySelector('#qr').hasAttribute('src') &&
        !document.querySelector('#code').textContent && !document.querySelector('#fingerprint').textContent));
      await page.screenshot({path: `${output}/test_console_${name}.png`, fullPage: true, animations: 'disabled'});
    };
    page.on('pageerror', () => { error = true; });
    // Playwright's Node request context verifies the fixture certificate via NODE_EXTRA_CA_CERTS.
    // No modification to the operating system or Chrome's certificate store.
    await page.route('**/*', async route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin || url.search) {
        error = true;
        return route.abort();
      }
      if (route.request().method() === 'POST') requests.push(url.pathname);
      try {
        const response = await route.fetch({ maxRedirects: 0, maxRetries: 0 });
        if (url.pathname === '/console/confirm' && response.ok() && !dropped) {
          dropped = true;
          await response.dispose();
          return route.abort('failed');
        }
        await route.fulfill({ response });
        await response.dispose();
      } catch {
        error = true;
        await route.abort();
      }
    });
    const visible = id => page.locator('#' + id).waitFor();
    const click = id => page.locator('#' + id).click();
    const field = (id, value) => page.locator('#' + id).fill(value);
    const state = async value => {
      try {
        await page.locator(`#workspace[data-state="${value}"][aria-busy=false]`).waitFor();
      } catch (failure) {
        const workspace = page.locator('#workspace');
        const actual = await workspace.getAttribute('data-state', {timeout: 1000}).catch(() => null);
        const known = ['empty', 'issued', 'pending', 'unknown', 'confirmed', 'bound', 'connecting',
          'online', 'stale', 'disconnected', 'stop_requested', 'stopped', 'revoked', 'expired'];
        console.error(`Console: expected ${value}, saw ${known.includes(actual) ? actual : 'unavailable'}`);
        throw failure;
      }
    };
    const fits = async () => {
      for (const [width, height] of [[320, 680], [390, 840], [1280, 850]]) {
        await page.setViewportSize({width, height});
        assert.ok(await page.evaluate(() =>
          document.documentElement.scrollWidth <= innerWidth &&
          [...document.querySelectorAll('input,button,output,dd,dt,p,h1,h2,h3')].every(el =>
            !el.clientWidth || el.scrollWidth <= el.clientWidth + 1)));
      }
    };
    await page.clock.install();
    await page.goto(origin + '/console/');
    await visible('password');
    await fits();
    await capture('login');
    await field('password', password);
    await click('login');
    await visible('sms');
    const codes = await step('verify');
    await field('sms', codes.sms);
    await field('totp', codes.totp);
    await click('verify');
    await state('empty');
    assert.ok(await page.evaluate(() => !document.cookie && !localStorage.length && !sessionStorage.length));
    await step('authenticated');
    await click('refresh');
    await state('empty');
    await click('access');
    await visible('reentry-password');
    await fits();
    await field('reentry-password', 'intentionally-wrong');
    await click('renew');
    await page.locator('#session-error:not(:empty)').waitFor();
    assert.equal(await page.locator('#reentry-password').inputValue(), '');
    await step('unchanged');
    await field('reentry-password', password);
    await click('renew');
    await page.locator('#session-dialog').waitFor({ state: 'hidden' });
    await state('empty');
    await step('renewed');
    await click('invite');
    await state('issued');
    assert.ok(await page.locator('#access').isHidden());
    assert.ok(await page.locator('#qr').evaluate(el => el.naturalWidth > 100));
    await fits();
    const code = await page.locator('#code').textContent();
    assert.ok(/^[A-Z2-7]{4}(?:-[A-Z2-7]{4}){7}$/.test(code));
    const png = await page.locator('#qr').evaluate(el => el.src.split(',')[1]);
    await step('claim', {code, png});
    await page.reload();
    await state('pending');
    assert.equal(await page.locator('#code').textContent(), '');
    assert.ok(await page.locator('#confirm').isDisabled());
    await fits();
    const fingerprint = (await page.locator('#fingerprint').textContent()).replaceAll(' ', '');
    assert.ok(/^[a-f0-9]{64}$/.test(fingerprint));
    await step('compare', { match: createHash('sha256').update(fingerprint).digest('base64url') });
    await page.locator('#matched').check();
    await click('confirm');
    await state('unknown');
    assert.ok(dropped);
    assert.ok(await page.locator('#confirm').isHidden());
    await click('refresh');
    await state('confirmed');
    assert.ok(await page.locator('#access').isHidden());
    assert.equal(await page.locator('#fingerprint').textContent(), '');
    await step('bind');
    await click('refresh');
    await state('bound');
    assert.notEqual(await page.locator('#link-state').textContent(), '在线');
    if (native) {
      assert.equal(await page.locator('#battery').textContent(), '未获取');
      await capture('bound');
    } else {
      await step('report');
      await click('refresh');
      await state('online');
      assert.equal(await page.locator('#battery').textContent(), '0%');
      assert.equal(await page.locator('#charging').textContent(), '未获取');
      await page.emulateMedia({ colorScheme: 'dark' });
      await fits();
      await capture('online');
      await page.clock.fastForward(62_000);
      await state('stale');
      assert.match(await page.locator('#battery').textContent(), /上次/);
      await step('disconnect');
      await click('refresh');
      await state('disconnected');
      assert.match(await page.locator('#battery').textContent(), /上次/);
    }
    await click('stop');
    await state('stop_requested');
    assert.equal(await page.locator('#battery').textContent(), '未获取');
    if (native) await capture('stop_requested');
    await step('ack');
    await click('refresh');
    await state('stopped');
    if (native) {
      await page.setViewportSize({width: 390, height: 844});
      await page.emulateMedia({ colorScheme: 'dark' });
      await capture('stopped');
    }
    await click('revoke');
    await page.keyboard.press('Escape');
    await state('stopped');
    await click('revoke');
    await click('accept-revoke');
    await state('revoked');
    if (native) await step('revoked');
    await click('logout');
    await visible('password');
    assert.ok(await page.locator('#access').isHidden());
    await page.reload();
    await visible('password');
    assert.equal(await page.locator('#workspace').isVisible(), false);
    for (const action of ['invite', 'confirm', 'stop', 'revoke']) {
      assert.equal(requests.filter(path => path === '/console/' + action).length, 1);
    }
    assert.equal(requests.filter(path => path === '/console/reenter').length, 2);
    assert.ok(!error);
  } finally {
    await browser.close();
  }
}

run().catch(error => {
  // Credentials and codes are never included in failures.
  console.error(error.name, error.stack?.split('\n').find(line => line.includes('test_device_console_web.cjs')));
  process.exitCode = 1;
}).finally(() => process.stdin.destroy());
