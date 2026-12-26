import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { mapDeviceSnapshot, normalizeLink } = require('../apps/web/device-summary.js');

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
