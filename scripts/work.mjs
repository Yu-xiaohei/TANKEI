import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';

export const stages = { P: '工程准备', A: '基础闭环', B: '协作与管理', C: '主动服务', R: '首版验收' };
export const lists = {
  development: '开发任务', self: '开发自测', integration: '集成测试', acceptance: '产品验收'
};
const modes = {
  code:'代码交付', web:'离线浏览器', emulator:'Android 模拟器', unit:'单元测试',
  simulation:'模拟输入', pilot:'可行性小测', database:'隔离数据库', isolated:'隔离模块联测',
  service:'真实服务', device:'真机', chain:'真机与服务', restore:'恢复演练',
  soak:'连续运行', shadow:'影子观察', audit:'用例复核'
};
const allowed = {
  development:['code'], self:['web','emulator','unit','simulation','pilot'],
  integration:['database','isolated','service','device','chain','restore','soak','shadow'], acceptance:['audit']
};
const cases = 'A01 A02 A03 A04 B01 B02 C01 C02 C03 C04 D01 D02 E01 E02'.split(' ');
const identifiers = {development:/^DEV-\d{2,}$/,self:/^SELF-\d{2,}$/,integration:/^INT-\d{2,}$/};

function verify(condition, message) {
  if (!condition) throw new Error(message);
}

// A work node closes only after its own checks. A check can use earlier nodes
// or another check in its own node; it never depends on closing itself.
function checkLists(work, root, tasks) {
  const rows = new Map();
  const grouped = new Map([...tasks.keys()].map(id => [id, []]));
  for (const type of Object.keys(lists)) {
    verify(Array.isArray(work[type]) && work[type].length, `缺少${lists[type]}清单`);
    for (const item of work[type]) {
      const {id, task, title, check, needs = [], state, proof, deferred} = item;
      const parent = tasks.get(task);
      verify(parent && !task.startsWith('P-'), `${id} 未知产品工作号 ${task}`);
      verify((type === 'acceptance' ? cases.includes(id) : identifiers[type].test(id)) && !rows.has(id),
        `错误或重复的${lists[type]}编号：${id}`);
      const mode = item.mode ?? ({development:'code',acceptance:'audit'})[type];
      verify(allowed[type].includes(mode), `${id} 验证环境不符`);
      verify([title,check,item.owner ?? parent.owner].every(v => typeof v === 'string' && v.trim()), `${id} 缺少内容`);
      verify(Array.isArray(needs) && needs.length === new Set(needs).size, `${id} 前置项格式错误`);
      verify([undefined,'active','blocked','failed','done'].includes(state), `${id} 状态错误`);
      verify(state !== 'blocked' || (parent.state === 'blocked' && parent.blocker?.trim()), `${id} 未登记节点阻塞`);
      if (state === 'done' || state === 'failed') {
        verify(proof && /^docs\/quality\/[a-z0-9_-]+\.md$/.test(proof.evidence) &&
          existsSync(resolve(root, proof.evidence)), `${id} 缺少证据`);
        verify(proof.mode === mode, `${id} 实测环境不符`);
        verify(typeof proof.version === 'string' && proof.version.trim() && (!parent.version || proof.version === parent.version), `${id} 版本不符`);
        const report = readFileSync(resolve(root,proof.evidence),'utf8');
        const key = `- \`${id}\` · ${modes[mode]} · \`${proof.version}\` · `;
        const outcomes = report.split(/\r?\n/).filter(line => line.startsWith(key));
        const result = state === 'failed' ? '失败' : type === 'development' ? '已实现' : '通过';
        verify(outcomes.at(-1)?.trimEnd() === key + result, `${id} 证据的编号、环境、版本或最新结论不符`);
      } else verify(!proof, `${id} 未执行项不能挂通过或失败证据`);
      const row = {type,id,task,title,check,mode:modes[mode],owner:item.owner ?? parent.owner,
        needs,state,deferred: deferred === true,version:proof?.version ?? parent.version ?? '未编号'};
      rows.set(id,row);
      grouped.get(task).push(row);
    }
  }
  verify(cases.every(id => rows.has(id)), '产品验收须完整保留原 14 组用例');
  const visiting = new Set(), visited = new Set();
  function upstream(parent, id) {
    return parent.needs.some(key => key === id || upstream(tasks.get(key),id));
  }
  function visit(row) {
    const {id,task,needs,state,type} = row;
    if (visited.has(id)) return;
    verify(!visiting.has(id), `清单循环依赖：${id}`);
    visiting.add(id);
    const parent = tasks.get(task);
    for (const key of needs) {
      const required = rows.get(key);
      verify(required, `${id} 引用未知检查 ${key}`);
      verify(required.task === task || upstream(parent,required.task), `${id} 跨任务前置项无效：${key}`);
      visit(required);
    }
    if (type === 'acceptance') verify(needs.length && needs.every(key => rows.get(key).type === 'integration'),
      `${id} 产品验收必须引用联测`);
    if (type === 'integration') verify(needs.length, `${id} 联测缺少前置检查`);
    if (type === 'self' && row.mode !== modes.pilot) verify(needs.some(key => {
      const required = rows.get(key);
      return required.type === 'development' && required.task === task;
    }), `${id} 缺少本节点开发自测前置`);
    const deferredReady = item => item.state === 'done' || (row.deferred === true && item.deferred === true);
    const waiting = [...parent.needs.filter(key => !deferredReady(tasks.get(key))),
      ...needs.filter(key => !deferredReady(rows.get(key)))];
    if (state && state !== 'blocked') {
      verify(parent.state && !waiting.length, `${id} 工作未开始或前置项未完成：${waiting.join('、')}`);
    }
    if (!state && !waiting.length && (!parent.state || parent.state === 'blocked')) waiting.push(task);
    row.state = state ?? (waiting.length ? 'waiting' : 'ready');
    row.waiting = waiting;
    visiting.delete(id);
    visited.add(id);
  }
  rows.forEach(visit);
  for (const [task, entries] of grouped) {
    if (task.startsWith('P-')) continue;
    verify(entries.length, `${task} 未关联清单`);
    for (const entry of entries) {
      if (entry.type === 'development') verify(entries.some(r => r.type === 'self' && r.needs.includes(entry.id)),
        `${entry.id} 未关联开发自测`);
      if (['review','done'].includes(tasks.get(task).state)) {
        verify(entry.state === 'done' || entry.deferred === true, `${task} 的 ${entry.id} 未通过`);
      }
    }
  }
  return grouped;
}

