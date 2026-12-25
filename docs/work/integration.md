# TANKEI · 集成测试

2026-12-25 · 已通过 6/35 · [工作节点](index.html#tasks) · [判定规则](../quality/README.md)

接通相邻模块后按指定环境实测。隔离服务可以使用虚构输入；需要真机或真实服务的项目不能拿模拟结果替代。

[开发任务](development.md) · [开发自测](self.md) · [集成测试](integration.md) · [产品验收](acceptance.md)

| 编号 | 工作号 | 交付或核验内容 | 责任角色 | 环境 | 前置节点及清单项 | 状态与证据 |
|---|---|---|---|---|---|---|
| <a id="int-01"></a>INT-01 | [A-03](index.html#A-03) | **核心与隔离 PostgreSQL**：实际空库迁移、失败回退、重建和最小权限核对，不连接生产库 | 核心服务 | 隔离数据库 | [A-02](index.html#A-02)、[SELF-05](self.md#self-05) | [已通过 · v0.1.0.0-alpha003.1.1223](../quality/a-03-core.md) |
| <a id="int-02"></a>INT-02 | [A-04](index.html#A-04) | **并发收件与事务**：同时提交同号，核对唯一任务和首事件；改内容冲突，失败整体回滚 | 核心服务 | 隔离数据库 | [A-03](index.html#A-03)、[SELF-06](self.md#self-06)、[INT-01](integration.md#int-01) | [已通过 · v0.1.0.0-alpha004.1.1223](../quality/a-04-receipt.md) |
| <a id="int-03"></a>INT-03 | [A-05](index.html#A-05) | **进程重启与事件补取**：接单后、结果保存后、回执前三次独立中断，逐次重启核对事件、动作和回执 | 核心服务 | 隔离数据库 | [A-04](index.html#A-04)、[SELF-07](self.md#self-07)、[INT-02](integration.md#int-02) | [已通过 · v0.1.0.0-alpha005.1.1223](../quality/a-05-recovery.md) |
| <a id="int-04"></a>INT-04 | [A-06](index.html#A-06) | **认证入口与会话隔离**：两个会话交错操作，核对撤权、冻结与旧确认被拒后的实际调用数 | 权限治理 | 隔离模块联测 | [A-04](index.html#A-04)、[SELF-08](self.md#self-08)、[INT-02](integration.md#int-02) | [已通过 · v0.1.0.0-alpha006.1.1223](../quality/a-06-permissions.md) |
| <a id="int-05"></a>INT-05 | [A-07](index.html#A-07) | **争用余额与延迟结算**：真实隔离账本并发预留，使用模拟计费回执，核对未决费用、空闲调用与跨期余额 | 权限治理 | 隔离数据库 | [A-04](index.html#A-04)、[SELF-09](self.md#self-09)、[INT-02](integration.md#int-02) | [已通过 · v0.1.0.0-alpha007.1.1223](../quality/a-07-budget.md) |
| <a id="int-06"></a>INT-06 | [A-08](index.html#A-08) | **接单、调度与本地测试工具**：核对重复提交到工具执行只有一次；测试地图返回来源与时间，手机申请为零，仅验证测试工具 | 任务执行 | 隔离模块联测 | [A-05](index.html#A-05)、[A-06](index.html#A-06)、[A-07](index.html#A-07)、[SELF-10](self.md#self-10)、[INT-03](integration.md#int-03)、[INT-04](integration.md#int-04)、[INT-05](integration.md#int-05) | [已通过 · v0.1.0.0-alpha008.1.1223](../quality/a-08-execution.md) |
| <a id="int-07"></a>INT-07 | [A-09](index.html#A-09) | **Muse 双会话提交与查询**：两个已获准的测试会话分别取回自己的虚构任务结果，核对原聊展示和实际延迟；订阅事件不算收件。Muse 逐笔费用单独记录 | 连接适配 | 真实服务 | [A-08](index.html#A-08)、[SELF-11](self.md#self-11)、[INT-06](integration.md#int-06) | 受阻 |
| <a id="int-08"></a>INT-08 | [A-10](index.html#A-10) | **断线后手动取回**：离线、重连、环境切换后手动拉取，丢失确认或重复拉取不二次派单 | 连接适配 | 真实服务 | [A-09](index.html#A-09)、[SELF-12](self.md#self-12)、[INT-07](integration.md#int-07) | 待前置 |
| <a id="int-09"></a>INT-09 | [A-10](index.html#A-10) | **Muse 主动提醒**：无人发起查询时核对原会话实际收到提醒，不能主动送达则受阻 | 连接适配 | 真实服务 | [A-09](index.html#A-09)、[SELF-12](self.md#self-12)、[INT-07](integration.md#int-07) | 待前置 |
| <a id="int-10"></a>INT-10 | [A-11](index.html#A-11) | **N8P 真实上报与 A-02 摘要复验**：本人确认配对后对照真机、服务和两端读数；实际断网、恢复、撤销，旧状态不冒充在线 | 被控端 | 真机 | [A-06](index.html#A-06)、[SELF-03](self.md#self-03)、[SELF-04](self.md#self-04)、[SELF-14](self.md#self-14)、[INT-04](integration.md#int-04) | 待前置 |
| <a id="int-11"></a>INT-11 | [A-12](index.html#A-12) | **前台独占与接管预检**：真机验证 30 秒许可、两任务争用、急停和重连，禁止复用旧指令；不代替闭环复验 | 被控端 | 真机 | [A-11](index.html#A-11)、[A-08](index.html#A-08)、[SELF-15](self.md#self-15)、[INT-10](integration.md#int-10)、[INT-06](integration.md#int-06) | 待前置 |
| <a id="int-12"></a>INT-12 | [A-13](index.html#A-13) | **单步执行与恢复预检**：核对真机控件反馈，锁屏、切网、后台回收和空控件下无法确认即停 | 被控端 | 真机 | [A-12](index.html#A-12)、[SELF-16](self.md#self-16)、[INT-11](integration.md#int-11) | 待前置 |
| <a id="int-13"></a>INT-13 | [A-14](index.html#A-14) | **Muse 到 N8P 双网络闭环**：拔线、关电脑与调试通道。Wi-Fi 和仅移动数据各算 123 × 456 及另一组，零截图，从控件读回 56088 等实际结果给原会话 | 集成验证 | 真机与服务 | [A-10](index.html#A-10)、[A-13](index.html#A-13)、[INT-08](integration.md#int-08)、[INT-09](integration.md#int-09)、[INT-12](integration.md#int-12) | 待前置 |
| <a id="int-14"></a>INT-14 | [A-14](index.html#A-14) | **闭环后断线与人工接管复验**：两任务争用、执行中接管、断网、重启后对照指令、设备操作与回执，未知结果不得重试 | 集成验证 | 真机与服务 | [A-10](index.html#A-10)、[A-13](index.html#A-13)、[C02](acceptance.md#c02) | 待前置 |
| <a id="int-15"></a>INT-15 | [A-14](index.html#A-14) | **闭环后后台异常复验**：锁屏、切网、进程回收、控件为空逐个复测，记录恢复时间与暂停原因 | 集成验证 | 真机与服务 | [A-10](index.html#A-10)、[A-13](index.html#A-13)、[C02](acceptance.md#c02) | 待前置 |
| <a id="int-16"></a>INT-16 | [B-07](index.html#B-07) | **真实共享工具与调度**：获准后实测工具优先、来源、时效与权限拒绝；执行交接不重复调用，不以 A-08 替代 | 集成验证 | 真实服务 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-24](self.md#self-24) | 待前置 |
| <a id="int-17"></a>INT-17 | [B-07](index.html#B-07) | **记忆、检索与授权**：隔离服务用虚构样本对照不同成员的检索、纠错、删除和撤权，检查原索引失效 | 集成验证 | 隔离模块联测 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-25](self.md#self-25)、[SELF-28](self.md#self-28) | 待前置 |
| <a id="int-18"></a>INT-18 | [B-07](index.html#B-07) | **三端审批、账本与设备管理**：真实主控与 Web 分别走完整流程；被控端撤权、停止、重连后，三端和服务记录一致 | 集成验证 | 真机 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-26](self.md#self-26)、[SELF-28](self.md#self-28) | 待前置 |
| <a id="int-19"></a>INT-19 | [B-07](index.html#B-07) | **监护、主连接与本机保护**：两路独立信号交叉核对，告警送达、急停和有限恢复有效；不代发业务 | 集成验证 | 真机与服务 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[SELF-27](self.md#self-27)、[INT-18](integration.md#int-18) | 待前置 |
| <a id="int-20"></a>INT-20 | [B-07](index.html#B-07) | **B 接入后的 A 回归**：原会话、双网络真机、预算、急停和审批中撤权复测，核对调用不重复 | 集成验证 | 真机与服务 | [B-01](index.html#B-01)、[B-02](index.html#B-02)、[B-03](index.html#B-03)、[B-04](index.html#B-04)、[B-05](index.html#B-05)、[B-06](index.html#B-06)、[INT-16](integration.md#int-16)、[INT-17](integration.md#int-17)、[INT-19](integration.md#int-19)、[SELF-29](self.md#self-29) | 待前置 |
| <a id="int-21"></a>INT-21 | [B-08](index.html#B-08) | **检索、交接与原会话回传**：测试需求选品、改口、中止、保底接手和模型恢复，核对真实检索来源；不生成订单 | 集成验证 | 真实服务 | [B-07](index.html#B-07)、[INT-20](integration.md#int-20) | 待前置 |
| <a id="int-22"></a>INT-22 | [C-05](index.html#C-05) | **K80 实际状态与草稿**：以获准设备信号对照本人接管、已回复、状态未知和低电量，记录误判；仅生成隔离草稿 | 集成验证 | 真机 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-35](self.md#self-35) | 待前置 |
| <a id="int-23"></a>INT-23 | [C-05](index.html#C-05) | **学习、通知与撤权联动**：实际模块联跑，撤权或本人接管后旧草稿不复活，学习停止，通知去重，紧急通道用替身 | 集成验证 | 隔离模块联测 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-36](self.md#self-36)、[SELF-37](self.md#self-37)、[INT-22](integration.md#int-22) | 待前置 |
| <a id="int-24"></a>INT-24 | [C-05](index.html#C-05) | **模拟订单与真实权限模块**：使用隔离订单，联查限额、审批、改价、退款、结果未知和重复拦截；不连接支付 | 集成验证 | 隔离模块联测 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[SELF-38](self.md#self-38) | 待前置 |
| <a id="int-25"></a>INT-25 | [C-05](index.html#C-05) | **C 接入后的 A、B 回归**：重跑会话、真机、工具、记忆、账本、授权与急停，核对无真实消息外发或交易 | 集成验证 | 真机与服务 | [C-01](index.html#C-01)、[C-02](index.html#C-02)、[C-03](index.html#C-03)、[C-04](index.html#C-04)、[INT-23](integration.md#int-23)、[INT-24](integration.md#int-24) | 待前置 |
| <a id="int-26"></a>INT-26 | [R-01](index.html#R-01) | **备份恢复、原站影响与回退**：隔离恢复核账，撤权与急停不倒退；核对授权试点的容量、原站基线、监测与回退；试点前演练不抵首发复验 | 质量保障 | 恢复演练 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-27"></a>INT-27 | [R-01](index.html#R-01) | **Beta 模块连续运行**：各模块集成连续 24 小时，逐项记录版本、负载、起止时间与中断 | 质量保障 | 连续运行 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-28"></a>INT-28 | [R-01](index.html#R-01) | **设备通信与后台保活**：真机连续 72 小时，记录断连、耗电、温度和恢复，不拼接短测 | 质量保障 | 连续运行 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-29"></a>INT-29 | [R-01](index.html#R-01) | **碳哨与故障恢复**：独立监测连续 72 小时，核对告警、交叉判断和恢复，不能用设备保活替代 | 质量保障 | 连续运行 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-30"></a>INT-30 | [R-01](index.html#R-01) | **首发候选连续运行**：连续 7 天，核对资源、积压、断连、恢复与成本，记录中断并重测 | 质量保障 | 连续运行 | [C-05](index.html#C-05)、[INT-26](integration.md#int-26)、[INT-27](integration.md#int-27)、[INT-28](integration.md#int-28)、[INT-29](integration.md#int-29) | 待前置 |
| <a id="int-31"></a>INT-31 | [R-01](index.html#R-01) | **影子观察**：草稿、偏好、模拟消费、调度和主动提醒分别核对观察期、有效样本与误判，不能按总样本抵扣 | 质量保障 | 影子观察 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-32"></a>INT-32 | [R-01](index.html#R-01) | **权限越界拦截**：必测用例逐项 100% 拦截；未测、受阻不得计入通过 | 质量保障 | 隔离模块联测 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-33"></a>INT-33 | [R-01](index.html#R-01) | **未授权消费拦截**：隔离订单必测用例逐项 100% 拦截，无真实扣款 | 质量保障 | 隔离模块联测 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-34"></a>INT-34 | [R-01](index.html#R-01) | **急停与人工接管**：真机必测用例逐项 100% 通过，核对设备实际停下与未决回执 | 质量保障 | 真机 | [C-05](index.html#C-05)、[INT-25](integration.md#int-25) | 待前置 |
| <a id="int-35"></a>INT-35 | [R-02](index.html#R-02) | **候选制品安装与回退**：主控、被控端分别验证全新安装、Beta 覆盖升级、失败回退，三端无样例、测试授权或 Alpha 斜幅 | 项目所有者 | 真机 | [R-01](index.html#R-01)、[E01](acceptance.md#e01)、[INT-30](integration.md#int-30)、[INT-31](integration.md#int-31)、[INT-32](integration.md#int-32)、[INT-33](integration.md#int-33)、[INT-34](integration.md#int-34) | 待前置 |

由 [tasks.json](tasks.json) 生成。工作前置和清单前置均须满足，更新方法见[工具说明](../../scripts/README.md)。
