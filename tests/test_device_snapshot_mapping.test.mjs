import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { createSummary, mapDeviceSnapshot, normalizeLink } = require('../apps/web/device-summary.js');

const received = '2026-12-26T14:00:00+00:00';
const sampled = '2026-12-26T13:59:59.000Z';
const clock = { now: received, staleAfterMs: 1_000 };

function snapshot(overrides = {}) {
  return {
    device_id: 'device-n8p', generation: 2, seq: 3, link: 'online', received_at: received,
    metrics: { battery: { value: 0, sampled_at: sampled } },
    ...overrides
  };
}

test('映射连接状态并保留零值', () => {
  assert.deepEqual(normalizeLink('连接中'), { state: 'connecting', label: '连接中' });
  assert.deepEqual(normalizeLink('在线'), { state: 'online', label: '在线' });
  assert.deepEqual(normalizeLink({ stale: true, state: 'online' }), { state: 'stale', label: '已过期' });
  const view = mapDeviceSnapshot({
    key: 'n8p',
    link: '在线',
    reportedAt: '2026-12-26T14:00:00.000Z',
    metrics: [{ label: '电量', value: 0, sampledAt: '2026-12-26T14:00:00.000Z' }]
  });
  assert.equal(view.linkState, 'online');
  assert.equal(view.metrics[0].value, '0');
  assert.equal(view.metrics[0].stale, false);
});

test('缺测保持空值，显式或阈值过期才标记 stale', () => {
  const view = mapDeviceSnapshot({
    link: { state: 'connecting' },
    metrics: [
      { label: '网络', sampledAt: '2026-12-26T13:00:00.000Z' },
      { label: '温度', value: '31.2 °C', sampledAt: '2026-12-26T13:00:00.000Z', stale: true },
      { label: '电量', value: 42, sampledAt: '2026-12-26T13:59:00.000Z' }
    ]
  }, { now: '2026-12-26T14:00:00.000Z', staleAfterMs: 30 * 60 * 1000 });
  assert.equal(view.linkState, 'connecting');
  assert.equal(view.metrics[0].value, '');
  assert.equal(view.metrics[0].stale, true);
  assert.equal(view.metrics[1].stale, true);
  assert.equal(view.metrics[2].value, '42');
  assert.equal(view.metrics[2].stale, false);
});

test('S1：Core 快照保留设备、代次、序号、原始采样和零值', () => {
  const view = mapDeviceSnapshot(snapshot(), clock);
  assert.equal(view.key, 'device-n8p');
  assert.equal(view.generation, 2);
  assert.equal(view.seq, 3);
  assert.equal(view.link, '在线');
  assert.equal(view.reported, received);
  assert.deepEqual(view.metrics, [{ label: 'battery', value: '0', sampled, stale: false }]);
});

test('S1：旧代次、错设备、重复或倒序序号、旧采样和接收时钟倒退不生效', () => {
  const previous = mapDeviceSnapshot(snapshot(), clock);
  for (const overrides of [
    { generation: 1, seq: 99 }, { device_id: 'device-other', seq: 4 },
    { key: 'device-other', seq: 4 }, { seq: 3 }, { seq: 2 },
    { seq: 4, received_at: sampled },
    { seq: 4, metrics: { battery: { value: 58, sampled_at: '2026-12-26T13:59:58Z' } } },
    { generation: 3, seq: 1, metrics: { battery: { value: 58, sampled_at: '2026-12-26T13:59:58Z' } } }
  ]) {
    assert.equal(mapDeviceSnapshot(snapshot(overrides), { ...clock, previous }), null);
  }
  assert.equal(previous.metrics[0].value, '0');
  assert.equal(previous.metrics[0].sampled, sampled);
});

test('S1：连接代次和消息序号均为正安全整数，空连接的序号单独处理', () => {
  for (const value of [0, -1, 0.5, true, '2', undefined, Number.MAX_SAFE_INTEGER + 1]) {
    assert.equal(mapDeviceSnapshot(snapshot({ generation: value }), clock), null);
    assert.equal(mapDeviceSnapshot(snapshot({ seq: value }), clock), null);
  }
  for (const overrides of [
    { link: 'connecting' }, { link: 'connecting', seq: 0 }, { received_at: null },
    { received_at: 'not-a-date' }, { received_at: '2026-12-26T14:00:00' }
  ]) {
    assert.equal(mapDeviceSnapshot(snapshot(overrides), clock), null);
  }
  const max = Number.MAX_SAFE_INTEGER;
  assert.equal(mapDeviceSnapshot(snapshot({ generation: max, seq: max }), clock).seq, max);
});

test('S2：同序号断连优先生效，重连等待心跳，保留旧读数和已完成任务', () => {
  const task = { visible: true, title: '同步', stage: '完成', outcome: '已核实' };
  const previous = mapDeviceSnapshot(snapshot({ task }), clock);
  const disconnected = mapDeviceSnapshot(snapshot({ link: 'disconnected', task }), { ...clock, previous });
  assert.equal(disconnected.link, '连接中断');
  assert.equal(disconnected.linkState, 'disconnected');
  assert.deepEqual(disconnected.task, task);
  assert.equal(mapDeviceSnapshot(snapshot({ seq: 4 }), { ...clock, previous: disconnected }), null);
  const connecting = mapDeviceSnapshot(snapshot({
    generation: 3, seq: 0, received_at: null, link: 'connecting'
  }), { ...clock, previous: disconnected });
  assert.equal(connecting.linkState, 'connecting');
  assert.equal(connecting.reported, '');
  assert.equal(connecting.metrics[0].sampled, sampled);
  const heartbeat = mapDeviceSnapshot(snapshot({ generation: 3, seq: 1 }), {
    now: '2026-12-26T14:00:00.001Z', staleAfterMs: 1_000, previous: connecting
  });
  assert.equal(heartbeat.linkState, 'online');
  assert.deepEqual(heartbeat.metrics, [{ label: 'battery', value: '0', sampled, stale: true }]);
  assert.equal(mapDeviceSnapshot(snapshot({
    generation: 3, seq: 0, received_at: null, link: 'disconnected'
  }), { ...clock, previous: connecting }).link, '连接中断');
});

