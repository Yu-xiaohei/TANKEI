const assert = require('node:assert/strict');
const { mkdirSync } = require('node:fs');
const { resolve } = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require('playwright');
const work = require('../docs/work/tasks.json');

const target = process.argv[2] || '--local';
const url = {
  '--local':pathToFileURL(resolve('docs/work/index.html')).href,
  '--candidate':pathToFileURL(resolve('output/tankei-site/dev/progress/index.html')).href,
  '--online':'https://dev.tankei.yunobase.com/progress/'
}[target];
assert.ok(url && process.argv.length <= 3, 'node tests/test_work_web.cjs [--local|--candidate|--online]');

async function check(browser) {
  const page = await browser.newPage({offline:target !== '--online',colorScheme:'light',viewport:{width:1440,height:900}});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', req => {
    if (req.url().split('#')[0] !== url) errors.push(req.url());
  });
  page.setDefaultTimeout(5000);
  const dir = resolve('output/playwright/test_work');
  if (target === '--local') mkdirSync(dir, {recursive:true});
  const capture = name => target === '--local' && page.screenshot({path:`${dir}/test_work_web_${name}.png`});
  const $ = sel => page.locator(sel);
  const tab = async name => {
    // The default tab is already current before its first hashchange rebuilds the filters.
    const previous = await $('#status option[value="done"]').elementHandle();
    await $(`nav a[href="#${name}"]`).click();
    await page.waitForFunction(option => !option.isConnected, previous);
    await previous.dispose();
    await $(`nav a[href="#${name}"][aria-current]`).waitFor();
  };
  const jump = async (parent, id) => {
    await $(`${parent} a[href="#${id}"]`).click();
    await $(`details[open][data-id="${id}"]`).waitFor();
  };
  const readIds = () => $('details').evaluateAll(nodes => nodes.map(n => n.dataset.id).sort());
  await page.goto(url, {timeout:20000});
  assert.equal(await $('time').innerText(), work.updated);
  assert.equal(await $('nav a').count(), 5);
  await capture('desktop');
  let runs = 0;
  for (const name of ['tasks','development','self','integration','acceptance']) {
    await tab(name);
    const data = work[name];
    assert.equal(await $('#count').innerText(),`共 ${data.length} 项`);
    assert.deepEqual(await readIds(), data.map(t => t.id).sort());
    const passed = data.filter(t => t.state === 'done').length;
    if (name !== 'tasks') assert.equal((await $('nav a[aria-current] b').innerText()).replace(/\s/g,''),`${passed}/${data.length}`);
    await $('#status').selectOption('done');
    assert.equal(await $('#count').innerText(),`筛选出 ${passed} 项`);
    assert.equal(await $('details').count(),passed);
    await $('#reset').click();
    await $('#phase').selectOption('A');
    assert.deepEqual(await readIds(),data.filter(t => (t.task || t.id).startsWith('A-')).map(t => t.id).sort());
    await $('#query').fill('NO-MATCH-999');
    assert.equal(await $('.empty').count(),1);
    await $('#reset').click();
    await $('summary').first().press('Enter');
    assert.equal(await $('details[open]').count(),1);
    for (const mode of ['light','dark']) {
      await $(`input[value="${mode}"]`).check();
      assert.equal(await page.evaluate(() => getComputedStyle(document.documentElement).colorScheme),mode);
      for (const width of [320,390,430,431,630,631,850,851,1440]) {
        await page.setViewportSize({width,height:width < 630 ? 844 : 900});
        const issues = await page.evaluate(() => {
          const issues = [];
          if (document.documentElement.scrollWidth > innerWidth) issues.push('水平溢出');
          for (const el of document.querySelectorAll('header>div,nav a,.stat,h1,h2,.summary,summary,summary span,.info,.related,.gates,.controls')) {
            if (el.clientWidth && el.scrollWidth > el.clientWidth + 1) issues.push(el.className || el.tagName);
          }
          return issues;
        });
        assert.deepEqual(issues,[],`${name} ${mode} ${width}px: ${issues.join(', ')}`);
        if (width === 390 && name === 'acceptance' && mode === 'dark') await capture('mobile');
        runs++;
      }
    }
  }
  assert.equal(await $('#gates a').count(),5);
  await jump('#gates','A-14');
  await jump('details[open]','C02');
  await jump('details[open]','INT-14');
  await tab('tasks');
  await $('#query').fill('H-01');
  assert.deepEqual(await readIds(),['A-06','A-07']);
  for (const id of ['A-06','A-07']) {
    assert.ok(work.tasks.find(t => t.id === id).review, `${id} 仍须独立确认`);
  }
  await $('#query').fill(work.tasks.find(t => t.id === 'A-02').version);
  assert.deepEqual(await readIds(),['A-02']);
  await $('summary').press('Enter');
  assert.equal(await $('details[open] a[href="#INT-10"]').count(),1);
  await jump('details[open]','SELF-04');
  await jump('details[open]','INT-10');
  assert.match(await $('details[open]').innerText(),/真机/);
  await page.setViewportSize({width:390,height:844});
  await page.reload();
  assert.equal(await $('details[open]').getAttribute('data-id'),'INT-10');
  assert.equal(await $('input[value="dark"]').isChecked(),true);
  assert.ok(await $('details[open] summary').evaluate(el => el.getBoundingClientRect().top < innerHeight));
  await capture('linked');
  assert.deepEqual(errors,[]);
  console.log(`Chrome ${browser.version()} ${target}：五个视图，${runs} 组布局，计数、筛选、键盘、主题与跨清单跳转通过`);
}

(async () => {
  const browser = await chromium.launch({channel:'chrome'});
  try { await check(browser); } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
