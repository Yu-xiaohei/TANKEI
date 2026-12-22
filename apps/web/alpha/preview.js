'use strict';

const root = document.documentElement;
const stage = document.querySelector('#stage');
const query = new URLSearchParams(location.search);
const handset = query.get('handset') === '1' && query.get('mode') === 'app';
root.toggleAttribute('data-handset', handset);
const system = matchMedia('(prefers-color-scheme:dark)');
const opaque = matchMedia('(prefers-reduced-transparency:reduce), (prefers-contrast:more), (forced-colors:active)');
const supportsGlass = CSS.supports('(backdrop-filter:blur(1px)) or (-webkit-backdrop-filter:blur(1px))');
const reduced = matchMedia('(prefers-reduced-motion:reduce)');
const defaults = { theme: 'light', scale: 100, frost: true, bold: false, contrast: false };
const settings = { ...defaults };
let full = query.get('variant') !== 'soft';
const pages = { home: ['house', '主页'], chat: ['message', '碳涟'], status: ['activity', '状态'], settings: ['sliders', '设置'] };
const filters = ['全部', '进行中', '待确认', '已完成'];
const tasks = [
  { title: '整理周末出行安排', icon: 'calendar', owner: '于蛋', time: '20:28', state: 2,
    brief: '展览改到下午，等你确认', result: '周六上午有两场活动重叠。展览可以改到下午，等你确认后再调整日程。' },
  { title: '归档十二月相册', icon: 'image', owner: '资料整理', time: '20:24', state: 1,
    brief: '已归类 96 / 128 张照片', result: '已按拍摄日期归类 96 张照片，还有 32 张待整理。未修改原图。' },
  { title: '提取访谈录音要点', icon: 'audio', owner: '内容编辑', time: '20:16', state: 1,
    brief: '已转写 18 分钟，正在核对', result: '已完成前 18 分钟的转写，正在核对说话人和时间标记。' },
  { title: '汇总本周会议纪要', icon: 'file', owner: '于蛋', time: '19:42', state: 3,
    brief: '已提取 6 项后续工作', result: '三份纪要已合并，提取了 6 项后续工作，已核对来源。' },
  { title: '检查备用机连接', icon: 'phone', owner: '设备维护', time: '18:50', state: 3,
    brief: '设备在线，执行许可有效', result: '已收到备用机的连接回执，检查时执行许可有效。' },
  { title: '整理离线阅读清单', icon: 'folder', owner: '资料整理', time: '17:15', state: 3,
    brief: '去重后保留 12 篇文章', result: '已去除 3 条重复条目，保留 12 篇文章。' },
  { title: '核对下周日程', icon: 'calendar', owner: '日程助理', time: '16:10', state: 3,
    brief: '5 个日程均无时间冲突', result: '已核对下周 5 个日程，时间没有重叠。' },
  { title: '生成每日简报', icon: 'file', owner: '内容编辑', time: '08:30', state: 3,
    brief: '今日日程和待办已汇总', result: '早间简报已生成，包含今天的日程和未完成事项。' }
];
const threads = [
  [
    ['于蛋', '20:12', '周六想去看展，顺便把上午的安排一起核对一下。'],
    ['日程助理', '20:17', '10:00 有一场读书会，预计 11:30 结束。和上午的展览场次重叠了。'],
    ['出行助理', '20:22', '从书店到美术馆坐地铁约 35 分钟。选 14:00 的场次，路上和午饭的时间都够。'],
    ['于蛋', '20:28', '那就保留读书会，把看展放到下午。等你确认，日历暂时没改。']
  ],
  [
    ['资料整理', '20:08', '十二月的照片共 128 张，先按日期整理，不动原图。'],
    ['设备维护', '20:12', '备用机已接入 Wi-Fi，剩余空间足够。'],
    ['资料整理', '20:24', '已经整理好 96 张。最后一批里有几张同名照片，会按拍摄时间区分。']
  ],
  [
    ['内容编辑', '20:05', '这段录音有三个人发言。我先按时间整理，再分别标注。'],
    ['于蛋', '20:09', '请把引用和总结分开，保留原始时间点。'],
    ['内容编辑', '20:16', '前 18 分钟已经转完，正在逐段核对说话人。']
  ]
];
const devices = [
  { name: 'Redmi Note 8 Pro', alias: '备用机', battery: 78, network: 'Wi-Fi', time: '20:30', permit: '许可有效', task: 1,
    latency: [26,25,24,26,27,24,23,23,25,29,30,27,24,24,22,25,26,36,39,30,27,26,25,23,23,24,22,21,24,29,27,26,24,23,25,26,25,24,27,33,34,32,28,29,24,23,21,24,25,25,26,23,22,21,22,26,28,27,26,24,24] },
  { name: 'Mi Pad 5', alias: '书房平板', battery: 46, network: 'Wi-Fi', time: '20:29', permit: '许可已过期', task: null,
    latency: [36,38,38,39,37,35,34,33,34,39,42,45,41,38,37,39,38,37,37,35,33,34,32,31,34,34,37,40,44,41,38,35,34,34,36,38,42,40,43,48,46,42,38,36,36,35,34,32,33,35,34,35,37,41,43,40,37,36,35,36,38] }
];
const clock = minute => `${String(Math.floor(minute / 60)).padStart(2, '0')}:${String(minute % 60).padStart(2, '0')}`;
const icon = id => `<svg class="icon" aria-hidden="true" viewBox="0 0 24 24"><use href="#${id}"/></svg>`;
const logo = '<img src="../../../assets/brand/03-web/tankei-web-auto-theme.svg" width="30" height="24" alt="TANKEI">';
const mist = content => `<div class="mist"><div class="glass">${content}</div></div>`;
const styles = getComputedStyle(root);
const token = key => styles.getPropertyValue(`--${key}`).trim().toUpperCase();

