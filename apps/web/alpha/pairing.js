(() => {
  const root = document.documentElement;
  const stateButtons = [...document.querySelectorAll('[data-state]')];
  const stateBadge = document.querySelector('#state-badge');
  const linkState = document.querySelector('#link-state');
  const subtitle = document.querySelector('#device-subtitle');
  const connection = document.querySelector('#connection');
  const connectionNote = document.querySelector('#connection-note');
  const reported = document.querySelector('#reported');
  const reportedNote = document.querySelector('#reported-note');
  const notice = document.querySelector('#notice');
  const confirm = document.querySelector('#confirm');
  const revoke = document.querySelector('#revoke');
  const timeline = document.querySelector('#timeline');

  const states = {
    pending: {
      label: '待确认', link: '未连接', subtitle: 'Android · 待本人核对',
      connection: '待配对', connectionNote: '没有设备身份', reported: '未获取',
      reportedNote: '等待有效设备连接', notice: '确认后才会建立独立设备身份，申请不会授予执行权限。',
      confirm: true, revoke: true, events: [['申请已登记', '等待本人在可信主控端核对目标']]
    },
    confirmed: {
      label: '已绑定', link: '已绑定', subtitle: 'Android · 只读状态已获准',
      connection: '在线', connectionNote: '当前代次有效', reported: '刚刚',
      reportedNote: '电量 60% · 采样时间有效', notice: '设备身份已建立，当前页面仍只展示获准的只读摘要。',
      confirm: false, revoke: true, events: [['本人已确认', '建立独立设备身份'], ['首次上报', '只读摘要已更新']]
    },
    frozen: {
      label: '已冻结', link: '已暂停', subtitle: 'Android · 保护状态已冻结',
      connection: '暂停', connectionNote: '重连不会自动解除', reported: '保留旧值',
      reportedNote: '最后采样 2 分钟前 · 不代表在线', notice: '冻结后停止新动作，必须由本人恢复；旧状态不自动变成实时。',
      confirm: false, revoke: false, events: [['保护已冻结', '新申请与重连均保持暂停']]
    },
    expired: {
      label: '已过期', link: '不可用', subtitle: 'Android · 申请已过期',
      connection: '未绑定', connectionNote: '需要重新发起申请', reported: '未获取',
      reportedNote: '过期申请不会恢复', notice: '申请超过截止时间后不能再确认，需重新发起一次性申请。',
      confirm: false, revoke: false, events: [['申请已过期', '原编号不可复用']]
    },
    revoked: {
      label: '已撤销', link: '已撤销', subtitle: 'Android · 身份已失效',
      connection: '已断开', connectionNote: '旧身份不能重连', reported: '未获取',
      reportedNote: '撤销后清空可见摘要', notice: '撤销会使旧连接和后续认证失效，不恢复原绑定。',
      confirm: false, revoke: false, events: [['绑定已撤销', '旧身份与旧会话均不可恢复']]
    }
  };

  function renderEvent([title, detail]) {
    const item = document.createElement('div');
    item.className = 'event';
    const body = document.createElement('div');
    const heading = document.createElement('strong');
    heading.textContent = title;
    const copy = document.createElement('p');
    copy.textContent = detail;
    body.append(heading, copy);
    item.append(body);
    return item;
  }

  function render(key) {
    const view = states[key];
    stateButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.state === key)));
    stateBadge.textContent = view.label;
    linkState.textContent = view.link;
    subtitle.textContent = view.subtitle;
    connection.textContent = view.connection;
    connectionNote.textContent = view.connectionNote;
    reported.textContent = view.reported;
    reportedNote.textContent = view.reportedNote;
    notice.textContent = view.notice;
    confirm.disabled = !view.confirm;
    revoke.disabled = !view.revoke;
    timeline.replaceChildren(...view.events.map(renderEvent));
  }

  stateButtons.forEach(button => button.addEventListener('click', () => render(button.dataset.state)));
  confirm.addEventListener('click', () => render('confirmed'));
  revoke.addEventListener('click', () => render('revoked'));
  document.querySelector('.modes').addEventListener('change', event => {
    if (event.target.value === 'system') delete root.dataset.theme;
    else root.dataset.theme = event.target.value;
  });
  document.querySelector('#scale').addEventListener('change', event => {
    root.style.fontSize = `${event.target.value}%`;
  });
  render('pending');
})();
