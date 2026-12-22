# A-06 · 来源绑定与会话隔离

2026-12-23 01:33 北京时间 · 权限治理 / Codex Desktop / GPT-5 / 功能 `006`。本机 Windows x64、CPython 3.13.13、PostgreSQL 16.16。使用一次性身份和虚构任务。[权限模块](../features/permissions/README.md)的技术检查通过，[H-01 本人合测](README.md#人工合测)另记。

- `DEV-06` · 代码交付 · `v0.1.0.0-alpha006.1.1223` · 已实现
- `SELF-08` · 单元测试 · `v0.1.0.0-alpha006.1.1223` · 通过
- `INT-04` · 隔离模块联测 · `v0.1.0.0-alpha006.1.1223` · 通过
- `A03` · 用例复核 · `v0.1.0.0-alpha006.1.1223` · 通过

## 复现

按[运行手册](../../services/core/README.md#复现)准备测试环境。在 `services/core/` 依次运行[权限测试](../../tests/test_core_permissions.py)，最后一组重新创建独立数据库和回环服务，不沿用联测结果。

```powershell
.venv/Scripts/python.exe -B -m unittest discover -s ../../tests -p test_core_permissions.py -k PermissionTest -v
.venv/Scripts/python.exe -B -m unittest discover -s ../../tests -p test_core_permissions.py -k PermissionDatabaseTest -v
.venv/Scripts/python.exe -B -m unittest discover -s ../../tests -p test_core_permissions.py -k AcceptanceA03 -v
```

三次分别通过 3、10、1 项，无跳过。联测通过 HTTP 接收、变更任务，权限判断调用内部 Python 接口，按实际事务和库内记录核对；没有对外审批接口。

| 检查 | 操作与预期 | 实测 |
|---|---|---|
| DEV-06 | 将连接、本人配对与一次性确认分开，限制应用权限 | [迁移](../../services/core/tankei_core/permission_schema.py)前无对应表；迁移后应用不能直接读写配对及审批表，不能篡改或删除审计记录 |
| SELF-08 | 输入无有效身份、不可见任务、旧版本或迟到确认；更换对象、数量、金额、动作和期限 | 身份与可见性使用返回行样本；均未获准。仅原样确认文本匹配，明确拒绝或取消不能放行 |
| INT-04 | 同名会话来自不同来源，或同一来源分属两条会话；交错确认和消费 | 错配均拒绝，放行 0 次；各自匹配后各放行 1 次。两次同时确认只有 1 次成功，两次同时消费也仅 1 次成功 |
| INT-04 | 先批准再撤销、冻结再恢复、本人配对失效；变更版本或任务状态 | 旧许可不恢复。运行中、已停止、已完成、结果未知或待核对均不能放行。拒绝后同版不能改为同意 |
| INT-04 | 强制审计写入失败，检查事务是否部分成功 | 返回数据库错误，放行数 0；移除故障后原确认可正常消费一次 |
| A03 | 新库两条会话双向错用，伪造来源，连接身份冒充本人、缺少本人身份，外部商品文字声称获批，超期、变更后沿用旧版、无确认消费 | 9 次均拒绝；9 条审计，不含测试凭据、外部原文或确认全文；审批表为空、放行 0 次 |

**修复与复测。** 最初缺少权限模块和三张表。补齐后，单独调用数据库函数时版本不符仍可写入确认；增加数据库版本、任务状态和待核对校验后，同一反例不再写入。过期文本原本仅在数据库层被拦截，现本地判断也返回 `expired`。以上三组均在修复后复跑通过。

**H-01 技术证据。** `permission_scenario` 实测跨会话、旧版本、冻结均为 `denied`。另一任务先返回 `approved`，撤销其连接后消费同一次确认返回 `denied`，两项任务合计 `released=0`。这里计量的是数据库放行记录，不是设备或外部工具的执行结果。未连接真实账户、设备或付费服务；不代替本人确认、后续真实接入或整体验收。