// Interpolate one continuous colour field for the whole screen. No control
// has its own light source; the glass reveals the colour at its position.
function makeMist() {
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 192;
  const ctx = canvas.getContext('2d');
  const field = [
    [[188,185,230,18], [175,188,234,24], [168,200,242,22], [198,178,225,12]],
    [[206,179,235,88], [171,167,241,94], [128,188,249,110], [105,196,250,124]],
    [[248,131,189,222], [183,100,235,242], [81,154,255,255], [68,211,255,248]],
    [[245,175,206,132], [187,159,236,190], [122,182,242,200], [109,224,202,210]]
  ];
  const mix = (a, b, t) => a + (b - a) * t * t * (3 - 2 * t);
  const image = ctx.createImageData(canvas.width, canvas.height);
  for (let y = 0; y < canvas.height; y++) {
    const v = y / (canvas.height - 1);
    for (let x = 0; x < canvas.width; x++) {
      const u = x / (canvas.width - 1);
      const col = 3 * (u + .28 * u * (1 - u) * Math.sin(6 * v));
      const row = 3 * (v + .34 * v * (1 - v) * Math.sin(4 * u - 1.6));
      const i = Math.min(2, Math.floor(col)), j = Math.min(2, Math.floor(row));
      for (let k = 0; k < 4; k++) {
        const top = mix(field[j][i][k], field[j][i+1][k], col - i);
        const bottom = mix(field[j+1][i][k], field[j+1][i+1][k], col - i);
        image.data[4 * (y * canvas.width + x) + k] = mix(top, bottom, row - j);
      }
    }
  }
  ctx.putImageData(image, 0, 0);
  root.style.setProperty('--field', `url("${canvas.toDataURL()}")`);
  const level = .30;
  root.style.setProperty('--intensity', level * (1.25 - .5 * level) * .85);
}

function navigation(s) {
  const nav = `<nav aria-label="主导航">${Object.entries(pages).map(([id, [glyph, name]]) =>
    `<button data-view="${id}" ${s.view === id ? 'aria-current="page"' : ''}>${icon(glyph)}<span>${name}</span></button>`
  ).join('')}</nav>`;
  if (s.app) return `<footer>${mist(nav)}</footer>`;
  return `<aside>${nav}<section class="shortcuts"><h2>我的设备</h2>${devices.map((d, i) =>
    `<button data-device="${i}">${icon('phone')}<span>${d.alias}</span><small>${d.battery}%</small></button>`).join('')}</section>
    <div class="footmark">TANKEI <small>Alpha</small></div></aside>`;
}

