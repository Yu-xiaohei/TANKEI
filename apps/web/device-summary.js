const LINK_STATES = new Map([
  ['connecting', ['connecting', '连接中', '连接中…']],
  ['online', ['online', '在线']],
  ['stale', ['stale', '已过期']],
  ['disconnected', ['disconnected', '连接中断']],
  ['offline', ['offline', '离线']],
  ['unknown', ['unknown', '状态未知']]
]);
// Keep only ordering metadata across gaps, never historical values in the rendered view.
const sampleTimes = new WeakMap();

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
    // Core records microseconds. Date.parse drops digits beyond milliseconds.
    const subMs = value.match(/\.\d{3}(\d{1,3})(?:Z|\+00:00)$/);
    return subMs ? parsed + Number(`0.${subMs[1]}`) : parsed;
  }
  return NaN;
}

function utcTimestamp(value) {
  if (typeof value !== 'string' || value.startsWith('0000-') ||
      !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/.test(value)) return '';
  const ms = Date.parse(value);
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 19) === value.slice(0, 19)
    ? value : '';
}

function normalizeLink(link) {
  const source = link && typeof link === 'object' ? link : { state: link };
  const raw = textValue(source.state ?? source.label, 'unknown').toLowerCase();
  for (const [state, labels] of LINK_STATES) {
    if (labels.includes(raw)) {
      if (source.stale === true && state === 'online') return { state: 'stale', label: '已过期' };
      return { state, label: labels[1] };
    }
  }
  return { state: 'unknown', label: '状态未知' };
}

function normalizeMetric(metric, { now = Date.now(), staleAfterMs, clockMismatch } = {}) {
  const item = metric && typeof metric === 'object' ? metric : {};
  const sampledSource = 'sampled_at' in item ? utcTimestamp(item.sampled_at) : item.sampledAt ?? item.sampled;
  const sampled = timestampValue(sampledSource);
  const age = timestampMs(now) - timestampMs(sampledSource);
  const stale = item.stale === true || clockMismatch === true || age < 0 ||
    (staleAfterMs !== undefined && (!Number.isFinite(staleAfterMs) || staleAfterMs < 0 || age > staleAfterMs));
  return {
    label: textValue(item.label, '未命名读数'),
    value: sampled ? textValue(item.value) : '',
    sampled,
    stale
  };
}

function advancesSnapshot(next, previous) {
  if (!previous) return true;
  if (previous.key !== next.key || next.generation < previous.generation) return false;
  if (next.generation !== previous.generation) return true;
  if (previous.linkState === 'disconnected' || next.seq < previous.seq) return false;
  if (next.seq > previous.seq) return true;
  // A timeout or transport close changes link status without a new packet.
  return next.reported === previous.reported && (next.linkState === 'disconnected' ||
    (previous.linkState === 'online' && next.linkState === 'stale'));
}

/**
 * Map a full authorized Core projection or an unversioned Alpha example.
 * Scope `previous` to one selection. A rejected response must not replace it.
 */
function mapDeviceSnapshot(source, { previous, now = Date.now(), staleAfterMs, heartbeatTimeoutMs } = {}) {
  if (!source || typeof source !== 'object' || ('access' in source && source.access !== 'granted')) return null;
  const versioned = 'device_id' in source || 'generation' in source || 'seq' in source;
  const key = source.device_id ?? source.key;
  const { generation, seq } = source;
  const reported = 'received_at' in source ? utcTimestamp(source.received_at)
    : timestampValue(source.reportedAt ?? source.reported);
  const receivedMs = timestampMs(reported);
  const age = timestampMs(now) - receivedMs;
  const clockMismatch = !Number.isFinite(timestampMs(now)) || age < 0;
  let link = normalizeLink(source.link ?? source.linkState);
  if (versioned) {
    if (typeof key !== 'string' || !key.trim() || ('key' in source && source.key !== key) ||
        !Number.isSafeInteger(generation) || generation < 1 || !Number.isSafeInteger(seq) || seq < 0) return null;
    if (seq === 0) {
      if (!['connecting', 'disconnected'].includes(link.state) || reported || source.received_at != null) return null;
    } else if (!['online', 'stale', 'disconnected'].includes(link.state) ||
        !Number.isFinite(receivedMs) || receivedMs < previous?.lastReceivedMs) return null;
  } else if (previous) return null;
  if (link.state === 'online' && (clockMismatch || (heartbeatTimeoutMs !== undefined &&
      (!Number.isFinite(heartbeatTimeoutMs) || heartbeatTimeoutMs < 0 || age > heartbeatTimeoutMs)))) {
    link = normalizeLink('stale');
  }
  const counters = versioned ? { generation, seq, lastReceivedMs: seq ? receivedMs : previous?.lastReceivedMs } : {};
  const identity = { key: textValue(key), link: link.label, linkState: link.state, reported, ...counters };
  if (!advancesSnapshot(identity, previous)) return null;
  if (versioned && (source.metrics === null || typeof source.metrics !== 'object' ||
      Array.isArray(source.metrics) || Object.entries(source.metrics).some(([name, item]) =>
        !/^[a-z][a-z0-9_]{0,31}$/.test(name) || !item || typeof item !== 'object' ||
        Array.isArray(item) || !(item.value == null || ['string', 'boolean'].includes(typeof item.value) ||
          Number.isFinite(item.value))))) return null;
  const entries = Array.isArray(source.metrics) ? source.metrics :
    Object.entries(source.metrics ?? {}).map(([label, item]) => ({ ...item, label }));
  const metrics = entries.filter(item => item?.visible !== false)
    .map(item => normalizeMetric(item, {
      now, staleAfterMs, clockMismatch: clockMismatch || (versioned && link.state !== 'online')
    }));
  const times = new Map(sampleTimes.get(previous));
  if (versioned) {
    const sameFrame = generation === previous?.generation && seq === previous?.seq;
    for (const item of metrics) {
      const time = timestampMs(item.sampled);
      const prior = previous?.metrics.find(metric => metric.label === item.label);
      if (sameFrame && (item.sampled !== prior?.sampled || item.value !== prior?.value)) return null;
      if (time > receivedMs || time < (times.get(item.label) ?? timestampMs(prior?.sampled))) return null;
      if (Number.isFinite(time)) times.set(item.label, time);
    }
  }
  const permit = source.permit && typeof source.permit === 'object'
    ? source.permit.label ?? source.permit.state
    : source.permit;
  const task = source.task;
  const view = {
    ...identity,
    alias: textValue(source.alias),
    model: textValue(source.model),
    permit: textValue(permit),
    reason: textValue(source.reason),
    task: task === null ? null : task?.visible === true
      ? { visible: true, title: task.title, stage: task.stage, outcome: task.outcome } : undefined,
    metrics
  };
  if (versioned) sampleTimes.set(view, times);
  return view;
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
      if (generation !== token || (device?.device_id ?? device?.key) !== key) return;
      if ('access' in device && device.access !== 'granted') {
        generation++;
        render({ message: device.access === 'signedOut' ? messages.signedOut : messages.revoked, loading: false });
        return;
      }
      if (device.key !== key) return;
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
