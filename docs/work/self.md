# TANKEI · 开发自测

2026-12-26 · 已通过 13/39 · [工作节点](index.html#tasks) · [判定规则](../quality/README.md)

按端和环境分别记录。B、C 先做可行性与冲突小测，不能代替完整实现后的测试。

[开发任务](development.md) · [开发自测](self.md) · [集成测试](integration.md) · [产品验收](acceptance.md)

| 编号 | 工作号 | 交付或核验内容 | 责任角色 | 环境 | 前置节点及清单项 | 状态与证据 |
|---|---|---|---|---|---|---|
| <a id="self-01"></a>SELF-01 | [A-01](index.html#A-01) | **Web 主题与布局**：明暗对比、键盘、窄屏及大字，参考样式独立复测 | 界面设计 | 离线浏览器 | [P-02](index.html#P-02)、[DEV-01](development.md#dev-01) | [已通过 · v0.1.0.0-alpha001.2.1222](../quality/a-01-theme.md) |
| <a id="self-02"></a>SELF-02 | [A-01](index.html#A-01) | **主控主题与 Alpha 标识**：安装升级、冷启动、主题切换、大字与桌面斜幅，未测真机 | 界面设计 | Android 模拟器 | [P-02](index.html#P-02)、[DEV-01](development.md#dev-01) | [已通过 · v0.1.0.0-alpha001.2.1222](../quality/a-01-theme.md) |
| <a id="self-03"></a>SELF-03 | [A-02](index.html#A-02) | **Web 离线状态与键盘**：7 组 9 个虚构场景；空态、许可过期、缺回执、完成后离线、缺测和迟到响应分别核对 | 界面设计 | 离线浏览器 | [A-01](index.html#A-01)、[DEV-02](development.md#dev-02) | [已通过 · v0.1.0.0-alpha002.1.1222](../quality/a-02-status.md) |
| <a id="self-04"></a>SELF-04 | [A-02](index.html#A-02) | **主控离线状态与切换**：虚构数据核对选择器、旋转、授权与延迟响应，不验证真实断网和接管 | 界面设计 | Android 模拟器 | [A-01](index.html#A-01)、[DEV-02](development.md#dev-02) | [已通过 · v0.1.0.0-alpha002.1.1222](../quality/a-02-status.md) |
| <a id="self-05"></a>SELF-05 | [A-03](index.html#A-03) | **启动保护**：配置缺失、目标非测试库或迁移失败时不开放服务 | 核心服务 | 单元测试 | [A-02](index.html#A-02)、[DEV-03](development.md#dev-03) | [已通过 · v0.1.0.0-alpha003.1.1223](../quality/a-03-core.md) |
| <a id="self-06"></a>SELF-06 | [A-04](index.html#A-04) | **收件契约**：同号重试、换内容、非法输入、写入失败均有可区分结果 | 核心服务 | 单元测试 | [A-03](index.html#A-03)、[DEV-04](development.md#dev-04) | [已通过 · v0.1.0.0-alpha004.1.1223](../quality/a-04-receipt.md) |
| <a id="self-07"></a>SELF-07 | [A-05](index.html#A-05) | **恢复状态机**：注入中断与重复确认，未确认可补取，未知结果不重试动作 | 核心服务 | 单元测试 | [A-04](index.html#A-04)、[DEV-05](development.md#dev-05) | [已通过 · v0.1.0.0-alpha005.1.1223](../quality/a-05-recovery.md) |
| <a id="self-08"></a>SELF-08 | [A-06](index.html#A-06) | **身份和权限反例**：错误来源、跨会话、冻结、撤权与迟到确认均拒绝 | 权限治理 | 单元测试 | [A-04](index.html#A-04)、[DEV-06](development.md#dev-06) | [已通过 · v0.1.0.0-alpha006.1.1223](../quality/a-06-permissions.md) |
| <a id="self-09"></a>SELF-09 | [A-07](index.html#A-07) | **额度边界**：覆盖余额恰好、超额、跨月回执与重复扣账，不触发付费 | 权限治理 | 单元测试 | [A-04](index.html#A-04)、[DEV-07](development.md#dev-07) | [已通过 · v0.1.0.0-alpha007.1.1223](../quality/a-07-budget.md) |
| <a id="self-10"></a>SELF-10 | [A-08](index.html#A-08) | **执行互斥**：重复调度只执行一次；停止后不调用工具，工具可用时不申请手机 | 任务执行 | 单元测试 | [A-05](index.html#A-05)、[A-06](index.html#A-06)、[A-07](index.html#A-07)、[DEV-08](development.md#dev-08) | [已通过 · v0.1.0.0-alpha008.1.1223](../quality/a-08-execution.md) |
| <a id="self-11"></a>SELF-11 | [A-09](index.html#A-09) | **连接器消息映射与侧聊隔离**：合成双会话不转投，缺号不推断，冲突或撤权停止；协议读取不签收，核对原会话回执及并发去重；使用官方 SDK 与模拟服务端区分发送应答和关联回复 | 连接适配 | 模拟输入 | [A-08](index.html#A-08)、[DEV-09](development.md#dev-09) | [已通过 · v0.1.0.0-alpha009.3.1224](../quality/a-09-muse.md) |
| <a id="self-39"></a>SELF-39 | [A-09](index.html#A-09) | **自定义连接器样例接口**：共享连接只受理固定样例，先受理后执行；错号拒绝，重复不重做，撤权不回报。仅验证隔离接口，不代表聊天身份可信 | 连接适配 | 可行性小测 | [A-08](index.html#A-08)、[DEV-09](development.md#dev-09) | [已通过 · v0.1.0.0-alpha009.3.1224](../quality/a-09-custom.md) |
| <a id="self-12"></a>SELF-12 | [A-10](index.html#A-10) | **重连去重**：模拟离线、乱序和确认丢失；不将手动查询标成主动送达 | 连接适配 | 模拟输入 | [A-09](index.html#A-09)、[DEV-10](development.md#dev-10) | [已通过 · v0.1.0.0-alpha011.1.1226](../quality/a-10-muse.md) |
| <a id="self-13"></a>SELF-13 | [A-11](index.html#A-11) | **配对前安全检查**：未确认、过期、重复配对失败；撤销与急停入口可用后才接真机 | 被控端 | 模拟输入 | [A-06](index.html#A-06)、[DEV-11](development.md#dev-11) | 待前置 |
| <a id="self-14"></a>SELF-14 | [A-11](index.html#A-11) | **状态映射**：模拟断流、错设备、过期读数，旧数据不覆盖新状态 | 被控端 | 模拟输入 | [A-06](index.html#A-06)、[DEV-12](development.md#dev-12) | 待前置 |
| <a id="self-15"></a>SELF-15 | [A-12](index.html#A-12) | **许可时间边界**：模拟时钟覆盖 30 秒前后，抢占、重连、急停均不恢复旧许可 | 被控端 | 单元测试 | [A-11](index.html#A-11)、[A-08](index.html#A-08)、[DEV-13](development.md#dev-13) | 待前置 |
| <a id="self-16"></a>SELF-16 | [A-13](index.html#A-13) | **控件校验**：缺失、过期和换页时禁止继续，未收到反馈不重复点击 | 被控端 | 模拟输入 | [A-12](index.html#A-12)、[DEV-14](development.md#dev-14) | 待前置 |
| <a id="self-17"></a>SELF-17 | [B-01](index.html#B-01) | **调度与工具可行性**：两个成员争用同一资源，升级再降级，工具可用时不重复申请手机 | 任务执行 | 可行性小测 | [A-14](index.html#A-14) | 待前置 |
| <a id="self-18"></a>SELF-18 | [B-02](index.html#B-02) | **记忆可行性**：同组虚构样本测试纠错、撤权、跨成员隔离，对比检索方案 | 记忆服务 | 可行性小测 | [A-14](index.html#A-14) | 待前置 |
| <a id="self-19"></a>SELF-19 | [B-03](index.html#B-03) | **三端操作可行性**：同权流程对等，覆盖审批撤回、接管、冻结与移动流量限制 | 界面设计 | 可行性小测 | [A-14](index.html#A-14) | 待前置 |
| <a id="self-20"></a>SELF-20 | [B-04](index.html#B-04) | **监护可行性**：主连接、备用连接分别断开，交叉核实后只告警或有限制动 | 设备监护 | 可行性小测 | [A-14](index.html#A-14) | 待前置 |
| <a id="self-21"></a>SELF-21 | [B-05](index.html#B-05) | **权限与审计可行性**：过期、撤权和重复批准不生效，未决费用保留 | 权限治理 | 可行性小测 | [A-14](index.html#A-14) | 待前置 |
| <a id="self-22"></a>SELF-22 | [B-06](index.html#B-06) | **候选筛选可行性**：替换口味或取消，旧候选失效，无下单动作 | 任务执行 | 可行性小测 | [A-14](index.html#A-14) | 待前置 |
| <a id="self-23"></a>SELF-23 | [B-07](index.html#B-07) | **B 开发前冲突复测**：并发争用、审批中撤权和急停后重连均无重复动作，未解决不进入完整开发 | 集成验证 | 可行性小测 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-17](self.md#self-17)、[SELF-18](self.md#self-18)、[SELF-19](self.md#self-19)、[SELF-20](self.md#self-20)、[SELF-21](self.md#self-21)、[SELF-22](self.md#self-22) | 待前置 |
| <a id="self-24"></a>SELF-24 | [B-07](index.html#B-07) | **调度与工具实现**：交接后责任唯一；能力不足可升级，拒绝时不绕行 | 集成验证 | 单元测试 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[DEV-15](development.md#dev-15) | 待前置 |
| <a id="self-25"></a>SELF-25 | [B-07](index.html#B-07) | **记忆实现**：未确认内容不升级为事实，纠正后旧索引不可用 | 集成验证 | 单元测试 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[DEV-16](development.md#dev-16) | 待前置 |
| <a id="self-26"></a>SELF-26 | [B-07](index.html#B-07) | **三端实现**：空态、拒绝、超时、撤权、退出与重进均可区分，旧缓存不越权 | 集成验证 | 模拟输入 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[DEV-17](development.md#dev-17) | 待前置 |
| <a id="self-27"></a>SELF-27 | [B-07](index.html#B-07) | **监护实现**：异常去重、冷却与有限恢复，监护端不能提交业务 | 集成验证 | 单元测试 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[DEV-18](development.md#dev-18) | 待前置 |
| <a id="self-28"></a>SELF-28 | [B-07](index.html#B-07) | **审批与账本实现**：批准范围变化后重审，过期或重复到账不改写历史 | 集成验证 | 单元测试 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[DEV-19](development.md#dev-19) | 待前置 |
| <a id="self-29"></a>SELF-29 | [B-07](index.html#B-07) | **筛选实现**：改口、来源过期、超时、中止均不沿用旧候选 | 集成验证 | 单元测试 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[DEV-20](development.md#dev-20) | 待前置 |
| <a id="self-30"></a>SELF-30 | [C-01](index.html#C-01) | **草稿可行性**：状态不明、本人回复或接管时停止；仅生成获准草稿 | 消息协作 | 可行性小测 | [B-08](index.html#B-08) | 待前置 |
| <a id="self-31"></a>SELF-31 | [C-02](index.html#C-02) | **学习可行性**：虚构反馈可追溯、可撤回，无进展或预算不足不继续 | 记忆服务 | 可行性小测 | [B-08](index.html#B-08) | 待前置 |
| <a id="self-32"></a>SELF-32 | [C-03](index.html#C-03) | **提醒可行性**：模拟周期交界、静默与重复触发，紧急路径不实拨 | 消息协作 | 可行性小测 | [B-08](index.html#B-08) | 待前置 |
| <a id="self-33"></a>SELF-33 | [C-04](index.html#C-04) | **消费模拟可行性**：限额、改价、退款、重复请求用虚构订单，不接支付 | 权限治理 | 可行性小测 | [B-08](index.html#B-08) | 待前置 |
| <a id="self-34"></a>SELF-34 | [C-05](index.html#C-05) | **C 开发前冲突复测**：本人接管或权限变更时，草稿、学习和通知不沿用旧授权 | 集成验证 | 可行性小测 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-30](self.md#self-30)、[SELF-31](self.md#self-31)、[SELF-32](self.md#self-32)、[SELF-33](self.md#self-33) | 待前置 |
| <a id="self-35"></a>SELF-35 | [C-05](index.html#C-05) | **草稿实现**：切换前台、同名联系人、撤权、迟到消息均不误投 | 集成验证 | 模拟输入 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[DEV-21](development.md#dev-21) | 待前置 |
| <a id="self-36"></a>SELF-36 | [C-05](index.html#C-05) | **学习实现**：纠错、删除、过期和停止条件逐项验证 | 集成验证 | 单元测试 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[DEV-22](development.md#dev-22) | 待前置 |
| <a id="self-37"></a>SELF-37 | [C-05](index.html#C-05) | **报告实现**：模拟跨周期、离线补取与确认，提醒不重发，不实拨 | 集成验证 | 模拟输入 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[DEV-23](development.md#dev-23) | 待前置 |
| <a id="self-38"></a>SELF-38 | [C-05](index.html#C-05) | **订单模拟实现**：模拟重复提交、待核对、部分退款与跨期；真实外部动作数为零 | 集成验证 | 模拟输入 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[DEV-24](development.md#dev-24) | 待前置 |

由 [tasks.json](tasks.json) 生成。工作前置和清单前置均须满足，更新方法见[工具说明](../../scripts/README.md)。