function finder(hidden = false) {
  return `<div class="finder" role="search" ${hidden ? 'hidden' : ''}>${mist(`${icon('search')}
    <input type="search" aria-label="任务关键词" placeholder="搜索任务或成员" autocomplete="off">
    <button class="tool" data-clear aria-label="清空搜索" title="清空搜索" hidden>${icon('clear')}</button>`)}</div>`;
}

function taskRow(t, index) {
  return `<button class="task row" data-task="${index}">
    <span class="tile">${icon(t.icon)}</span>
    <span class="grow"><b>${t.title}</b><span class="brief">${t.brief}</span><small>${t.owner} · ${t.time}</small></span>
    <span class="state state-${t.state}">${filters[t.state]}</span>${icon('right')}</button>`;
}

function home(s) {
  const opened = s.search || !!s.keyword;
  const stats = filters.map((name, i) => `<button data-filter="${i}" aria-pressed="${s.filter === i}">
    <span>${icon([full ? 'grid' : 'list', 'activity', 'clock', 'check'][i])}${!full && !i ? '全部任务' : name}</span>
    <strong></strong></button>`).join('');
  return `${full ? finder() : ''}
    <div class="summary" role="group" aria-label="任务状态">${full ? stats : mist(stats)}</div>
    <div class="overview">
    <section>
      <div class="bar results"><h2 aria-live="polite"></h2>
        ${full ? '' : `<button class="tool" data-search aria-label="搜索任务" title="搜索任务" aria-expanded="${opened}">${icon('search')}</button>`}
      </div>
      ${full ? '' : finder(!opened)}
      <div class="tasks">${tasks.map(taskRow).join('')}</div>
      <p class="empty" role="status" hidden>没有匹配的任务</p>
    </section>
    ${s.app ? '' : `<section class="snapshot">
      <div class="bar"><h2>设备状态</h2><button data-view="status" class="link">查看详情 ${icon('arrow')}</button></div>
      <div class="monitoring">${deviceInfo(s)}${chart(s)}</div>
      <div class="bar"><h2>碳涟动态</h2><button data-view="chat" class="link">全部讨论 ${icon('arrow')}</button></div>
      ${threads.slice(0, 2).map((messages, i) => {
        const [by, time, text] = messages.at(-1);
        return `<button class="update" data-thread="${i}"><span class="inline"><b>${by}</b><small>${time}</small></span>${text}</button>`;
      }).join('')}
    </section>`}
  </div>`;
}

function taskDetail(s) {
  const t = tasks[s.task];
  return `<section class="detail">
    <div class="subject"><span class="tile">${icon(t.icon)}</span><h2>${t.title}</h2></div>
    ${facts([['任务状态', filters[t.state]], ['负责人', t.owner], ['最近更新', `12 月 22 日 ${t.time}`]])}
    <h3>${t.state === 3 ? '任务结果' : '最新进展'}</h3>
    <p>${t.result}</p>
    ${s.task === 1 ? '<progress aria-label="归档进度" value="96" max="128"></progress>' : ''}
    ${threads[s.task] ? `<button class="row" data-thread="${s.task}">${icon('message')}<span class="grow">查看碳涟讨论</span>${icon('right')}</button>` : ''}
    ${[1, 4].includes(s.task) ? `<button class="row" data-device="0">${icon('phone')}<span class="grow">${devices[0].name}</span>${icon('right')}</button>` : ''}
  </section>`;
}

function facts(items) {
  return `<dl>${items.map(([name, value]) => `<div><dt>${name}</dt><dd>${value}</dd></div>`).join('')}</dl>`;
}

