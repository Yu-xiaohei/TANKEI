# TASK-SUBMIT · 接收任务的最小约定

本机 Alpha v1，未对外发布。维护：核心服务；当前调用方是隔离 HTTP 夹具和本地原会话连接器，接入真实 Muse 前另核兼容性和身份映射。业务边界见[功能卡](../docs/features/task-receipt/README.md)。

| 项 | 约定 |
|---|---|
| 操作 | `POST /v1/tasks`。来源从已配对连接取得，正文无权选择来源、授权或预算。虚构的 `caller` 和 `frozen` 是测试条件，不能作为请求字段。 |
| 最小正文 | `request_id` 来源内唯一；`thread_ref` 指向已验证的原会话；`goal` 为目标。均为非空字符串，不接受额外字段。执行建议和期限待扩展，不静默忽略。 |
| 校验顺序 | 每次提交（包括重试）先核冻结、撤权与配对身份，不通过返回 `403`。再核正文，缺项、空白、类型错误或额外字段返回 `400`。会话不可见返回 `403`，不查询或透露旧任务。拒绝请求不占用请求号。 |
| 接收 | 校验通过再按认证来源与 `request_id` 去重。首次提交时任务、首事件及必要待发记录须一同持久化，成功才返回 `201`、`task_id`、初始 `revision`。受理不等于执行或审批。 |
| 重试 | 同来源同号、字段值完全相同（字段顺序无关）返回 `200` 和原接收回执，不代表当前进度。改目标或换到另一个**可见**会话才是 `409` 冲突，不改原任务。不同来源不共用请求号空间。存储异常不得回成功，超时按原请求号核对。 |
| 查询与变更 | `GET /v1/tasks/{id}` 查当前版本；`POST /v1/tasks/{id}/changes` 变更目标或请求停止。停止禁止后续动作，已发动作另核实。 |
| 取件与回执 | `GET /v1/inbox` 只取原收件方未确认的结果，读取不删除。`POST /v1/inbox/{event_id}/ack` 只确认该事件，不表示本人已读或批准。 |
| 兼容 | 新字段先明确缺省值、旧端能力和拒绝策略，再增双向样例。改变请求号作用域或重放语义须另定迁移与回退，不直接覆盖旧约定。 |

## 传输与错误

仅本机回环。一次性隔离身份由夹具创建，单一 `Authorization: Bearer` 头传递随机 32 字节的无填充 base64url 值，服务只按摘要查有效配对。每个配对绑定一个来源和会话，冻结、撤销或到期即拒绝。不可传入真实凭据。有正文时用 `Content-Type: application/json`，UTF-8，最多 65536 字节，标识各限 512 字节。拒绝重复键、纯空白文本、字段类型不符、NUL 和无效 Unicode；字段值不自动裁剪。

接单成功返回 `{"task_id":"<UUID>","revision":1}`，失败只返回 `{"error":"<类别>"}`，均不缓存。`400 invalid` 修正参数；`403 denied` 先核对连接授权，不探测其他会话；`409 conflict` 核对请求原意，不换号重试相同委托；`503 unavailable` 或回包丢失时先查服务就绪，再用相同请求号和原文核对。异常不回显正文或存储细节。

在项目根目录执行 `node --test tests/test_task_receipt.test.mjs`。[虚构序列](submit.json)的 `expect` 简写为 `[状态码, 任务号, 初版]` 或 `[状态码, 错误类别]`。[离线脚本](../tests/test_task_receipt.test.mjs)只演练语义；[HTTP 联测](../tests/test_core_receipt.py)把实际 UUID 映射到顺序别名并逐条核对，见[实测](../docs/quality/a-04-receipt.md)。

## 查询、变更与补取

以下接口均须重新验证配对；不存在或不可见的任务、事件一律 `403`。成功均为 `200`。详见[重启与回执实测](../docs/quality/a-05-recovery.md)。