export function validateTasks(work, root) {
  const { updated, tasks } = work;
  verify(/^\d{4}-\d{2}-\d{2}$/.test(updated) &&
    new Date(updated).toISOString().slice(0, 10) === updated, '进度日期无效');
  verify(Array.isArray(tasks) && tasks.length, '缺少任务');
  const seen = new Map();
  for (const t of tasks) {
    verify(/^[PABCR]-\d{2,}$/.test(t.id) && !seen.has(t.id), `错误或重复的任务号：${t.id}`);
    for (const field of ['title', 'owner', 'check']) {
      verify(typeof t[field] === 'string' && t[field].trim(), `${t.id} 缺少 ${field}`);
    }
    verify(Array.isArray(t.needs) && new Set(t.needs).size === t.needs.length, `${t.id} 前置项格式错误`);
    verify([undefined, 'done', 'active', 'blocked', 'review'].includes(t.state), `${t.id} 状态错误`);
    verify(t.review === undefined || typeof t.review === 'boolean', `${t.id} 验收标志错误`);
    verify(t.accepted === undefined || typeof t.accepted === 'boolean', `${t.id} 验收结果须为布尔值`);
    verify(!t.accepted || (t.review && t.state === 'done'), `${t.id} 验收通过与任务状态不符`);
    verify(t.state !== 'blocked' || t.blocker?.trim(), `${t.id} 未说明阻塞原因`);
    if (t.state === 'review' || t.state === 'done') {
      verify(/^docs\/[^\s\\]+\.md$/.test(t.evidence) && !t.evidence.includes('..') &&
        existsSync(resolve(root, t.evidence)), `${t.id} 缺少本地证据`);
      verify(t.state !== 'review' || t.review, `${t.id} 不是本人验收项`);
      verify(t.state !== 'done' || !t.review || t.accepted === true, `${t.id} 本人尚未验收`);
    }
    seen.set(t.id, t);
  }
  const visiting = new Set();
  const visited = new Set();
  function visit(t) {
    if (visited.has(t.id)) return;
    verify(!visiting.has(t.id), `循环依赖：${t.id}`);
    visiting.add(t.id);
    for (const id of t.needs) {
      verify(seen.has(id), `${t.id} 引用未知任务 ${id}`);
      visit(seen.get(id));
      verify(!t.state || t.state === 'blocked' || seen.get(id).state === 'done', `${t.id} 前置项未完成：${id}`);
    }
    visiting.delete(t.id);
    visited.add(t.id);
  }
  tasks.forEach(visit);
  return tasks.map(t => {
    const waiting = t.needs.filter(id => seen.get(id).state !== 'done');
    // Export only the fields used in the local view, never the evidence text.
    return {
      id: t.id, title: t.title, owner: t.owner, check: t.check, needs: t.needs, waiting,
      state: t.state ?? (waiting.length ? 'waiting' : 'ready'),
      review: !!t.review, blocker: t.blocker ?? '', version: t.version ?? '未编号'
    };
  });
}

