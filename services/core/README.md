# TANKEI Core · 本地测试工程

`A-03` 至 `A-11` · 2026-12-30 · 核心服务、权限治理、任务执行、连接适配、被控端 / Codex Desktop / GPT-5。仅供隔离测试，使用本机回环、虚构任务、临时身份和全新数据库；不接真实设备、模型、账户或外部流量。进程版本为最新集成模块 `011`，[分项版本](tankei_core/__init__.py)分别登记。

## 复现

从仓库根目录执行。Windows x64 实测 uv 0.11.7、CPython 3.13.13、PostgreSQL 16.16；[直接依赖](pyproject.toml)及[传递版本和散列](uv.lock)固定。`uv sync` 首次需访问 PyPI，在本目录生成独立 `.venv`。无需 Docker、现有数据库或实际账号。

```powershell
Set-Location -LiteralPath services/core
uv sync --locked --default-index https://pypi.org/simple
uv run --locked python -B -m unittest discover -s ../../tests -p test_core_startup.py -v
```

联测需要 PostgreSQL 16 的 `postgres`、`initdb` 和 `pg_ctl`。已有本地工具时，仅在当前进程把 `TANKEI_TEST_PG_BIN` 设为它们所在的绝对目录；不要指定数据目录。否则可在**仓库根目录**为 Windows x64 准备以下独立副本。目录已存在时先核对来源，不覆盖陌生文件。

```powershell
New-Item -ItemType Directory -Path output/test_a03/pg16
npm pack @embedded-postgres/windows-x64@16.16.0-beta.19 --ignore-scripts --registry=https://registry.npmjs.org --pack-destination output/test_a03/pg16 --silent
$pkg = 'output/test_a03/pg16/embedded-postgres-windows-x64-16.16.0-beta.19.tgz'
$digest = [Convert]::ToBase64String([Convert]::FromHexString((Get-FileHash -LiteralPath $pkg -Algorithm SHA512).Hash))
if ($digest -cne 'gZaGX69jDQLBTVfw0NjgmsJvMVSkdaS24z/jXRgfpQX4oiQ2KGIGsxEpAleCGGYC7ZxWEZcAo7yGHhE0IXGQhg==') { throw 'PostgreSQL package mismatch' }
tar -xf $pkg -C output/test_a03/pg16
output/test_a03/pg16/package/native/bin/postgres.exe --version
```

在 `services/core/` 执行完整检查。不得在配置过 `PG*` 变量的进程内运行。缺少工具、版本不符或无法连接会失败，不降级成模拟。

```powershell
uv run --locked --offline python -B -m unittest discover -s ../../tests -p "test_core_*.py" -v
```

[测试夹具](../../tests/test_core_cluster.py)在 `.agent-tmp/` 下每次新建独立数据目录，使用随机高端口和一次性随机口令。`initdb` 通过管道接收口令，角色使用 SCRAM 验证；引导前核对实例实际数据目录和大版本。只有夹具持有临时管理员权限。联测后先停进程再清临时目录。异常中断后先核对目录、进程及归属，不删除活动数据目录。不得对现有集群运行夹具中的建库语句。

建议完整回归、浏览器联测与模拟器构建分开运行。独立测试库启动等待 20 秒，关闭检查点允许 90 秒；不改变业务请求期限。关闭失败、超时、进程标记异常或目录无法验证时保留现场并报错，不能把清理失败计为通过。见[夹具异常回归](../../tests/test_core_cluster_shutdown.py)。

## 启动与停止

[CLI](tankei_core/__main__.py)只读取当前进程的六项设置。由测试夹具分别注入，不提交配置文件。不得借用开发站、正式环境或个人数据库凭据。

| 配置 | 允许值 |
|---|---|
| `TANKEI_ENV`、`TANKEI_DB_HOST`、`TANKEI_DB_NAME` | 分别为 `test`、`127.0.0.1`、`tankei_test`；实例名也须为 `tankei_test` |
| `TANKEI_DB_PORT` | 49152 至 65535 的单一端口 |
| `TANKEI_DB_USER` | `tankei_migrator` 仅迁移；`tankei_app` 仅检查及启动服务 |
| `TANKEI_DB_PASSWORD` | 当次角色的非空随机口令，不进入参数、文档及日志 |

拒绝继承 `PG*` 和 `DATABASE_URL*`。连接时核对实际实例、角色、其他可连接库和权限。两个角色都不能建库、建角色、复制、绕过行级安全、加入其他角色或创建临时表。仅迁移角色可在专属 `tankei` 模式内建表，应用只能读取结构记录、调用受限身份函数和按授权读写业务表。运行接口不接受数据库地址。

在上述独立环境内运行 `uv run --locked python -m tankei_core <命令>`。`--version` 输出完整 Alpha 编号。参数或配置不合规退出 `2`；数据库连接、权限、结构或迁移检查失败退出 `3`，不输出底层错误细节。迁移与只读命令成功输出 `revision=N`，退出 `0`。

