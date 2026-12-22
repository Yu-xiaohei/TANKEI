import test from 'node:test';
import assert from 'node:assert/strict';
import { fileURLToPath } from 'node:url';
import { renderBoard, renderLists, validate, validateTasks } from '../scripts/work.mjs';
import work from '../docs/work/tasks.json' with { type: 'json' };

const root = fileURLToPath(new URL('../', import.meta.url));
const task = (id, needs = []) => ({id, title:'测试', owner:'维护', check:'检查', needs});
const check = (...tasks) => validateTasks({updated:'2026-12-22', tasks},root);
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

// Replay the handoff before A-02 confirmation even after later nodes open.
function plan() {
  const data = structuredClone(work);
  for (const t of data.tasks) {
    if (t.id.startsWith('P-') || t.id === 'A-01') continue;
    delete t.accepted;
    if (t.id === 'A-02') t.state = 'review';
    else delete t.state;
  }
  for (const r of [...data.development,...data.self,...data.integration,...data.acceptance]) {
    if (['A-01','A-02'].includes(r.task)) continue;
    delete r.state;
    delete r.proof;
  }
  return data;
}
const items = data => validate(data,root).flatMap(t => t.items);

test('四清单：小块确认、模拟器自测不计入联测和原 14 组产品验收', () => {
  const sample = plan();
  const rows = items(sample);
  const ids = type => rows.filter(r => r.type === type).map(r => r.id).sort();
  assert.deepEqual(ids('acceptance'), 'A01 A02 A03 A04 B01 B02 C01 C02 C03 C04 D01 D02 E01 E02'.split(' '));
  assert.ok(rows.some(r => r.type === 'integration' && r.task === 'A-11' && r.needs.includes('SELF-04')));
  assert.equal(validate(sample,root).find(t => t.id === 'A-03').state,'waiting');
  Object.assign(sample.tasks.find(t => t.id === 'A-02'), {state:'done',accepted:true});
  const tasks = validate(sample,root);
  assert.equal(tasks.find(t => t.id === 'A-03').state,'ready');
  for (const type of ['integration','acceptance']) {
    assert.deepEqual(items(sample).filter(r => r.type === type && r.state === 'done'),
      rows.filter(r => r.type === type && r.state === 'done'));
  }
});

test('四清单：漏项、无效引用、错序与循环依赖不能生成页面', () => {
  const mutate = change => {
    const data = plan();
    change(data);
    return () => items(data);
  };
  assert.throws(mutate(d => d.acceptance.pop()), /验收/);
  assert.throws(mutate(d => d.integration[0].needs = ['SELF-999']), /未知/);
  assert.throws(mutate(d => d.integration[0].needs = ['INT-01']), /循环/);
  assert.throws(mutate(d => d.acceptance[0].needs = ['SELF-01']), /联测/);
  assert.throws(mutate(d => d.self[0].needs = ['DEV-03']), /前置|跨任务/);
  assert.throws(mutate(d => d.self[0].task = 'A-99'), /未知/);
  assert.throws(mutate(d => d.integration[0].mode = 'simulation'), /环境/);
});

test('四清单：无证据、错用环境、过期版本和跨项挪用记录均拒绝', () => {
  for (const [change, message] of [
    [d => delete d.self[0].proof, /证据/],
    [d => d.self[0].proof.mode = 'device', /环境/],
    [d => d.self[0].proof.version = '旧版', /版本/],
    [d => d.self[0].proof.evidence = 'docs/quality/a-02-status.md', /证据/],
    [d => Object.assign(d.integration.find(r => r.mode === 'device'), {state:'done',proof:d.self[1].proof}), /环境/],
    [d => delete d.self[0].state, /证据|未通过/],
    [d => Object.assign(d.tasks.find(t => t.id === 'A-03'),done), /前置/]
  ]) {
    const sample = plan();
    change(sample);
    assert.throws(() => items(sample),message);
  }
});

