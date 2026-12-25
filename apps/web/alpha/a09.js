'use strict';

const $ = selector => document.querySelector(selector);
const lanes = {a:{}, b:{}};
const sides = Object.keys(lanes);
const panels = {};
const startText = side => `请用 Muse 原生 Poppy Conversations 访问 https://dev.tankei.yunobase.com，新开一条协议对话，仅提交一次，首条 message.text 必须原样为 sample-${side}，不加问候或其他文字。受理后回复“已受理 ${side.toUpperCase()}”并结束本轮。若原生收到完成消息，自动在本旁聊报告地点、完成核对码。保留本条协议对话。不重试，不用脚本、定时任务或其他通道。`;
const lookupText = '请续接本旁聊刚才已受理的那条 TANKEI 原生 Poppy 协议对话，只发一次消息，message.text 原样为 status。只报本次返回的地点、查回码和完成核对码。不要新开对话、不复述历史、不重试、不用脚本或定时任务。';
const notice = $('#notice'), output = $('#text'), report = $('#report');
const limit = 30 * 60 * 1000;
let start, wall, stopped = false, busy = false;

function clock(ms) {
  const digit = n => String(Math.floor(n)).padStart(2, '0');
  return `${digit(ms / 60000)}:${digit(ms / 1000 % 60)}.${Math.floor(ms / 100 % 10)}`;
}

function elapsed() {
  if (start === undefined) return 0;
  const ms = Math.round(performance.now() - start);
  if (!stopped && (ms > limit || ms < 0 || Math.abs(Date.now() - wall - ms) > 2000)) {
    stopped = true;
    notice.textContent = ms > limit ? '计时超时，本轮已停止' : '本机时钟中断，本轮已停止';
    clearText();
  }
  return ms;
}

function clearText() {
  output.hidden = true;
  output.value = '';
}

async function copy(text, message) {
  busy = true;
  refresh();
  try {
    await navigator.clipboard.writeText(text);
    notice.textContent = message;
  } catch {
    output.value = text;
    output.hidden = false;
    output.select();
    notice.textContent = '自动复制不可用，已选中下方文字';
  } finally {
    busy = false;
    refresh();
  }
}

function allowed(side, ms) {
  const {a, b} = lanes, row = lanes[side];
  if (busy || stopped || row.seen !== undefined) return [];
  if (row.copy === undefined) return side === 'a' || a.sent !== undefined ? ['copy'] : [];
  if (row.sent === undefined) return ['sent'];
  if (row.asked !== undefined) return ['seen'];
  if (row.ask !== undefined) return ['asked'];
  const choices = row.auto === undefined ? ['auto'] : [];
  if ((side === 'b' || b.asked !== undefined) &&
      (row.auto !== undefined || ms - b.sent >= 240000)) choices.push('ask');
  return choices;
}

function canUndo(side) {
  const last = Object.keys(lanes[side]).at(-1);
  if (!last || stopped || busy) return false;
  if (side === 'a' && last === 'sent' && lanes.b.copy !== undefined) return false;
  if (side === 'b' && last === 'asked' && lanes.a.ask !== undefined) return false;
  return true;
}

function show(element, value) {
  if (element.textContent !== value) element.textContent = value;
}

function phase(side, ms) {
  const row = lanes[side];
  if (row.seen !== undefined) return '查回已记录';
  if (stopped) return '计时已停止';
  if (row.asked !== undefined) return '等待查回结果';
  if (row.ask !== undefined) return '待标记查回发送';
  if (row.sent === undefined) return row.copy !== undefined ? '待标记委托发送' : '等待委托';
  if (side === 'a' && lanes.b.asked === undefined) return row.auto !== undefined ? '等待 B 先查回' : '等待自动回报';
  const wait = 240000 - (ms - lanes.b.sent);
  return wait > 0 && row.auto === undefined ? `等待自动回报 · ${Math.ceil(wait/1000)} 秒后可查回` : '待查回';
}

function refresh() {
  const done = sides.filter(s => lanes[s].seen !== undefined).length;
  const ms = done === 2 ? Math.max(lanes.a.seen, lanes.b.seen) : elapsed();
  show($('#count'), `查回 ${done} / 2`);
  report.disabled = busy || stopped || done !== 2;
  for (const side of sides) {
    const row = lanes[side], panel = panels[side];
    const first = row.auto ?? row.seen;
    const interval = (from, to) => to === undefined ? '未记录' : clock(to - from);
    const available = allowed(side, ms);
    show(panel.state, phase(side, ms));
    if (!stopped) show(panel.clock, clock((row.seen ?? ms) - (row.sent ?? ms)));
    show(panel.first, interval(row.sent, first));
    show(panel.lookup, interval(row.asked, row.seen));
    panel.undo.disabled = !canUndo(side);
    for (const button of panel.buttons) {
      const key = button.dataset.mark;
      button.disabled = !available.includes(key);
      const pressed = String(row[key] !== undefined);
      if (button.getAttribute('aria-pressed') !== pressed) button.setAttribute('aria-pressed', pressed);
    }
  }
}

function mark(side, key) {
  if (!allowed(side, elapsed()).includes(key)) return;
  if (start === undefined) {
    start = performance.now();
    wall = Date.now();
  }
  clearText();
  lanes[side][key] = elapsed();
  const label = side.toUpperCase();
  if (key === 'copy') return copy(startText(side), `已复制 ${label} 委托`);
  if (key === 'ask') return copy(lookupText, `已复制 ${label} 查回指令`);
  notice.textContent = `${label} · ${panels[side].root.querySelector(`[data-mark="${key}"]`).textContent}`;
  refresh();
}

for (const side of sides) {
  const root = $('template').content.firstElementChild.cloneNode(true);
  root.id = side;
  const label = `旁聊 ${side.toUpperCase()}`;
  root.querySelector('h2').textContent = label;
  root.setAttribute('aria-label', label);
  const undo = root.querySelector('[data-undo]'), buttons = root.querySelectorAll('[data-mark]');
  panels[side] = {root, undo, buttons, state:root.querySelector('.state'), clock:root.querySelector('.elapsed'),
    first:root.querySelector('.first'), lookup:root.querySelector('.lookup')};
  for (const button of buttons) {
    const tick = undo.querySelector('svg').cloneNode(true);
    tick.classList.add('tick');
    tick.querySelector('use').setAttribute('href', '#check');
    button.prepend(tick);
    button.onclick = () => mark(side, button.dataset.mark);
  }
  undo.onclick = () => {
    if (!canUndo(side)) return;
    const row = lanes[side];
    delete row[Object.keys(row).at(-1)];
    if (lanes.a.copy === undefined) start = undefined;
    clearText();
    notice.textContent = `${label} · 已撤销本地标记，勿重复发送`;
    refresh();
  };
  $('.lanes').append(root);
}

report.onclick = () => copy(JSON.stringify({'sample-a':lanes.a, 'sample-b':lanes.b}), '已复制双聊计时报告');
refresh();
setInterval(() => {
  if (start !== undefined && !stopped && report.disabled) refresh();
}, 100);
