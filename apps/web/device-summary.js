const LINK_STATES = new Map([
  ['connecting', ['connecting', '连接中', '连接中…']],
  ['online', ['online', '在线']],
  ['stale', ['stale', '已过期']],
  ['offline', ['offline', '离线', '连接中断']],
  ['unknown', ['unknown', '状态未知']]
]);

function textValue(value, fallback = '') {
  if (value === null || value === undefined) return fallback;
  if (typeof value === 'string') return value.trim() ? value : fallback;
  return String(value);
}

function timestampValue(value) {
  if (typeof value === 'string') return value.trim();
  if (value instanceof Date && Number.isFinite(value.getTime())) return value.toISOString();
  if (typeof value === 'number' && Number.isFinite(value)) {
    const date = new Date(value);
    return Number.isFinite(date.getTime()) ? date.toISOString() : '';
  }
  return '';
}

function timestampMs(value) {
  if (value instanceof Date) return value.getTime();
  if (typeof value === 'number') return Number.isFinite(value) ? value : NaN;
  if (typeof value === 'string' && value.trim()) {
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? parsed : NaN;
  }
  return NaN;
}

function normalizeLink(link) {
  const source = link && typeof link === 'object' ? link : { state: link };
  if (source.stale === true) return { state: 'stale', label: '已过期' };
  const raw = textValue(source.state ?? source.label, 'unknown').toLowerCase();
  for (const [state, labels] of LINK_STATES) {
    if (labels.includes(raw)) {
      return { state, label: state === 'connecting' ? '连接中' : labels.find(label => label === raw) ?? raw };
    }
  }
  return { state: 'unknown', label: '状态未知' };
}

function normalizeMetric(metric, { now = Date.now(), staleAfterMs } = {}) {
  const item = metric && typeof metric === 'object' ? metric : {};
  const sampledSource = item.sampledAt ?? item.sampled;
  const sampled = timestampValue(sampledSource);
  const age = Number.isFinite(staleAfterMs) && staleAfterMs >= 0
    ? timestampMs(now) - timestampMs(sampledSource)
    : NaN;
  const stale = item.stale === true || (Number.isFinite(age) && age > staleAfterMs);
  return {
    label: textValue(item.label, '未命名读数'),
    value: textValue(item.value),
    sampled,
    stale
  };
}

/**
 * Convert a device snapshot into the smallest structure consumed by createSummary.
 * Missing values stay empty for the renderer to show "未获取"; zero is preserved.
 */
function mapDeviceSnapshot(snapshot, options = {}) {
  const source = snapshot && typeof snapshot === 'object' ? snapshot : {};
  const link = normalizeLink(source.link ?? source.linkState);
  const permit = source.permit && typeof source.permit === 'object'
    ? source.permit.label ?? source.permit.state
    : source.permit;
  return {
    key: textValue(source.key),
    alias: textValue(source.alias),
    model: textValue(source.model),
    link: link.label,
    linkState: link.state,
    reported: timestampValue(source.reportedAt ?? source.reported),
    permit: textValue(permit),
    reason: textValue(source.reason),
    task: source.task ?? null,
    metrics: Array.isArray(source.metrics)
      ? source.metrics.map(metric => normalizeMetric(metric, options))
      : []
  };
}

// Changing the selection invalidates even late responses for the same device.
function createSummary(messages, render) {
  let generation = 0;
  const text = (value, fallback = messages.missing) =>
    typeof value === 'string' && value.trim() ? value : fallback;

  function metric({ label, value, sampled, stale }) {
    if (!text(value, '') || !text(sampled, '')) return { label, value: messages.missing, note: '' };
    return { label, value, note: stale ? `${messages.stale} · ${sampled}` : sampled };
  }

  function taskInfo(task) {
    if (task === null) return null;
    if (task?.visible !== true) return undefined;
    return { title: text(task.title), stage: text(task.stage), outcome: text(task.outcome, messages.unknownOutcome) };
  }

  return ({ access, phase, key }) => {
    const token = ++generation;
    if (access !== 'granted') {
      render({ message: access === 'signedOut' ? messages.signedOut : messages.revoked, loading: false });
      return;
    }
    if (phase === 'empty') {
      render({ message: messages.empty, loading: false });
      return;
    }
    render({ message: messages.loading, loading: true });
    if (phase !== 'ready' || !key) return;
    return device => {
      if (generation !== token || device?.key !== key) return;
      generation++;
      render({
        alias: text(device.alias), model: text(device.model), link: text(device.link),
        reported: text(device.reported), permit: text(device.permit, messages.unknownPermit),
        reason: text(device.reason), task: taskInfo(device.task), metrics: (device.metrics ?? []).map(metric)
      });
    };
  };
}

if (typeof module !== 'undefined') module.exports = { createSummary, mapDeviceSnapshot, normalizeLink, normalizeMetric };
