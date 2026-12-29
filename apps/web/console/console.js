(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const choices = ['invite', 'confirm', 'reject', 'cancel', 'stop', 'revoke'];
  const views = {
    empty: ['未绑定', '添加设备', '每份配对邀请只能使用一次。', ['invite']],
    issued: ['等待申请', '一次性配对邀请', '请在被控端扫码或输入配对码。', ['cancel']],
    pending: ['待确认', '核对设备指纹', '若指纹不一致，请拒绝申请。', ['confirm', 'reject']],
    confirmed: ['已确认', '等待设备完成绑定', '本人已确认，尚未建立设备身份。', ['cancel']],
    bound: ['已绑定', '设备已绑定', '暂未取得有效上报。', ['stop', 'revoke']],
    connecting: ['已绑定', '连接中', '等待首次心跳。', ['stop', 'revoke']],
    online: ['已绑定', '配对完成', '正在接收只读状态。', ['stop', 'revoke']],
    stale: ['已绑定', '心跳已过期', '保留上次采样，不代表当前状态。', ['stop', 'revoke']],
    disconnected: ['已绑定', '连接中断', '等待设备重新连接。', ['stop', 'revoke']],
    stop_requested: ['暂停未确认', '等待设备回执', 'Core 已阻断上报，尚未收到设备确认。', ['revoke']],
    stopped: ['已暂停', '设备已确认暂停', '重连不会解除暂停。', ['revoke']],
    expired: ['已过期', '配对邀请已过期', '本次邀请不再有效。', ['invite']],
    cancelled: ['已取消', '已取消配对', '原邀请已失效。', ['invite']],
    rejected: ['已拒绝', '申请已拒绝', '未建立设备身份。', ['invite']],
    revoked: ['已撤销', '绑定已撤销', '原身份无法重新连接。', ['invite']],
    unknown: ['待核对', '状态暂时未知', '请刷新状态，不要重复提交。', []]
  };
  let pair = null;
  let candidate = null;
  let previous = null;
  let busy = false;
  let invitationTimer;
  let sessionTimer;
  let sampleTimer;
  const clock = {staleAfterMs: 60000, heartbeatTimeoutMs: 60000};
  let epoch = 0;

  function clearSensitive() {
    clearTimeout(invitationTimer);
    clearTimeout(sampleTimer);
    candidate = null;
    $('fingerprint').textContent = $('code').textContent = '';
    $('qr').removeAttribute('src');
    $('secret').hidden = $('verification').hidden = true;
    $('secret').querySelector('details').open = false;
    $('matched').checked = false;
    $('confirm').disabled = true;
    $('revoke-dialog').close();
  }

  function lock(value) {
    busy = value;
    $('workspace').setAttribute('aria-busy', String(value));
    for (const button of document.querySelectorAll('button')) button.disabled = value;
    $('confirm').disabled = value || !$('matched').checked || !candidate;
  }

  function show(state, snapshot) {
    clearSensitive();
    const [badge, title, notice, actions] = views[state];
    $('workspace').dataset.state = state;
    $('state-badge').dataset.state = state;
    $('state-badge').textContent = badge;
    $('action-title').textContent = title;
    $('notice').textContent = notice;
    // Rotating the approving session would invalidate a device's pending bind.
    $('access').hidden = ['issued', 'pending', 'confirmed', 'unknown'].includes(state);
    for (const id of choices) $(id).hidden = !actions.includes(id);
    $('link-state').textContent = snapshot?.link ?? (['stopped', 'stop_requested'].includes(state)
      ? '上报已阻断' : ['unknown', 'bound'].includes(state) ? '状态未知' : '未连接');
    $('link-state').dataset.state = snapshot?.linkState ?? 'offline';
    $('reported').textContent = snapshot?.reported ? new Date(snapshot.reported).toLocaleTimeString() : '未获取';
    for (const key of ['battery', 'charging']) {
      const metric = snapshot?.metrics.find(item => item.label === key);
      let text = '未获取';
      if (metric?.value) {
        text = key === 'battery' ? `${metric.value}%` : metric.value === 'true' ? '充电中' : '电池供电';
        if (metric.stale) text = `上次 · ${text}`;
      }
      $(key).textContent = text;
    }
    previous = snapshot ?? null;
  }

  function reset(message = '') {
    epoch++;
    clearTimeout(sessionTimer);
    pair = null;
    show('empty');
    $('management').hidden = $('session-tools').hidden = $('codes-form').hidden = true;
    $('session-dialog').close();
    $('reentry-form').reset();
    $('session-until').textContent = '';
    $('session-until').removeAttribute('datetime');
    $('auth').hidden = $('password-form').hidden = false;
    $('password-form').reset();
    $('codes-form').reset();
    $('feedback').textContent = message;
    lock(false);
  }

  async function post(action, data = {}) {
    const current = epoch;
    const response = await fetch(`/console/${action}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Tankei-Console': '1' },
      body: JSON.stringify(data), credentials: 'same-origin', cache: 'no-store',
      redirect: 'error', signal: AbortSignal.timeout(10000)
    });
    const body = await response.json();
    if (current !== epoch) throw new Error('expired');
    if (!response.ok) throw new Error(response.status === 403 ? 'denied' : 'unknown');
    return body;
  }

  function scheduleCheck(deadline, callback) {
    const delay = Date.parse(deadline) - Date.now();
    return setTimeout(callback, Number.isFinite(delay) ? Math.max(delay, 0) : 0);
  }

  function renderSnapshot(raw) {
    let next = mapDeviceSnapshot(raw, {previous, ...clock});
    // A repeated read may age the same sample, but cannot change its content.
    if (!next && previous && raw.generation === previous.generation && raw.seq === previous.seq &&
        raw.device_id === previous.key && (raw.received_at ?? '') === previous.reported) {
      const current = mapDeviceSnapshot(raw, clock);
      if (current?.linkState === previous.linkState &&
          current.metrics.length === previous.metrics.length && current.metrics.every((item, index) =>
            item.sampled === previous.metrics[index].sampled && item.value === previous.metrics[index].value &&
            item.label === previous.metrics[index].label)) next = current;
    }
    if (!next) return show('unknown');
    show(next.linkState, next);
    if (next.linkState !== 'online') return;
    const deadline = Math.min(Date.parse(next.reported) + clock.heartbeatTimeoutMs,
      ...next.metrics.filter(item => item.sampled && !item.stale)
        .map(item => Date.parse(item.sampled) + clock.staleAfterMs));
    // Include the last millisecond at the deadline and allow for sub-millisecond Core timestamps.
    sampleTimer = setTimeout(() => {
      if (previous === next) renderSnapshot(raw);
    }, Math.max(0, deadline + 2 - Date.now()));
  }

  async function displayPair() {
    if (!pair) return show('empty');
    const data = await post('lookup', {pair_ref: pair});
    if (!Object.hasOwn(views, data.state)) throw new Error('unknown');
    if (data.state === 'bound') {
      let raw;
      try {
        raw = await post('snapshot', {pair_ref: pair});
      } catch (error) {
        if (error.message !== 'denied') throw error;
        const fresh = await post('lookup', {pair_ref: pair});
        return show(fresh.state);
      }
      return renderSnapshot(raw);
    }
    show(data.state);
    if (data.state === 'pending') {
      candidate = {device_id: data.device_id, fingerprint: data.fingerprint};
      $('fingerprint').textContent = data.fingerprint.match(/.{1,4}/g).join(' ');
      $('verification').hidden = false;
    } else if (data.state === 'issued') {
      $('notice').textContent = '邀请已生成，配对码不再展示。若已遗失，请先取消本次申请。';
    }
    if (data.expires_at) invitationTimer = scheduleCheck(data.expires_at, invalidate);
  }

  function invalidate() {
    show('unknown');
    $('feedback').textContent = '申请已到本地显示期限，请刷新核对。';
  }

  async function resume() {
    const session = await post('session');
    if (session.pair_ref !== pair) previous = null;
    pair = session.pair_ref;
    clearTimeout(sessionTimer);
    sessionTimer = scheduleCheck(session.expires_at, () => reset('登录已到期，请重新验证。'));
    $('session-until').dateTime = session.expires_at;
    $('session-until').textContent = new Date(session.expires_at).toLocaleString();
    $('auth').hidden = true;
    $('management').hidden = $('session-tools').hidden = false;
    await displayPair();
  }

  async function run(action) {
    if (busy) return;
    lock(true);
    const current = epoch;
    $('feedback').textContent = '';
    try {
      if (action === 'logout') {
        show('empty');
        await post('logout');
        return reset('已退出登录');
      }
      if (action === 'begin') {
        const password = $('password').value;
        $('password-form').reset();
        await post('begin', {password});
        $('password-form').hidden = true;
        $('codes-form').hidden = false;
        $('sms').focus();
      } else if (action === 'finish') {
        const data = {sms: $('sms').value, totp: $('totp').value};
        $('codes-form').reset();
        await post('finish', data);
        await resume();
      } else if (action === 'reenter') {
        if (!$('session-dialog').open || $('access').hidden) return;
        const password = $('reentry-password').value;
        $('reentry-form').reset();
        $('session-error').textContent = '';
        await post('reenter', {password});
        $('session-dialog').close();
        await resume();
      } else if (action === 'resume' || action === 'refresh') {
        await resume();
      } else if (action === 'invite') {
        pair = crypto.randomUUID();
        show('unknown');
        const invitation = await post('invite', {pair_ref: pair});
        show('issued');
        $('secret').hidden = false;
        $('code').textContent = invitation.code;
        $('qr').src = invitation.image;
        $('notice').textContent = `本次邀请截止于 ${new Date(invitation.expires_at).toLocaleTimeString()}。`;
        invitationTimer = scheduleCheck(invitation.expires_at, invalidate);
      } else {
        const data = {pair_ref: pair};
        if (action === 'confirm' || action === 'reject') {
          if (!candidate || (action === 'confirm' && !$('matched').checked)) return;
          Object.assign(data, candidate);
        }
        show('unknown');
        await post(action, data);
        await displayPair();
      }
    } catch (error) {
      if (current !== epoch) return;
      if (action === 'reenter') {
        if (error.message === 'denied' && $('session-dialog').open) {
          try {
            await post('session');
            $('session-error').textContent = '验证未通过，登录有效期未延长。';
            $('reentry-password').focus();
            return;
          } catch {
            if (current !== epoch) return;
          }
        }
        reset('登录状态未确认，请重新载入核对。');
      } else if (action === 'begin' || action === 'finish') {
        $('feedback').textContent = error.message === 'denied' ? '验证未通过或已过期。' : '验证服务暂不可用。';
      } else if (action === 'logout') {
        show('unknown');
        $('feedback').textContent = '退出尚未确认，请再次退出。';
      } else if (error.message === 'denied') {
        reset(action === 'resume' ? '' : '授权无效，请重新验证。');
      } else {
        show('unknown');
        $('feedback').textContent = '暂时无法确认服务状态。';
        if (action === 'resume') reset('验证服务暂不可用，请重新载入。');
      }
    } finally {
      if (current === epoch) lock(false);
    }
  }

  for (const [form, action] of [['password-form', 'begin'], ['codes-form', 'finish'], ['reentry-form', 'reenter']]) {
    $(form).addEventListener('submit', event => { event.preventDefault(); run(action); });
  }
  $('matched').addEventListener('change', () => lock(busy));
  $('access').addEventListener('click', () => {
    if (!busy && !$('access').hidden && !$('session-tools').hidden) $('session-dialog').showModal();
  });
  $('end-reentry').addEventListener('click', () => $('session-dialog').close());
  $('session-dialog').addEventListener('close', () => {
    $('reentry-form').reset();
    $('session-error').textContent = '';
  });
  for (const id of [...choices, 'logout', 'refresh']) {
    $(id).addEventListener('click', () => {
      if (busy || $(id).hidden) return;
      if (id === 'revoke') $('revoke-dialog').showModal();
      else run(id);
    });
  }
  $('keep').addEventListener('click', () => $('revoke-dialog').close());
  $('accept-revoke').addEventListener('click', () => {
    if ($('revoke-dialog').open && !$('revoke').hidden) run('revoke');
  });
  $('back').addEventListener('click', () => reset());
  window.addEventListener('pagehide', () => reset());
  window.addEventListener('pageshow', event => { if (event.persisted) run('resume'); });
  if (location.protocol === 'https:' && location.hostname === '127.0.0.1') run('resume');
  else $('feedback').textContent = '本机测试服务未连接。';
})();