| 命令 | 前提与效果 |
|---|---|
| `upgrade --target 1` | 空模式建迁移记录表；已在 1 则核对，不重复建表 |
| `upgrade` | 从空或已知旧结构顺序迁移至当前版本；不自动降级 |
| `downgrade --target 1` | 从 2 撤下就绪视图，保留首条记录；目标 0 还会移除记录表 |
| `rebuild --confirm tankei_test` | 在同一事务内退到 0 再升到当前版本，仅限已知且无业务记录的可丢弃结构 |
| `check` | 应用角色核对全部版本、校验值、视图及权限，不隐式迁移 |
| `serve --port 8000` | 单进程，仅在启动校验通过后监听 `127.0.0.1`；前台用 Ctrl+C 停止 |

[服务](tankei_core/server.py)提供 `GET /health/ready`。每次通过线程池执行新的只读事务，正常返回 `200 {"ready":true}`，失联、版本或权限异常返回 `503 {"ready":false}`；不缓存、不信任代理头，不返回角色、异常或连接信息。[业务接口](../../contracts/README.md)使用独立短事务，在应用角色下核对身份及版本，不接公网。连接超时 3 秒、等锁 2.5 秒、单语句 5 秒；未做生产流量或限流测试。

## 结构与恢复

[迁移源](tankei_core/database.py)按顺序追加，不改已应用步骤。`tankei.schema_migrations` 是唯一权威记录，`tankei.core_status` 只投影最大版本；不能仅凭最大版本判断就绪。

| 字段 | 类型、约束与来源 |
|---|---|
| `revision` | `integer` 正整数主键，迁移位置从 1 连续编号；主键索引用于唯一性及顺序核对 |
| `checksum` | 非空 64 位十六进制文本，迁移器计算上行 SQL、零字节、下行 SQL 拼接的 SHA-256 |
| `applied_at` | 非空 `timestamptz`，数据库在写入时取 `clock_timestamp()`，记录该步应用时刻 |

结构 3 增加 `connections`（单向摘要和配对范围，应用无直接表权限）、`tasks`（来源和请求号唯一，保存原目标）、`events`（任务内序号唯一）。配对解析函数固定搜索路径、锁定有效身份；[接收](tankei_core/receipt.py)在同一事务插入任务和首事件。受理即时返回，没有需异步投递的结果。

| 追加结构 | 数据与运行行为 | 复测 |
|---|---|---|
| [4 · 恢复](tankei_core/recovery_schema.py) | 任务版本、状态、目标和待核对标志，变更请求、结果事件、逐条回执。单实例启动先把中断的运行中任务标为未知，不重放 | [A-05](../../docs/quality/a-05-recovery.md) |
| [5 · 权限](tankei_core/permission_schema.py) | 独立本人配对、一次确认及脱敏审计。撤销或冻结使未消费确认失效，恢复连接不能复活许可 | [A-06](../../docs/quality/a-06-permissions.md) |
| [6 · 预算](tankei_core/budget_schema.py) | 月额、任务额及调用账本。未知费用继续占用，迟到回执按原调用号核对；使用整数微元 | [A-07](../../docs/quality/a-07-budget.md) |
| [7 · 设备配对](tankei_core/device_schema.py) | 设备所有者、独立会话、单次邀请、设备指纹、绑定与最新连接代次。应用角色只可经限定函数办理，不能直接读写表 | [A-11](../../docs/quality/a-11-pairing.md) |
| [8 · 登录](tankei_core/device_login_schema.py) | 专用签发身份、短期验证及限次。只有签发方通过独立证明才可核发会话，应用不直接访问两表 | [本人验证](../../tests/test_core_device_login.py) |
| [9 · 停止查证](tankei_core/device_stop_schema.py) | 仅增设备安全函数，凭设备持有证明和原配对记录核对或确认停止，不下发任务或恢复执行 | [停止回执](../../tests/test_core_device_stop_sync.py) |
| [10 · 申请查证](tankei_core/device_claim_schema.py) | 按原设备持有证明和目标只读查证，未确认或旧绑定尚未释放时不放行 | [申请查证](../../tests/test_core_device_claim_status.py) |
| [11 · 短信许可](tankei_core/device_pnvs_schema.py) | 每个签发身份一份有期限的许可，限定目标、剩余次数和最近一次发送尝试；应用不可读写表或自行增额 | [隔离短信](../../tests/test_core_device_pnvs.py) |
| [12 · 重启恢复](tankei_core/device_resume_schema.py) | 仅显式托管的新登记写入恢复摘要；旧行保持空值。应用只能调用布尔校验函数，不能直接读写摘要 | [登记与重启](../../tests/test_core_device_login.py) |

数据库只供单个 Core 服务使用，不能让多个服务同时做启动恢复。权限和预算是内部模块，未串接真实执行。合测只离线读取[脱敏回放](../../docs/quality/h-01.md)，不需要启动进程。

迁移排他锁与业务共享锁互斥；DDL 和版本写入失败整体回滚，不做级联删除。停服务后再操作。降级与重建拒绝未识别的表、视图、索引、所有者或非空业务表；即使只有一条配对也不重置。结果不明先核对版本、任务和事件，保留原实例，用新夹具复现，不在原库试删。夹具正常退出仅清理自己新建的临时库。无真实数据备份或恢复能力。

实测路径见[启动单测](../../tests/test_core_startup.py)、[隔离库联测](../../tests/test_core_postgres.py)、[接单实测](../../docs/quality/a-04-receipt.md)及[功能卡](../../docs/features/core/README.md)。

## A-08 本地执行

