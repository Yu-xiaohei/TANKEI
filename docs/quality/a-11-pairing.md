# A-11 · N8P 配对申请与本人决定

2026-12-29 19:34 北京时间 · 被控端、核心服务、界面设计、工程维护 / Codex Desktop / GPT-5 / A-11 · 功能 `010` · 被控端、隔离管理页和本轮 Core 模块 `v0.1.0.0-alpha010.18.1229`；主控和离线演练 `010.16`。

**[DEV-11](../work/development.md#dev-11) 进行中。** 隔离管理页可通过回环 HTTPS 与 Core 联测，主控和 Web 离线演练、被控端本机急停分别验证。`confirmed` 是本人决定，`bound` 是设备完成绑定，`online` 还需要当前代次有效上报。三个状态均不授予执行权限。[分项版本](../../services/core/tankei_core/__init__.py)独立登记，常规进程版本为 `v0.1.0.0-alpha011.1.1226`。

## 010.18 登录、配对与停止

Windows x64、CPython 3.13.13、PostgreSQL 16.16、Chrome 159、JDK 17、Android 36 专用模拟器。使用[隔离测试工厂](../../services/core/README.md#本人验证与浏览器联测)，不在常规 Core、静态站或主控 Alpha 挂载业务入口。

| 范围 | 操作与核对 | 限制 |
|---|---|---|
| SV10、P1 | [登录](../../tests/test_core_device_login.py)使用实验密码、模拟短信和验证器动态码。服务端核对短期验证次数、重启后重复使用、并发签发、过期、冻结及退出。Web 为 72 小时，App 为 15 天；读取不自动续期 | 模拟短信由内存收件箱接收，非实际本人身份或外部投递 |
| P1、P2、P3 | [管理页](../../tests/test_core_device_console.py)只接受同源管理请求，不把设备接口开放给浏览器。登录后生成单次邀请，核对指纹、确认、绑定、暂停与撤销分别判定。退出后原会话失效 | 仅使用临时证书、独立测试库和虚构设备 |
| P4 | [停止查证](../../tests/test_core_device_stop_sync.py)验证绑定答复缺失时按原申请查证，三次并发只有一次落库，时间不被重复确认改写。错身份、错设备、撤权与冻结后拒绝。管理端发起的暂停与设备主动暂停均阻断上报 | 原申请号不代表身份证明，浏览器不能替设备确认停止 |
| P4、P5 | [Android 复测](../../apps/controlled/README.md#本地复现)：`010.17` 写入、重开，`010.18` 同签名升级，代次 1、2、3，最后清除并复核探针。完整仪器测试 `PASS`、`-1`，含存储失败、丢失绑定答复、急停确认中断和重开查证 | `versionCode=4`，Debug、测试包、Release 构建成功，Lint 0 错误 26 警告。`aapt2` 核对无权限。端点由仪器测试提供，设备没有联网 |

**缺陷与复测。** 首轮 202 项 Core 回归有一项同步客户端握手超时。分开复现拒绝握手和已连接后发文本，改用异步客户端，按原超时分别核对 HTTP 403、关闭码 1003，40 轮三种请求对照通过。停止、管理页与 WSS 共 11 项专项通过。随后两个测试库并行关闭，旧夹具在 20 秒超时后误清尚在写入的临时数据，整次结果不计通过。改为仅在确认停机后清理，超时保留目录；[启动和退出回归](../../tests/test_core_cluster_shutdown.py)四项通过。

**最终复测。** `test_core_*.py` 全部 212 项通过（设备类 113 项），无跳过。跨标签页续期曾使刚批准的申请无法绑定，现于密码验证前及换发时均核对本会话的未完成确认；15 项登录测试通过，主动退出仍能撤销。另跑 [Chrome 联测](../../tests/test_device_console_browser.py)：同源登录、错误密码不续期、主动登录成功才换发、Android 解析器解码原图、确认丢回执后只查不重发、0% 与缺测、过期、断流、请求暂停、设备回执、撤销和退出均通过。三种视口复核布局。进度页独立检查 90 组布局通过。

**未测。** 真实本人验证渠道、系统级应急冻结、设备端网络、相机、实际采集、真机与远端独立服务仍未联测。待入口符合[前置条件](../plans/2026-12-23-n8p-pairing.md#既定范围与顺序)后再验 `SELF-13`。本节不代表 `DEV-12`、`SELF-14` 或 `INT-10` 已通过。

## 010.17 被控端

按[被控端说明](../../apps/controlled/README.md#本地复现)在独立 Android 36 模拟器复测。`assembleDebug`、`assembleDebugAndroidTest`、`assembleRelease` 成功，Lint 0 错误 26 警告。`aapt2` 核对调试包版本码 3、Alpha 图标资源、未申请权限；安装包内有 ZXing 说明、Apache 许可和备份排除配置。

- P1：合成二维码图像解码后与手输码一致；非法前缀、版本、URL、越界像素和纯色图拒绝。未使用摄像头。
- P2、P3：合成端点丢失绑定回执后，重开只核对原申请，提交次数仍为 1。独立 Keystore 记录截断、密钥缺失、绑定撤销均停报，重配后指纹不同。仅测试端点，没有开通设备联网。
- P4、P5：四次独立进程探针 `seed → reopen → upgrade → cleared` 均通过。进程重启和同版覆盖安装后，代次从 1 递增到 2、3；仅在专用模拟器清除测试应用数据，文件和密钥均消失。另做模拟器系统重启，合成记录可重验，真实 Alpha 界面仍显示本机已暂停、急停回执未确认。首轮系统 UI 锁屏服务超时，选择等待恢复后复查。未测跨版本升级或物理换板。

## 010.16 实测

Windows x64，CPython 3.13.13、PostgreSQL 16.16、OpenSSL 3.6.2。按[Core 说明](../../services/core/README.md#a-11-独立模块)运行完整 `test_core_*.py` 186 项通过，包含 91 项设备测试，无跳过。只使用虚构身份、一次性测试库、回环地址和临时证书。

| 范围 | 测试及实际结果 | 边界 |
|---|---|---|
| P1、P2 | [隔离库 11 项](../../tests/test_core_device_enrollment.py)：缺任何验证项、其他本人、错目标、错指纹、错误凭据、过期或已撤销均被拒。并发确认和绑定各只有一个赢家，回滚无半成品，丢回执可按原申请查证。新设备须先撤销旧设备 | 管理会话由测试夹具提供，不代表真实三重登录 |
| P3、P4、S1 | [绑定与上报 5 项](../../tests/test_core_device_lab.py)：同名设备各用自己的绑定；服务重建后旧代次失效，停报、撤销、冻结立即阻断新帧和摘要。仅整数电量、布尔供电和缺测可进入实验摘要 | 授权和代次持久化，读数不跨进程保留 |
| 回环收发 | [加密连接 4 项](../../tests/test_core_device_wss.py)：客户端校验证书，手输码与二维码载荷经 HTTPS 申请、确认、绑定；WSS 连接、心跳、上报后两份本人会话读数相同。暂停先阻断，收到合成设备回执后才标已停；重连、异常帧和拒绝路径通过 | 客户端为 Python；未接摄像头、N8P 或远端 Core |
| 展示 | Web 三组状态测试共 21 项通过；[Chrome 159 离线演练](../../tests/test_pairing_web.cjs)覆盖 15 个状态，键盘、撤销确认、暂停及重连，6 个代表状态 × 5 种视口 × 2 种字号 × 明暗，共 120 组布局通过 | 从模拟快照读取，断线保留上次值，撤销清空；不接入管理 API |
| Android | JDK 17、Gradle 9.3.1、SDK 35；两端 Debug、测试、Release 构建通过。Lint 32.5.3：主控 0 错误 12 警告，被控 0 错误 27 警告。独立 API 36 模拟器上两端仪器测试均返回 `PASS`、`-1`；主控从原生入口实际打开离线 WebView，被控端组帧中途停止、写入失败和进程冷启动后复测通过 | 无网络权限。最小 API、设备系统重启、相机、真实通信和电量采集未测 |

**缺陷与复测。** 修正 SQLite 微秒截止误判、冻结重开、冻结伪造回执、早到回执、重连缺测后旧值覆盖、旧连接关闭影响新连接、计数和 UTF-8 边界。首轮 Windows 回环客户端拒绝握手后出现套接字清理警告，改用仅限测试线程的选择器事件循环并检查异步异常，完整复测未再出现。主控首次测试在脚本就绪但 WebView 未显示时过早断言，改为同时检查文档与可见视图后通过。Lint 仍提示 SDK、备份配置、共享资源、图标及离线 WebView 等，未据此宣称发布就绪。

**当时的下一步。** 核验本人验证与扫码端、设备专属安全存储和停机回执，再按[前置条件](../plans/2026-12-23-n8p-pairing.md#真机准入与验收)复核。`SELF-13`、`DEV-12`、`SELF-14` 和 `INT-10` 均不提前通过；未开放业务端口或连接真机。

以下为 `010.1` 至 `010.15` 历次记录，环境限制与统计以当次为准。

## 功能入口

[LocalPairingRequests](../../services/core/tankei_core/device_pairing.py) 仅供进程内调用。[专项测试](../../tests/test_core_device_pairing.py)提供虚构设备、可控 UTC 时钟和独立的模拟本人会话。没有二维码、配对码、真实凭据、设备连接、控制入口或数据库写入。

1. `request` 按非零 UUID、虚构目标和截止时间登记 `pending`。同号不能重用、换目标或延长期限。编号只关联申请，不能代替身份验证。
2. `decide` 在锁内重新核对本人会话、目标和有效期。确认、拒绝、取消分别记录 `confirmed`、`rejected`、`cancelled`。只有待决定的申请能接受一次决定。
3. `lookup` 按原号返回不可修改的记录。没有可核实记录时不推断成功或失败；不靠重新提交查证。申请到期限制的是待决定状态，不抹去先前已经记录的决定。
4. `revoke` 可撤销待决定或已确认的申请。`freeze` 冻结这两类记录并关闭当前实例的新申请。两者均需独立本人校验，仅影响本实例，不是设备急停或系统冻结。

## 复现

Windows x64、CPython 3.13.13。在已有[项目独立环境](../../services/core/README.md#复现)的 `services/core/` 目录执行，无需启动服务或连接手机：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s ../../tests -p test_core_device_pairing.py -v
```

2026-12-23 17:43 北京时间，被控端完成 13 项行为测试；工程维护补充独立版本检查后复跑共 14 项，失败 0、错误 0、跳过 0。2026-12-26 13:54 北京时间补测后共 17 项，失败 0、错误 0、跳过 0。测试中的一分钟仅用于构造截止边界，不是正式配对有效期。

本轮新增覆盖：确认后凭据只能消费一次并生成绑定标识；错误或重复凭据不绑定；已绑定记录在撤销或冻结后不可再查；并发与原有时效、拒绝、撤权用例保持通过。

## DEV-12 · 设备上报模拟

新增 `DeviceReportStore` 与 `test_core_device_report.py`，仅用于隔离进程内演练。覆盖已绑定设备连接、连接代次、严格递增 `seq`、心跳、采样时间、过期 link、零值与缺测区分，以及错设备、旧代次、重复/倒序、未来采样、撤销和冻结停报。A-11 设备专项共 24 项通过。

仍未接入数据库持久化、生产 WSS、Android 被控端网络、真机或远端 Core；本地模拟不能替代后续真实联测。

## DEV-11 / DEV-12 · 身份、持久化与两端映射补充

本轮新增三个隔离模块：

- `DeviceIdentityRegistry`：用设备专属 secret 的摘要和 HMAC-SHA256 做最小持有证明，覆盖版本、过期、撤销、冻结和 nonce 防重放。它明确不是生产 Ed25519 实现，未接网络或真机。
- `PersistentBindingLedger`：用本地 SQLite 演练跨实例保留、确认后单次凭据消费、过期、撤销和冻结。凭据只存 SHA-256 摘要；该模块不是生产 PostgreSQL 适配器。
- Web `mapDeviceSnapshot` 与 Android `DeviceReportState`：统一 `connecting / online / stale`、缺测、零值、采样过期、旧 `generation` 和重复/倒序 `seq` 的只读映射。

身份、上报与持久化专项共 35 项通过；Web 现有摘要、代次和映射 11 项通过；Android 纯 Java 状态模型用 `javac -Xlint:all` 编译通过。仍未接入 Core 路由、WSS、PostgreSQL 迁移、N8P 真机或急停闭环。

## DEV-11 / DEV-12 · 隔离闭环

新增 `test_core_device_flow.py`，以本地 SQLite 绑定记录串接设备身份、opaque `binding_ref`、连接代次与只读上报。覆盖确认后认证和读数、撤销后旧流阻断、错设备拒绝、新代次重置序号。该闭环 4 项通过，A-11 Core 专项累计 40 项通过。

## DEV-11 / DEV-12 · 急停闩锁

新增 `PersistentStopLatch` 与 `test_core_device_safety.py`。停机请求持久化为 `stop_requested`，在未收到设备回执时也立即阻断新心跳、读数和重连；收到回执后进入 `stopped`，冻结进入终态。`DeviceReportStore` 可通过 `can_report` 回调读取该闩锁，不会因为重连自动恢复。安全闩锁 6 项、跨模块急停闭环 1 项通过，A-11 Core 专项累计 47 项通过。

该模块仍是本地 SQLite 隔离实现，不发送停机指令、不冒充设备回执、不接 WSS 或真机；真实急停需要在后续真机联测中核对“实际停下”与“未决回执”。

## DEV-11 / DEV-12 · 设备传输适配器

新增 `DeviceTransport` 与 `test_core_device_transport.py`。适配器严格解析 JSON 帧，拒绝重复字段、未知字段、超大帧和非对象；连接帧先核对绑定，再验证设备持有证明，随后才进入连接代次。心跳与读数帧只能使用当前设备和代次，采样时间按 UTC 字符串解析；急停闩锁拒绝新帧和重连。

本轮传输契约 4 项通过，A-11 Core 专项累计 51 项通过。该模块尚未注册 FastAPI/WSS 路由，避免在数据库和生产证书未准备前开放网络入口。

## DEV-11 / DEV-12 · 异步网关边界

新增 `DeviceGateway` 与 `test_core_device_gateway.py`。网关只负责接受一个 socket、交给传输适配器、返回最小状态 JSON，并在拒绝、停机或断开时关闭连接；它不生成凭据、不执行任务、不把读数直接转成控制权限。

网关边界 3 项通过，A-11 Core 专项累计 54 项通过。当前仍未挂载 FastAPI/WSS 路由，下一步需先完成 Core 持久化迁移和证书/监听配置检查。

## DEV-11 / DEV-12 · 隔离 WebSocket 应用工厂

新增 `create_device_app()` 与 `test_core_device_ws_app.py`。它只注册 `/v1/devices/connect` WebSocket 路由，复用异步网关，不创建同路径的 HTTP 入口。当前环境缺少 `httpx2`，因此只做路由结构核验；实际 WebSocket 客户端联测仍待依赖和 Core 监听配置齐备。

WebSocket 应用工厂现含路由注册和 ASGI 内存联测 2 项通过，A-11 Core 专项累计 56 项通过。内存联测实际走过连接、心跳、读数和断开，不代表生产监听已开启。

## UI / Android 构建复核

补齐设计源中的 `radius` tokens，生成 Android `tk_radius_md`，修复 `DeviceSummaryView` 的真实构建缺项；新增 Android `DeviceReportClient`，只负责严格连接、心跳、读数帧、nonce、HMAC-SHA256 proof 和递增 `seq` 的本地序列化，不打开网络连接；补充非法设备 ID、零 UUID、错误 secret 和空 metrics 拒绝回归。使用 JDK 17、Gradle 9.3.1、Android SDK Platform 35 和 Build Tools 36.0.0 离线构建：

```text
assembleDebug assembleDebugAndroidTest · BUILD SUCCESSFUL
PASS: 9 native scenarios + strict device frames, late responses, missing fields, access and report boundaries
```

模拟器覆盖虚构状态组件和 Android 端严格帧序列化，不代表 N8P 真机、Core/WSS、真实密钥或急停联测。

## P 组实测

下表对应[实施计划](../plans/2026-12-23-n8p-pairing.md#本地实施与模拟)中的申请记录子集，不按清单项计数。

| 场景 | 输入与预期 | 本次观察 |
|---|---|---|
| P1 身份和范围 | 使用申请号、目标、非本人或已失效会话尝试查看和确认；更换目标或给出未知决定 | 无权查询返回 `None`，无效决定返回 `denied`。申请保留 `pending`；仅当前模拟本人可对原目标作决定 |
| P1 时效和终态 | 无效申请不留记录；拒绝、取消、到期后再确认 | 截止前一微秒仍待决定，到点查询或尝试确认均使待决定记录转为 `expired`。已观察到过期后回拨时钟也不恢复；拒绝与取消不能改为同意 |
| P2 并发与重复 | 同一实例先由 8 个线程争同一申请号，再由 8 个线程竞争确认 | 两轮各 1 次写入、7 次拒绝。原号不能替换目标或改期，查询结果不可修改 |
| P2 失败与查证 | 身份校验异常或返回非布尔真值；另一次模拟调用者丢弃确认结果 | 前者没有写入决定。后者按原号查到 `confirmed`，即使已到申请截止时刻也保留该记录，重复决定被拒。未模拟数据库提交失败或真实网络丢包 |
| P3 撤销与冻结 | 对待决定和已确认记录分别撤销或冻结，随后再次确认或登记 | 非本人无法撤销或冻结。撤销后原号不可复用；冻结后旧决定不能再用，也不能登记新申请。未验证设备身份失效或重连 |

**失败与复测。** 初测缺少配对模块。补齐基础登记后，到点查询仍返回 `pending`；让查证与决定共用截止检查后，原用例返回 `expired`。另测时钟不可用时，本人撤销误返 `denied`；修复后仍拒绝确认，仅允许经本人校验的撤销，时钟恢复后记录保持 `revoked`。

## 早期原型未测项

记录只保存在单个实例中，退出即丢失；线程竞争不代表多进程或持久化事务。P1 至 P3 仍缺扫码与手输、真实本人验证、一次性凭据消费与绑定原子落盘、撤销后的重连及跨端核对。P4 离线急停和 P5 重启、升级与重配均未测。

本轮已形成 [SELF-13](../work/self.md#self-13) 配对前安全检查和 [SELF-14](../work/self.md#self-14) 状态映射的隔离证据：未确认、过期、重复、撤销、急停、错设备、迟到响应、过期读数和旧状态覆盖均有回归。由于 DEV-11/DEV-12 尚未按工作流关闭，暂不登记为清单通过；该证据只适用于模拟输入与本地 ASGI，不代表真实设备安全。

下一步是满足[真机准入条件](../plans/2026-12-23-n8p-pairing.md#真机准入与验收)后安排 [INT-10](../work/integration.md#int-10)。真实本人验证、设备凭据、Core 生产路由、证书监听、N8P 真机、断网恢复和实际急停回执仍未测；无真机或部署授权时不宣称联测通过。

## Core 应用工厂门禁

新增 `create_app()` 与 `register_device_routes()`。默认 `tankei_core.server.serve()` 不注册 `/v1/devices/connect`；只有显式注入 `device_transport_factory` 才会加入 WebSocket 路由。`test_core_server_app.py` 覆盖默认关闭与显式开启两种状态，避免部署时因导入模块而误开放设备入口。

## VPS 接入条件只读核对

2026-12-26 23:57 北京时间只读核对 `yuno-prod`：公网 80/443 由 Nginx 提供，PostgreSQL 仅监听本机 5432，现有 `dev.tankei.yunobase.com` server 块仅提供静态进度页；未发现 TANKEI Core 服务、设备 WSS 监听或 `/v1/devices/connect` 反向代理。该核对未改 Nginx、systemd、数据库或证书，当前仍不能安排真机连接。

## 独立被控端协议层

新增 `apps/controlled/` 最小 Android 模块，包名 `com.yunobase.tankei.controlled`。它只生成连接、心跳和只读上报帧，复用同一组设备 ID、非零 `binding_ref`、代次、nonce、HMAC-SHA256 proof、UTC 采样时间和递增 `seq` 校验；不打开网络，不声明无障碍、调试或远程控制权限，不保存真实密钥，也不包含执行动作入口。

使用 JDK 17、Gradle 9.3.1、Android SDK Platform 35 和 Build Tools 36.0.0 构建：

```text
assembleDebug assembleDebugAndroidTest · BUILD SUCCESSFUL
PASS: controlled endpoint strict frames and rejection boundaries
```

该模块已安装到 `emulator-5554` 并完成协议层 instrumentation。此证据只覆盖本地帧序列化和输入拒绝；WSS、凭据安全存储、采集器、Core 生产监听、N8P 真机和急停回执仍未接入。
