import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const source = new URL('../packages/design/status.json', import.meta.url);
const model = new URL('../apps/web/device-summary.js', import.meta.url);

function sample(id) {
  const cases = existsSync(source) ? JSON.parse(readFileSync(source)).samples : [];
  const item = cases.find(s => s.id === id);
  assert.ok(item, `缺少独立状态样例 ${id}`);
  return item;
}

function viewer() {
  assert.ok(existsSync(model), '缺少只读状态组件');
  let view;
  const { createSummary } = require('../apps/web/device-summary.js');
  const { messages } = JSON.parse(readFileSync(source));
  const select = createSummary(messages, next => { view = next; });
  return { select, current: () => view };
}

function show(item) {
  const { select, current } = viewer();
  select(item)?.(item.device);
  return current();
}

test('A-02：加载和空列表分开，均不推断离线', () => {
  assert.deepEqual(show(sample('loading')), { message: '正在读取设备状态', loading: true });
  assert.deepEqual(show(sample('empty')), { message: '暂无已绑定设备', loading: false });
});

test('A-02：在线但过期，心跳不授予许可', () => {
  const info = show(sample('expired'));
  assert.equal(info.link, '在线');
  assert.equal(info.permit, '暂不可执行');
  assert.equal(info.reason, '执行许可已过期');
  assert.equal(info.reported, '12 月 22 日 20:30:12');
  assert.equal(info.task.outcome, '尚未执行');
});

test('A-02：低功耗保留真实时间，没有任务不等于未知结果', () => {
  const info = show(sample('saving'));
  assert.equal(info.link, '在线');
  assert.equal(info.reported, '12 月 22 日 20:26:00');
  assert.match(info.reason, /20:31:00/);
  assert.equal(info.task, null);
});

test('A-02：失联待核对，保留动作阶段和历史采样时间', () => {
  const info = show(sample('missingReceipt'));
  assert.equal(info.link, '连接中断');
  assert.equal(info.task.stage, '操作已开始');
  assert.equal(info.task.outcome, '结果待核对');
  assert.ok(info.metrics.every(m => m.note.includes('20:28:03')));
});

test('A-02：完成后离线不改写已核实的结果', () => {
  const info = show(sample('completed'));
  assert.equal(info.link, '离线');
  assert.equal(info.task.stage, '已完成');
  assert.match(info.task.outcome, /已核实/);
});

test('A-02：缺项、过期与正常读数并存，不用零填补缺测', () => {
  const item = sample('partial');
  const { metrics } = show(item);
  assert.equal(metrics[0].value, '64%');
  assert.equal(metrics[1].value, '未获取');
  assert.equal(metrics[2].value, '31.2 °C');
  assert.match(metrics[2].note, /已过期.*20:15:00/);
  const stale = structuredClone(item);
  delete stale.device.metrics[2].sampled;
  assert.equal(show(stale).metrics[2].value, '未获取');
});

test('A-02：切换设备和撤权后，旧请求不得更新或恢复详情', () => {
  const a = sample('expired'), b = sample('partial');
  const { select, current } = viewer();
  select(a)(a.device);
  const late = select(a);
  const next = select(b);
  assert.equal(current().loading, true);
  next(a.device);
  assert.equal(current().loading, true);
  next(b.device);
  late(a.device);
  assert.equal(current().alias, b.device.alias);
  for (const id of ['revoked', 'signedOut']) {
    const pending = select(a);
    select({ ...sample(id), device: b.device });
    pending(a.device);
    assert.deepEqual(current(), { message: id === 'revoked' ? '暂无查看权限' : '已退出登录', loading: false });
  }
});

test('A-02：未明确授权时拒绝显示，未知结果和无任务分开', () => {
  const item = sample('expired');
  assert.equal(show({ ...item, access: undefined }).message, '暂无查看权限');
  const unknown = structuredClone(item);
  delete unknown.device.task.outcome;
  delete unknown.device.permit;
  unknown.device.privateNote = '不可见';
  const info = show(unknown);
  assert.equal(info.task.outcome, '结果未知');
  assert.equal(info.permit, '执行条件未知');
  assert.doesNotMatch(JSON.stringify(info), /不可见/);
  unknown.device.task.visible = false;
  assert.equal(show(unknown).task, undefined);
});
