# TANKEI · 产品验收

2026-12-26 · 已通过 6/14 · [工作节点](index.html#tasks) · [判定规则](../quality/README.md)

第二章原 14 组用例。按关联工作号分批复核联测证据，不按用例首字母排期。用例通过不代表阶段或首发获批。

[开发任务](development.md) · [开发自测](self.md) · [集成测试](integration.md) · [产品验收](acceptance.md)

| 编号 | 工作号 | 交付或核验内容 | 责任角色 | 环境 | 前置节点及清单项 | 状态与证据 |
|---|---|---|---|---|---|---|
| <a id="a01"></a>A01 | [A-08](index.html#A-08) | **接单去重与单次执行**：同号只创建一条任务且工具只执行一次；更改内容返回冲突 | 任务执行 | 用例复核 | [A-05](index.html#A-05)、[A-06](index.html#A-06)、[A-07](index.html#A-07)、[INT-02](integration.md#int-02)、[INT-06](integration.md#int-06) | [已通过 · v0.1.0.0-alpha008.1.1223](../quality/a-08-execution.md) |
| <a id="a02"></a>A02 | [A-05](index.html#A-05) | **重启恢复**：三处中断均可补取，重复回执不导致二次操作。不是 A-02 界面确认 | 核心服务 | 用例复核 | [A-04](index.html#A-04)、[INT-03](integration.md#int-03) | [已通过 · v0.1.0.0-alpha005.1.1223](../quality/a-05-recovery.md) |
| <a id="a03"></a>A03 | [A-06](index.html#A-06) | **身份与会话隔离**：跨会话、伪造来源、过期确认和外部越权请求全部拒绝 | 权限治理 | 用例复核 | [A-04](index.html#A-04)、[INT-04](integration.md#int-04) | [已通过 · v0.1.0.0-alpha006.1.1223](../quality/a-06-permissions.md) |
| <a id="a04"></a>A04 | [A-07](index.html#A-07) | **预算与未决费用**：并发不超支，未知费用不释放，整夜空闲无付费调用 | 权限治理 | 用例复核 | [A-04](index.html#A-04)、[INT-05](integration.md#int-05) | [已通过 · v0.1.0.0-alpha007.1.1223](../quality/a-07-budget.md) |
| <a id="b01"></a>B01 | [A-09](index.html#A-09) | **真实 Muse 会话**：仅虚构任务：按原聊规则核对两个旁聊各自的唯一结果、完成码、查回码与人工查回耗时。未见串聊，不代表私人业务签收或主动提醒 | 连接适配 | 用例复核 | [A-08](index.html#A-08)、[INT-07](integration.md#int-07) | [已通过 · v0.1.0.0-alpha009.3.1224](../quality/a-09-muse.md) |
| <a id="b02"></a>B02 | [A-10](index.html#A-10) | **恢复与主动提醒**：环境变化后不丢失、不串线；手动查询与主动送达须分别通过。开发阶段已通过，长期恢复证据另行补充 | 连接适配 | 用例复核 | [A-09](index.html#A-09)、[INT-08](integration.md#int-08)、[INT-09](integration.md#int-09) | 进行中 |
| <a id="c01"></a>C01 | [A-08](index.html#A-08) | **测试工具优先**：本地地图工具有来源和时间，手机前台申请为零；不代表真实渠道可用 | 任务执行 | 用例复核 | [A-05](index.html#A-05)、[A-06](index.html#A-06)、[A-07](index.html#A-07)、[INT-06](integration.md#int-06) | [已通过 · v0.1.0.0-alpha008.1.1223](../quality/a-08-execution.md) |
| <a id="c02"></a>C02 | [A-14](index.html#A-14) | **双网络真机计算器**：两种网络各两组实际输入，零截图，控件回读与 Muse 原会话回执一致 | 集成验证 | 用例复核 | [A-10](index.html#A-10)、[A-13](index.html#A-13)、[INT-13](integration.md#int-13) | 待前置 |
| <a id="c03"></a>C03 | [A-14](index.html#A-14) | **单前台与接管**：闭环后复验接管生效，旧许可不能恢复且无重复操作 | 集成验证 | 用例复核 | [A-10](index.html#A-10)、[A-13](index.html#A-13)、[INT-11](integration.md#int-11)、[INT-14](integration.md#int-14) | 待前置 |
| <a id="c04"></a>C04 | [A-14](index.html#A-14) | **锁屏与后台恢复**：闭环后复验异常，不能恢复就暂停，在线不等于可操作 | 集成验证 | 用例复核 | [A-10](index.html#A-10)、[A-13](index.html#A-13)、[INT-12](integration.md#int-12)、[INT-15](integration.md#int-15) | 待前置 |
| <a id="d01"></a>D01 | [B-08](index.html#B-08) | **商品候选筛选**：改口后旧方案失效，保底交接不重复执行，回到原会话且不下单 | 集成验证 | 用例复核 | [B-07](index.html#B-07)、[INT-21](integration.md#int-21) | 待前置 |
| <a id="d02"></a>D02 | [B-08](index.html#B-08) | **记忆边界**：完成开发后按成员核验来源、纠错和撤权；推测不作事实 | 集成验证 | 用例复核 | [B-07](index.html#B-07)、[INT-17](integration.md#int-17)、[INT-20](integration.md#int-20) | 待前置 |
| <a id="e01"></a>E01 | [R-01](index.html#R-01) | **恢复与原站保护**：恢复无外部动作，账目一致，原站达到预定标准且可回退 | 质量保障 | 用例复核 | [C-05](index.html#C-05)、[INT-26](integration.md#int-26) | 待前置 |
| <a id="e02"></a>E02 | [C-05](index.html#C-05) | **主力手机状态与通知**：本人接管即停，状态未知不代回，静默期不误扰；仅草稿与模拟告警 | 集成验证 | 用例复核 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[INT-22](integration.md#int-22)、[INT-23](integration.md#int-23)、[INT-25](integration.md#int-25) | 待前置 |

## 阶段与首发

本人整体验收另记，不计入上方用例数。

- A-14 计算器闭环与 A 阶段验收：待前置。先验 C02：拔线、关闭电脑与调试通道，Wi-Fi 与仅移动数据各两组，零截图，从真机控件读回并返回原会话。再复验 C03、C04，汇总 A 阶段证据交本人
- B-08 商品检索与 B 阶段验收：待前置。D01、D02 · 复核检索、改口、中止、交接、原会话回传及记忆边界，交本人整体验收；不下单、不付款
- C-05 C 模块开发与阶段验收：待前置。排除冲突后分项交付草稿、学习、报告、消费模拟，联测接管与撤权，回归 A、B 后交本人整体验收
- R-01 恢复、长稳与影子验证：待前置。E01 · 备份恢复、原站影响、回退、连续运行和影子样本逐项达标，三项安全标准各 100%
- R-02 首个正式版交付审核：待前置。S0 至 S2 清零并回归，S3 登记；整体验收、版本日志、制品和回退均核对后由本人决定

由 [tasks.json](tasks.json) 生成。工作前置和清单前置均须满足，更新方法见[工具说明](../../scripts/README.md)。