test('S2：独立判断心跳超时和读数过期，允许同序号从在线变为过期', () => {
  const timeout = { heartbeatTimeoutMs: 300_000, staleAfterMs: 1_000 };
  const previous = mapDeviceSnapshot(snapshot(), { ...timeout, now: '2026-12-26T14:05:00Z' });
  assert.equal(previous.linkState, 'online');
  assert.equal(previous.metrics.length, 1);
  assert.equal(previous.metrics[0].stale, true);
  const expired = mapDeviceSnapshot(snapshot(), { ...timeout, now: '2026-12-26T14:05:00.001Z', previous });
  assert.equal(expired.linkState, 'stale');
  assert.equal(mapDeviceSnapshot(snapshot(), { ...clock, previous: expired }), null);
  assert.equal(mapDeviceSnapshot(snapshot({ link: 'disconnected' }), {
    ...timeout, now: '2026-12-26T14:05:01Z', previous: expired
  }).linkState, 'disconnected');
});

test('S3：缺时刻和无效时刻按缺测处理，时钟矛盾不显示新鲜，隐藏未授权任务', () => {
  const view = mapDeviceSnapshot(snapshot({
    metrics: {
      invalid: { value: 4, sampled_at: 'invalid' },
      missing: { value: 8, sampled_at: null },
      empty: { value: null, sampled_at: sampled },
      flag: { value: false, sampled_at: sampled }
    },
    task: { visible: false, title: 'hidden' }
  }), clock);
  assert.deepEqual(view.metrics.map(metric => metric.value), ['', '', '', 'false']);
  assert.equal(view.task, undefined);
  assert.doesNotMatch(JSON.stringify(view), /hidden/);
  const backwards = mapDeviceSnapshot(snapshot(), { ...clock, now: sampled });
  assert.notEqual(backwards.linkState, 'online');
  assert.equal(backwards.metrics[0].stale, true);
  assert.equal(mapDeviceSnapshot(snapshot({
    metrics: { battery: { value: 1, sampled_at: '2026-12-26T14:00:00.001Z' } }
  }), clock), null);
});

test('S4：撤权或退出清空摘要，已发请求无法恢复旧内容', () => {
  const messages = { revoked: '撤权', signedOut: '退出', loading: '加载中' };
  const selected = { access: 'granted', phase: 'ready', key: 'device-n8p' };
  for (const access of ['revoked', 'signedOut']) {
    const denied = snapshot({ access, alias: '不可见' });
    assert.equal(mapDeviceSnapshot(denied, clock), null);
    let view;
    const select = createSummary(messages, next => { view = next; });
    const pending = select(selected);
    pending(denied);
    pending({ key: selected.key, alias: '不可见' });
    assert.deepEqual(view, { message: messages[access], loading: false });
  }
});

test('S3：UTC 微秒精度下也能识别未来或倒退的采样，不将无时区时间当新鲜', () => {
  const first = '2026-12-26T13:59:59.000002+00:00';
  const sampleAt = (time, seq) => snapshot({ seq, metrics: { battery: { value: 0, sampled_at: time } } });
  const previous = mapDeviceSnapshot(sampleAt(first, 3), clock);
  assert.equal(mapDeviceSnapshot(sampleAt('2026-12-26T13:59:59.000001Z', 4), { ...clock, previous }), null);
  assert.equal(mapDeviceSnapshot(sampleAt('2026-12-26T14:00:00.000001Z', 4), clock), null);
  assert.equal(mapDeviceSnapshot(sampleAt('2026-12-26T13:59:59', 4), clock).metrics[0].value, '');
});

test('S1：缺测不重置采样顺序，同序号断线不替换同一采样的值', () => {
  const first = mapDeviceSnapshot(snapshot(), clock);
  const missing = mapDeviceSnapshot(snapshot({ seq: 4, metrics: {} }), { ...clock, previous: first });
  assert.deepEqual(missing.metrics, []);
  const late = { battery: { value: 99, sampled_at: '2026-12-26T13:59:58Z' } };
  assert.equal(mapDeviceSnapshot(snapshot({ seq: 5, metrics: late }), { ...clock, previous: missing }), null);
  const changed = { battery: { value: 99, sampled_at: sampled } };
  assert.equal(mapDeviceSnapshot(snapshot({ link: 'disconnected', metrics: changed }),
    { ...clock, previous: first }), null);
  const closed = mapDeviceSnapshot(snapshot({ link: 'disconnected' }), { ...clock, previous: first });
  assert.equal(closed.metrics[0].stale, true);
  assert.equal(closed.metrics[0].value, '0');
});

test('S3：版本化摘要拒绝伪造日历时间和非法读数结构', () => {
  for (const invalid of [
    { received_at: '0000-01-01T00:00:00Z' }, { received_at: '2026-02-29T00:00:00Z' },
    { metrics: { battery: { value: { hidden: true }, sampled_at: sampled } } },
    { metrics: 'battery' }, { metrics: { battery: null } }
  ]) assert.equal(mapDeviceSnapshot(snapshot(invalid), clock), null);
});