1. 查询返回 `task_id`、`thread_ref`、`revision`、`state`、`goal`、`waiting_for`、`result`。状态有 `accepted`、`running`、`unknown`、`completed`、`stopped`。结果未保存时为 `null`。执行中中断保留 `waiting_for: "reconciliation"`，即使后来停止也不清除；其他情况为 `null`。暂无费用和期限字段。
2. 变更仅接受 `{"request_id":"edit","revision":1,"goal":"新目标"}` 或 `{"request_id":"stop","revision":1,"stop":true}` 这样的正文。请求号与接单共用来源内命名空间；版本是 1 至 2147483646 的整数。只有已受理且未开始的任务能改目标。旧版、状态不允许或同号不同内容返回 `409`。成功返回 `task_id`、加一后的 `revision` 和 `state`，同号原文重试取原变更回执。
3. 取件可带 `thread_ref`、`limit`（十进制 1 至 100，默认 20）及 `after`（同一收件范围内的结果事件号）。不接受额外或重复参数。按事件时间和事件号排序，`items` 各含 `task_id`、`event_id`、`revision`、`seq`、`thread_ref`、`result`。有续页时 `next` 是本页末条事件号，否则 `null`。下一轮从头取，不能用游标代替确认。
4. 确认不带正文或查询参数，重复请求也返回 `{"received":true}`。其他结果仍可补取。开始和写入结果仅为内部测试调用，不提供 HTTP 执行、审批或计费接口。

## 原会话连接器

[A-09](../docs/quality/a-09-muse.md) 复用以上接口，不增加聊天、配对或执行路由。`Origin` 由可信宿主给出来源与原会话标识，每条委托还须有稳定消息号；三者各不超过 512 个 UTF-8 字节。`thread_ref` 按来源和会话派生，`request_id` 按该引用和消息号派生，同一条委托重试不换号。摘要只用于稳定映射，不是授权凭据、加密或匿名保证。一次性测试配对必须与该来源和引用一致。

`submit` 只返回受理任务号，不返回执行结论。`collect` 按任务查当前版本，逐页匹配未确认事件，只向当前绑定的 `Conversation.accept_once` 交付。宿主须核对会话、按事件号去重并返回已保存的来源、会话、任务号、版本和事件号。回执不符、超时、切换会话时不确认；再次手动取件仍使用同一事件，不重做工具动作。只有宿主的原子去重有效时，才能保证同一事件在重取时不重复收件。Core 确认与客户端展示、本人的已读或审批分别判定。Poppy 试点接入隔离 Core 时，额外以宿主密钥对 `owner + request_id` 生成一次性内部绑定，并在提交、完成两侧核对；该绑定只约束 TANKEI 进程内的工作进程，不等同平台提供的原聊天身份。

异步宿主使用 `prepare(chat, task_id)` 读取 `Delivery`，不写确认。`Delivery.receipt` 仅描述**预期**回执，不能当作收件证据。宿主独立完成接收并持久化后，`confirm_saved(chat, task_id)` 重查原配对下的待交付事件，只用事件号调用可信宿主的 `saved_receipt(event_id)`。五项字段全部匹配且会话未切换才确认，不再交付正文。无待交付事件返回 `None`，有事件但没有匹配回执报 `unconfirmed`。不能把模型返回的核对码、事件读取或调用者提供的回执直接写成确认。

[A-10](../docs/quality/a-10-muse.md) 不新增网络路由。`resume(chat, after=None)` 返回 `PendingPage(items, after)`，每次最多十条；`after` 为空表示没有下一页。查询不执行、投递或签收。`notify_pending(chat, is_current=...)` 仅在获准的单次唤醒中处理首页。`WakeHost` 必须同时支持跨实例按事件号原子去重的 `accept_once` 和独立的 `saved_receipt`。已存回执只补确认，新交付还要回读一致；失败停止，不确定项留待下次核对。`WakeReport.sent` 和 `reconciled` 分别记录本轮经过交付调用和仅补确认的事件，`more` 是起始读取时的分页提示，不代表需要启动轮询。

