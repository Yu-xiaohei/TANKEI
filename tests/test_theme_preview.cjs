// Standalone visual checks for the B/30% design review. No network or device APIs.
const assert = require('node:assert/strict');
const { resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');

const source = pathToFileURL(resolve('apps/web/alpha/theme.html')).href;
const output = resolve('output/playwright/test_a01_mist_subtle');

async function checkLayout(page, label) {
  const issues = await page.evaluate(() => {
    const errors = [];
    if (document.documentElement.scrollWidth > innerWidth) errors.push('页面溢出');
    const nodes = document.querySelectorAll('.screen,.scroll,.page,.review,button,fieldset,.row,.summary,.glass,.messages,.compose,.specs,.spec-grid,.preferences,select,input,label,.pick,.plot,.chart,.axis');
    for (const el of nodes) {
      if (!el.offsetWidth) continue;
      if (el.scrollWidth > el.clientWidth + 1 && !el.matches('select,input')) {
        errors.push(`${el.className || el.tagName} ${el.clientWidth}/${el.scrollWidth} ${el.textContent.trim().slice(0,20)}`);
      }
      if (el.matches('button,input,select,.review label') && Math.min(el.offsetWidth, el.offsetHeight) < 48) {
        errors.push(`触控 ${el.outerHTML.slice(0, 70)} ${el.offsetWidth}x${el.offsetHeight}`);
      }
    }
    return errors;
  });
  return issues.map(issue => `${label} ${issue}`);
}

async function checkGlass(glass, label, errors) {
  const screen = glass.locator('xpath=ancestor::section[@data-screen]');
  // Expose the actual backdrop for sampling without changing the field itself.
  const mask = await glass.page().addStyleTag({content: '.screen > * {visibility:hidden !important}'});
  let img;
  try { img = await screen.screenshot({ animations: 'disabled' }); }
  finally { await mask.evaluate(n => n.remove()); }
  const result = await glass.evaluate(async (el, png) => {
    const bitmap = new Image();
    bitmap.src = 'data:image/png;base64,' + png;
    await bitmap.decode();
    const canvas = document.createElement('canvas');
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(bitmap, 0, 0);
    const color = (x, y) => [...ctx.getImageData(Math.round(x * bitmap.width), Math.round(y * bitmap.height), 1, 1).data].slice(0,3);
    const spread = rgb => Math.max(...rgb) - Math.min(...rgb);
    let jump = 0;
    for (const x of [.08,.4,.92]) {
      let previous = color(x, .06);
      for (let i = 7; i <= 94; i++) {
        const sample = color(x, i / 100);
        jump = Math.max(jump, ...sample.map((v, k) => Math.abs(v - previous[k])));
        previous = sample;
      }
    }
    return {
      filter: getComputedStyle(el).backdropFilter,
      intensity: Number(getComputedStyle(document.documentElement).getPropertyValue('--intensity')),
      alpha: Number(getComputedStyle(el.closest('.screen'), '::before').opacity),
      rim: getComputedStyle(el, '::before').content,
      top: spread(color(.5,.07)), pink: color(.08,.72), lilac: color(.4,.7), blue: color(.92,.64), jump
    };
  }, img.toString('base64'));
  assert.match(result.filter, /blur\(18px\)/);
  assert.equal(result.intensity, .2805);
  assert.equal(result.alpha, .2244, `${label} 背景彩色层应比原柔雾减淡 20%`);
  assert.equal(result.rim, 'none');
  const {pink, lilac, blue, top, jump} = result;
  const full = label.includes('full');
  if (top > 9 || jump > 5 || pink[0] - pink[1] < (full ? 12 : 4) ||
      lilac[2] <= lilac[1] || blue[2] - blue[0] < (full ? 16 : 5) || blue[1] <= blue[0]) {
    errors.push(`${label} 大色块混色取样 ${JSON.stringify(result)}`);
  }
}

async function run(browser) {
  const desktop = {width: 1440, height: 1010};
  const page = await browser.newPage({offline: true, viewport: desktop, reducedMotion: 'reduce'});
  const errors = [];
  page.setDefaultTimeout(4500);
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', r => { if (!/^(file|data):/.test(r.url())) errors.push(r.url()); });
  const load = async (q = '') => {
    await page.goto(source + q);
    assert.ok(await page.evaluate(() => window.__ready && [...document.images].every(img => img.naturalWidth)), errors.join('\n'));
  };
  const mode = id => page.locator(`input[name=mode][value=${id}]`).check();
  const variant = id => page.locator(`input[name=variant][value=${id}]`).check();
  const theme = id => page.locator(`input[name=theme][value=${id}]`).check();
  const go = (view, host = page) => host.locator(`nav [data-view=${view}]`).click();
  const save = async name => {
    await page.mouse.move(0, 0);
    await page.screenshot({path:`${output}/test_theme_preview_${name}.png`, animations: 'disabled'});
  };
  await load('?mode=app&handset=1&theme=dark');
  assert.equal(await page.locator('.screen').count(), 1);
  assert.equal(await page.locator('.platforms').isVisible(), false);
  assert.equal(await page.locator('.screen').evaluate(n => n.clientWidth), desktop.width);
  for (const width of [320,390,844]) {
    await page.setViewportSize({width,height:width === 844 ? 390 : 844});
    for (const version of ['full','soft']) {
      await variant(version);
      errors.push(...await checkLayout(page, `APK ${width} ${version}`));
    }
  }
  await page.setViewportSize(desktop);
  for (const version of ['full','soft']) for (const scheme of ['light','dark']) {
    await load(`?theme=${scheme}&variant=${version}&t=2`);
    assert.equal(await page.locator('html').getAttribute('data-variant'), version);
    const colors = await page.evaluate(() => [document.body, document.querySelector('aside')].map(n => getComputedStyle(n).backgroundColor));
    assert.deepEqual(colors, scheme === 'dark' ? ['rgb(36, 36, 36)', 'rgb(44, 44, 44)'] : ['rgb(245, 243, 238)', 'rgb(245, 245, 245)']);
    await checkGlass(page.locator(version === 'full' ? '.finder .glass' : '.summary .glass'), `Web ${version} ${scheme}`, errors);
    await save(`${version}_web_${scheme}_home`);
    for (const view of ['chat','status','settings']) {
      await go(view);
      await save(`${version}_web_${scheme}_${view}`);
    }
    await mode('app');
    assert.deepEqual(await page.locator('.screen h1').allTextContents(), [version === 'full' ? '3 项待办' : '主页','碳涟','状态']);
    await save(`${version}_app_${scheme}_home`);
    await checkGlass(page.locator('footer .glass').first(), `APP ${version} ${scheme}`, errors);
    await mode('spec');
    assert.equal(await page.locator('.grays div').count(), 16);
    assert.match(await page.locator('.parameters').innerText(), /彩光 30%[\s\S]*背景混入 80%/);
    if (version === 'full') await save(`spec_${scheme}`);
  }
  await load();
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
  assert.ok(await page.locator('[type=search]').isVisible());
  await page.locator('[data-filter="1"]').click();
  assert.equal(await page.locator('.tasks button:visible').count(), 2);
  await variant('soft');
  assert.ok(await page.locator('[type=search]').isHidden());
  await page.locator('[data-search]').click();
  await page.locator('[type=search]').fill('不存在');
  assert.ok(await page.locator('.empty').isVisible());
  await page.locator('[type=search]').fill('相册');
  await variant('full');
  assert.equal(await page.locator('[type=search]').inputValue(), '相册');
  assert.deepEqual(await page.locator('[data-filter] strong').allTextContents(), ['1','1','0','0']);
  await page.locator('[data-clear]').click();
  assert.equal(await page.locator('.tasks button:visible').count(), 2);
  await page.locator('[type=search]').fill('相册');
  await page.locator('.tasks button:visible').click();
  assert.equal(await page.locator('progress').getAttribute('value'), '96');
  await variant('soft');
  assert.equal(await page.locator('progress').getAttribute('value'), '96');
  await page.keyboard.press('Escape');
  await page.locator('[type=search]').waitFor();
  assert.equal(await page.locator('[type=search]').inputValue(), '相册');
  assert.ok(await page.locator('[data-task="1"]').evaluate(n => n === document.activeElement));
  await page.locator('[data-task="1"]').click();
  await page.locator('[data-thread="1"]').click();
  await page.locator('.compose input').fill('<b>本地试填</b>');
  await page.locator('.compose input').press('Enter');
  assert.equal(await page.locator('.note p').textContent(), '<b>本地试填</b>');
  await go('status');
  await page.locator('.pick [data-device="1"]').click();
  assert.match(await page.locator('.device').textContent(), /许可已过期/);
  await page.locator('[data-select=range]').selectOption('15');
  await page.locator('.plot input').press('Home');
  assert.equal(await page.locator('.reading small').textContent(), '20:14');
  await page.locator('[data-logs]').click();
  assert.equal(await page.locator('.logs time').count(), 10);
  await mode('app');
  const phone = page.locator('[data-screen="1"]');
  await go('settings', phone);
  await phone.locator('[data-option=frost]').uncheck();
  const checkOpaque = async () => {
    const effects = await page.locator('.glass').evaluateAll(nodes => nodes.map(n => getComputedStyle(n).backdropFilter));
    assert.deepEqual(effects, Array(5).fill('none'));
    assert.equal(await phone.evaluate(n => getComputedStyle(n,'::before').content), 'none');
  };
  await checkOpaque();
  await phone.locator('[data-option=frost]').check();
  await phone.locator('[data-option=contrast]').check();
  await variant('full');
  await checkOpaque();
  await phone.locator('[data-reset]').click();
  await theme('system');
  await page.emulateMedia({colorScheme:'light', contrast:'more'});
  await page.waitForFunction(() => !document.documentElement.classList.contains('translucent'));
  assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
  await checkOpaque();
  await page.emulateMedia({contrast:'no-preference',colorScheme:'dark'});
  await page.setViewportSize({width:390,height:844});
  await load();
  assert.equal(await page.locator('.screen:visible').count(), 1);
  assert.equal(await page.locator('html').getAttribute('data-mode'), 'app');
  await save('full_phone_light');
  await variant('soft');
  await save('soft_phone_light');
  await theme('dark');
  await save('soft_phone_dark');
  await variant('full');
  await save('full_phone_dark');
  await go('chat', phone);
  await phone.locator('[data-select=thread]').selectOption('2');
  assert.match(await phone.locator('.messages').textContent(), /说话人/);
  await theme('light');
  await save('full_phone_chat');
  assert.equal(await page.evaluate(() => document.getAnimations().length), 0);
  await page.emulateMedia({reducedMotion:'no-preference'});
  await load('?t=2');
  assert.ok(await page.evaluate(() => document.getAnimations().some(a => a.animationName === 'drift' && a.playState === 'paused')));
  await phone.locator('[data-filter="1"]').click();
  assert.ok(await phone.locator('.task:visible').first().evaluate(n => n.getAnimations().some(a => a.id === 'appear')));
  await load('?reduced=1');
  assert.equal(await page.evaluate(() => document.getAnimations().length), 0);
  await page.emulateMedia({reducedMotion:'reduce'});
  for (const width of [320,390,760,800,801,981,1024,1440]) {
    await page.setViewportSize({width,height:820});
    for (const scale of [100,200]) {
      await mode('spec');
      await page.locator('[data-option=scale]').selectOption(String(scale));
      errors.push(...await checkLayout(page, `参数 ${width} ${scale}`));
      for (const id of ['web','app']) {
        await mode(id);
        const host = page.locator('.screen').first();
        for (const view of ['home','chat','status','settings']) {
          await go(view, host);
          for (const version of ['full','soft']) {
            await variant(version);
            errors.push(...await checkLayout(page, `${version} ${id} ${view} ${width} ${scale}`));
          }
        }
      }
    }
  }
  assert.deepEqual(errors, []);
  console.log(`Chrome ${browser.version()}：两版离线交互、动效与减弱、B 30% 像素取样、明暗和实色回退、8 宽度 x 2 字号 x 17 布局通过。`);
}

(async () => {
  const browser = await chromium.launch({channel:'chrome'});
  try { await run(browser); } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
