import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const { createSummary } = createRequire(import.meta.url)('../apps/web/device-summary.js');
const { messages, samples } = JSON.parse(
  readFileSync(new URL('../packages/design/status.json', import.meta.url), 'utf8')
);

// S1 partial: request callbacks, not device connection generations or packet sequences.
test('A-11 S1 前置：同设备刷新时，旧请求、错设备和重复响应不能改写 Web 摘要', () => {
  const older = samples.find(item => item.id === 'saving');
  const newer = samples.find(item => item.id === 'missingReceipt');
  const other = samples.find(item => item.id === 'partial');
  assert.equal(older.key, newer.key);
  assert.notEqual(other.key, newer.key);
  assert.equal(older.device.link, '在线');
  assert.equal(older.device.reported, '12 月 22 日 20:26:00');
  assert.equal(newer.device.reported, '12 月 22 日 20:28:03');

  const views = [];
  const select = createSummary(messages, view => views.push(view));
  const late = select(older);
  const current = select(newer);
  const pending = views.length;
  current(other.device);
  assert.equal(views.length, pending, '错设备不能抢占当前请求');

  current(newer.device);
  assert.equal(views.length, pending + 1);
  const latest = views.at(-1);
  assert.equal(latest.link, '连接中断');
  assert.equal(latest.reported, newer.device.reported);
  assert.equal(latest.metrics[0].value, newer.device.metrics[0].value);
  assert.ok(latest.metrics[0].note.includes(newer.device.metrics[0].sampled));
  assert.equal(latest.task.outcome, '结果待核对');

  late(older.device);
  assert.equal(views.length, pending + 1, '同设备迟到的在线响应不能覆盖当前中断状态');
  current(newer.device);
  assert.equal(views.length, pending + 1, '同一请求只提交一次结果');
});
