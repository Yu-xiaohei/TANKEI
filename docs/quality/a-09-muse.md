# A-09 · 原会话提交与手动取回

2026-12-23 · 连接适配 / Codex Desktop / GPT-5 · `009` · `v0.1.0.0-alpha009.2.1223` · 工作分支 `codex/a-03-core`。

**当前：按本人选择转向[方案 C，无蓝牙云端接入](../decisions/0002-muse-cloud.md)。** 本机 HTTPS 隔离验证通过，真实 Muse 联测仍受阻。两个会话已获准；未部署业务接口、创建连接器、启用轮询或调用付费 API。无需重扫蓝牙。

## 方案 C 隔离验证

2026-12-23 · `A-09 / SELF-11` 补充证据，接续 `4b82c81`。Windows x64、Python 3.13.13、OpenSSL 3.6.2、一次性 PostgreSQL 16、项目锁定的 FastAPI 和 Uvicorn。独立[验证工具](../../scripts/muse_cloud.py)只在测试夹具的 `127.0.0.1` 随机端口接受 HTTPS，不挂载到 Core，不新增产品版本或运行依赖。

每轮用独立来源、两份临时授权和两个固定样例。`POST /probe/v1/submit` 和 `GET /probe/v1/result` 均不接收正文或查询参数。测试账号只在隔离库内使用，授权与样例对应关系由服务器查表，不能从聊天选择任务、收件方或工具。首次返回 `accepted` 仅表示受理；执行经过 A-06 隔离审批与 A-08 本地工具。查询没有签收副作用。两个路径均不是公网地址。

| 检查 | 结果 |
|---|---|
| 独立授权和反序取回 | 两个任务号不同。先完成 B，A 仍待执行；随后完成 A。各自只读到匹配样例，重复取件不签收，手机请求零次 |
| 重复提交与回包丢失核对 | 并发同一测试授权得到一次 `201`、一次 `200`，按原授权查询仍是同一受理号 |
| 不允许客户端选目标 | 手填会话、消息、任务、来源和目标参数均拒绝。Core 路由、接口文档和确认入口不对实验开放。同一授权在不同客户端可读同一结果，不能证明是两个聊天 |
| 失效与错配 | 缺失、重复、其他轮次、错误授权范围、冻结、撤销和过期均拒绝 |
| 证书信任 | 客户端仅临时信任本轮证书并校验目标，未信任的客户端握手失败；不修改系统信任库 |