**信任边界。** 自定义连接器的 API 鉴权、聊天中填写的编号、设备订阅中的 `message.user` 都不能单独构造可信 `Origin`。只读侧聊检查不实现 `Conversation`，也不能把设备发送应答转成 `Receipt`。平台无可信绑定时不开放任务提交、查询和确认，不以定时轮询替代验证。见[接入方案核查](../docs/quality/a-09-muse.md#接入方案核查)。

[方案 C 的 HTTPS 实验](../docs/quality/a-09-muse.md#方案-c-隔离验证)有两份独立样例授权，每份只产生一个受理号。另设[连接级授权](../docs/quality/a-09-muse.md#共享连接实验)，只允许即时核对，不接受正文或查询参数，不得复用返回的标记查询任务。两类授权不能混用。这些都是本机实验，不是产品接口，不改变以上契约。

## A-11 本机配对与验证

仅由 [Lab 工厂](../services/core/tankei_core/device_lab_app.py)和[浏览器工厂](../services/core/tankei_core/device_console.py)显式装配。默认 `serve` 不挂载，不允许外网、明文、转发、查询串或客户端传入身份标志。隔离测试使用全新临时库和一次性 TLS 证书，不是线上 API。

| 操作 | 条件与结果 |
|---|---|
| 本人验证 | `POST /console/begin` 收测试密码，`finish` 核对本轮短信测试码及验证器动态码。三项通过才签发 Web 会话，浏览器仅用同源安全 Cookie，不向 JS 返回会话凭据。`session` 查状态不续期；`reenter` 仅有效会话主动验证密码后换发。若本会话的有效确认正待设备绑定，暂不换发。`logout` 仍在服务端直接撤销。客户端不能指定本人或延长有效期 |
| 本人管理 | `POST /console/{操作}` 仅限同源已登录 Web，额外校验 `X-Tankei-Console: 1`；原生夹具用 `POST /v1/pairing/{操作}` 加独立本人 Bearer，拒绝网页 Origin / Cookie。`invite` 创建，`lookup` 查原申请，`confirm` / `reject` 同时核对设备和指纹，`cancel` 取消，`stop` 先停报，`revoke` 撤销，`snapshot` 查获准摘要 |
| 设备申请 | 仅 `/v1/pairing/`，设备 Bearer 与本人凭据分开。`claim` 提交 `device_id` 及手输码或 QR 载荷后只得 `pair_ref`；`bind` 同一设备、原申请且已确认才建立唯一绑定；回执不明用 `restore` 核对，不重放。申请、凭据、指纹和验证码均不写 URL 或日志 |
| 申请查证 | `claim-status` 只收 `device_id` 及原设备 Bearer，返回 `state` 和原 `pair_ref`。申请答复未收到时不重发 `claim`。`pending` 仍需等待（包括旧绑定尚未释放），`confirmed` 可尝试一次 `bind`，`bound` 表示已有绑定；状态不是授权，提交时仍需原子核验。过期未绑定、已停止、撤权或证明不符均不返回原引用；查证停止另走 `stop-status` |
| 停止 | 管理端请求后显示 `stop_requested`。设备可按 `binding_ref` 与 `device_id` 读 `pending-stop` 并在实际停止后 `ack`。若绑定回执未保存，可用原 `pair_ref`、`device_id` 和设备凭据查 `stop-status`。本机已持久急停才可发 `local-stop`，结果未知先查状态，不发恢复许可。本人管理端不代填设备回执 |

仅邀请签发时返回本次手输码和二维码。载荷格式 `TANKEI:1:` 加 32 个大写 Base32 字符；手输码每 4 位一组，8 组以短横连接，二者消费同一邀请。申请号和绑定号使用小写非零规范 UUID。`issued → pending → confirmed → bound` 各自独立，不能由前一项推断后一项，更不能推断在线或可执行。

## A-11 设备连接帧（离线适配器）

`services/core/tankei_core/device_transport.py` 提供网络无关的严格帧适配。[本机 WSS 测试](../tests/test_core_device_wss.py)使用 `/v1/devices/connect`、二进制 UTF-8 JSON 帧，网络层和应用层均限制在 8192 字节。拒绝重复 JSON 字段、未知字段、非对象、数组和无效 UTF-8。

连接帧固定字段为 `binding_ref`、`device_id`、`generation`、`nonce`、`signature`。Core 先用 opaque `binding_ref` 查询有效绑定，再用设备持有证明核对 `device_id`、`generation`、`nonce` 和签名；两者任一失败都不创建连接状态。

心跳帧固定为 `kind=heartbeat`、`device_id`、`generation`、`seq`；读数帧固定为 `kind=report`、上述字段和 `metrics`。连接代次、序号均为 `1..9007199254740991`，新代次须大于服务端保存值。摘要中尚未收到第一帧时序号为 0。`metrics` 每项必须是 `{value, sampled_at}`，时间为 UTC（`Z` 或 `+00:00`，最多六位小数）。实验工厂只允许 `battery`（整数 0 至 100）和 `charging`（布尔），值或时间缺失用 `null`，心跳不刷新旧采样。错设备、旧代次、重复或倒序消息不推进状态；急停、撤销和冻结阻断上报。

本节仅说明隔离接口，不代表已开放公网端点、确定生产证书策略或验证真机兼容性。