function chat(s) {
  const menu = threads.map((messages, i) => `<button data-thread="${i}" aria-pressed="${s.thread === i}">
    ${icon(tasks[i].icon)}<span class="grow"><b>${tasks[i].title}</b><small>${messages.at(-1)[0]} · ${messages.at(-1)[1]}</small></span></button>`).join('');
  return `<div class="conversation">
    <div class="topics"><h2>任务讨论</h2>${menu}</div>
    <section class="discussion">
      <select aria-label="切换讨论" data-select="thread">${threads.map((_, i) =>
        `<option value="${i}" ${i === s.thread ? 'selected' : ''}>${tasks[i].title}</option>`).join('')}</select>
      <div class="bar">
        <h2>${tasks[s.thread].title}</h2>
        <button class="link" data-task="${s.thread}">任务详情 ${icon('arrow')}</button>
      </div>
      <div class="messages" role="log" aria-label="讨论记录">
        ${threads[s.thread].map(([by, time, text]) => `<article>
          <span class="avatar">${by === '于蛋' ? logo : icon(by === '出行助理' ? 'arrow' : by === '设备维护' ? 'phone' : tasks[s.thread].icon)}</span>
          <div><div class="inline"><b>${by}</b><small>${time}</small></div><p>${text}</p></div>
        </article>`).join('')}
      </div>
      <form class="reply" autocomplete="off">${mist(composer())}</form>
    </section>
  </div>`;
}

function composer() {
  return `<div class="compose"><input aria-label="本地回复" maxlength="400" placeholder="添加本地回复">
    <button class="tool" aria-label="发送本地回复" title="发送本地回复" disabled>${icon('send')}</button></div>`;
}

function deviceInfo(s) {
  const d = devices[s.device];
  return `<div class="device">
    <div class="subject"><span class="tile">${icon('phone')}</span>
      <div class="grow"><b>${d.name}</b><small>在线 · ${d.permit}</small></div>
      <div class="power">${icon('battery')}${d.battery}%</div>
    </div>
    <div class="inline"><small>${icon('wifi')}${d.network}</small><small>最近上报 ${d.time}</small></div>
  </div>`;
}

function samples(s) {
  const d = devices[s.device];
  const [hours, minutes] = d.time.split(':').map(Number);
  return d.latency.slice(-s.range - 1).map((ms, i) => ({
    ms, time: clock(hours * 60 + minutes - s.range + i)
  }));
}

function chart(s) {
  const data = samples(s);
  const id = `trend-${s.id}`;
  const pts = data.map(({ ms }, i) => [600 * i / s.range, 150 - (ms - 10) * 3.5]);
  // Keep the curve monotone between measured values. The cursor snaps to actual samples.
  let line = `M${pts[0].join(' ')}`;
  for (let i = 1; i < pts.length; i++) {
    const [x0, y0] = pts[i - 1], [x, y] = pts[i];
    line += ` C${x0 + (x-x0)/3} ${y0} ${x - (x-x0)/3} ${y} ${x} ${y}`;
  }
  return `<section class="chart">
    <div class="bar"><h3>心跳延迟</h3><select data-select="range" aria-label="时间范围">
      ${[15,30,60].map(n => `<option value="${n}" ${n === s.range ? 'selected' : ''}>最近 ${n} 分钟</option>`).join('')}
    </select></div>
    <div class="reading"><strong>${data.at(-1).ms}</strong> ms <small>${data.at(-1).time}</small></div>
    <div class="plot">
      <svg viewBox="0 0 600 160" preserveAspectRatio="none" aria-hidden="true">
        <defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1">
          <stop stop-color="currentColor" stop-opacity=".25"/><stop offset="1" stop-color="currentColor" stop-opacity=".01"/>
        </linearGradient></defs>
        <path d="M0 10H600 M0 80H600 M0 150H600" fill="none" stroke="var(--line)" stroke-dasharray="4 5" vector-effect="non-scaling-stroke"/>
        <path d="${line} V158H0Z" fill="url(#${id})"/>
        <path d="${line}" fill="none" stroke="currentColor" stroke-width="2.25" vector-effect="non-scaling-stroke"/>
      </svg>
      <i style="--x:1;--y:${pts.at(-1)[1]/1.6}%"></i>
      <input type="range" aria-label="心跳采样时间" min="0" max="${s.range}" value="${s.range}" aria-valuetext="${data.at(-1).time}，${data.at(-1).ms} 毫秒">
    </div>
    <div class="axis">${[0,.33,.67,1].map(n => `<small>${data[Math.round(n*s.range)].time}</small>`).join('')}</div>
  </section>`;
}

