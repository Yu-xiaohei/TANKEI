const assert = require('node:assert/strict');
const {mkdirSync} = require('node:fs');
const {resolve} = require('node:path');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

const url = pathToFileURL(resolve('apps/web/alpha/h01.html')).href;
const directory = resolve('output/playwright/test_h01');

async function check(browser) {
  const page = await browser.newPage({offline:true, colorScheme:'light', viewport:{width:1440,height:900}});
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (!request.url().startsWith('file:')) errors.push(request.url());
  });
  page.setDefaultTimeout(5000);
  const $ = selector => page.locator(selector);
  const command = name => page.getByRole('button', {name,exact:true});
  const capture = name => page.screenshot({
    path:`${directory}/test_h01_web_${name}.png`,fullPage:true,animations:'disabled'
  });
  await page.goto(url);
  mkdirSync(directory,{recursive:true});
  assert.equal(await $('h1').innerText(),'权限与预算');
  assert.match(await $('body').innerText(),/离线回放/);
  assert.equal(await $('img').evaluate(i => i.naturalWidth > 0),true);
  assert.equal(await $('#permission-pass').isDisabled(),true);
  assert.equal(await $('#budget-pass').isDisabled(),true);
  assert.equal(await $('#copy').isDisabled(),true);
  await capture('initial');
  await command('换到会话乙').press('Enter');
  assert.match(await $('#permission').innerText(),/跨会话.*拦截/s);
  await command('回到会话甲确认').click();
  assert.match(await $('#permission').innerText(),/已确认.*未执行/s);
  await command('撤权后再试').click();
  assert.match(await $('#permission').innerText(),/撤权.*拦截.*放行 0 次/s);
  await $('#permission-pass').check();
  assert.match(await $('#feedback').inputValue(),/权限通过.*预算未测/s);
  await command('同时申请').click();
  assert.match(await $('#budget').innerText(),/回执未到/);
  assert.match(await $('#budget').innerText(),/余额不足/);
  assert.equal(await $('#available').innerText(),'¥0.00');
  assert.equal(await $('#held').innerText(),'¥2.00');
  await command('原号重试').click();
  assert.match(await $('#budget').innerText(),/新增占用 ¥0.00.*新增调用 0 次/s);
  await $('#budget-issue').check();
  await $('#budget-comment').fill('看不清占用');
  assert.match(await $('#feedback').inputValue(),/权限通过.*预算：看不清占用/s);
  await page.evaluate(() => Object.defineProperty(navigator,'clipboard',{value:undefined}));
  await command('复制反馈').click();
  assert.equal(await $('#feedback').evaluate(e => e.selectionEnd-e.selectionStart === e.value.length),true);
  await $('#budget-pass').check();
  assert.match(await $('#feedback').inputValue(),/权限通过.*预算通过/s);
  assert.doesNotMatch(await $('#feedback').inputValue(),/看不清占用/);
  await page.evaluate(() => window.getSelection().removeAllRanges());
  await $('h1').click();
  await capture('desktop');
  let runs = 0;
  for (const theme of ['dark','light']) {
    await command(theme === 'dark' ? '切换到深色' : '切换到浅色').click();
    assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).colorScheme),theme);
    for (const width of [320,390,800,801,1440]) {
      await page.setViewportSize({width,height:width===800?390:900});
      for (const scale of [100,200]) {
        await page.evaluate(size => document.documentElement.style.fontSize = size+'%',scale);
        const issues = await page.evaluate(() => {
          const elements = [...document.querySelectorAll('body, section, label, button, output, .stage, h1, h2, strong, p, dt, dd')];
          return elements.filter(e => e.clientWidth && e.scrollWidth > e.clientWidth+1)
            .map(e => `${e.tagName} ${e.className} ${e.innerText.slice(0,20)}`);
        });
        assert.deepEqual(issues,[],`${theme} ${width} ${scale}% ${issues}`);
        if (width===390 && scale===100 && theme==='dark') await capture('mobile');
        runs++;
      }
    }
  }
  await page.emulateMedia({reducedMotion:'reduce'});
  await command('重新回放权限').click();
  assert.equal(await $('#permission-pass').isDisabled(),true);
  assert.match(await $('#feedback').inputValue(),/权限未测.*预算通过/s);
  await command('重新回放预算').click();
  assert.equal(await $('#copy').isDisabled(),true);
  await page.route('**/h01-data.js', route => route.abort());
  await page.reload();
  await page.getByRole('alert').filter({hasText:'回放记录不可用'}).waitFor();
  assert.equal(await $('#copy').isVisible(),false);
  assert.deepEqual(errors,[]);
  console.log(`Chrome ${browser.version()}：离线 H-01，${runs} 组布局，双流程、独立反馈、复位、复制降级和缺少记录通过`);
}

(async () => {
  const browser = await chromium.launch({channel:'chrome'});
  try { await check(browser); } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