先确认模块缺失，再完成实现。[专项测试](../../tests/test_muse_cloud.py) 5 项通过。首次验证命令使用临时开发文件名，现以独立文件名运行，不随 `test_core_*.py` 引入 OpenSSL 要求。复现：先按[运行手册](../../services/core/README.md#复现)准备环境，确保 `openssl` 在路径上，在 `services/core/` 执行：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s ..\..\tests -p test_muse_cloud.py -v
```

下方蓝牙与 SDK 材料为早期路线记录，不是方案 C 验收前置。

## Windows 蓝牙桥

2026-12-23 · 连接适配 / Codex Desktop / GPT-5 · `A-09 / SELF-11` 补充验证。基线 `fdfedc1`，独立[实验工具与复测入口](../../scripts/muse-ble/README.md)，未改 `009.2` 产品代码。只检查主控手机 Muse 的首次设备发现与配对传输，不涉及 N8P、远端 Core 或业务部署。

| 检查 | 观察与结论 |
|---|---|
| Windows 与 Ubuntu | Release 构建零警告、零错误。Windows 6 组通过，覆盖单订阅者、帧长、启动时序、取消、SDK 设备信息往返和空闲退出。Ubuntu 9 项通过，系统 GI 依赖有弃用提示 |
| 发现范围 | 同一轮两次请求最初产生两份回应，收紧为首次设备信息返回后即结束，回归通过。缺令牌和已有配对分别拒绝；不自动开始配对 |
| 广播启动 | 不可连接空服务停在 `Created`。改为可连接空服务后观察到 `Aborted / Success` 紧接 `Started`，原实现误判启动失败。改为仅在启动期限内等待明确的 `Started`，启动后的中断仍停止；空服务及实际发现模式都收到 `Started` |
| 退出 | 首次 8 秒空闲测试报清理超时。改为显式结束管道、限制清理等待后复测按预期返回窗口结束，Windows 与 WSL 桥进程均为 0。系统在 3 秒内未回报 `Stopped`，仅记为已请求停止，未独立验证空中信号消失 |
| 本人实测 | `4b7d53d` 的发现入口启动后，手机显示找不到设备，重扫三次未出现候选。设备发现失败，未进入配对或双会话测试。`INT-07` 仍受阻，不增加通过项 |

### 发现失败复核

2026-12-23 · `A-09` / 连接适配 / Codex Desktop / GPT-5。本轮是设备发现预检，不是 `INT-07` 任务提交失败。已记录本人反馈，不要求重复原测试。

1. **本机实测。** 默认适配器电源开启。按 WinRT 默认适配器地址匹配 Windows 本地无线电，`BluetoothGetRadioInfo` 读取的名称不匹配 SDK 前缀。启动器实测返回 `NAME_MISMATCH`、退出码 `4`，在手机操作提示和广播前停止。未修改电脑名、蓝牙设置、驱动或注册表，未重启。
2. **最可能的原因。** [官方 SDK 配对说明](https://github.com/meta/muse-gadget-sdk/blob/dfff3ea5e2b97b493b0b6495cb290dd2221662ed/linux/AGENTS.md#pairing)描述了 `MuseGadget` 前缀匹配；原工具仅打印 SDK 标签，没有将其设为广播名称。[微软广播接口说明](https://learn.microsoft.com/en-us/uwp/api/windows.devices.bluetooth.advertisement.bluetoothleadvertisementpublisher)将本地名称列为系统保留字段。[社区实测 #387](https://github.com/meta/muse-gadget-sdk/issues/387)有同类现象，改用 `MG-` 前缀后可见，后续配对仍受限。本机没有从独立接收端核对空中数据，不能把此推断记为唯一根因或已修复。
3. **独立的写入兼容问题。** 旧桥把发出通知的 160 字节上限套给手机写入，Windows 首次在 161 字节拒绝，Linux 亦拒绝合法长帧，最长管道帧被截断。现按方向限制，接收最多 512 字节且不超过协商 MTU 减 3，通知仍最多 160 字节。161、177、241、253、512 字节和超界路径通过，Release 零警告、零错误，Windows 7 组、Ubuntu 11 项通过。此变更只影响连接后的交换，不会解决设备列表为空，也不能修复手机拒绝发送超过 512 字节的情况。
4. **后续。** 本人选择方案 C 后暂停设备路线，不改电脑名、不重启、不要求复扫。正式 N8P 直连远端 Core 的目标不变。

## 接入方案核查

2026-12-23 · 本人转交的 Muse 内部文档核查只涉及自定义连接器，不外传原文。下表来自公开文档与源码，实际运行证据另见[离线互操作](#官方-sdk-离线互操作)。

| 路径 | 能确认什么 | 对 TANKEI 的限制 |
|---|---|---|
| 自定义 API / MCP 连接器 | Muse 主动出站，同一轮工具结果可供原聊天回复。凭据代理只证明连接获准 | 没有可供 Core 验真的会话、消息声明。手填标识、共享密钥都不证明归属；无平台事件去重、异步回投或用户收件保证 |
| [Meta Gadget SDK](https://github.com/meta/muse-gadget-sdk/tree/dfff3ea5e2b97b493b0b6495cb290dd2221662ed/linux) | 官方设备通道，独立于普通连接器。[LinkSession](https://github.com/meta/muse-gadget-sdk/blob/dfff3ea5e2b97b493b0b6495cb290dd2221662ed/linux/src/musegadget/link_client.py) 支持按给定侧聊查存在性并订阅；[终端示例](https://github.com/meta/muse-gadget-sdk/blob/dfff3ea5e2b97b493b0b6495cb290dd2221662ed/linux/src/musegadget/terminal_chat.py) 处理 `message.user` | `open_side_chat` 的编号回显来自调用参数。事件可能缺少编号，用户角色也可能来自设备。`send_chat` 是设备发起用户消息，省略编号会发往主聊，陌生编号可能新建聊天。其应答不是助理回投或已读凭据，本版不调用 |
| 第三方 CLI / MCP | [muse-mcp](https://github.com/jsonpang/muse-mcp) 复用 [muse-cli](https://github.com/nikships/muse-cli) 的连接逻辑 | 不是两个独立通道。未证明最小权限、可信消息归属及助理交付，不接入个人登录态，不采集历史 |

**历史候选：官方 SDK 加自写适配，现已暂停。** 不能按时间邻近、相同文案或最近一条消息拼接身份。事件回放按任务收件契约持久去重；结果不明先查记录，不自动重发。调度或钩子轮询如需试验另行授权，不能代替 A-10 主动送达证据。

### 配对前检查

2026-12-23 · 已核对移动端入口。[官方配对说明](https://github.com/meta/muse-gadget-sdk/blob/dfff3ea5e2b97b493b0b6495cb290dd2221662ed/README.md)指定用 Android 或 iOS 的 Muse 添加 Linux Gadget，未要求在 Windows 客户端重复开启。“允许社群设备”只允许进入配对流程，已有电脑在线不代表 TANKEI 已配对。

本人已确认了解社群设备的权限说明并同意继续测试。未经厂商验证本身不作为阻塞。限定两个测试侧聊是本次操作范围，不表示平台按会话限权。首次配对需要可用的蓝牙低功耗外设、官方 SDK 令牌及手机端确认。令牌由本人保管，不发到聊天或写入仓库。未安装默认常驻服务，未开通远程命令或文件访问。

## 官方 SDK 离线互操作

2026-12-23 · `A-09 / SELF-11` 补充证据 · `v0.1.0.0-alpha009.2.1223` · 连接适配 / Codex Desktop / GPT-5。未改产品代码。本次使用 Meta `musegadget` 0.1.0，提交 `dfff3ea5e2b97b493b0b6495cb290dd2221662ed`，临时检出的源码、许可、测试及回复样例共 119 个文件与该提交一致。未引入第三方插件。

| 位置 | 实测 | 能得出的结论 |
|---|---|---|
| Windows，Python 3.13.13 | `MuseTurn` 回复解析 73 项通过；`LinkSession` 因 `config` 导入 Unix 专用 `fcntl` 在收集时失败 | Windows 可直接测试回复解析，不能直接运行该版 Linux 连接模块 |
| Windows，WinRT | BLE 外设能力为真；随机测试标识的本地 GATT 服务、写入和通知特征创建成功，状态为 `Created`，进程退出释放 | 未广播、未发现或连接手机。不能据此断言 Windows 适配已可用 |
| Ubuntu / WSL 2，Python 3.14.4 | 原版 `LinkSession` 加载成功。官方收发专项 12 项通过，TANKEI 互操作 4 项通过 | 真 SDK、进程内模拟服务端，未连接 Muse 智能体。不是 16 次真实会话 |
| Ubuntu 配对环境 | SDK `check_network` 为 `OK`（仅 TCP），`check_bluetooth` 为 `WARN`；无 `bluetoothctl`、无已注册的 BlueZ 服务、可见控制器 0 个 | 首次配对受阻，不能把 Windows 能用蓝牙视作子系统已接入，也不能把 TCP 可达视为已登录 |

[互操作测试](../../tests/test_muse_sdk_link.py)通过官方自带的内存测试端创建 `LinkSession`，关闭设备命令注册。前三项实际调用 TANKEI `probe_side_chats`，第四项只验证官方收发与回复解析。测试不使用账号或历史记录。

1. 两条订阅按相反顺序返回局部同号的用户消息，A 的重复计数为 1，B 为 0。两边各计一条唯一消息。
2. 第二个会话不存在时停止，不改投主聊、不发送消息。
3. A 订阅出现 B 的标识时拒绝，另一条流关闭。
4. 两条模拟设备消息分别收到关联回复。一条回复先于发送应答，另一条晚于应答；其他任务的回复不纳入结果，发送应答本身不产生助理回复。此项不能证明真实唤醒或人工已读。

### 复现互操作

单独运行，不加入 Core 默认测试。使用上述提交的原版 `linux/src`、`linux/tests` 与 `protocols/test-vectors`。以下命令在项目根目录的 Linux 环境执行，`SDK` 指向已核验的 SDK 根目录。使用临时测试环境，安装 `pytest==9.0.2`、`websockets==17.1`、`cryptography==46.0.5`、`psycopg[binary]==3.3.10`。不需要运行 SDK 安装器。Windows 仅可单跑最后一项，改用分号拼接模块路径并启用 UTF-8。

```bash
export PYTHONPATH="$SDK/linux/src:$SDK/linux/tests:services/core"
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python3 -B -m pytest -q -p no:cacheprovider --noconftest tests/test_muse_sdk_link.py
python3 -B -m pytest -q -p no:cacheprovider --noconftest "$SDK/linux/tests/test_link_client.py" -k 'side_chat or send_chat_posts or acknowledgement or chat_events or oversized_chat_event or subscription_ready'
python3 -B -m pytest -q -p no:cacheprovider --noconftest "$SDK/linux/tests/test_muse_turn.py"
```

## 009.2 只读检查

[只读原型](../../services/core/tankei_core/muse_probe.py)不在 Core 启动或 HTTP 路由中注册，不接收模型工具参数。仅由隔离宿主传入已核准的两个既有侧聊及持续授权检查。两边存在性核对成功才并行订阅。只观察事件元数据，不取历史、不读取正文作判断、不写回、不创建任务、不签收。真实订阅本身可能携带消息正文，故只许空白测试侧聊，禁止记录原始事件。

| 合成检查 | 观察结果 |
|---|---|
| 少于或多于两个、重复、空白、主聊、非法编号；侧聊不存在或返回不符 | 输入无效时零查询；任一存在性检查失败时零订阅 |
| 两路局部消息号相同、同路重复、缺号、伪装正文、未完成消息及助理消息 | 各路独立计数；只统计明确的用户消息，缺号单列，不从顺序、正文或订阅参数推断归属 |
| 跨聊、同一事件多处标识冲突、撤权、异常、静默超时 | 停止且关闭订阅，不返回可用于接单的身份或原始错误 |
| 长连接与大量无关事件 | 共用最长 30 秒窗口，每路最多 32 个事件。只返回各路唯一、重复、缺号计数和截断标志，不落盘 |

先复现新模块缺失和版本不符；实现后 [10 项只读测试](../../tests/test_core_muse_probe.py)及原连接器 12 项共 22 项通过，无跳过。启动回归 5 项、离线锁文件与进程版本检查通过。沿用下述 Windows 与隔离库环境。未跑其余 Core 套件。只读检查的窗口内计数**不等于**宿主跨重启去重、平台身份验证或用户收件。未新增运行依赖、迁移或对外接口；停用时取消观察，回到 `009.1` 即可。

- `DEV-09` · 代码交付 · `v0.1.0.0-alpha009.2.1223` · 已实现
- `SELF-11` · 模拟输入 · `v0.1.0.0-alpha009.2.1223` · 通过

## 009.1 本地连接器

[连接器](../../services/core/tankei_core/muse.py)通过[现有 HTTP 契约](../../contracts/README.md#原会话连接器)向本地 Core 提交、查询、取件和确认。不从目标正文解析投递地址。结果须匹配当前会话、任务、版本和已完成结果。仅在宿主返回一致的事件回执后确认该条；无待交付结果不等于任务失败，也不表示已读。

`Conversation` 是可信宿主需提供的接口，`accept_once` 必须在接收时原子核对会话并按事件号去重。连接器只对同一实例的取件串行化，不能替宿主提供跨进程去重或验证外部身份。当前只有[测试宿主](../../tests/test_core_muse.py)，未绑定真实客户端。宿主不能证明会话归属或收件时停在待核对，不能改投或再次执行工具。

## 自测记录

环境：Windows x64、Python 3.13.13、一次性 PostgreSQL 16.16、项目锁定的 FastAPI 与 Uvicorn。实际启动 Core 并走回环 HTTP，会话上下文和接收端用合成输入；执行样例走 A-06 独立测试审批和 A-08 本地工具。翻页测试单独写入 11 个合成检查点，不把它们计作工具调用。

| 分支 | 预期与观察 |
|---|---|
| 版本、来源与消息编号 | `--version` 与模块一致。同一消息可重建原号；换来源、会话或消息分开，缺失及越界引用拒绝 |
| 双会话交错 | 同来源两条会话以相同局部编号提交不同样例，重发仍为原任务，改目标冲突。先取 B 再取 A，分别仅收 B、A 的一条结果 |
| 错会话、错配对、错任务、冻结、撤销 | 收件端零投递，未确认结果不转投。换到另一个来源下同名会话也拒绝 |
| 空回执、错误来源、任务号、事件号或版本 | 不确认，原结果仍可取。接收期间切换会话或超时也不确认，不回显宿主错误 |
| 并发、重复确认与翻页 | 两次并发取件只有一次返回回执；原凭据重复确认无副作用，另一凭据被拒。仅取第 11 条，前十条仍待取 |
| 确认写入失败 | 临时约束阻止写入，原事件仍待取。解除约束、重新创建连接器后按同一事件补确认，合成宿主只保留一条结果 |
| 输入错误 | 空白、空消息号、无效 Unicode、NUL 和过大请求均返回 `invalid`，未落任务 |

初测先确认模块与版本缺失，首轮 7 项通过。扩展至 12 项后，空消息号、无效 Unicode 分别在生成引用、编码正文时抛出底层异常。提交入口统一转换错误并限制输入后，原 12 项全部通过，无跳过；另跑启动回归 5 项通过，离线锁定检查通过。没有重跑其余 Core 全套。

- `DEV-09` · 代码交付 · `v0.1.0.0-alpha009.1.1223` · 已实现
- `SELF-11` · 模拟输入 · `v0.1.0.0-alpha009.1.1223` · 通过

## 复现

按[运行手册](../../services/core/README.md#复现)准备独立工具，在 `services/core/` 执行：

```powershell
uv lock --check --offline
.\.venv\Scripts\python.exe -B -m tankei_core --version
.\.venv\Scripts\python.exe -B -m unittest discover -s ..\..\tests -p 'test_core_muse*.py' -v
.\.venv\Scripts\python.exe -B -m unittest discover -s ..\..\tests -p test_core_startup.py -v
```

`009.1` 无依赖、表结构和服务端路由变更。停用连接器即可停止本次手动取件；保留未决事件，不删除配对或任务，不通过重新执行补发结果。`009.1` 的上一可用隔离版为[008](a-08-execution.md)。

## INT-07 与 B01

两个测试会话已获准，真实任务往返 0/2。文档核查不算联测。Core 仅监听本机，尚未验证受保护的宿主接入、可信配对或原会话收件。`INT-07` 受阻，`B01` 待前置，本人未验收，不进入 `A-10`。

1. 先由 Muse 云端只读请求已经公开的开发站进度页，返回状态码与原始页面摘要，不运行网页代码、不读其他聊天。将结果与当时的静态发布包核对。不得拿本机或浏览器代测当成 Muse 出站证据。
2. 原会话和消息标识有可核验绑定、隔离与撤销能力，且已过试点前检查并获部署批准后，才可试受保护的远端接口。每个会话计划一次无敏感委托、一次手动查询。外部付费 API 预算为零，不启用循环、主动提醒或生产工具。
3. 两个原会话分别发起虚构样例 A、B，再反序查询。只留脱敏别名，逐条核对任务、结果事件、收件和原会话展示。记录提交到展示的实际耗时、人工等待和平台用量依据；账单不可核实时标未决，不写免费。
4. 两边各收到自己的唯一结果且延迟与费用可核对才通过 `INT-07`。另行复核 `B01`，最后交本人分块确认。缺任一证据不升级状态。

## 工程进度同步

2026-12-23 12:54 北京时间 · 工程维护 / Codex Desktop / GPT-5。`009.2` 提交 `d5d8b27` 已推送并核对。只更新开发站 `/progress/`，隔离预览、HTTPS 回读和 Chrome 159 候选与公网各 90 组通过。页面 SHA-256 `6d1f6c7d4efc5d1b01da0b61b0ecc46f01ef135ffebe39d21c1b39a2f576d420`，四清单通过数不变。

2026-12-23 12:32 北京时间 · 工程维护 / Codex Desktop / GPT-5。工作分支 `codex/a-03-core` 先推送开工记录 `f822e72`，再推送本地实现和联测阻塞记录 `79d5551`。两次都只切换开发站 `/progress/`，分别完成隔离预览、HTTPS 回读、Chrome 159 候选与公网各 90 组检查。最终进度页 SHA-256 `951b694f3ae7c5c27ea36d72c1d470ea68d50337e9b62688253157762e805f7f`。四清单为开发 9/24、自测 11/38、集成 6/35、验收 5/14。两版回退包已按[交接索引](../agent-files.md)保留，未发布业务接口。