[执行器](tankei_core/execution.py)仅供隔离测试内部调用，不增加 HTTP 执行端点或常驻调度器。它先消费精确的一次性批准，再调用[恢复模块](tankei_core/recovery.py)通过任务行锁争取 `accepted → running` 单次执行权；并发失败者不能重复调用工具。任务状态与 `started` 事件在同一事务提交。许可消费和执行认领是相邻的独立事务，之间如停止则会拒绝执行且该批准已消费。

仅内置固定虚构样例 `LocalMapTool`；每条结果标明本地夹具来源、UTC 观察时间、工具调用次数和手机申请次数。没有真实地图网络访问、手机、模型或计费动作。超时或结果无法持久化时写为未知 / 待核对；不重复执行工具。隔离数据库验证见[A-08 记录](../../docs/quality/a-08-execution.md)。

## A-09 手动取件

[MuseConnector](tankei_core/muse.py) 是本地回环客户端，不是对外聊天服务。用可信宿主的 `Origin` 和对应短期配对构造实例，`submit(chat, message_id, goal)` 提交，`collect(chat, task_id)` 手动取回。无待取事件时返回 `None`，成功时返回该事件的 `Receipt`，失败按 `ConnectorError` 类别处理。不得从对话正文构造身份、替换收件方或把配对值交给模型。