function statusView(s) {
  const d = devices[s.device];
  const pick = devices.map((device, i) => `<button data-device="${i}" aria-pressed="${s.device === i}">${icon('phone')}${device.alias}</button>`).join('');
  const logs = samples(s).reverse().slice(0, s.logs ? 10 : 3);
  return `<div class="pick">${mist(pick)}</div>
    <div class="telemetry">
      <section class="monitoring">${deviceInfo(s)}${chart(s)}</section>
      <section class="record">
        <h2>执行状态</h2>
        ${facts([['连接状态', '在线'], ['执行条件', d.permit]])}
        ${d.task === null ? '<p>暂无执行中的任务</p>' : taskRow(tasks[d.task], d.task)}
        <div class="bar"><h2>心跳日志</h2><button class="link" data-logs aria-expanded="${s.logs}">${s.logs ? '收起' : '展开'} ${icon('history')}</button></div>
        <div class="logs">${logs.map(l => `<div><time>${l.time}</time><span>收到心跳</span><b>${l.ms} ms</b></div>`).join('')}</div>
      </section>
    </div>`;
}

function settingsView() {
  return `<section class="preferences">
    <h2>外观</h2>
    <label class="row"><span class="grow">主题</span><select data-option="theme">
      <option value="system">跟随系统</option><option value="dark">碳岩灰</option><option value="light">暖白</option>
    </select></label>
    <label class="row"><span class="grow">字号缩放</span><select data-option="scale">
      ${[100,125,150,175,200].map(n => `<option value="${n}">${n}%</option>`).join('')}</select></label>
    ${[['frost','局部磨砂'],['bold','加粗文字'],['contrast','增强对比度']].map(([key, label]) =>
      `<label class="row"><span class="grow">${label}</span><input type="checkbox" role="switch" data-option="${key}"></label>`).join('')}
    <button class="link" data-reset>恢复默认外观</button>
  </section>`;
}

function specs() {
  const grays = ['11','19','24','2C','34','40','50','66','80','99','BC','CC','DE','E8','F5','FF'];
  return `<div class="specs">
    <div class="bar"><h1>B 柔雾 · 样式参考</h1><a href="examples.html">A / B / C 对照 ${icon('arrow')}</a></div>
    ${mist(`<div class="parameters"><b>彩光 30%</b><span>背景混入 ${Math.round(Number(token('field-gain')) * 100)}%</span><span>模糊 18 px</span><span>内容面 52%</span><span>饱和度 85%</span></div>`)}
    <div class="proportions"><span>60% 底色</span><span>30% 内容</span><span>10%</span></div>
    <div class="swatches">${[['bg','底色'],['paper','内容面'],['accent','重点'],['ink','主文'],['muted','辅文'],['action-text','交互文字']].map(([k, name]) =>
      `<div><i style="background:var(--${k})"></i><div>${name}<small data-token="${k}"></small></div></div>`).join('')}</div>
    <h2>中性灰阶</h2>
    <div class="grays">${grays.map((g, i) => `<div style="background:#${g.repeat(3)};color:${i < 8 ? '#fff' : '#111'}"
      title="#${g.repeat(3)}">G${String(i+1).padStart(2,'0')}</div>`).join('')}</div>
    <div class="spec-grid">${settingsView()}
      <section><h2>文字层级</h2>${['页面标题','模块标题','分组标题','小标题','正文','标签','注释'].map((name, i) => {
        const key = ['display','title','section','subhead','body','label','caption'][i];
        return `<div class="row"><span class="grow" style="font-weight:var(--weight-${key});font-size:var(--size-${key});line-height:var(--line-${key})">${name}</span><small>${[30,24,20,18,16,14,12][i]} / ${[42,34,28,26,24,21,18][i]} px</small></div>`;
      }).join('')}</section>
      <section><h2>间距</h2>${['xs','sm','md','lg','xl','xxl'].map(k => `<div class="row"><span class="space" style="width:var(--space-${k})"></span>${token('space-'+k).toLowerCase()}</div>`).join('')}</section>
    </div><a href="baseline.html">Alpha 001.1 原始验收页 ${icon('arrow')}</a>
  </div>`;
}

