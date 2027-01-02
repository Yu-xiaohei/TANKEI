# TANKEI · 开发任务

2026-12-31 · 已实现 10/24 · [工作节点](index.html#tasks) · [判定规则](../quality/README.md)

统计实际交付的功能块，不含资料准备、可行性小测或整体验收。已实现仍可等待本人确认。

[开发任务](development.md) · [开发自测](self.md) · [集成测试](integration.md) · [产品验收](acceptance.md)

| 编号 | 工作号 | 交付或核验内容 | 责任角色 | 环境 | 前置节点及清单项 | 状态与证据 |
|---|---|---|---|---|---|---|
| <a id="dev-01"></a>DEV-01 | [A-01](index.html#A-01) | **主控与 Web 共用设计基线**：交付明暗变量、字号间距、独立 Alpha 标识和柔雾参考，不定稿界面 | 界面设计 | 代码交付 | [P-02](index.html#P-02) | [已实现 · v0.1.0.0-alpha001.2.1222](../quality/a-01-theme.md) |
| <a id="dev-02"></a>DEV-02 | [A-02](index.html#A-02) | **两端只读设备摘要**：显示连接、许可、任务结果及采样时间；只接离线样例，不发控制指令 | 界面设计 | 代码交付 | [A-01](index.html#A-01) | [已实现 · v0.1.0.0-alpha002.1.1222](../quality/a-02-status.md) |
| <a id="dev-03"></a>DEV-03 | [A-03](index.html#A-03) | **核心启动与隔离库迁移**：固定运行环境，交付启动校验、建表、升级、回退与重建入口 | 核心服务 | 代码交付 | [A-02](index.html#A-02) | [已实现 · v0.1.0.0-alpha003.1.1223](../quality/a-03-core.md) |
| <a id="dev-04"></a>DEV-04 | [A-04](index.html#A-04) | **任务受理与幂等写入**：同来源请求号去重，任务与首事件原子提交，冲突返回明确错误 | 核心服务 | 代码交付 | [A-03](index.html#A-03) | [已实现 · v0.1.0.0-alpha004.1.1223](../quality/a-04-receipt.md) |
| <a id="dev-05"></a>DEV-05 | [A-05](index.html#A-05) | **事件持久化与回执补取**：保存交付事件、确认与重启检查点，未知结果只核对不重放 | 核心服务 | 代码交付 | [A-04](index.html#A-04) | [已实现 · v0.1.0.0-alpha005.1.1223](../quality/a-05-recovery.md) |
| <a id="dev-06"></a>DEV-06 | [A-06](index.html#A-06) | **会话绑定与权限校验**：按可信身份限制会话，撤销、冻结和旧版本阻断后续动作 | 权限治理 | 代码交付 | [A-04](index.html#A-04) | [已实现 · v0.1.0.0-alpha006.1.1223](../quality/a-06-permissions.md) |
| <a id="dev-07"></a>DEV-07 | [A-07](index.html#A-07) | **费用预留、结算与对账**：并发锁定可用额度，保留未决支出，重复账单只结算一次 | 权限治理 | 代码交付 | [A-04](index.html#A-04) | [已实现 · v0.1.0.0-alpha007.1.1223](../quality/a-07-budget.md) |
| <a id="dev-08"></a>DEV-08 | [A-08](index.html#A-08) | **执行单元与工具路由**：绑定单一负责人，先查工具和授权；可停止，保留来源、时间和调用次数 | 任务执行 | 代码交付 | [A-05](index.html#A-05)、[A-06](index.html#A-06)、[A-07](index.html#A-07) | [已实现 · v0.1.0.0-alpha008.1.1223](../quality/a-08-execution.md) |
| <a id="dev-09"></a>DEV-09 | [A-09](index.html#A-09) | **Muse 本地连接器与侧聊只读检查**：按原配对提交、只读取件、核对已存回执；保留手动取件，侧聊观察不触发任务或回执 | 连接适配 | 代码交付 | [A-08](index.html#A-08) | [已实现 · v0.1.0.0-alpha009.3.1224](../quality/a-09-muse.md) |
| <a id="dev-10"></a>DEV-10 | [A-10](index.html#A-10) | **重连、补取与主动提醒**：分离手动查询与主动投递，按事件去重，保留未确认事件 | 连接适配 | 代码交付 | [A-09](index.html#A-09) | [已实现 · v0.1.0.0-alpha011.1.1226](../quality/a-10-muse.md) |
| <a id="dev-11"></a>DEV-11 | [A-11](index.html#A-11) | **最小可信配对入口**：隔离库已验证换钥和丢失运行密钥后的恢复。旧会话失效，仍须重新验证本人。服务器权限复测和合成材料加密交付通过。本人选择 A · 服务器本机保护为主线，宿主介质未加密风险已由本人知情接受，免费独立密钥服务仅作备选；整机与独立后台恢复待验证 | 被控端 | 代码交付 | [A-06](index.html#A-06) | 进行中 |
| <a id="dev-12"></a>DEV-12 | [A-11](index.html#A-11) | **设备上报与只读摘要接入**：本机演练已验证加密连接、跨实例代次与获准读数，主控与 Web 映射已自测。待前置通过后接入设备采集和两端实际摘要 | 被控端 | 代码交付 | [A-06](index.html#A-06)、[SELF-13](self.md#self-13) | 待前置 |
| <a id="dev-13"></a>DEV-13 | [A-12](index.html#A-12) | **前台独占与本机接管**：执行许可限时 30 秒，断线、接管或撤销立即停，重连先对账 | 被控端 | 代码交付 | [A-11](index.html#A-11)、[A-08](index.html#A-08) | 待前置 |
| <a id="dev-14"></a>DEV-14 | [A-13](index.html#A-13) | **可中止的单步执行与回读**：核实目标控件后执行一步，保存实际反馈，无法确认则暂停 | 被控端 | 代码交付 | [A-12](index.html#A-12) | 待前置 |
| <a id="dev-15"></a>DEV-15 | [B-07](index.html#B-07) | **多成员调度与共享工具**：接入任务交接、模型升降级和受权技能复用，统一协调工具与手机占用 | 任务执行 | 代码交付 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-23](self.md#self-23) | 待前置 |
| <a id="dev-16"></a>DEV-16 | [B-07](index.html#B-07) | **共享记忆与纠错**：按权限检索来源，撤回和更正同步影响索引与关联记录 | 记忆服务 | 代码交付 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-23](self.md#self-23) | 待前置 |
| <a id="dev-17"></a>DEV-17 | [B-07](index.html#B-07) | **主控、被控与 Web 管理**：接入任务、审批、暂停、账单、设备与流量管理；被控端提供本地保护 | 界面设计 | 代码交付 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-23](self.md#self-23) | 待前置 |
| <a id="dev-18"></a>DEV-18 | [B-07](index.html#B-07) | **独立监护与故障恢复**：实现碳哨交叉判断、告警、限定制动与重连，不授予业务执行权 | 设备监护 | 代码交付 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-23](self.md#self-23) | 待前置 |
| <a id="dev-19"></a>DEV-19 | [B-07](index.html#B-07) | **审批、额度与审计**：实现审批去重、临时权限到期、冻结、账本追溯与记录清理 | 权限治理 | 代码交付 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-23](self.md#self-23) | 待前置 |
| <a id="dev-20"></a>DEV-20 | [B-07](index.html#B-07) | **候选检索与重选**：按条件筛选，保存来源与时间，改口作废旧方案，不提供订单入口 | 任务执行 | 代码交付 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-23](self.md#self-23) | 待前置 |
| <a id="dev-21"></a>DEV-21 | [C-05](index.html#C-05) | **主力手机状态与代回草稿**：联合本人接管、设备状态与联系人权限，最多生成草稿，无发送入口 | 消息协作 | 代码交付 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-34](self.md#self-34) | 待前置 |
| <a id="dev-22"></a>DEV-22 | [C-05](index.html#C-05) | **反馈学习与长期关注**：保存可纠正、删除的偏好依据，限制预算、期限与无进展重试 | 记忆服务 | 代码交付 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-34](self.md#self-34) | 待前置 |
| <a id="dev-23"></a>DEV-23 | [C-05](index.html#C-05) | **周期报告与提醒合并**：生成晨报、周报和月报，按静默、时效及确认状态调度，紧急通道只模拟 | 消息协作 | 代码交付 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-34](self.md#self-34) | 待前置 |
| <a id="dev-24"></a>DEV-24 | [C-05](index.html#C-05) | **模拟订单与权限拦截**：实现限额、改价重审、重复拦截与退款对账，无真实下单或支付通道 | 权限治理 | 代码交付 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-34](self.md#self-34) | 待前置 |

由 [tasks.json](tasks.json) 生成。工作前置和清单前置均须满足，更新方法见[工具说明](../../scripts/README.md)。