`009.3` 支持分步取件：`prepare(chat, task_id)` 只读，`confirm_saved(chat, task_id)` 从已绑定的 `ReceiptStore` 查证独立收件记录，不重发正文。两者都重新核对原配对和任务。没有可信宿主回执就保持待签收，不要改用 `collect` 补发。见[回环对话验证](../../docs/quality/a-09-conversations.md#本机结果)。

[专项测试与真实联测条件](../../docs/quality/a-09-muse.md)覆盖回环 HTTP、单次授权和本地工具，真实宿主需另行提供[接收契约](../../contracts/README.md#原会话连接器)。本机 Alpha 不可作为公网服务运行，也不要求提供个人账户凭据。

`009.2` 的[只读侧聊检查](tankei_core/muse_probe.py)只依赖两个读取方法，未装载设备 SDK；`009.3` 的分步取件另走 `MuseConnector`。`probe_side_chats(link, sides, is_current=...)` 由隔离宿主传入批准的侧聊对和持续授权检查，返回两个无标识的 `Observation`。这不是任务连接器。用 `test_core_muse*.py` 运行原连接器与合成订阅自测，无需真实账号或设备。

## A-10 断线恢复与单次提醒

`011.1` 在同一原会话配对下提供两个入口。重连后用 `resume(chat, after=...)` 分页查看待取事件，不需要本地任务列表，不发送或确认。可信宿主单次唤醒时调用 `notify_pending(chat, is_current=...)`，先查已存回执，未收到的才交付，回读匹配后才确认。每次仅处理首页，后续唤醒从尚未确认的第一项开始。没有常驻任务。

见[复现与联测边界](../../docs/quality/a-10-muse.md#复现)。独立 HTTPS 样例只验证取件，不能作为可信宿主或提供聊天回执。

## A-11 独立模块

[独立工厂](tankei_core/device_lab_app.py)仅用于本机回环 TLS 测试，设备接口拒绝明文、查询串、网页来源和 Cookie。默认 `serve` 不挂载配对路由、不开 WebSocket。`test_core_device_wss.py` 还需 PATH 上的 OpenSSL 3 CLI（本机 3.6.2）及开发依赖 `websockets==17.4`。测试创建临时证书，仅本次客户端信任，核验主机和证书，不修改系统信任，不接真机。

```powershell
uv run --locked --offline python -B -m unittest discover -s ../../tests -p "test_core_device_*.py" -v
```

- [DeviceEnrollment](tankei_core/device_enrollment.py)：管理与设备凭据分离。一次性手输码与二维码载荷共用一份邀请，五分钟是实验值。`confirm` 不直接绑定；设备 `bind` 成功才有绑定，回执不明只能 `restore` 原申请。暂停即停报，回执另记，撤权不复活原绑定。
- [DeviceLab](tankei_core/device_lab.py)：每个绑定独立验证持有证明，首次连接和重连均按数据库代次判定。摘要仅含设备、代次、序号、连接、接收时间、电量和供电状态；心跳不刷新采样。HMAC 验证材料及快照仅在进程内，实验缓存一小时；重启后须重新证明身份，不能沿用旧代次。
- 结构 7 至 11 随隔离库迁移；降级和重建只允许空库，非空时保留数据并停用实验入口。旧 SQLite 和内存实现仅作回归。测试身份仅供隔离验证；设备冻结不是全系统冻结。见[分项复测](../../docs/quality/a-11-pairing.md)。
- `claim-status` 仅接受原申请设备的证明，查回当前阶段和原申请号，不续期、不绑定、不签发凭据。设备提交绑定前仍须重新通过数据库的实际检查。
- 设备用原申请、目标和自身凭据调用 `stop-status` 查询停止状态，先在本机保存暂停，再用 `local-stop` 确认。此路径不依赖设备是否已收到绑定答复。丢回执时只查原记录，重复确认不会更新时间。浏览器只能请求暂停，不能替设备回执。

## 隔离库首次登记

`010.29` 的 [OwnerSetup](tankei_core/device_owner_setup.py) 只由独立的本机测试宿主调用。没有 HTTP 登记入口，不读取本机账号或密钥。每个试验使用全新的 PostgreSQL 16 隔离库和随机测试口令。

1. 操作端两次提供一致的临时口令（可打印、至多 128 个字符，去除两端空白后至少 12 个字符）。内存中生成 Argon2 验证值和独立的 `TANKEI Lab / Setup-……` 条目。登记有效期五分钟，取消、过期或提交一次即失效。
2. 用同一个隔离库的迁移角色与应用配置调用 `confirm`。应用角色不能自行开户。串行核对库中尚无所有者，包括冻结或未完成初始化的旧身份。按数据库时钟验证动态码，同一事务写入所有者、签发凭据摘要和已消费时段；结果不明不重放。
3. 成功只返回本次运行的登录服务、所有者引用和可选短信路由摘要。不会分配发送许可、申请云凭据、签发登录会话或配对设备。使用模拟短信接口时，测试宿主另行核准回环路由的单次许可。登录必须用新的动态码。

**复现。** 在 `services/core/` 运行 `uv run --no-env-file --locked --inexact --offline python -B -m unittest discover -s ../../tests -p test_core_device_login.py -v`，再按[管理页说明](#本人验证与浏览器联测)跑 Chrome 联测。试验结束销毁临时库。默认不托管，进程退出后材料不可恢复，不能将此入口当成生产账号初始化或恢复工具。继续保留原短信占用记录。

## 隔离身份重启恢复

`010.31` 只在测试宿主显式传入 `retain` 时保留合成身份。普通 Core、首次登记默认路径和 `Trial-Login.cmd` 都不启用托管。没有新增 HTTP 路由或自动恢复操作。

1. 宿主预先准备独占的私有目录，另行提供 32 字节随机密钥。[OwnerStore](tankei_core/device_owner_store.py) 使用锁定版本的 `cryptography` Fernet 密封所有者编号、签发材料、Argon2id 验证值及验证器种子。文件不含明文密码、短信验证码、云凭据或宿主密钥。独占创建、刷盘和读回一致才确认；不覆盖已存在的文件。
2. [登记](tankei_core/device_owner_setup.py)在单一所有者事务内写入与身份材料和短信路由绑定的摘要。托管失败或确认时已超时则回滚。文件和数据库并非同一事务；孤立文件不能用于登录，结果不明时保留原件、核对原库，不重试登记。
3. 新进程用应用角色调用 `resume_owner`，核对密封材料、原路由及原库中仍有效的签发身份。只读核对成功只重建登录服务，不创建会话、不调用短信、不重置限额。丢失密钥、材料不符、身份冻结或已撤销均停止，不能切换路径补登。

**复现。** 完成上面的依赖同步，在 `services/core/` 运行以下两组，或使用完整 Core 套件。父进程只充当临时密钥提供者和测试手机，两个 `spawn` 子进程先后退出，使用同一隔离库。再用[浏览器联测](#本人验证与浏览器联测)验证重新载入的签发身份。

```powershell
uv run --no-env-file --locked --inexact --offline python -B -m unittest discover -s ../../tests -p test_core_device_owner_store.py -v
uv run --no-env-file --locked --inexact --offline python -B -m unittest discover -s ../../tests -p test_core_device_login.py -v
```

另一个独立用例仅重启[夹具](../../tests/test_core_cluster.py)自身新建的 PostgreSQL 16。重启前核对临时目录、实例数据目录和端口，重启后确认数据库进程启动时间变化、登录次数和已用动态码时段不变，注销的会话仍然失效。密钥切换演练只向另一个新目录写入新副本，单独核对两把临时密钥；不删除或撤销旧副本。

**边界。** 宿主和目录的权限隔离是前提，Windows ACL 需由宿主保证。测试结束销毁目录、密钥与数据库。密封文件即使换目录也不得提交。正式密钥来源、轮换和吊销、备份、整机重启和遗失验证器后的独立恢复未验收；不要在此夹具中使用真实材料。

## 密钥托管与恢复

`010.32` 增加[宿主交付](tankei_core/device_owner_keys.py)、[双份托管与换代](tankei_core/device_owner_custody.py)。只供隔离宿主显式调用；普通服务和登录试验仍不启用，未增加网络接口或迁移。参见[正式方案候选和恢复手册](../../docs/plans/2026-12-30-owner-custody.md)及[验证记录](../../docs/quality/a-11-pairing.md#01032-密钥托管与恢复)。恢复服务不等于登录成功，也不等于从旧数据库恢复业务。

在 `services/core/` 使用上面的隔离环境和 PostgreSQL 16。用例自行创建临时密钥、模拟收件箱与空库，禁止传入真实密钥。

```powershell
uv run --locked --offline --inexact --no-env-file python -B -m unittest discover -s ../../tests -p test_core_device_custody.py -v
```

在 Linux 仓库根目录以有 systemd 用户会话的普通用户单独执行 `python3 -IB tests/test_owner_credentials_linux.py -v`。依赖本机 systemd、`systemd-creds` 和 `bwrap`。用 `LoadCredential=` 在临时用户单元校验只读交付；宿主加密另在两个断网的临时文件系统中验证，只有 `/usr` 只读共享。没有现成环境则不运行这项、登记未测，不能拿模拟调用代替。不会安装常驻服务或把测试凭据用于实际登录。

`010.33` 另测[系统单元只读交付](../../docs/quality/a-11-pairing.md#01033-系统单元交付)：在同一 Linux 环境、仓库根目录运行 `python3 -IB tests/test_owner_system_unit_linux.py -v`。要求用户运行时目录支持 POSIX ACL。用合成材料、真实只读挂载和内核 ACL，模拟 `root` 属主字段，不请求管理员权限。[服务器权限复测](../../docs/quality/a-11-pairing.md#服务器权限复测)另用 6 个真实临时单元验证读取边界，仅用非密钥标记。实际系统管理器加密交付另测。

`open_host_owner` 与 `load_owner_keys` 的可选关键字 `system_unit` 只接受可信启动配置指定的系统服务名。指定时严格核对单一运行槽的路径、只读挂载、属主和完整 ACL；不允许维护密钥或自动回退。未指定时仍要求目录和文件归进程有效用户且权限分别为 `0500`、`0400`。见[两种只读布局](../../docs/plans/2026-12-30-owner-custody.md#两种只读布局)。

## 本人验证与浏览器联测

仅 [create_console](tankei_core/device_console.py) 挂载浏览器入口。`create_app`、静态站和离线 Alpha 不加载此入口。实验密码、签发材料、短信收件箱与验证器种子由隔离测试在内存创建；校验算法实际执行，不使用真实账号或外部短信服务。单一签发身份与设备所有者关联，不接受客户端选择身份。登录有效期由数据库决定，Web 72 小时、App 15 天；查询和心跳不续期。主动重验密码并成功返回才换发，旧会话同时失效。密码入口、验证尝试、主动续期分别限次；五分钟窗口、三次上限及 TOTP 上一时段容差仅为本机参数。没有生产密钥托管、正式登录凭据、应急 PIN 或跨服务冻结入口。

先完成 `uv sync --locked` 与[被控端构建](../../apps/controlled/README.md#本地复现)，准备好 OpenSSL 3、JDK 17 的 `JAVA_HOME`、Node.js、Chrome 和可通过 `NODE_PATH` 解析的 Playwright。在 `services/core/` 运行下列**独立**测试，不自动计入 `test_core_*.py`：

```powershell
$env:TANKEI_TEST_ZXING = (Get-ChildItem -LiteralPath "$env:USERPROFILE/.gradle/caches/modules-2/files-2.1/com.google.zxing/core/3.6.0" -Recurse -Filter 'core-3.6.0.jar' | Select-Object -First 1).FullName
uv run --locked --offline python -B -m unittest discover -s ../../tests -p test_device_console_browser.py -v
```

测试校验 JAR 的 SHA-256，用被控端的 Java 解析器直接读取管理页 QR，并比对手输码。Chrome 仅访问随机本机端口；Playwright 的请求上下文在本次子进程中额外信任夹具的临时证书，经过 HTTPS 获取响应，不关闭证书验证。输入只通过临时匿名管道传递，不写参数、日志、截图或磁盘。模拟端从 WebSocket 发合成读数，管理页面实际发起配对确认、暂停和撤销，只有设备端能给出停止回执。所有临时监听和数据库随测试停止。

上面是未设置 `TANKEI_TEST_AVD` 的默认路径，发送端为 Python。[模拟器路径](../../apps/controlled/README.md#模拟器与管理页联测)改用 Node Lab 独立发起 HTTPS 申请、查证、绑定与停机回执，不发送合成读数。仅此路径由[测试驱动](../../tests/test_device_lab_emulator.py)挂载临时的单次图片传递端点，检查请求来源和本轮仪器进程的持有证明。该端点不在 Core 工厂中，不允许站点或真实服务复用。两种测试串行执行，分别留证。

浏览器套件包含两个独立用例。`test_synthetic_console` 使用默认不托管的身份和内存收件箱，按上述选项选择设备端。`test_pnvs_console` 从密封材料重新创建登录服务后才挂载页面，始终使用 Python 模拟设备和单次短信许可，向本机 HTTPS 替身提交表单。仅从替身取得验证码，并核对收件目标、发送流水及剩余额度。单独复测后者时，在上述命令末尾追加 `-k test_pnvs_console`。

## 阿里云号码认证

`010.21` 选用号码认证服务（PNVS）的[短信验证码 API](https://help.aliyun.com/zh/pnvs/developer-reference/api-dypnsapi-2017-05-25-sendsmsverifycode)，不走运营商一键登录。**默认未启用。** [登录模块](tankei_core/device_login.py)只能在本机收件箱 `deliver` 与显式注入的 [PnvsSms](tankei_core/device_pnvs.py) 中选一个，不自动切换。常规服务不读取云凭据、不挂载登录入口。

1. 号码、配套赠送签名及模板由服务端固定，不接收页面传入的目标。当前仅支持中国内地号码、[登录/注册模板 `100001`](https://help.aliyun.com/zh/pnvs/user-guide/sms-authentication-service/) 和变量 `code`、`min`。以控制台实际可用签名和模板变量为准，不能套用历史示例签名。凭据接口只接受宿主在内存提供的临时 STS 材料，发送动作仅需 `dypns:SendSmsVerifyCode`，不内置账户或长期密钥。
2. 每次登录由 Core 生成六位验证码，数据库仅保留与本次挑战绑定的校验值。密码通过后再次核对签发身份、冻结、挑战及许可期限。许可绑定号码、签名和模板的带密钥摘要；默认没有许可，应用不能自行授权。Web 和 App 共用 60 秒间隔，先在独立事务扣一次发送额度，再发请求。
3. 只向固定 HTTPS 主机发送一次 `SendSmsVerifyCode`。[ACS3](https://help.aliyun.com/zh/sdk/product-overview/v3-request-structure-and-signature) 签名覆盖实际表单字节，URL 不带参数。不跟随跳转，关闭自动重试和验证码回传。只认 HTTP 200、业务成功、匹配的 `OutId` 和非空 `BizId`；请求失败或结果不明不放行、不自动补发或退还额度。额度是尝试次数，不是运营商账单。
4. 受理不等于送达或登录。验证码由 Core 校验，不调用云端代验。挑战自创建起五分钟有效；还要校验独立动态口令，冻结或超时不签发会话。

**`010.22` 临时凭据。** 宿主通过 `AliyunSts.from_credentials` 传入 [AssumeRole](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-assumerole) 返回的 `Credentials` 字典，含 `AccessKeyId`、`AccessKeySecret`、`SecurityToken`、`Expiration`，不传整个响应。只接收 `STS.` 开头的临时 ID 和 UTC 到期时间。直接构造时也须提供带 UTC 时区的 `expires_at`。此模块不申请凭据、不读取本机云配置。校验只判断格式和本地时效，不能证明云端已授权。

Core 每次取用宿主提供的凭据，在扣减发送次数前拒绝过期或剩余不超过 30 秒的凭据。30 秒是本地余量，不是云端限制。拒绝不消耗短信额度，登录入口的尝试限次仍生效；不自动刷新、重试或切换为长期密钥。

在 `services/core/` 运行 `uv run --locked --offline python -B -m unittest discover -s ../../tests -p test_core_device_pnvs.py -v`。使用合成身份、临时库和本机 HTTPS 替身；不需要云账号、真实号码或短信。实发前须核对签名模板、最小发送权限、凭据托管和费用上限，另获本人授权。见[验证记录](../../docs/quality/a-11-pairing.md)。

### 短信角色预检

`010.23` 的[独立宿主适配](../../scripts/pnvs_role.py)不随 Core 启动。仅在受控宿主已从安全存储显式配置 RAM 用户的 `StaticAKCredentialsProvider` 时，由宿主调用 `prepare_sms_role(provider, role_arn)`。宿主不得省略任一凭据字段或依赖环境变量。入口拒绝通用凭据客户端、长期密钥字符串和 SDK 调试模式。不要在登录请求内重复换取。函数会调用云端 STS，**下方离线测试除外**。

1. 由运维侧核对专用角色的[完整 ARN](https://help.aliyun.com/zh/ram/developer-reference/api-ram-2015-05-01-getrole) 和信任关系，保留角色名的大小写。用户仅需要对指定角色的 `sts:AssumeRole`，角色仅需要 `dypns:SendSmsVerifyCode`。按[接口授权信息](https://help.aliyun.com/zh/pnvs/developer-reference/api-dypnsapi-2017-05-25-sendsmsverifycode)，该动作资源为 `*`，不能代替 Core 对收件目标和次数的限制。
2. [身份查询](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-getcalleridentity)仅允许同账号 `RAMUser` 进入下一步。[角色扮演](https://help.aliyun.com/zh/ram/developer-reference/api-sts-2015-04-01-assumerole)请求固定会话策略和 900 秒时长。返回的角色和本次随机会话须匹配；剩余时间须大于 30 秒且不超过 930 秒，后者含 30 秒时钟容差。
3. 失败返回 `None`，保持短信关闭；成功仅得到内存中的 `AliyunSts`，由宿主交给 `PnvsSms.credentials`。获取凭据不批准发送、不保证实际权限有效，也不代表用户已收到短信。禁止打印请求、返回体或凭据。

在 `services/core/` 独立运行[SDK 离线复测](../../tests/test_pnvs_role_sdk.py)。固定的四个可选包均为 Apache-2.0，不加入常规 Core 依赖。首次准备依赖须访问 PyPI（去掉 `--offline`）；测试本身不访问云端。

```powershell
uv run --locked --inexact --offline --with alibabacloud-sts20150401==1.2.0 --with alibabacloud-tea-openapi==0.4.10 --with darabonba-core==1.0.11 --with alibabacloud-credentials==1.0.13 python -B -m unittest discover -s ../../tests -p test_pnvs_role_sdk.py -v
```

### 本机 STS 验证

`010.25`：仅由本人在可信的 Windows 电脑上运行。先完成上面的离线复测，确保 `uv` 可使用已缓存的依赖。关闭共享、录屏和终端记录，双击 [Check-STS.cmd](../../scripts/Check-STS.cmd)。不要将任何输入写在命令行、环境变量、配置文件、截图或聊天里。

1. 在 RAM 角色详情中，使用 **ARN** 旁的复制按钮，粘贴整行 `acs:ram::<账号ID>:role/<角色名>` 后按回车。不要手拼、改大小写或只填角色名。
2. 从安全保管处依次输入该角色信任的 **RAM 子用户** 的 AccessKey ID 和 AccessKey Secret，各按一次回车。不要使用主账号。三项均不回显，缺少材料可按 `Ctrl+C` 取消。
3. **第三次回车将请求云端 STS。** `--offline` 只限制 `uv` 准备依赖，不限制身份验证联网。先查调用身份，同账号 RAM 用户通过后才尝试换取 15 分钟的受限角色。程序不保存凭据、不启动登录服务、不发送短信。

只反馈最后一行 `STS_` 状态，不转发终端原文。`STS_OK` 仅表示本次身份与角色验证成功，不证明短信可发、送达或收费。没有状态码时仅反馈“未显示状态码”。

| 状态 | 下一步 |
|---|---|
| `STS_INPUT_ARN` | 第 1 项：格式错误时从角色详情复制完整 ARN。若提示与本机指定角色不一致，按下节核对联测配置，不要改写 ARN |
| `STS_INPUT_ID` | 第 2 项：只粘贴被授权子用户的 AccessKey ID，不是用户 ID 或账号名 |
| `STS_INPUT_SECRET` | 第 3 项：只使用与上一项配套的原始 AccessKey Secret，不使用遮盖值。找不到原值就停止，不要发截图 |
| `STS_CANCELLED` / `STS_SETUP` | 已取消或运行条件不符。核对是否在交互式终端运行 |
| `STS_IDENTITY` / `STS_ROLE` | 身份查询或同账号检查、角色换取或响应检查未通过。也可能是网络问题，不能仅据此扩大权限 |

前三种均在联网前退出。输入不会回显；粘贴不生效时用终端菜单的「粘贴」，每次只粘贴一项。旧版的 `STS_INPUT` 无法区分字段，请关闭旧窗口后重新运行当前脚本。

### 单次短信联测

**本轮已结束。** 2026-12-30 本人确认收到短信且账单符合预期。单次许可已用完（1/1），保留占用记录，不再运行发送工具。以下为联测流程记录，不是新的发送授权。正式登录仍需单独验证。

`010.26` 的 [Windows 入口](../../scripts/Trial-SMS.cmd)是独立的本人操作工具，区别于上面的纯身份预检。**最后确认会实际发起一次可能计费的请求。** 默认不启用，公开仓库不含本机限制文件，不要用测试夹具生成真实配置。不会开放 Web 接口、要求输入收到的验证码、签发会话或连接设备。

**角色核对。** 预检不读取联测配置，联测另要求本机 `role` 与已批准的专用角色 ARN 中 `:role/` 后的名称逐字一致。以 ARN 中的大小写为准，不按控制台显示名推断。`010.27` 起，格式错误和指定角色不一致分别提示；两者都在读取密钥前停止。若不一致，先核对配置来源，不改云权限或换用其他角色。

**离线回归。** 仅运行以下命令，不运行联测入口。在 `services/core/` 使用上面的依赖、回环测试所需的 OpenSSL 和本机 PostgreSQL 16。测试使用合成身份、本机 HTTPS 和独立临时目录。

```powershell
uv run --no-env-file --locked --inexact --offline --with alibabacloud-sts20150401==1.2.0 --with alibabacloud-tea-openapi==0.4.10 --with darabonba-core==1.0.11 --with alibabacloud-credentials==1.0.13 python -B -X utf8 -m unittest discover -s ../../tests -p "test_pnvs_*.py"
```

**仅限本人实测。** 在已授权且已准备好本机限制文件的原工作区操作。关闭录屏、共享与终端记录，不把输入或截图发到聊天。仅在未尝试过、收件目标为本人且确认计费后继续。

1. 在号码认证服务的[短信认证参数配置](https://help.aliyun.com/zh/pnvs/user-guide/sms-authentication-service/)查看赠送签名名称、赠送登录模板 `100001` 及变量 `code`、`min`。核对[短信认证 API 按量价](https://help.aliyun.com/zh/pnvs/product-overview/product-pricing)和账号实际计费条件，估算本次费用上界。不要点快速测试。
2. 双击 `Trial-SMS.cmd`，按提示输入签名名称、模板编号、核对过的费用上界（元）、本人手机号两遍和**新设的本次临时口令**两遍。不要使用已有账号密码。费用检查只比较本人输入和本地上限，不查询账单，也不是云端限额。
3. 在同一窗口按上节方式输入专用角色 ARN 和配套的子用户凭据。上次 `STS_OK` 不会留下可复用的身份。换取成功后，输入大写 `SEND` 并回车才会进入发送流程；不确定就取消。确认后等待临时数据库正常关闭，不重开、重试或改用其他渠道。
4. `SMS_ACCEPTED` 表示接口受理，另核对本人收件及账单。`SMS_UNKNOWN`、`SMS_LOCKED`、确认后中断或无状态码均不得补发，先查号码认证服务的发送记录。只反馈状态、是否收到、费用是否符合预期，不提供验证码、手机号或凭据。`SMS_SIGN`、`SMS_TEMPLATE`、`SMS_COST`、`SMS_PHONE`、`SMS_PASSWORD` 表示输入不合要求；`STS_` 见上节，`SMS_SETUP` 表示准备未完成，`SMS_CANCELLED` 表示已取消。

**边界。** 本机独占记录先于数据库许可创建，使用固定路径，跨窗口、进程重启和临时库清理保留。仅记录已占用，不证明请求已发出。不要删除、恢复旧副本或更换工作区重复测试。数据库仅保留目标与挑战的校验值，Core 验证临时口令后先扣减许可再提交，禁止自动重试。停止使用时退出入口，保留占用记录。

## 本机三重登录联测

**本轮已结束。** 本人已确认[登录与注销通过](../../docs/quality/a-11-pairing.md#01030-本机三重登录联测)。两轮各自的短信许可均已占用，请保留记录，不再运行两个实发入口。下列步骤仅供核对原流程，开发复测使用本节末尾的离线命令。

`010.30` 的 [Trial-Login.cmd](../../scripts/Trial-Login.cmd) 使用临时身份和本机 PostgreSQL 16，直接调用 Core 验证密码、短信及独立动态码，核对会话后立即注销。不开管理页、不配对、不接入正式账号。与上次只查收件的 `Trial-SMS.cmd` 不共用发送许可，**不要再运行旧入口**。公开副本缺少本机许可，不能实发。

**本人操作。** 只在获准的原工作区进行，关闭录屏、共享和终端记录。准备独立验证器，确认本轮本人号码、赠送签名、登录模板 `100001` 和实际计费上限。不能确认费用时不要发送，程序只比较输入金额，不查询或限制云端账单。

1. 双击新入口。按提示输入签名、模板、单次费用上界（元）、本人手机号两次、新设的临时口令两次（12 至 128 个字符，不复用旧密码）。第二次输入也用于 Core 登录验证。按[本机 STS 验证](#本机-sts-验证)输入角色与子用户身份，第三项回车后联网换取临时身份，**此时未申请短信**。
2. 用验证器添加当前的 `TANKEI Lab / Setup-……` 临时条目，在电脑登记窗口核对一次动态码。二维码五分钟内有效；登记不匹配、过期或取消不发送。请保留该条目到本次登录结束，不使用先前自检的 `Test-……`。
3. **只有要实发时**，在两分钟内于隔离登录窗口输入大写 `SEND`，点击「发送一条短信」。确认前可按 Esc 取消。请求受理后，在同一窗口填写短信验证码及登记后刷新的动态码，再点「登录并注销」。挑战从发起时计五分钟，最多核对三次；输错只核对原短信，不另发。不要强制关闭终端。
4. 等程序清理临时库，只移除本次同名验证器条目。只反馈最后一行状态、是否收到和账单是否符合预期。不要提供号码、身份材料、口令、验证码、二维码或截图。

`LOGIN_OK` 要求登录后会话有效、注销成功且原会话已失效。`LOGIN_SETUP`、`LOGIN_CANCELLED`、`LOGIN_ENROLL` 表示环境未就绪、取消或登记失败。`SMS_` 输入提示及 `STS_` 见上节。`LOGIN_STOPPED`、`LOGIN_CODES`、`LOGIN_EXPIRED` 表示受理后停止、验证码核对未通过或过期；`LOGIN_SESSION` 未证实会话或注销结果。`LOGIN_LOCKED`、`LOGIN_UNKNOWN` 或确认后中断均按已占用处理。**发送确认后无论结果如何都不重开、不补发、不移除记录。** 受理、收件、登录、计费分别记录。

**开发复测。** 使用[单次短信联测](#单次短信联测)的 `test_pnvs_*.py` 命令，需要 Tk。测试用独立临时目录、合成身份和回环 HTTPS 替身，不运行真实入口。另按下节复测验证器与 Core。

## 本机验证器自检

`010.28` 的 [Windows 入口](../../scripts/Check-TOTP.cmd)只核对独立验证器兼容性。需要已准备好的 Core 环境、`uv` 和带 Tk 的 Python；不用账号、数据库、短信或云端凭据。启动时只用本机缓存，不开监听端口。二维码和输入仅在本机窗口处理，不导出到文件或剪贴板。

1. 停止共享屏幕后双击 `Check-TOTP.cmd`。用验证器添加当前窗口的 `TANKEI Lab / Test-……` **临时**条目，不替换已有条目。若不希望临时条目同步，使用本地离线验证器。
2. 在电脑自检窗口输入该临时条目的 6 位动态码，点击「核对」。不要用短信验证码、其他账号的动态码或任何已有密钥。五分钟到期，最多核对三次，按 Esc 可取消。
3. 仅反馈终端的 `TOTP_` 状态，不发二维码、动态码或截图。结束后按照终端提示，只删除本次同名临时条目。`TOTP_OK` 表示本机核对匹配；`TOTP_EXPIRED` 已过期，`TOTP_LIMIT` 未匹配达到上限，`TOTP_CANCELLED` 已取消，`TOTP_SETUP` 环境或窗口异常。

自检使用本机时间，与[登录模块](tankei_core/device_login.py)共用当前和上一时段的判断。实际登录只取数据库时间，重复使用由数据库拦截。测试不会持久绑定验证器、登录账号或开通设备权限。

**自动复测。** 在 `services/core/` 使用[浏览器联测](#本人验证与浏览器联测)相同的 `JAVA_HOME`、`TANKEI_TEST_ZXING`，执行 `uv run --no-env-file --locked --inexact --offline python -B -X utf8 -m unittest discover -s ../../tests -p test_device_authenticator.py -v`。隐藏窗口使用合成输入，Java 只从匿名管道取得临时内容。另跑 `test_core_device_login.py` 核对签发与防重用。