export function validate(work, root) {
  const tasks = validateTasks(work,root);
  const byId = new Map(work.tasks.map(t => [t.id,t]));
  for (const key of ['A-01','A-02','A-14','B-08','C-05','R-01','R-02']) {
    verify(byId.get(key)?.review, `${key} 必须由本人确认`);
  }
  const groups = checkLists(work,root,byId);
  return tasks.map(t => ({...t,items:groups.get(t.id)}));
}

const scope = {
  development:'统计实际交付的功能块，不含资料准备、可行性小测或整体验收。已实现仍可等待本人确认。',
  self:'按端和环境分别记录。B、C 先做可行性与冲突小测，不能代替完整实现后的测试。',
  integration:'接通相邻模块后按指定环境实测。隔离服务可以使用虚构输入；需要真机或真实服务的项目不能拿模拟结果替代。',
  acceptance:'第二章原 14 组用例。按关联工作号分批复核联测证据，不按用例首字母排期。用例通过不代表阶段或首发获批。'
};
const labels = {ready:'可开始',active:'进行中',blocked:'受阻',waiting:'待前置',failed:'未通过',review:'待本人确认',done:'已通过'};

export function renderLists(work,root) {
  const tasks = validate(work,root);
  const nodes = new Map(tasks.map(t => [t.id,t]));
  const rows = tasks.flatMap(t => t.items);
  const byId = new Map(rows.map(r => [r.id,r]));
  const links = Object.entries(lists).map(([key,name]) => `[${name}](${key}.md)`).join(' · ');
  return Object.keys(lists).map(type => {
    const records = work[type].map(item => byId.get(item.id));
    const count = records.filter(r => r.state === 'done').length;
    const lines = [
      `# TANKEI · ${lists[type]}`, '',
      `${work.updated} · ${type === 'development' ? '已实现' : '已通过'} ${count}/${records.length} · [工作节点](index.html#tasks) · [判定规则](../quality/README.md)`, '',
      scope[type], '', links, '',
      '| 编号 | 工作号 | 交付或核验内容 | 责任角色 | 环境 | 前置节点及清单项 | 状态与证据 |',
      '|---|---|---|---|---|---|---|'
    ];
    for (const [i,r] of records.entries()) {
      const {proof} = work[type][i];
      const state = type === 'development' && r.state === 'done' ? '已实现' : labels[r.state];
      const needs = [
        ...nodes.get(r.task).needs.map(id => `[${id}](index.html#${id})`),
        ...r.needs.map(id => `[${id}](${byId.get(id).type}.md#${id.toLowerCase()})`)
      ].join('、');
      const result = proof ? `[${state} · ${r.version}](../${proof.evidence.slice(5)})` : state;
      lines.push(`| <a id="${r.id.toLowerCase()}"></a>${r.id} | [${r.task}](index.html#${r.task}) | **${r.title}**：${r.check} | ${r.owner} | ${r.mode} | ${needs || '无'} | ${result} |`);
    }
    if (type === 'acceptance') {
      lines.push('', '## 阶段与首发', '', '本人整体验收另记，不计入上方用例数。', '');
      for (const task of tasks.filter(t => ['A-14','B-08','C-05','R-01','R-02'].includes(t.id))) {
        lines.push(`- ${task.id} ${task.title}：${labels[task.state]}。${task.check}`);
      }
    }
    lines.push('', '由 [tasks.json](tasks.json) 生成。工作前置和清单前置均须满足，更新方法见[工具说明](../../scripts/README.md)。', '');
    return [`docs/work/${type}.md`,lines.join('\n')];
  });
}

export function renderBoard(work, root, template) {
  const data = JSON.stringify({ updated: work.updated, stages, tasks: validate(work, root) });
  return template.replace('/*LISTS*/', JSON.stringify(lists))
    .replace('/*TASK_DATA*/', () => data.replaceAll('<', '\\u003c'));
}
