# 协作与交接

这里只接受项目所有者授权的协作。[工程仓库](https://github.com/Yu-xiaohei/TANKEI)公开可见，项目为个人自用，未授予开源或再分发许可。维护人和私密报告入口由项目所有者指定，不在公开讨论中提交私人材料。

按[项目命名规范](assets/brand/README.md#项目命名与文字标识)使用全大写 `TANKEI`。提交前核对文档、界面和仓库链接；引用既有技术标识时保留实际大小写。

以下是责任角色，不是已经开通的平台权限。未经本人授权不合并、不发布、不做破坏性变更。跨模块改动由相关负责人共同复核；意见不一致或负责人无法联系时暂停受影响部分，保留交接记录交本人决定，不自行接替审批。

| 路径 / 模块 | 谁负责 | 需要谁复核 |
|---|---|---|
| `scripts/`、`tests/`、`docs/work/` | 工程维护 | 对应模块负责人，验收口径变更由本人决定 |
| `contracts/`、`services/core/` | 核心服务 | 连接适配、权限治理 |
| `apps/controlled/`、`packages/device-wire/` | 被控端 | 核心服务、主控、权限治理 |
| `docs/design/`、`packages/design/`、`apps/controller/`、`apps/web/` | 界面设计 | 两端负责人和本人 |
| 设备、记忆、监护与部署 | 各自模块负责人 | 权限治理和本人；不得自批扩权 |
| 发布、预算与重要变更 | 项目所有者 | 他人只提供建议与证据，未指定替补 |

## 从认领到交付

1. 阅读[快速开始](docs/development/quickstart.md)、相关模块和[任务清单](docs/work/tasks.json)。检查工作树、既有认领与前置项。一项只设一个负责人。获准开工且前置项都完成后，按[进度字段](scripts/README.md)标为 `active`。若阻塞则写明原因、影响和解除条件，先排障复测，不覆盖他人进度。
2. 确定可观察的结果、失败用例、证据路径和不做的范围。真正开发新功能时才按顺序登记[编号](docs/版本日志.md)。新工作分支从已核对的基线建立，如 `codex/a-01-theme`。一个可独立验证的改动对应一次提交，标题格式 `类型(范围): 变更结果 (工作号)`。未授权不创建提交或推送。
3. 先写失败用例，再完成最小变更。更新功能卡与验证证据；进度变化按[工具说明](scripts/README.md)重新生成。执行 `node scripts/prepare.mjs` 和相应产品检查，检查差异及私有资料排除。合并前需相关负责人核对，有风险的改动须本人同意。
4. 交接说明：工作号、分支及提交（没有则注明）、实际改动、证据、失败与未测、阻塞、下一项、需要的批准。仅在授权范围内同步。遵守[行为准则](CODE_OF_CONDUCT.md)与[安全报告](SECURITY.md)。
5. 退出或撤回时，交代未决动作和仍在使用的文件，协调负责人后更新状态。已合并内容按影响范围另提回退变更，复测后再交付，不强制覆盖历史。

## 进度与 Git 同步

以工作号串联[开发任务](docs/work/development.md)、[开发自测](docs/work/self.md)、[集成测试](docs/work/integration.md)和[产品验收](docs/work/acceptance.md)。进度页给出当前结论，功能卡说明实现范围，验证记录保存可复测的细节，版本日志按实际交付留档。相同事实只维护一份详细记录，其他入口链接过去。四类结果各自登记，禁止用模拟、可行性小测或单块确认替代真实联测和阶段验收。

| 时点 | 当次更新 | 对齐要求 |
|---|---|---|
| 开工、范围变化、阻塞或解除 | [任务源](docs/work/tasks.json)、实施计划、相关功能卡 | 工作号、负责人、前置项、实现边界；新功能先登记功能号。阻塞写明影响和解除条件 |
| 可验证的改动或修复 | 代码、测试、模块说明和[验证文件登记](docs/agent-files.md) | 分端写实测环境、失败与复测、未测项。涉及共享规则时同步设计或接口文档 |
| 转验收、退回或本人通过 | 任务源、项目首页、功能卡、验收记录及[版本日志](docs/版本日志.md) | 核对功能号、完整版本、适用端、证据和下一步。自测通过不代替本人验收，退回后移除通过标记；发布另计 |

每个节点按以下顺序同步，不攒到整个阶段结束：

1. 更新任务源和对应文档，按工作号、清单号、完整版本、实测环境、结论与前置项核对。失败保留证据，退回后同步撤销受影响的通过标记。
2. 执行 `node scripts/prepare.mjs --write` 和 `node scripts/prepare.mjs`，核对四份生成清单、页面、相关产品测试和暂存差异。进度页交互变动另跑 `node tests/test_work_web.cjs`。
3. 提交已授权的工作分支。推送前按[工具说明](scripts/README.md)运行 `node scripts/check-history.mjs`，核对实际推送范围，路径检查失败或授权不足时停止。获准推送后用 `git ls-remote --heads origin <分支>` 对照 `git rev-parse HEAD`，一致才记为 Git 已同步；失败不强推。
4. 同步[开发站工程进度](https://dev.tankei.yunobase.com/progress/)。2026-12-22 本人已将该路径纳入常规授权。核对公开字段、隐藏阻塞详情，按本机发布记录隔离预览；只允许该页变化，保留上版再切换。无内容变化时只复核、不重复发布。通过公网 HTTPS 回读，比对发布页摘要、任务数、状态、版本与依赖。失败时按记录回退，分别报告 Git 和线上状态，不能用推送成功代替上线验证。

APK、截图、私有记录和运行配置留在本地。此授权不含合并主分支、修改其他页面或路由、部署业务服务或发布应用。没有发布环境时标注“开发站待同步”，不把发布凭据带进仓库。

## 人工测试安排

在已授权范围内连续推进。完成底层模块、提交 Git 或同步进度站都不是等待节点；前置已满足且无需本人决定时，直接继续下一项。确实需要本人确认、额外授权或排障后仍受阻时，说明受影响的工作和最小操作，先推进其他可独立完成的部分。不得代签验收或越过阶段门槛。

先按工作号分别自测和联测，再把同一环境、同一体验路径且互不依赖本人结论的相邻小模块交给本人一次测试。按[人工合测](docs/quality/README.md#人工合测)提供一份入口和反馈单，逐项记版本、范围、结论和复测。不得用整批通过替代未测项、跨过前置审批或等到阶段末才测试。

## 可直接复用的记录格式

**问题 / 功能提议**：标题与工作号；影响谁；当前行为与期望；环境、版本和最小复现；影响与等级；合成样例；不在范围内的事；验收条件和负责人。涉及隐私走私密渠道。

**变更评审**：关联任务及规则；前后差异与取舍；受影响的端、接口与兼容性；权限、费用与数据变化；已跑命令和证据；未测和风险；停止、恢复及回退；需本人验收项。不要把未执行的检查打勾。

## 第三方材料台账

| 本次接触的材料 | 来源及状态 | 处理 |
|---|---|---|
| 工程准备命令与进度页 | Node.js 内置模块、浏览器原生控件；无新增运行包 | 不随工程打包运行时 |
| [A-09 Poppy 独立实验](docs/quality/a-09-poppy.md) | `jose` 6.3.1（MIT，无传递依赖）用于本机 JWT 验证；官方 Poppy Company 校验器 `1eef4ecc`（Apache-2.0）作独立测试代理 | [独立锁文件](scripts/muse-poppy/package-lock.json)；Node 24 已验证。官方工具仅从固定提交单独准备，不打包；换版本须重审规范、文件摘要和整组互操作。可停用，不改变 Core 或工程自检 |
| Core 本地进程 | PyPI 直接依赖 FastAPI 0.168.4（MIT）、Uvicorn 0.58.0（BSD-3-Clause）、Psycopg 3.3.10 及 binary 同版（LGPL-3.0-only） | HTTP、ASGI 和 PostgreSQL 访问；[锁文件](services/core/uv.lock)固定依赖，不分发环境。升级或改用源码构建前复测迁移、权限、启动及二进制声明 |
| A-11 回环测试 | PyPI `websockets` 17.4（BSD-3-Clause，开发依赖）及本机 OpenSSL 3 CLI（Apache-2.0） | 仅测试客户端、Uvicorn Sans-I/O 和临时证书；版本固定在 [Core 锁文件](services/core/uv.lock)，不随 APK 分发。更换前复测 TLS、断流与拒绝路径 |
| A-11 隔离本人验证及邀请 | PyPI `argon2-cffi` 25.1.0、`PyOTP` 2.12.5（MIT）、`Segno` 1.6.6（BSD-3-Clause） | 验证密码、动态码、服务端生成 QR。锁定所有传递依赖，实验夹具不外发短信、不打包服务环境。更新时复测验证码时效、权限、会话、QR 跨语言互读 |
| A-11 隔离身份托管 | [PyPI cryptography 51.0.1](https://pypi.org/project/cryptography/51.0.1/)（Apache-2.0 或 BSD-3-Clause） | 使用 Fernet 对合成登记材料做认证加密，不自行实现密码算法。版本及散列见 [Core 锁文件](services/core/uv.lock)，不随 APK 分发；升级前复测旧记录兼容、异常拒绝和跨进程登录。未提供独立密钥时不启用托管 |
| A-11 Linux 凭据交付复测 | 本机 systemd 259.5-0ubuntu3.4（LGPL-2.1+）、bubblewrap 0.11.1（LGPL-2.0+） | [独立测试](tests/test_owner_credentials_linux.py)使用临时用户单元和断网的临时文件系统。按本机软件包版权文件登记，不安装或随产品分发。更换环境须重验目录权限、凭据名称和宿主绑定 |
| A-11 短信请求离线对照 | [阿里云 Python OpenAPI SDK](https://pypi.org/project/alibabacloud-tea-openapi/0.4.10/) `alibabacloud-tea-openapi` 0.4.10（Apache-2.0） | 仅隔离环境核对合成请求签名；[回归测试](tests/test_core_device_pnvs.py)保留固定样例的输出摘要，不引入运行依赖或分发 SDK。协议或签名字段变化时重新对照 |
| A-11 被控端二维码 | Maven Central `com.google.zxing:core:3.6.0`（Apache-2.0） | 依赖仅负责二维码识别与合成图测试。仅 Lab 通过系统 Camera2 取景。保留 [来源](apps/controlled/src/main/assets/licenses/ZXing.txt) 和 [许可](apps/controlled/src/main/assets/licenses/Apache-2.0.txt)。升级或改用其他阅读器时重测格式、异常图、双端码一致性和安装兼容性 |
| PostgreSQL 16.16 隔离测试工具 | 可使用自备 PostgreSQL 16；本机取自 npm `@embedded-postgres/windows-x64` 16.16.0-beta.19（打包项目 MIT，数据库及所含库各自许可） | 只在本机使用，核对 SHA-512，不运行安装脚本，不随仓库发布；版本变化另验 |
| 进度页和 Web Alpha 外观图标 | [模板](scripts/board.html)、[界面预览](apps/web/alpha/theme.html)、[原验收页](apps/web/alpha/baseline.html)、[设备状态](apps/web/alpha/status.html)和 [H-01](apps/web/alpha/h01.html) 内嵌 Lucide 0.468.0 的 Sun、Moon、Monitor、RotateCcw、ShieldCheck、Wallet、Copy 等图标，标明 ISC | 保留来源与许可声明；替换时复核图标许可 |
| TK 标志及动效 V2 | 本人提供的[品牌素材](assets/brand/README.md) | 仅限本项目使用。保留母版，对外分发前另核授权 |
| 两份文档参考及旧预览 | 本地提供，分发权未核定 | 不默认跟踪或再分发，选用代码、图标、字体前另核许可 |
| 原标签画布工具 | 原锁文件记录 X6 2.18.1、esbuild 0.25.12 为 MIT，Lucide 0.468.0 为 ISC | 仅保留本地原物。上述为直接依赖元数据，不代表已核完传递依赖、素材和声明义务 |

引入任何新依赖前核定来源、版本、必要性、许可证、维护状态、升级和替代方案。公开前逐项核实授权与声明，未明确的材料不打包。
