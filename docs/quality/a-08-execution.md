# A-08 · 执行单元与本地测试工具

2026-12-23 · 任务执行 / Codex Desktop / GPT-5 · `008` · `v0.1.0.0-alpha008.1.1223`。使用 Windows x64、Python 3.13.13 与项目锁定依赖；只用一次性身份、虚构任务和独立 PostgreSQL 16.16。无真实地图、账户、模型、设备、手机前台或费用。

## 范围与执行边界

- `DEV-08` · 执行协调器与本地地图样例 · 已实现
- `SELF-10` · 单次执行、停止、撤权及未知状态测试 · 通过
- `INT-06` · 接单、执行、权限及隔离库联测 · 通过
- `A01` · 接单去重与单次执行 · 通过
- `C01` · 本地测试工具优先 · 通过

[执行器](../../services/core/tankei_core/execution.py)只接受当前版本 `read_test` 范围。确认消费与执行认领各在一个短数据库事务内：消费一次性权限后，[运行状态转换](../../services/core/tankei_core/recovery.py)通过任务行锁把 `accepted` 改成 `running` 并写入 `started` 事件。并发请求只有一个能取得执行权；工具调用不在数据库事务中运行。停止或撤权在调用前生效时不得调用工具。执行后如停止或写回失败，不能重试工具；结果不明时记为 `unknown` / `reconciliation`，持久化暂时不可用则重启恢复将 `running` 改成 `unknown`。

目前只有 `LocalMapTool`，查找固定虚构样例，不访问任何地图服务。结果保留 `local-fixture://map-samples/v1` 来源、UTC 观察时间、工具调用数与手机请求数；预算调用数应为零。没有远端工具选择、手机申请、真实执行或费用接入。

## 复现

在 `services/core/` 使用项目独立环境：

```powershell
F:\Yuno-Develop\TANKEI\services\core\.venv\Scripts\python.exe -B -m unittest discover -s ..\..\tests -p test_core_execution.py -v
F:\Yuno-Develop\TANKEI\services\core\.venv\Scripts\python.exe -B -m unittest discover -s ..\..\tests -p "test_core_*.py" -v
```

第一条覆盖同号接单重放、改内容冲突、并发单次执行、本地样例、停止和撤权拦截、工具结果超时及结果事件写失败。第二条回归 A-03 至 A-08 的 Core 测试。联测只在夹具创建的新 PostgreSQL 目录运行；不设置现有数据库或生产连接。

## 当前验证状态

首次红灯确认 A-08 执行模块缺失。随后完成两次 A-08 专项运行及一次完整 Core 回归。专项 7 项通过；Core 共 53 项通过、无失败或跳过。覆盖同号重放仍为同一回执、同号改内容返回冲突、两个并发调度仅一个调用本地工具、停止及撤权拦截、超时与结果写失败转未知且不重放，以及地图来源、UTC 时间、零手机请求。

- `DEV-08` · 代码交付 · `v0.1.0.0-alpha008.1.1223` · 已实现
- `SELF-10` · 单元测试 · `v0.1.0.0-alpha008.1.1223` · 通过
- `INT-06` · 隔离模块联测 · `v0.1.0.0-alpha008.1.1223` · 通过
- `A01` · 用例复核 · `v0.1.0.0-alpha008.1.1223` · 通过
- `C01` · 用例复核 · `v0.1.0.0-alpha008.1.1223` · 通过

H-01 人工反馈另行登记：A-06 权限与 A-07 预算均由本人确认通过。该分块确认和以上隔离测试均不表示 A 阶段整体验收或发布批准。

## 待核与限制

授权消费先于任务执行认领，二者不在同一数据库事务。若停止恰好发生在这两个事务之间，任务不会执行，但本次一次性许可已消费；这是 fail-closed 行为，需记录为可用性限制。工具执行期间收到停止时不能声称撤销已发动作；A-08 当前工具纯本地、只读且无副作用。结果写入失败保持待核对，不盲目重试。该实现不证明后续真实服务、Muse、N8P 或手机执行安全。

## 工程进度同步

2026-12-23 10:22 北京时间 · 工程维护 / Codex Desktop / GPT-5。提交 `e450e27` 已推送至 `codex/a-03-core`。开发站 `/progress/` 由清单 `999da7f686a1f16e4f01950e5c1eaad59dfb192f8c950245c622f40feaf2abb6` 更新为 `8f801e49e35ee355592875cc6d1298343fbbd06f11dea33f1c39cab90fadd397`；旧包 SHA-256 `b5e0a3dd8a53914f94557022cb84574c10f4d7601fc3f16b2e01ab5f2719700b`，新页 SHA-256 `b764100f34871e4cee245f040d0a9a30050b0340390c9186d8ffc05caa518643`，新包 SHA-256 `4b3cada3eda8e86723e9ee45207d91cea4718cdfc0a61703c9982c5aa0b389be`。隔离预览、HTTPS 字节回读及 Chrome 159 候选和公网各 90 组检查通过。仅切换进度页，未部署 Core 或客户端。
