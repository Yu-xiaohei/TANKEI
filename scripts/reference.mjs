// The original checklists are optional local references, not redistribution inputs.
const guide = 'docs/development/quickstart.md';
const governance = 'CONTRIBUTING.md';
const feature = 'docs/features/task-receipt/README.md';
const map = 'docs/architecture/map.md';
const scope = 'docs/development/scope.md';
const quality = 'docs/quality/README.md';
const security = 'SECURITY.md';
const tasks = 'docs/work/tasks.json';
const core = 'services/core/README.md';
const api = 'contracts/README.md';
const start = {
  START: ['README.md', 'docs/README.md', map, scope, map, guide],
  OSS: [governance, governance, governance, 'CODE_OF_CONDUCT.md', security, governance, governance],
  PLAN: Array(7).fill(scope),
  FEAT: [feature],
  ARCH: Array(5).fill(map),
  MOD: ['scripts/README.md', 'scripts/README.md', 'scripts/README.md'],
  DEV: Array(5).fill(guide),
  SEC: [security, security],
  WORK: [tasks, feature, null, governance, governance, governance],
  QA: [quality],
  DOC: ['docs/README.md', 'docs/README.md']
};
const special = {
  'OSS-01':'仓库公开，未授权开源',
  'OSS-02':'限当前物料，复用前复核',
  'OSS-07':'角色分工已列，托管权限另行指定',
  'DEV-04':'离线合成样例，不提供产品演示入口',
  'FEAT-01':'本地任务链与未接入范围',
  'SEC-02':'权限设计，非上线授权',
  'WORK-01':'任务清单'
};
// An existing draft is a useful entry point, not a claim that its next milestone passed.
const related = {
  'API-01': [api, '本地接口及责任方'],
  'API-02': [api, '传输与请求响应'],
  'API-03': [api, '错误类别及恢复'],
  'API-04': [api, '隔离身份与校验顺序'],
  'API-05': [api, '字段与边界'],
  'API-06': [api, '兼容与变更'],
  'SRV-01': [core, '本地运行入口'],
  'SRV-02': [core, '就绪检查链'],
  'SRV-03': [core, '结构版本与事务'],
  'SRV-05': [core, '连接与事务超时'],
  'SRV-06': [core, '本地不可用响应'],
  'DATA-01': [core, '测试库结构'],
  'DATA-02': [core, '迁移字段'],
  'DATA-03': [core, '主键与核对路径'],
  'DATA-04': [core, '临时实例生命周期'],
  'DATA-05': [core, '升级和回退'],
  'DATA-06': [core, '独立实例与重建'],
  'WORK-01': [governance, '认领规则'],
  'ARCH-06': ['docs/decisions/0001-local-first.md', '首份架构决策'],
  'UX-03': ['docs/design/README.md', '现行色表与设计语义'],
  'UX-04': ['docs/plans/2026-12-22-design-baseline.md', '首个只读组件计划'],
  'UX-05': ['docs/design/README.md', '七组状态样例'],
  'DOC-03': ['docs/quality/preparation.md', '准备期复核记录'],
  'DOC-04': ['scripts/README.md', '现有检查范围']
};
const next = {
  START:'入口或版本变化', OSS:'对外协作或分发前', PLAN:'范围、成本或验证条件变化',
  FEAT:'每个功能开始时', ARCH:'跨模块改动前', MOD:'各模块创建时', DEV:'引入新工具链前',
  SEC:'敏感操作接入前', WORK:'认领、移交或评审时', QA:'每项变更与回归时', DOC:'索引或事实变化',
  UX:'A-01 起按组件补齐', WEB:'主控网页实现前', APP:'移动端工程创建前',
  DEVICE:'A-11 配对及真机测试前', SRV:'引入工作进程、计划作业或外部适配器时', API:'引入相应通信方式时',
  DATA:'引入跨端写入、导入导出或缓存时', AGENT:'A-08 执行能力接入前', MODEL:'接入模型前',
  MEM:'B-02 记忆小测前', EVAL:'首次能力测试前', GPU:'不在首版范围，按需重审',
  SHIP:'首个测试包构建前', OPS:'首次部署或演练前', HELP:'交付测试人员前'
};

export function reference(source) {
  const rows = [...source.matchAll(/^\| (([A-Z]+)-(\d+)) \| (起步|变更|发布|按需) \| \*\*(.+?)\*\* \|/gm)];
  const ids = new Set(rows.map(m => m[1]));
  const counts = Object.fromEntries(['起步','变更','发布','按需'].map(
    kind => [kind, rows.filter(m => m[4] === kind).length]));
  if (ids.size !== 223 || rows.length !== ids.size || Object.values(counts).join() !== '44,124,20,35') {
    throw new Error('参考清单结构改变，请重新核对分组，不自动沿用旧映射');
  }
  const lines = [
    '# 研发资料对照表', '',
    '由 `node scripts/prepare.mjs --write` 生成，仅本地使用。参照[原始清单](../../outputs/open-source-docs/README.md)与[模板](../../outputs/open-source-docs/templates.md)。',
    '', '44 项起步、124 项变更、20 项发布、35 项按需。下表表示资料入口或后续触发条件，不代表功能实现、授权或测试通过。',
    '', '| 编号 | 何时 | 主题 | 本期处理或后续触发点 |', '|---|---|---|---|'
  ];
  for (const [, id, group, n, timing, name] of rows) {
    const path = start[group]?.[Number(n) - 1];
    if (!next[group] || (timing === '起步' && !path)) throw new Error(`参考项缺少映射 ${id}`);
    const extra = related[id];
    const entry = timing === '起步'
      ? `[${special[id] || '工程入口'}](../../${path})`
      : extra?.[0] === core || extra?.[0] === api ? '本地 Core；真实接入时复核' : `待办 · ${next[group]}`;
    const link = extra ? ` · [${extra[1]}](../../${extra[0]})` : '';
    lines.push(`| ${id} | ${timing} | ${name} | ${entry}${link} |`);
  }
  return lines.join('\n') + '\n';
}