const screens = ['home', 'home', 'chat', 'status'].map((view, id) => ({
  view, id, app: id !== 0, filter: 0, task: null, thread: 0, device: 0,
  range: 60, logs: false, search: false, keyword: '', scroll: 0
}));
const notes = threads.map(() => []);
const drafts = threads.map(() => '');
let mode = matchMedia('(max-width: 760px)').matches ? 'app' : 'web';
const views = {home, chat, status: statusView, settings: settingsView};

function enter(nodes, distance = 8) {
  if (reduced.matches || root.hasAttribute('data-reduced')) return;
  let i = 0;
  for (const node of nodes) {
    if (node.hidden) continue;
    node.getAnimations().filter(a => a.id === 'appear').forEach(a => a.cancel());
    node.animate([
      {opacity: 0, transform: `translateY(${distance}px)`},
      {opacity: 1, transform: 'translateY(0)'}
    ], {id: 'appear', duration: full ? 440 : 290, delay: Math.min(i++, 4) * (full ? 38 : 18),
      easing: 'cubic-bezier(.22,.45,.28,1)', fill: 'backwards'});
  }
}

function renderScreen(s, transition = true) {
  const host = stage.querySelector(`[data-screen="${s.id}"]`);
  const detail = s.task !== null;
  const homeTitle = full && s.view === 'home' ? `${tasks.filter(t => t.state !== 3).length} 项待办` : pages[s.view][1];
  const header = detail
    ? `<button data-back class="tool" aria-label="返回" title="返回">${icon('back')}</button><h1>任务详情</h1>`
    : `<h1>${homeTitle}</h1>${s.view === 'home' ? '<time>12 月 22 日，星期二</time>' : ''}`;
  const body = detail ? taskDetail(s) : views[s.view](s);
  host.innerHTML = `${navigation(s)}<div class="scroll"><div class="page">
    <div class="heading">${header}${s.app ? logo : ''}</div>${body}</div></div>`;
  const input = host.querySelector('input[type="search"]');
  if (input) {
    input.value = s.keyword;
    filterRows(host, s);
  }
  const reply = host.querySelector('.compose input');
  if (reply) {
    reply.value = drafts[s.thread];
    reply.nextElementSibling.disabled = !reply.value.trim();
    for (const note of notes[s.thread]) appendNote(host, note);
  }
  host.querySelector('.scroll').scrollTop = s.scroll;
  syncControls(host);
  if (transition && !s.scroll) {
    enter(host.querySelectorAll('.detail,.tasks .task,.messages article,.telemetry>section,.preferences'), full ? 10 : 5);
  }
}

function syncControls(container) {
  for (const el of container.querySelectorAll('[data-option]')) {
    const key = el.dataset.option;
    if (el.type !== 'checkbox') el.value = settings[key];
    else {
      el.disabled = key === 'frost' && (opaque.matches || !supportsGlass || settings.contrast);
      el.checked = !el.disabled && settings[key];
    }
  }
  for (const el of container.querySelectorAll('[data-token]')) el.textContent = token(el.dataset.token);
}

function applyOptions() {
  root.dataset.theme = settings.theme === 'system' ? (system.matches ? 'dark' : 'light') : settings.theme;
  if (handset) document.title = `TANKEI · 柔雾参考 · ${root.dataset.theme === 'dark' ? '深色' : '浅色'}`;
  root.style.fontSize = `${settings.scale}%`;
  root.classList.toggle('bold', settings.bold);
  root.classList.toggle('contrast', settings.contrast);
  const glass = supportsGlass && settings.frost && !settings.contrast && !opaque.matches;
  root.classList.toggle('translucent', glass);
  document.querySelector('#preset').textContent = glass ? 'B 柔雾 · 30%' : 'B 柔雾 · 实色';
  document.querySelector(`[name=theme][value="${settings.theme}"]`).checked = true;
  syncControls(stage);
}

function render() {
  root.dataset.mode = mode;
  root.dataset.variant = full ? 'full' : 'soft';
  document.querySelector(`[name=variant][value="${root.dataset.variant}"]`).checked = true;
  document.querySelector(`[name=mode][value="${mode}"]`).checked = true;
  const visible = handset ? [screens[1]] : screens.filter(s => s.app === (mode === 'app'));
  stage.innerHTML = mode === 'spec' ? specs() : visible.map(s =>
    `<section class="screen" data-screen="${s.id}" aria-label="${s.app ? `APP ${s.id}` : 'Web'}"></section>`).join('');
  if (mode === 'spec') syncControls(stage);
  else visible.forEach(s => renderScreen(s));
}

