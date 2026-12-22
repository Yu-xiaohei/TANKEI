import assert from 'node:assert/strict';
import test from 'node:test';
import fixture from '../contracts/submit.json' with { type: 'json' };

// Executable examples only. This is neither the HTTP handler nor an authenticator.
function rehearsal() {
  const threads = new Map([['demo-a', ['thread-1', 'thread-2']], ['demo-b', ['thread-3']]]);
  const receipts = new Map();
  return ({ caller, body, frozen = false }) => {
    if (frozen || !threads.has(caller)) return [403, 'denied'];
    if (!body || Object.keys(body).length !== fixture.required.length ||
        fixture.required.some(k => !Object.hasOwn(body, k) || typeof body[k] !== 'string' || !body[k].trim())) {
      return [400, 'invalid'];
    }
    if (!threads.get(caller).includes(body.thread_ref)) return [403, 'denied'];
    const key = JSON.stringify([caller, body.request_id]);
    const content = JSON.stringify(fixture.required.map(k => body[k]));
    const old = receipts.get(key);
    if (old) return old.content === content ? [200, old.id, 1] : [409, 'conflict'];
    const id = `task-${receipts.size + 1}`;
    receipts.set(key, { id, content });
    return [201, id, 1];
  };
}

test('离线契约：按原顺序验证重复、冲突、隔离和冻结', () => {
  assert.deepEqual(fixture.required, ['request_id', 'thread_ref', 'goal']);
  assert.equal(fixture.operation, 'POST /v1/tasks');
  assert.ok(fixture.cases.length >= 10);
  const submit = rehearsal();
  for (const scenario of fixture.cases) {
    assert.deepEqual(submit(scenario), scenario.expect, scenario.name);
  }
  assert.deepEqual(submit(fixture.cases[0]), [200, 'task-1', 1]);
});

test('离线契约：字段缺失、类型错误和未授权请求不能占用编号', () => {
  const submit = rehearsal();
  const { caller, body } = fixture.cases[0];
  for (const field of fixture.required) {
    const incomplete = { ...body };
    delete incomplete[field];
    for (const value of [incomplete, { ...body, [field]: 123 }, { ...body, [field]: '\n' }]) {
      assert.deepEqual(submit({ caller, body: value }), [400, 'invalid']);
    }
  }
  assert.deepEqual(submit({ caller, body, frozen: true }), [403, 'denied']);
  assert.deepEqual(submit({ caller, body }), [201, 'task-1', 1]);
});
