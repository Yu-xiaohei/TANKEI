import test from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { renderBoard, validate } from '../scripts/work.mjs';
import work from '../docs/work/tasks.json' with { type: 'json' };

const root = fileURLToPath(new URL('../', import.meta.url));
const task = (id, needs = []) => ({id, title:'测试', owner:'维护', check:'检查', needs});
const check = (...tasks) => validate({updated:'2026-12-22', tasks},root);
const done = {state:'done', evidence:'docs/README.md'};

test('工作流：缺失、重复、循环依赖和越级开工均被拒绝', () => {
  const a = task('A-01'), b = task('A-02',['A-01']);
  assert.throws(() => check(a,a),/重复/);
  assert.throws(() => check(b),/未知/);
  assert.throws(() => check({...a,needs:['A-02']},b),/循环/);
  assert.throws(() => check(a,{...b,state:'active'}),/前置/);
  assert.deepEqual(check(a,b).map(t => t.state), ['ready','waiting']);
  assert.deepEqual(check({...a,...done},b).map(t => t.state), ['done','ready']);
});

test('工作流：不能把缺证据或未验收的任务标为完成', () => {
  const a = task('A-01');
  assert.throws(() => check({...a,state:'done'}),/证据/);
  assert.throws(() => check({...a,...done,review:true}),/本人/);
  assert.throws(() => check({...a,state:'blocked'}),/阻塞/);
  assert.equal(check({...a,...done,review:true,accepted:true})[0].state,'done');
});

test('工作流：本人通过只能登记在需本人验收且已完成的任务上', () => {
  const a = {...task('A-01'), ...done, accepted:true};
  assert.throws(() => check({...a, review:true, state:'review'}), /验收/);
  assert.throws(() => check(a), /验收/);
  assert.throws(() => check({...a, review:true, state:'active', accepted:'true'}), /验收/);
  assert.equal(check({...a, review:true, state:'review', accepted:false})[0].state,'review');
});

test('只读页面：不输出私有字段或把任务文字当页面代码', () => {
  const sample = structuredClone(work);
  sample.tasks[0].note = '私有备注样例';
  sample.tasks[0].title = '</script>示例';
  const data = renderBoard(sample,root,'/*TASK_DATA*/');
  assert.doesNotMatch(data, /私有备注样例|<\/script>/);
  assert.equal(JSON.parse(data).tasks[0].title, sample.tasks[0].title);
});