function filterRows(host, s, animate = false) {
  const rows = host.querySelectorAll('.tasks .task');
  const q = s.keyword.trim().toLowerCase();
  const counts = filters.map(() => 0);
  const visible = [];
  for (const row of rows) {
    const t = tasks[row.dataset.task];
    const match = `${t.title} ${t.owner}`.toLowerCase().includes(q);
    if (match) {
      counts[0]++;
      counts[t.state]++;
    }
    row.hidden = !match || (s.filter !== 0 && t.state !== s.filter);
    if (!row.hidden) visible.push(row);
  }
  for (const button of host.querySelectorAll('[data-filter]')) {
    const i = +button.dataset.filter;
    button.setAttribute('aria-pressed', String(s.filter === i));
    button.querySelector('strong').textContent = counts[i];
  }
  host.querySelector('[data-clear]').hidden = !s.keyword;
  host.querySelector('.results h2').textContent = q ? `搜索结果 · ${visible.length}` : s.filter ? filters[s.filter] : '今日任务';
  host.querySelector('.empty').hidden = visible.length !== 0;
  if (animate) enter(visible, 6);
}

function appendNote(host, note) {
  const message = document.createElement('article');
  message.className = 'note';
  message.innerHTML = '<div><b>我</b><small>本地</small><p></p></div>';
  message.querySelector('p').textContent = note;
  host.querySelector('.messages').append(message);
}

function showPoint(input, index) {
  const s = screens[input.closest('.screen').dataset.screen];
  const point = samples(s)[index];
  const chart = input.closest('.chart');
  chart.querySelector('strong').textContent = point.ms;
  chart.querySelector('small').textContent = point.time;
  const cursor = chart.querySelector('i');
  cursor.style.setProperty('--x', index / s.range);
  cursor.style.setProperty('--y', `${(150 - (point.ms - 10) * 3.5)/1.6}%`);
  input.value = index;
  input.setAttribute('aria-valuetext', `${point.time}，${point.ms} 毫秒`);
}

stage.addEventListener('pointermove', ({target, clientX, pointerType}) => {
  if (!target.matches('.plot input') || pointerType !== 'mouse') return;
  const {left, width} = target.getBoundingClientRect();
  const index = Math.max(0, Math.min(+target.max, Math.round((clientX-left) / width * target.max)));
  if (index !== target.valueAsNumber) showPoint(target, index);
});
stage.addEventListener('input', ({target}) => {
  const host = target.closest('.screen');
  if (!host) return;
  const s = screens[host.dataset.screen];
  if (target.matches('[type=search]')) {
    s.keyword = target.value;
    filterRows(host, s, !target.value);
  } else if (target.matches('.plot input')) showPoint(target, target.valueAsNumber);
  else if (target.matches('.compose input')) {
    drafts[s.thread] = target.value;
    for (const input of stage.querySelectorAll('.compose input')) {
      if (screens[input.closest('.screen').dataset.screen].thread !== s.thread) continue;
      input.value = target.value;
      input.nextElementSibling.disabled = !target.value.trim();
    }
  }
});
stage.addEventListener('submit', event => {
  event.preventDefault();
  const {thread} = screens[event.target.closest('.screen').dataset.screen];
  const text = drafts[thread].trim();
  if (!text) return;
  notes[thread].push(text);
  drafts[thread] = '';
  for (const host of stage.querySelectorAll('.screen:has(.compose)')) {
    if (screens[host.dataset.screen].thread !== thread) continue;
    appendNote(host, text);
    host.querySelector('.compose input').value = '';
    host.querySelector('.compose button').disabled = true;
  }
  event.target.querySelector('input').focus();
  event.target.scrollIntoView({block: 'nearest'});
});