test('四清单：未完成不得送审，通过与失败不能共用同一结论', () => {
  const sample = plan();
  const row = sample.self.find(r => r.id === 'SELF-04');
  row.state = 'failed';
  assert.throws(() => items(sample), /证据/);
  row.state = 'active';
  delete row.proof;
  assert.throws(() => items(sample), /未通过/);
  sample.tasks.find(t => t.id === 'A-02').state = 'active';
  assert.equal(items(sample).find(r => r.id === row.id).state, 'active');
  const output = renderBoard(sample,root,'/*TASK_DATA*/');
  assert.doesNotMatch(output, /docs\/quality|proof|evidence/);
});

test('四清单：不能删掉联测前置或绕过开发自测', () => {
  for (const [type,id] of [['self','SELF-03'],['integration','INT-01'],['acceptance','C02']]) {
    const data = plan();
    data[type].find(r => r.id === id).needs = [];
    assert.throws(() => items(data), /前置|自测|联测/);
  }
});

test('四清单：开发前小测、真实环境、闭环后复验和整体验收分别把关', () => {
  const rows = new Map(items(work).map(r => [r.id,r]));
  const needs = (id,...keys) => keys.forEach(key => assert.ok(rows.get(id).needs.includes(key),`${id} 缺 ${key}`));
  for (const row of work.development) {
    if (row.task === 'B-07') needs(row.id,'SELF-23');
    if (row.task === 'C-05') needs(row.id,'SELF-34');
  }
  needs('B02','INT-08','INT-09');
  needs('C02','INT-13');
  needs('INT-14','C02');
  needs('INT-15','C02');
  needs('C03','INT-14');
  needs('C04','INT-15');
  needs('D02','INT-17','INT-20');
  needs('E02','INT-22','INT-25');
  needs('INT-35','E01','INT-30','INT-31','INT-32','INT-33','INT-34');
  const tasks = new Map(work.tasks.map(t => [t.id,t]));
  for (const [id,keys] of Object.entries({'A-03':['A-02'],'A-14':['A-10','A-13'],'B-08':['B-07'],
    'B-07':['B-01','B-02','B-03','B-04','B-05','B-06'],'C-05':['C-01','C-02','C-03','C-04'],
    'R-01':['C-05'],'R-02':['R-01']})) {
    for (const key of keys) assert.ok(tasks.get(id).needs.includes(key),`${id} 缺 ${key}`);
  }
  for (const t of tasks.values()) {
    if (/^B-0[1-6]$/.test(t.id)) assert.ok(t.needs.includes('A-14'));
    if (/^C-0[1-4]$/.test(t.id)) assert.ok(t.needs.includes('B-08'));
  }
  for (const [mode,ids] of Object.entries({service:[7,8,9,16,21],device:[10,11,12,18,22,34,35],
    chain:[13,14,15,19,20,25],soak:[27,28,29,30],shadow:[31]})) {
    for (const n of ids) assert.equal(work.integration.find(r => r.id === `INT-${String(n).padStart(2,'0')}`).mode,mode);
  }
});

test('四清单：四份文档与页面投影使用相同编号和结果，忽略私有备注', () => {
  const data = plan();
  data.self[0].privateNote = '不输出的记录';
  const docs = new Map(renderLists(data,root));
  const rows = items(data);
  assert.equal(docs.size,4);
  assert.match(docs.get('docs/work/development.md'),/DEV-03 .* \[A-02\]\(index\.html#A-02\) \| 待前置/);
  for (const [path,md] of docs) {
    const subset = rows.filter(r => path === `docs/work/${r.type}.md`);
    assert.ok(md.includes(`${subset.filter(r => r.state === 'done').length}/${subset.length}`));
    for (const r of subset) assert.ok(md.includes(`</a>${r.id} | [${r.task}](index.html#${r.task}) |`));
    assert.doesNotMatch(md,/不输出的记录/);
  }
  assert.doesNotMatch(renderBoard(data,root,'/*TASK_DATA*/'),/不输出的记录/);
});
