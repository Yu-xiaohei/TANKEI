import test from 'node:test';
import assert from 'node:assert/strict';
import { checkMarkdown } from '../scripts/markdown.mjs';

const check = files => checkMarkdown(new Map(Object.entries(files)), path => Object.hasOwn(files, path));

test('文档：本页、跨页、编码后的锚点和重名标题均按实际目标校验', () => {
  assert.deepEqual(check({
    'docs/a.md': '[本页](#标题-1)\r\n[跨页](../b.md#83-agent-%E6%9D%83%E9%99%90)\r\n## 标题\r\n## 标题',
    'b.md': '## 8.3 Agent 权限 ##'
  }), {total:1, anchors:2, tables:0});
  assert.throws(() => check({'a.md':'[本页](#错)'}), /a\.md:1.*#错/);
  assert.throws(() => check({'a.md':'[跨页](b.md#错)', 'b.md':'# 对'}), /a\.md:1.*b\.md#错/);
});

test('文档：表头、对齐行与数据行同宽，转义管道不分列', () => {
  const header = '| 名称 | 内容 |\r\n| :--- | ---: |\r\n';
  assert.equal(check({'a.md':header + '| A\\|B | C |'}).tables, 1);
  assert.throws(() => check({'a.md':header + '| A |'}), /a\.md:3.*2 列.*1 列/);
  assert.throws(() => check({'a.md':'A | B\n---|---|---'}), /a\.md:2.*2 列.*3 列/);
});

test('文档：清单行可跨文件引用，不接受重复或拼错的锚点', () => {
  const linked = {'a.md':'[对照](b.md#int-01)', 'b.md':'| <a id="int-01"></a>INT-01 |'};
  assert.equal(check(linked).anchors,1);
  assert.throws(() => check({...linked,'b.md':linked['b.md'].repeat(2)}), /重复锚点/);
  assert.throws(() => check({...linked,'a.md':'[对照](b.md#int-02)'}), /锚点不存在/);
});

test('文档：不同长度的代码围栏不产生链接、标题或表格', () => {
  const example = ['````md','```','[示例](missing.md)','````','  ~~~','# 标题','| 列 |','|---|','| 多 | 列 |','  ~~~'].join('\r\n');
  assert.deepEqual(check({'a.md':example}), {total:0, anchors:0, tables:0});
  assert.throws(() => check({'a.md':example + '\n[正文](#标题)'}), /标题锚点不存在/);
});

test('文档：归档仅核文件，非工程 Markdown 不校验锚点，不能越出工程目录', () => {
  const files = {
    'docs/archive/old.md':'[旧标题](../../a.md#旧)\n| 列 |\n|---|\n| 多 | 列 |',
    'a.md':'[归档](docs/archive/old.md#旧) [网页](a.html#旧) [外链](https://example.org/#旧)',
    'a.html':''
  };
  assert.deepEqual(check(files), {total:3, anchors:0, tables:0});
  assert.throws(() => check({'docs/archive/old.md':'[无文件](missing.md)'}), /missing\.md/);
  assert.throws(() => checkMarkdown(new Map([['a.md','[越界](../b.md)']]), () => true), /b\.md/);
});
