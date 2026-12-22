import { existsSync } from 'node:fs';
import { resolve } from 'node:path';

export const stages = { P: '工程准备', A: '基础闭环', B: '协作与管理', C: '主动服务', R: '首版验收' };

function verify(condition, message) {
  if (!condition) throw new Error(message);
}

export function validate(work, root) {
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

export function renderBoard(work, root, template) {
  const data = JSON.stringify({ updated: work.updated, stages, tasks: validate(work, root) });
  return template.replace('/*TASK_DATA*/', () => data.replaceAll('<', '\\u003c'));
}
