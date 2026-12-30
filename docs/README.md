# 文档导航

`DOC-INDEX` · A 阶段 · 2026-12-26 · 项目开发 Agent / Codex Desktop / GPT-5 / A-04 至 A-10。项目所有者定范围与验收，维护人随任务记录。当前无应用发布版本。

| 读者 / 工作 | 从这里开始 | 依据和交付 |
|---|---|---|
| 本人查看进度 | [本地进度页](work/index.html) · [开发站进度](https://dev.tankei.yunobase.com/progress/) | [任务记录](work/tasks.json)是进度源；每个进度节点核对 Git 与开发站，公开页不展示证据正文及阻塞详情。[版本日志](版本日志.md)只记实际编号与交付 |
| 开发与验证 | [开发任务](work/development.md) · [开发自测](work/self.md) · [集成测试](work/integration.md) · [产品验收](work/acceptance.md) | [判定规则](quality/README.md)区分模拟、真实接入、用例复核和本人整体验收。工作号 `A-02` 与用例 `A02` 不同 |
| 新协作者 | [快速开始](development/quickstart.md) | [贡献与交接](../CONTRIBUTING.md)、[行为准则](../CODE_OF_CONDUCT.md)、[安全报告](../SECURITY.md) |
| 判断某项能力何时做 | [范围、资源与风险](development/scope.md) | [工程地图及术语](architecture/map.md)、[本地验证次序](decisions/0001-local-first.md)、[Muse 云端接入](decisions/0002-muse-cloud.md)、[Poppy 验证与试点条件](quality/a-09-poppy.md) |
| 设计 / 客户端 | [设计语义和状态样例](design/README.md) · [跨端主题功能卡](features/theme/README.md) | [首块实施计划](plans/2026-12-22-design-baseline.md) · [A-01 验收记录](quality/a-01-theme.md) |
| 设备状态 | [只读摘要功能卡](features/device-status/README.md) · [Web 体验页](../apps/web/alpha/status.html) | [A-02 离线自测与文字提示确认](quality/a-02-status.md) · [A-11 配对与上报计划](plans/2026-12-23-n8p-pairing.md) · [密钥托管与恢复](plans/2026-12-30-owner-custody.md) · [申请记录与验证](quality/a-11-pairing.md) · [真机复验条件](work/integration.md#int-10) |
| 品牌与动效 | [TK 母版与各端素材](../assets/brand/README.md) | [自动明暗标](../assets/brand/03-web/tankei-web-auto-theme.svg)、[动效 V2](../assets/brand/06-motion-v2/tankei-motion-v2-preview.html) |
| 连接器 / 核心服务 | [核心工程与隔离测试库](features/core/README.md) · [任务接收](features/task-receipt/README.md) | [A-03 实施计划](plans/2026-12-23-core.md) · [实测](quality/a-03-core.md) · [运行手册](../services/core/README.md) · [接口与数据样例](../contracts/README.md) |
| 任务链 | [A-04 至 A-10 实施顺序](plans/2026-12-23-task-chain.md) · [权限](features/permissions/README.md) · [预算](features/budget/README.md) | [受理](quality/a-04-receipt.md) · [重启](quality/a-05-recovery.md) · [会话隔离](quality/a-06-permissions.md) · [预算占用](quality/a-07-budget.md) · [本地执行](quality/a-08-execution.md) · [原会话取回](quality/a-09-muse.md) · [恢复与提醒](quality/a-10-muse.md) |
| 本人集中体验 | [H-01 离线回放](../apps/web/alpha/h01.html) · [对照单](quality/h-01.md) | [合测安排](quality/README.md#人工合测) · [界面参考](design/h01.md)。一次反馈，分项确认 |
| 测试 / 发布 | [验证与放行](quality/README.md) | [准备期证据](quality/preparation.md)、[长期测试登记](agent-files.md) |
| 维护进度与检查工具 | [工具说明](../scripts/README.md) | [生成逻辑](../scripts/work.mjs)、[工作流测试](../tests/test_work_index.test.mjs) |

## 以哪份为准

| 核对的事实 | 修改或核对入口 | 不能据此推断 |
|---|---|---|
| 产品需求与授权 | 本人最新明确确认及对应章节；保留提议、示例、待实测等标记 | 架构建议、历史初稿和任务安排不构成执行许可 |
| 进度与阻塞 | 编辑 [tasks.json](work/tasks.json)，由[工程命令](../scripts/README.md)生成四份清单和进度页，按[节点同步 Git 和开发站](../CONTRIBUTING.md#进度与-git-同步) | 页面标记不能代替证据正文或本人验收；Git 推送后还须完成公网回读 |
| 界面和品牌 | [设计基线](design/README.md)、[共享色表](design/palette.css)及[标志母版](../assets/brand/00-master/TANKEI-original.svg) | 已换色的本地工具不代表正式客户端已实现 |
| 接口和行为 | [契约草案](../contracts/README.md)、样例及对应测试；实现后另核实际版本 | 离线用例不能证明服务已部署或真机可用 |
| 版本与放行 | [版本日志](版本日志.md)、构建制品、对应环境的核验记录与本人批准 | 测试编号、文档日期和计划版号不等于发布版本 |

冲突时先暂停受影响的动作，由维护人核对原始证据；产品范围或授权仍不明确时由本人裁定。决策记录说明方案的理由与代价。一个功能从规格链接到权限、接口、测试与版本，不在多处复制参数。

新增或变更页注明编号、适用阶段、负责人、状态、核对日期和依据；更新相邻入口，过期内容保留指向替代页。完整工作区另有 `docs/local-index.md`，连接私有定稿、运行环境、归档和两份参考文档。参考清单是写作检查表，不是 223 项产品需求；示例编号不进入项目版本表。

本次准备文档（未另标作者者同此页）按 `TANKEI-PREP-01` 维护，核验见准备期证据。复查触发：开工、改变跨端约定、发布及交接。
