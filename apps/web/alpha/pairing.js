(() => {
  const root = document.documentElement;
  const $ = id => document.getElementById(id);
  const actionIds = ['confirm', 'reject', 'cancel', 'stop', 'revoke'];
  const states = {
    issued: ['等待申请', '等待设备申请', '本次邀请只能使用一次。', ['cancel']],
    pending: ['待确认', '核对配对申请', '请与 N8P 上的指纹比对。若不一致，请拒绝申请。', ['confirm', 'reject']],
    confirmed: ['已确认', '等待设备完成绑定', '本人已确认，尚未建立设备身份。', ['cancel']],
    bound: ['已绑定', '等待设备连接', '已建立设备身份，尚未收到连接。', ['stop', 'revoke']],
    connecting: ['已绑定', '等待首次心跳', '已建立连接，尚未收到有效上报。', ['stop', 'revoke']],
    online: ['已绑定', '配对完成', 'N8P 正在上报电量和供电状态。', ['stop', 'revoke']],
    stale: ['已绑定', '心跳已过期', '没有收到新的心跳，保留上次采样。', ['stop', 'revoke']],
    disconnected: ['已绑定', '设备连接中断', '断开前的读数不能代表当前状态。', ['stop', 'revoke']],
    stop_requested: ['暂停未确认', '等待设备回执', 'Core 已阻断上报，尚未收到 N8P 的停止回执。', ['revoke']],
    stopped: ['已暂停', '设备已确认暂停', '已收到 N8P 的停止回执。重新连接不会解除暂停。', ['revoke']],
    revoked: ['已撤销', '绑定已撤销', '设备身份已失效，重新连接需要再次配对。', []],
    frozen: ['已冻结', '配对已冻结', '新申请和已有连接均已停用。', []],
    rejected: ['已拒绝', '配对申请已拒绝', '设备未绑定。', []],
    cancelled: ['已取消', '配对申请已取消', '本次邀请已失效。', []],
    expired: ['已过期', '配对申请已过期', '超过截止时间，请重新发起配对。', []]
  };
  const next = {
    issued: ['pending', '模拟设备申请'],
    confirmed: ['bound', '模拟设备绑定'],
    bound: ['connecting', '模拟连接'],
    connecting: ['online', '模拟首次上报'],
    online: ['disconnected', '模拟断线'],
    stale: ['connecting', '模拟重连'],
    disconnected: ['connecting', '模拟重连'],
    stop_requested: ['stopped', '模拟设备回执']
  };
  const logs = {
    issued: ['17:00:00', '已生成一次性邀请'],
    pending: ['17:00:12', '收到 N8P 的配对申请'],
    confirmed: ['17:00:24', '本人已核对指纹'],
    bound: ['17:00:28', '设备身份已建立'],
    connecting: ['17:00:30', '设备连接已建立'],
    online: ['17:00:32', '收到心跳和读数'],
    stale: ['17:01:33', '未按时收到心跳'],
    disconnected: ['17:00:54', '连接已中断'],
    stop_requested: ['17:01:40', '已请求暂停，等待回执'],
    stopped: ['17:01:43', '收到设备停止回执'],
    revoked: ['17:01:52', '设备身份已撤销'],
    frozen: ['17:01:54', '已冻结设备访问'],
    rejected: ['17:00:24', '本人已拒绝申请'],
    cancelled: ['17:00:27', '已取消配对申请'],
    expired: ['17:05:00', '申请超过截止时间']
  };
  const steps = ['issued', 'pending', 'confirmed', 'bound', 'connecting', 'online'];
  const labels = { bound: '绑定完成', connecting: '等待心跳', online: '在线',
    stale: '心跳过期', disconnected: '连接中断' };
  const selector = $('scenario');
  let current;
  let events;
  let generation;
  let lastSample;
  let previous;
  const stamp = time => `2026-12-29T${time}+08:00`;
  const formatTime = date => date.toLocaleTimeString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false });
  const utc = time => new Date(stamp(time)).toISOString();

  // Synthetic Core projections only. Use the same counters and UTC rules as the status view.
  function snapshot(state) {
    if (!['connecting', 'online', 'stale', 'disconnected'].includes(state)) {
      previous = lastSample = null;
      return null;
    }
    const waiting = state === 'connecting';
    const now = utc(events.at(-1)[0]);
    if (waiting) generation++;
    if (state === 'online') lastSample = now;
    const metric = value => ({ value, sampled_at: lastSample });
    previous = mapDeviceSnapshot({
      device_id: 'device-sample', generation, seq: waiting ? 0 : 2, link: state,
      received_at: waiting ? null : lastSample,
      metrics: lastSample ? { battery: metric(64), charging: metric(false) } : {}
    }, { now, staleAfterMs: 60_000, previous });
    return previous;
  }

  function renderStatus(state) {
    const view = snapshot(state);
    const blocked = ['stop_requested', 'stopped', 'frozen'].includes(state);
    const link = view?.link ?? (blocked ? '上报已阻断' : steps.includes(state) ? '未连接' : '不可用');
    $('link-state').textContent = link;
    $('link-state').dataset.state = view?.linkState ?? 'offline';
    $('reported').textContent = view?.reported ? formatTime(new Date(view.reported)) : '未获取';
    for (const name of ['battery', 'charging']) {
      const metric = view?.metrics.find(item => item.label === name);
      let value = '未获取';
      if (metric?.value) {
        const text = name === 'battery' ? `${metric.value}%` : metric.value === 'true' ? '充电中' : '电池供电';
        value = metric.stale ? `上次 · ${text}` : text;
      }
      $(name).textContent = value;
    }
  }

  function render(state, { reset = false, focus = false } = {}) {
    const [badge, title, notice, actions] = states[state];
    if (reset) {
      previous = null;
      generation = state === 'connecting' ? 0 : 1;
      lastSample = ['disconnected', 'stale'].includes(state) ? utc(logs.online[0]) : null;
      const last = steps.indexOf(state);
      events = last >= 0 ? steps.slice(0, last + 1).map(key => logs[key]) : [logs[state]];
      if (['disconnected', 'stale'].includes(state)) events.unshift(logs.online);
    } else {
      const [time, message] = logs[state];
      const seconds = Math.max(Date.parse(stamp(time)), Date.parse(stamp(events.at(-1)[0])) + 2000);
      events = [...events.slice(-2), [formatTime(new Date(seconds)), message]];
    }
    current = state;
    selector.value = state;
    $('state-badge').textContent = badge;
    $('state-badge').dataset.state = state;
    $('action-title').textContent = title;
    $('notice').textContent = notice;
    $('deadline').hidden = !['issued', 'pending', 'confirmed'].includes(state);
    $('verification').hidden = state !== 'pending';
    $('fingerprint').textContent = state === 'pending' ? 'DEMO  8F42  3A17  N8P0' : '';
    $('matched').checked = false;
    $('confirm').disabled = true;
    for (const id of actionIds) $(id).hidden = !actions.includes(id);
    $('advance').hidden = !next[state];
    $('advance').firstElementChild.textContent = next[state]?.[1] ?? '';
    renderStatus(state);
    $('timeline').replaceChildren(...events.slice(-3).reverse().map(([time, message]) => {
      const li = document.createElement('li');
      const mark = document.createElement('time');
      mark.textContent = time;
      li.append(mark, message);
      return li;
    }));
    if (focus) $('action-title').focus({ preventScroll: true });
  }

  for (const [key, [label]] of Object.entries(states)) selector.add(new Option(labels[key] ?? label, key));
  selector.addEventListener('change', () => render(selector.value, { reset: true }));
  $('matched').addEventListener('change', () => {
    $('confirm').disabled = current !== 'pending' || !$('matched').checked;
  });
  const destinations = { confirm: 'confirmed', reject: 'rejected', cancel: 'cancelled', stop: 'stop_requested' };
  for (const id of actionIds) {
    $(id).addEventListener('click', () => {
      if (!states[current][3].includes(id) || (id === 'confirm' && !$('matched').checked)) return;
      if (id === 'revoke') $('revoke-dialog').showModal();
      else render(destinations[id], { focus: true });
    });
  }
  $('advance').addEventListener('click', () => {
    if (next[current]) render(next[current][0], { focus: true });
  });
  $('keep').addEventListener('click', () => $('revoke-dialog').close());
  $('accept-revoke').addEventListener('click', () => {
    if (!$('revoke-dialog').open || !states[current][3].includes('revoke')) return;
    $('revoke-dialog').close();
    render('revoked', { focus: true });
  });
  const scheme = window.matchMedia('(prefers-color-scheme: dark)');
  function theme(mode) {
    if (mode === 'system') delete root.dataset.theme;
    else root.dataset.theme = mode;
    const dark = mode === 'dark' || (mode === 'system' && scheme.matches);
    document.title = `设备配对 · TANKEI Alpha · ${dark ? '深色' : '浅色'}`;
  }
  const modes = document.querySelector('.modes');
  const requested = new URLSearchParams(location.search).get('theme');
  if (['light', 'dark'].includes(requested)) modes.elements.theme.value = requested;
  theme(modes.elements.theme.value);
  modes.addEventListener('change', event => theme(event.target.value));
  scheme.addEventListener('change', () => theme(modes.elements.theme.value));
  $('scale').addEventListener('change', event => {
    root.style.fontSize = `${event.target.value}%`;
  });
  render('pending', { reset: true });
  window.__ready = true;
})();
