'use strict';

const byId = id => document.getElementById(id);
const theme = byId('theme');
function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? 'dark' : 'light';
  theme.title = dark ? '切换到浅色' : '切换到深色';
  theme.setAttribute('aria-label', theme.title);
  theme.querySelector('use').setAttribute('href', dark ? '#sun' : '#moon');
}
setTheme(matchMedia('(prefers-color-scheme: dark)').matches);
theme.onclick = () => setTheme(document.documentElement.dataset.theme !== 'dark');

// This review is tied to one measured scenario. Either task may win the race.
function matches(record, expected) {
  return record && Object.keys(record).length === Object.keys(expected).length &&
    Object.entries(expected).every(([key, value]) => record[key] === value);
}
function valid(data) {
  const b = data?.budget;
  if (!Array.isArray(b?.rows) || b.rows.length !== 2) return false;
  const {rows, retry, ...amounts} = b;
  return matches(data.versions, {
    permissions: 'v0.1.0.0-alpha006.1.1223', budget: 'v0.1.0.0-alpha007.1.1223'
  }) && matches(data.permission, {
    cross_thread: 'denied', stale_revision: 'denied', frozen: 'denied',
    before_revoke: 'approved', after_revoke: 'denied', released: 0
  }) && matches(amounts, {
    month: '2031-12', limit_micro: 100000000, spent_micro: 98000000, attempt_micro: 2000000,
    held_micro: 2000000, available_micro: 0, paid_calls: 1
  }) && matches(retry, {state: 'pending', added_held_micro: 0, added_paid_calls: 0}) &&
    rows.some(row => row?.label === '甲') && rows.some(row => row?.label === '乙') &&
    rows.some(row => matches(row, {label: row.label, state: 'pending', held_micro: b.held_micro})) &&
    rows.some(row => matches(row, {label: row.label, state: 'insufficient', held_micro: 0}));
}

function showRows(id, entries) {
  byId(id).replaceChildren(...entries.map(([name, result]) => {
    const row = document.createElement('div');
    const key = document.createElement('dt');
    const value = document.createElement('dd');
    key.textContent = name;
    value.textContent = result;
    row.append(key, value);
    return row;
  }));
}

const money = micro => `¥${(micro / 1000000).toFixed(2)}`;
function access(step) {
  const p = h01Replay.permission;
  const outcome = {denied: '已拦截', approved: '已确认，未执行'};
  byId('access-status').textContent = [
    '仅限本次读取 · 等待确认', '会话乙不能替会话甲确认',
    `会话甲${outcome[p.before_revoke]}`, `撤权后${outcome[p.after_revoke]} · 放行 ${p.released} 次`
  ][step];
  showRows('checks', step ? [
    ['跨会话确认', outcome[p.cross_thread]], ['旧版本确认', outcome[p.stale_revision]],
    ['冻结期间确认', outcome[p.frozen]]
  ] : [['发起会话', '会话甲'], ['可用范围', '本次请求'], ['放行次数', '0 次']]);
}
function budget(step) {
  const b = h01Replay.budget;
  byId('available').textContent = money(step ? b.available_micro : b.limit_micro - b.spent_micro);
  byId('held').textContent = money(step ? b.held_micro : 0);
  byId('period').textContent = `${b.month} 模拟账期 · 已结算 ${money(b.spent_micro)} / ${money(b.limit_micro)}`;
  const rows = b.rows.map(row => [`任务${row.label}`, !step ? `申请 ${money(b.attempt_micro)}` :
    row.state === 'pending' ? `占用 ${money(row.held_micro)} · 回执未到` : '余额不足']);
  if (step === 2) {
    rows.push(['原号重试', `新增占用 ${money(b.retry.added_held_micro)} · 新增调用 ${b.retry.added_paid_calls} 次`]);
  } else {
    rows.push(['模拟调用', `${step ? b.paid_calls : 0} 次`]);
  }
  showRows('requests', rows);
}

const feedback = byId('feedback');
const copy = byId('copy');
const notice = byId('notice');
function fit() {
  feedback.style.height = 'auto';
  feedback.style.height = `${feedback.scrollHeight}px`;
}
function update() {
  const answers = [...document.querySelectorAll('.decision input:checked')];
  const descriptions = answers.map(input => {
    const name = input.name === 'permission' ? '权限' : '预算';
    const comment = byId(`${input.name}-comment`);
    comment.hidden = input.value !== 'issue';
    if (!comment.hidden) return `${name}：${comment.value.trim() || '有问题'}`;
    return name + (input.value === 'pass' ? '通过' : '未测');
  });
  const {permissions, budget} = h01Replay.versions;
  feedback.value = `H-01 · ${descriptions.join('；')}\n权限 ${permissions} · 预算 ${budget}`;
  copy.disabled = answers.every(input => input.value === 'open');
  notice.textContent = '';
  fit();
}
function panel(id, name, version, commands, render) {
  const section = byId(id);
  const decision = section.querySelector('.decision');
  decision.append(byId('vote').content.cloneNode(true));
  decision.querySelector('legend').textContent = `${name}结论`;
  decision.querySelector('small').textContent = version;
  for (const input of decision.querySelectorAll('input')) {
    input.name = id;
    input.id = `${id}-${input.value}`;
  }
  const comment = decision.querySelector('textarea');
  comment.id = `${id}-comment`;
  comment.placeholder = `${name}哪里不符合预期？`;
  comment.setAttribute('aria-label', comment.placeholder);
  decision.oninput = update;
  const next = section.querySelector('.next');
  let step = 0;
  function display() {
    const finished = step === commands.length;
    render(step);
    next.disabled = finished;
    next.textContent = finished ? '回放结束' : commands[step];
    byId(`${id}-pass`).disabled = !finished;
  }
  next.onclick = () => {
    step++;
    display();
    if (next.disabled) decision.querySelector(':checked').focus({preventScroll: true});
  };
  section.querySelector('.reset').onclick = () => {
    step = 0;
    byId(`${id}-open`).checked = true;
    comment.value = '';
    display();
    update();
  };
  display();
}
if (typeof h01Replay !== 'undefined' && valid(h01Replay)) {
  panel('permission', '权限', h01Replay.versions.permissions, ['换到会话乙', '回到会话甲确认', '撤权后再试'], access);
  panel('budget', '预算', h01Replay.versions.budget, ['同时申请', '原号重试'], budget);
  byId('review').hidden = false;
  byId('unavailable').hidden = true;
  update();
  new ResizeObserver(fit).observe(feedback.parentElement, {box: 'content-box'});
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(feedback.value);
      notice.textContent = '已复制反馈';
    } catch {
      feedback.focus();
      feedback.select();
      notice.textContent = '浏览器未能复制，已选中反馈文字。';
    }
  };
}