// The three phone previews keep independent navigation positions. Only appearance
// and the in-memory discussion are shared. No local storage or backend is used.
function remember() {
  for (const host of stage.querySelectorAll('.screen')) {
    screens[host.dataset.screen].scroll = host.querySelector('.scroll').scrollTop;
  }
  history.replaceState({mode, screens}, '');
}
function navigate(s, next, focus) {
  remember();
  Object.assign(s, {task: null, scroll: 0}, next);
  history.pushState({mode, screens}, '');
  renderScreen(s, !('logs' in next || 'range' in next));
  const host = stage.querySelector(`[data-screen="${s.id}"]`);
  const el = host.querySelector(focus || 'h1');
  if (el?.matches('h1')) el.tabIndex = -1;
  el?.focus({preventScroll: true});
}
window.addEventListener('popstate', ({state}) => {
  if (!state?.screens) return;
  const prev = screens.find(s => s.task !== null && state.screens[s.id].task === null);
  mode = state.mode;
  const opener = prev && `[data-screen="${prev.id}"] [data-task="${prev.task}"]`;
  state.screens.forEach((s, i) => Object.assign(screens[i], s));
  render();
  if (opener) stage.querySelector(opener)?.focus({preventScroll: true});
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Escape' || event.defaultPrevented) return;
  const host = event.target.closest('.screen');
  const details = [...stage.querySelectorAll('[data-back]')].filter(button => button.offsetWidth);
  if (host ? host.querySelector('[data-back]') : details.length === 1) history.back();
});
document.addEventListener('change', ({target}) => {
  if (target.name === 'variant') {
    remember();
    full = target.value === 'full';
    render();
  } else if (target.name === 'mode') {
    remember();
    mode = target.value;
    history.pushState({mode, screens}, '');
    render();
  } else if (target.name === 'theme' || target.dataset.option) {
    settings[target.dataset.option || 'theme'] = target.type === 'checkbox' ? target.checked : target.value;
    applyOptions();
  } else if (target.dataset.select) {
    const s = screens[target.closest('.screen').dataset.screen];
    const key = target.dataset.select;
    navigate(s, {[key]: Number(target.value), scroll: key === 'range' ? target.closest('.scroll').scrollTop : 0}, `[data-select="${key}"]`);
  }
});
stage.addEventListener('click', ({target}) => {
  const button = target.closest('button');
  if (!button || button.closest('form')) return;
  const data = button.dataset;
  if ('reset' in data) {
    Object.assign(settings, defaults);
    applyOptions();
    return;
  }
  const host = button.closest('.screen');
  const s = screens[host.dataset.screen];
  if ('back' in data) history.back();
  else if ('view' in data) navigate(s, {view: data.view});
  else if ('task' in data) navigate(s, {task: +data.task}, '[data-back]');
  else if ('thread' in data) navigate(s, {thread: +data.thread, view: 'chat'});
  else if ('device' in data) navigate(s, {device: +data.device, view: 'status', logs: false});
  else if ('filter' in data && s.filter !== +data.filter) {
    s.filter = +data.filter;
    filterRows(host, s, true);
  } else if ('search' in data || 'clear' in data) {
    const field = host.querySelector('.finder');
    const input = field.querySelector('input');
    if ('search' in data) {
      s.search = field.hidden;
      field.hidden = !s.search;
      button.setAttribute('aria-expanded', String(s.search));
      if (s.search) enter([field]);
    }
    input.value = s.keyword = '';
    filterRows(host, s);
    if (!field.hidden) input.focus();
  } else if ('logs' in data) navigate(s, {logs: !s.logs, scroll: button.closest('.scroll').scrollTop}, '[data-logs]');
});

if (['app', 'web', 'spec'].includes(query.get('mode'))) mode = query.get('mode');
if (Object.hasOwn(pages, query.get('view'))) screens[mode === 'app' ? 1 : 0].view = query.get('view');
if (['light', 'dark', 'system'].includes(query.get('theme'))) settings.theme = query.get('theme');
if (query.get('state') === 'hover') root.dataset.state = 'hover';
if (query.get('reduced') === '1') root.dataset.reduced = '';
system.addEventListener('change', applyOptions);
opaque.addEventListener('change', applyOptions);
makeMist();
applyOptions();
render();
remember();
if (query.has('t') && Number.isFinite(+query.get('t'))) {
  for (const animation of document.getAnimations()) {
    animation.pause();
    animation.currentTime = Math.max(0, +query.get('t')) * 1000;
  }
}
window.__ready = true;
