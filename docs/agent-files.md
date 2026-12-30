# 验证文件登记

| 项目相对路径 | 类别与用途 | 运行或查看 | 保留条件 |
|---|---|---|---|
| `tests/test_owner_system_unit_linux.py` | A-11 系统单元只读挂载与指定用户 ACL，模拟文件属主；不读取宿主凭据 | [Linux 凭据复测](../services/core/README.md#密钥托管与恢复) | 长期回归；合成材料置于用户运行时 `tmp_a11_unit_*`，用后回收 |
| `tests/test_core_device_custody.py`、`tests/test_owner_credentials_linux.py` | A-11 双份托管、换钥、恢复、Linux 单元交付与隔离宿主加密 | [托管复测](../services/core/README.md#密钥托管与恢复) | 长期回归；仅合成材料，临时目录 `tmp_a11_custody_*` 和 Linux 用户运行时 `tmp_a11_credentials_*` 由夹具回收 |
| `tests/test_core_device_owner_store.py`、`.agent-tmp/tmp_a11_custody_*/` | A-11 隔离身份密封、并发写入和异常拒绝；登录与浏览器用例复用同类临时目录 | [进程重启复测](../services/core/README.md#隔离身份重启恢复) | 测试长期保留；仅含合成材料的临时目录随夹具销毁，不保存宿主密钥 |
| `tests/test_core_device_pnvs.py` | A-11 短信角色、临时凭据时效、签名、限发、异常和浏览器共用的 HTTPS 短信替身 | [Core 隔离复测](../services/core/README.md#阿里云号码认证) | 长期保留；无真实收件人或外部请求，临时库和证书用后清除 |
| `tests/test_pnvs_role_sdk.py` | A-11 可选 STS 客户端的请求转换、策略、域名、超时、拒绝行为及本机预检的输入、取消和输出隔离 | [SDK 离线复测](../services/core/README.md#短信角色预检) | 与 `scripts/pnvs_role.py` 和 `scripts/Check-STS.cmd` 共同保留；使用合成身份，拦截网络调用 |
| `tests/test_pnvs_trial.py`、`.agent-tmp/tmp_pnvs_trial_*/` | A-11 发送前核对、确认、中断与重开；每个用例单独的合成配置和占用记录 | [单次短信联测](../services/core/README.md#单次短信联测)中的离线命令，临时目录使用与入口一致的固定文件名 | 测试长期保留，临时目录用后清除；不接触实际联测配置或记录 |
| `tests/test_pnvs_login.py` | A-11 独立许可、临时登记、单次模拟短信、会话核对与注销，复用上一行的合成配置夹具 | [三重登录离线复测](../services/core/README.md#本机三重登录联测) | 与 `scripts/Trial-Login.cmd`、`scripts/pnvs_login.py` 共同保留；临时库、证书和配置用后清除，不保留码或截图 |
| `tests/test_device_authenticator.py`、`tests/test_device_authenticator_qr.java` | A-11 独立验证器的临时条目、二维码互读、口令校验、过期与取消 | [本机验证器自检](../services/core/README.md#本机验证器自检) | 与 `scripts/Check-TOTP.cmd`、`scripts/authenticator_trial.py` 共同保留；不保存二维码或动态码 |
| `tests/test_device_lab_build.test.mjs` | A-11 实验包联网、相机权限、独立包名与配对输入隐私 | `node --test tests/test_device_lab_build.test.mjs` | 与被控端构建配置共同保留 |
| `tests/test_device_lab_emulator.py`、`apps/controlled/src/androidTestLab/java/com/yunobase/tankei/controlled/test_device_https.java`、同目录 `test_device_https_endpoint.java` | A-11 专用模拟器配对表单、拒绝相机与预览、管理页联测、进程间恢复、停止与撤销 | [模拟器与管理页联测](../apps/controlled/README.md#模拟器与管理页联测) | 仪器测试长期保留；只在专用模拟器运行，合成密钥与记录用后清除 |
| `tests/test_core_device_claim_status.py` | A-11 丢失申请号、等待确认、替换及撤销 | 随 `test_core_device_*.py` 运行 | 隔离库长期回归 |
| `tests/test_core_cluster_shutdown.py` | PostgreSQL 隔离夹具关闭、超时、启动中断和重启范围 | 随 `test_core_*.py` 运行，只模拟子进程状态 | 随数据库测试长期保留 |
| `tests/test_core_device_login.py`、`tests/test_core_device_console.py`、`tests/test_core_device_stop_sync.py` | A-11 本人验证、浏览器会话和原申请停止回执 | [Core 复现](../services/core/README.md#复现) | 长期回归；仅用可销毁的本机库与合成身份 |
| `tests/test_device_console_browser.py`、`tests/test_device_console_web.cjs`、`tests/test_device_console_qr.java` | A-11 Chrome 经内存收件箱或恢复身份后的单次模拟短信登录，与 Android 配对码解析器、Core 联测 | [独立复现](../services/core/README.md#本人验证与浏览器联测) | 测试长期保留；临时证书与编译目录随夹具销毁 |
| `output/playwright/test_a11/test_console_*.png` | A-11 空白登录页、虚构设备状态截图 | 仅本机查看，截图前校验不含输入、二维码、指纹 | 本轮复核后可由下次复测替换，不发布 |
| `apps/controlled/src/androidTest/java/com/yunobase/tankei/controlled/test_device_binding.java`、`output/playwright/test_a11/test_node_reopen.png` | A-11 二维码、手输、Android Keystore、丢回执及进程和系统重启探针 | [被控端复现](../apps/controlled/README.md#本地复现) | 随被控端保留；模拟器截图仅本机核验 |
| `tests/test_core_device_enrollment.py`、`tests/test_core_device_lab.py`、`tests/test_core_device_wss.py` | A-11 隔离库、可信绑定、双端获准摘要和回环 TLS 联测 | [Core 说明](../services/core/README.md#a-11-独立模块) | 长期回归；临时库、证书和密钥随测试销毁 |
| `tests/test_pairing_web.cjs`、`output/playwright/test_a11/test_pairing_*.png` | A-11 配对演练、确认、断线、暂未回执、撤销与布局 | 根目录 `node tests/test_pairing_web.cjs` | 测试随页面保留；合成截图限本地复核，同次验收完毕后可替换 |
| `tests/test_git_index.test.mjs` | 工程检查：被控端源码范围、密封文件、强制暂存、历史删除及合并提交中的排除路径 | `node --test tests/test_git_index.test.mjs`，仅在 `.agent-tmp/` 创建合成 Git 仓库并随测试清理 | 随公开工程排除检查保留 |
| `apps/controlled/src/androidTest/java/com/yunobase/tankei/controlled/test_controlled_protocol.java` | A-11 被控端原生仪器测试 | [被控端复现](../apps/controlled/README.md#本地复现) | 随独立被控端保留，不作真机联测 |
| `apps/controller/src/main/java/com/yunobase/tankei/console/DeviceReportClient.java`、`apps/controller/src/androidTest/java/com/yunobase/tankei/console/test_device_summary.java` | A-11 长期测试，Android 端严格连接、心跳、读数帧序列化与原生状态回归；不打开网络 | `gradle --offline --no-daemon --max-workers=2 -Pandroid.aapt2FromMavenOverride=... assembleDebug assembleDebugAndroidTest` 后安装两份 APK，运行 `am instrument -w com.yunobase.tankei.console.alpha.test/com.yunobase.tankei.console.test_device_summary` | 随 A-11 真机接入保留；真实 WSS 接入后继续复用协议测试 |
| `tests/test_task_receipt.test.mjs` | 长期测试，受理、重复和隔离示例 | `node --test tests/test_task_receipt.test.mjs` | 接收协议变更一起更新；真实测试覆盖后评估替代 |
| `tests/test_muse_reconcile.test.mjs` | 长期测试，A-09 双聊事件、执行汇总与外部观察离线核对 | `node --test tests/test_muse_reconcile.test.mjs` | 随限时试点日志格式保留；仅合成数据 |
| `tests/test_muse_clock_web.cjs`、`apps/web/alpha/a09.html`、`apps/web/alpha/a09.js`、`apps/web/alpha/a09.css` | A-09 离线双聊计时页及浏览器回归，记录相对时间，不读聊天、不发送请求 | [操作与复核](quality/a-09-conversations.md#双聊计时)；`node tests/test_muse_clock_web.cjs` | 随双聊联测保留，合成图 `output/playwright/test_muse_clock/test_muse_clock_*.png` 供布局复核，替换前核实归属 |
| `tests/test_core_startup.py` | 长期测试，配置、角色和版本校验 | [Core 运行说明](../services/core/README.md#复现)，单独跑 `test_core_startup.py` | 随服务启动保护保留 |
| `tests/test_core_cluster.py` | 长期夹具，创建、按需重启和停止一次性 PostgreSQL 16 实例 | 仅由隔离联测调用，不接收现有数据目录 | 随数据库测试保留 |
| `tests/test_core_postgres.py` | 长期测试，实际迁移、权限、回退、重建与 HTTP | 依[复现步骤](../services/core/README.md#复现)跑 `test_core_*.py` | 数据库或启动变化时复测 |
| `tests/test_core_http.py` | 长期夹具，回环 HTTP、随机测试身份及隔离空库 | 由 Core 联测调用 | 随本地服务测试保留 |
| `tests/test_core_receipt.py` | 长期测试，接单协议、并发、失败回滚及保护业务记录 | 按 Core 说明跑 `test_core_receipt.py` | 随接单接口保留 |
| `tests/test_core_recovery.py` | 长期测试，恢复、补取、逐条确认与 A02 | [分项复现](quality/a-05-recovery.md) | 随任务及回执协议保留 |
| `tests/test_core_permissions.py` | 长期测试，独立审批、失效、隔离与 A03 | [分项复现](quality/a-06-permissions.md) | 随权限模块保留 |
| `tests/test_core_budget.py` | 长期测试，余额竞争、迟到回执、模拟空闲与 A04 | [分项复现](quality/a-07-budget.md) | 随账本保留 |
| `tests/test_core_execution.py` | 长期测试，A-08 单次执行、停止拦截、未知结果待核对及本地地图来源与时间 | [分项复现](quality/a-08-execution.md) | 随执行状态机和本地测试工具保留 |
| `tests/test_core_muse.py` | 长期测试，A-09 合成双会话映射、原会话手动收件、回执失败及去重，实际回环 HTTP 与隔离库 | [分项复现](quality/a-09-muse.md#复现) | 随会话接口、接收和回执契约保留 |
| `tests/test_core_muse_probe.py` | 长期测试，A-09 两路侧聊合成事件、标识冲突、撤权、限时与关闭；不加载设备 SDK | [分项复现](quality/a-09-muse.md#复现) | 随只读检查与侧聊接口保留 |
| `tests/test_muse_cloud.py`、`scripts/muse_cloud.py` | A-09 方案 C 独立 HTTPS 实验与专项测试，真实回环 TLS、一次性 PostgreSQL、虚构样例 | [运行条件与命令](quality/a-09-muse.md#方案-c-隔离验证) | 云端接入验证和回归期间保留，不挂载产品接口 |
| `tests/test_muse_custom.py`、`scripts/muse_custom.py` | A-09 / A-10 自定义连接器固定样例、只读查询、同窗口重建适配器，独立 HTTPS 和一次性数据库 | [专项复测](quality/a-09-custom.md#隔离复测) | 随 SELF-39、INT-36 和恢复回归保留；仅测试进程，临时证书和库随测试释放 |
| `tests/test_core_muse_resume.py` | A-10 真实回环 Core、一次性数据库与模拟宿主：断线、乱序、重复、撤权与丢回执 | [SELF-12 复现](quality/a-10-muse.md#复现) | 随连接器保留，测试结束释放临时库与回环监听 |
| `.agent-tmp/tmp_a10_custom_20261226_005117/` | A-10 隔离预演和单轮联测操作文件，配置与校验清单依工具要求使用固定文件名 | 仅按[本轮边界](quality/a-10-muse.md#真实联测)操作；`--status` 核对、`--stop` 撤回 | 仅本轮保留，不入 Git；撤回并完成脱敏核对后再清理，不留明文密钥 |
| `.agent-tmp/tmp_a09_custom_20261226_000409/` | INT-36 当轮私有预演、限时路由和本机安全录入窗口；固定配置文件名及摘要清单不入 Git | 操作脚本只用 `--status` 核对，`--stop` 撤回；见[交接](quality/a-09-custom.md#安全录入与撤回) | 仅当轮使用；服务停止、路由恢复与脱敏对账后复核清理，不保存明文密钥 |
| `tests/test_muse_poppy.mjs`、`tests/test_muse_poppy_trial.mjs`、`scripts/muse-poppy/` | A-09 回环 HTTPS、官方测试代理及限时试点；原只读模式不接 Core，双样例模式仅用一次性隔离库 | [定版材料及复现](quality/a-09-poppy.md#复现) | 独立专项保留，不进 Core 或默认离线自检；依赖可按锁文件重建；公网试点仍须另过共用主机准入 |
| `scripts/muse-poppy/conversations.mjs`、`tests/test_muse_poppy.mjs`、`tests/test_muse_poppy_core.py` | A-09 方案 4 回环对话、断线续读、隔离 Core 反序执行与未签收核对 | [专项命令](quality/a-09-conversations.md#复现) | 随 SELF-11 保留；临时证书、监听和隔离库随测试结束释放；Core 夹具不部署 |
| `scripts/muse-poppy/sample-core.mjs`、`tests/test_muse_poppy_trial.mjs`、`tests/test_muse_poppy_core.py` | A-09 私有套接字双样例演练，隔离库受理回读、反序执行、关闭与未签收核对 | [隔离 Core 双样例](quality/a-09-conversations.md#隔离-core-双样例) | 仅限短时测试，随 SELF-11 保留；子进程、回环监听和临时库在演练后关闭 |
| `scripts/muse-poppy/trial.mjs`、`tests/test_muse_poppy_trial.mjs`、`.agent-tmp/tmp_a09_conv_*/` | A-09 限时双样例试点、私有预演及撤回；临时目录含部署工具约定的固定文件名 | [同轮联测范围](quality/a-09-conversations.md#原生双聊与隔离-core-同轮联测)；本机仅运行 `node --test tests/test_muse_poppy_trial.mjs`，临时材料只读复核 | 专项保留；私有材料不入 Git，停用、恢复、审计完成后核对归属再清理；严守本人确认范围 |
| `scripts/muse_sample.py`、`tests/test_muse_sample.py` | A-09 仅合成数据的双样例传输夹具与回环 HTTP 测试，不读 Muse、账户或 Core 数据 | 项目 Python 执行 `python -B -m unittest discover -s tests -p "test_muse_sample.py" -v` | 作为短期接口试点的可复跑边界测试保留；停用方案时由维护人复核是否归档 |
| `.agent-tmp/tmp_a09_poppy_*/`、`.agent-tmp/tmp_a09_poppytest_*/` | 官方工具临时副本和每次测试的独立目录，内有官方规定的 `.poppy/` 及测试证书 | 仅检查目录是否残留，不复制或打印身份文件 | 前者用完核对路径后清理，后者测试关闭监听后自动清理；异常残留先确认归属 |
| `.agent-tmp/tmp_a09_tls_*/` | 仅本轮进程使用的本地测试证书目录，自动创建和清除，不进 Git | 只核查有无残留，不展示文件内容 | 正常退出自动移除，中断后确认测试已停止再清理 |
| `tests/test_muse_sdk_link.py` | 长期专项测试，A-09 使用官方 Linux SDK 和进程内模拟服务端验证双侧聊订阅、发送与回复绑定，不使用真实账号 | [按固定 SDK 版本独立运行](quality/a-09-muse.md#复现互操作) | 随 Muse Link 接口保留，升级 SDK 时复测 |
| `tests/test_muse_ble.py`、`tests/test_muse_ble/test_bridge.cs`、`tests/test_muse_ble/test_muse_ble.csproj` | 长期专项测试，Linux 管道、名称预检、收发长度、Windows 广播时序、单连接与 SDK 信息往返 | [构建与复测](../scripts/muse-ble/README.md#构建与复测) | 随 A-09 桥接工具保留 |
| `output/test_a09/sdk-dfff3ea5/`、`output/test_a09/dotnet/` | 本机固定 SDK 副本及 .NET 工具构建目录，保留 SDK 与框架要求的文件名，不入 Git | [首次发现](../scripts/muse-ble/README.md#首次发现) | 手机联测和复查期间保留，工具停用后复核清理 |
| `tests/test_core_h01.py`、`apps/web/alpha/h01-data.js` | H-01 隔离库联测和脱敏离线记录 | 按[对照单](quality/h-01.md)执行，只有显式 `--write` 更新记录 | 保留至合测结束并有替代证据 |
| `tests/test_h01_web.cjs` | 长期测试，离线回放、独立结论和缺失记录 | 具备 Chrome 和 Playwright 时执行 `node tests/test_h01_web.cjs` | 随 H-01 入口保留 |
| `output/playwright/test_h01/test_h01_web_*.png` | 桌面起始、完成及深色窄屏截图，不纳入 Git | 打开 PNG，使用上述浏览器测试复现 | 保留至合测及替代证据确认 |
| `output/test_a03/pg16/package/` | 本地测试工具，Windows x64 PostgreSQL 16.16，原包目录名固定 | 核验 `native/bin/postgres.exe --version`，按 Core 说明重建 | 仅本机保留供后续隔离联测，不入 Git |
| `.agent-tmp/tmp_a03_cluster_*/` | 夹具运行期私有数据目录，含 PostgreSQL 固定文件名 | 仅看进程、目录及启动诊断，不导出内容 | 正常结束自动清除，中断后先查归属及停机状态 |
| `tests/test_work_index.test.mjs` | 长期测试，节点、四清单、环境、证据、验收隔离及页面输出 | `node --test tests/test_work_index.test.mjs` | 随进度工具保留 |
| `tests/test_work_web.cjs` | 长期测试，进度页计数、筛选、主题、链接定位和响应布局 | 有 Playwright、Chrome 时执行 `node tests/test_work_web.cjs`，候选页与公网另见[工具说明](../scripts/README.md#清单字段) | 随进度工具保留 |
| `output/playwright/test_work/test_work_web_*.png` | 本地进度页桌面、手机与跨清单定位截图 | 打开 PNG，运行上述本地浏览器测试可复现 | 保留至下一次进度页布局复测 |
| `tests/test_markdown_structure.test.mjs` | 长期测试，标题锚点、表格列数、代码围栏和归档边界 | `node --test tests/test_markdown_structure.test.mjs` | 随文档检查规则保留 |
| `tests/test_theme_palette.test.mjs` | 长期测试，明暗对比、中性灰阶、单强调色、标志母版路径、Alpha 斜幅及本机工具一致性 | `node --test tests/test_theme_palette.test.mjs` | 随设计规范保留 |
| `tests/test_design_tokens.test.mjs` | 长期测试，A-01 非法输入、两端资源映射及生成物一致性 | `node --test tests/test_design_tokens.test.mjs` | 随跨端变量保留 |
| `tests/test_device_summary.test.mjs` | 长期测试，A-02 七组只读状态、失效与延迟响应 | `node --test tests/test_device_summary.test.mjs` | 随设备状态组件保留 |
| `tests/test_device_generation.test.mjs` | 长期回归，A-11 准备期核对同一设备 Web 刷新、错设备、重复响应和旧请求 | `node --test tests/test_device_generation.test.mjs` | 随 Web 摘要保留，不能替代上报连接代次测试 |
| `tests/test_core_device_pairing.py` | A-11 申请状态、时效、独立确认与撤销，并发和异常回归 | [专项复现](quality/a-11-pairing.md) | 随配对模块保留 |
| `tests/test_core_device_identity.py` | A-11 设备持有证明、版本、nonce、防重放、过期、撤销与冻结回归 | `services/core/` 下运行 `test_core_device_*.py` | 随身份模块保留；当前为隔离 HMAC 契约 |
| `tests/test_core_device_pairing_persistence.py` | A-11 本地 SQLite 跨实例绑定、单次凭据消费、过期、撤销与冻结回归 | `services/core/` 下运行 `test_core_device_*.py` | 随持久绑定原型保留；不替代 PostgreSQL 联测 |
| `tests/test_core_device_flow.py` | A-11 持久绑定、身份认证、opaque binding_ref、连接代次与只读上报隔离闭环 | `services/core/` 下运行 `test_core_device_*.py` | 随 A-11 闭环保留；不替代真实 Core/WSS 联测 |
| `tests/test_core_device_safety.py` | A-11 停机闩锁、未确认回执、终态、冻结与不可重连复活回归 | `services/core/` 下运行 `test_core_device_*.py` | 随安全闩锁保留；不替代真机急停验收 |
| `tests/test_core_device_transport.py` | A-11 连接/心跳/读数帧严格解析、设备身份、绑定、代次与急停阻断回归 | `services/core/` 下运行 `test_core_device_transport.py` | 随离线传输适配器保留；不替代 WSS 或真机联测 |
| `tests/test_core_device_gateway.py` | A-11 异步 socket 接受、最小状态回包、拒绝/停机/断开关闭边界 | `services/core/` 下运行 `test_core_device_gateway.py` | 随异步网关边界保留；未注册真实 WSS |
| `tests/test_core_device_ws_app.py` | A-11 隔离 FastAPI WebSocket 应用工厂路由注册与 ASGI 内存联测，覆盖连接、心跳、读数和断开 | `services/core/` 下运行 `test_core_device_ws_app.py` | 仅为隔离内存联测；缺少生产 Core/WSS、证书和真实设备时不计作真机联测 |
| `tests/test_core_server_app.py`、`services/core/tankei_core/server.py` | A-11 Core 应用工厂门禁，默认不注册设备 WebSocket，只有显式注入传输工厂才开放路由 | `services/core/` 下运行 `test_core_server_app.py` | 随生产路由接入保留；默认服务必须继续保持设备入口关闭 |
| `packages/design/tokens.json`、`scripts/design.mjs`、`tests/test_design_tokens.test.mjs` | A-01/A-11 圆角 tokens 生成与 Android 资源一致性回归 | `node scripts/design.mjs --write` 后运行设计 tokens 测试 | 随设计源保留；Android 构建用 JDK 17、Gradle 9.3.1 |
| `tests/test_core_device_report.py` | A-11 设备连接代次、心跳、序号、读数新鲜度、撤销与冻结回归 | `services/core/` 下运行 `test_core_device_*.py` | 随设备上报模块保留 |
| `tests/test_web_component_integration.test.mjs` | Web 只读状态组件接入共享设计 tokens、圆角 surface 和焦点语义 | `node --test tests/test_web_component_integration.test.mjs` | 随 Web 组件接入保留 |
| `tests/test_device_snapshot_mapping.test.mjs` | A-11 Web 快照映射，连接状态、缺测/零值、过期读数与摘要兼容结构 | `node --test tests/test_device_snapshot_mapping.test.mjs` | 随 Web 状态映射保留 |
| `apps/controller/src/main/java/com/yunobase/tankei/console/DeviceReportState.java`、`apps/controller/src/androidTest/java/com/yunobase/tankei/console/test_device_summary.java` | A-11 Android 纯 Java 状态模型与 generation/seq 边界断言 | 有 Android 工具链时运行 instrumentation；当前用 `javac -Xlint:all` 静态编译 | 随主控状态映射保留；Gradle 环境缺失时不得伪称构建通过 |
| `tests/test_design_components.test.mjs`、`packages/design/components.json`、`packages/design/components.css` | UI 可复用基础原语与设计 tokens：碳岩灰、暖白、灰阶、柔雾、按钮、字段、状态和指标 | `node --test tests/test_design_components.test.mjs` | 随组件库演进保留；未锁定最终业务 UI |
| `apps/web/alpha/pairing.html`、`apps/web/alpha/pairing.css`、`apps/web/alpha/pairing.js` | A-11 配对与只读摘要的独立离线参考页，五种模拟状态、主题和字号交互 | 浏览器直接打开 `apps/web/alpha/pairing.html` | 仅参考与回归，接入真实 Core 前不作为业务入口 |
| `tests/test_device_web.cjs` | 长期测试，A-02 离线 Web、布局、键盘与无障碍树 | 有 Playwright 和 Chrome 时执行 `node tests/test_device_web.cjs` | 随设备状态组件保留 |
| `apps/controller/src/androidTest/java/com/yunobase/tankei/console/test_device_summary.java` | 长期测试，A-02 原生视图、切换、授权和回执 | 构建并运行[独立 instrumentation](../apps/controller/README.md) | 随设备状态组件保留 |
| `packages/design/status.json`、`apps/web/alpha/status-data.js` | A-02 共享虚构样例与离线生成物 | `node scripts/prepare.mjs --write` 生成，主控使用源 JSON | 随两端 Alpha 验收入口保留 |
| `output/playwright/test_a02/test_device_web_*.png` | Web 许可过期、回执缺失、深色、手机与大字号截图 | 打开 PNG，复测见 [A-02](quality/a-02-status.md) | 验收及替代证据确认前保留 |
| `output/test_a02/test_device_android_*.png` | 主控升级、选择器、回执缺失、大字号、横屏、图标 | 打开 PNG，环境见 [A-02](quality/a-02-status.md) | 验收及替代证据确认前保留 |
| `output/test_a02/TANKEI-v0.1.0.0-alpha002.1.1222.apk` | 主控只读状态独立调试包，不随 Git 分发 | 核对[版本日志](版本日志.md)校验值 | 验收或替代版本确认前保留 |
| `tests/test_theme_web.cjs` | 长期测试，A-01 浏览器离线、布局及交互 | 环境提供 Playwright 与 Chrome 后执行 `node tests/test_theme_web.cjs` | 独立于工程自检，随验收页保留 |
| `tests/test_theme_examples.cjs` | 长期测试，A-01 三版彩光磨砂、冷暖取样、文字对比度、灰阶、交互和布局 | 环境提供 Playwright 与 Chrome 后执行 `node tests/test_theme_examples.cjs` | 随外观对照页保留 |
| `tests/test_theme_preview.cjs` | 长期测试，B 柔雾 30% 的两版 APP / Web 布局、主控单屏模式、交互、混色连续性、磨砂与减弱动效 | 环境提供 Playwright 与 Chrome 后执行 `node tests/test_theme_preview.cjs` | 随界面预览保留 |
| `output/playwright/test_a01_mist_subtle/test_theme_preview_*.png` | A-01 柔雾参考，背景减淡 20%，full 完整调整、soft 轻度调整及共用参数截图 | 打开 PNG，复现见 [Web 说明](../apps/web/README.md) | 本人验收及替代证据确认前保留 |
| `output/playwright/test_a01_mist/test_theme_preview_*.png` | 大色块柔雾预览，背景淡化前的对照截图 | 打开 PNG，与 `test_a01_mist_subtle/` 同名截图比较 | 本人验收及替代证据确认前保留 |
| `output/playwright/test_a01_preview/test_theme_preview_*.png` | 上一轮 B 柔雾界面截图，使用局部光带 | 打开 PNG 与大色块版本比较 | 本人验收及替代证据确认前保留 |
| `output/playwright/test_a01_opal/test_theme_examples_*.png` | 彩光磨砂截图：dark、light、mobile、hover、solid | 打开 PNG，复现见 [Web 说明](../apps/web/README.md) | 方案选定和替代证据确认前保留 |
| `output/playwright/test_a01_examples/test_theme_examples_*.png` | 上一轮山景外观对照截图，非当前示例 | 打开 PNG 与彩光版本比较 | 方案选定和替代证据确认前保留 |
| `output/playwright/test_a01/test_theme_web_*.png` | 本地 Web 证据：light、dark、mobile、large、breakpoint | 打开 PNG，复现见 [Web 说明](../apps/web/README.md) | 本人验收及替代证据确认前保留 |
| `output/test_a01/test_theme_controller_*.png` | 本地主控证据：light、dark、system_light、system_dark、focus、large、middle、bottom、landscape | 打开 PNG，尺寸与环境见 [A-01](quality/a-01-theme.md) | 本人验收及替代证据确认前保留 |
| `output/test_a01/test_theme_controller_002_*.png` | 主控 001.2 桌面及应用列表图标、升级、明暗、详情和轻度调整 | 打开 PNG，环境见 [A-01](quality/a-01-theme.md) | 本人验收及替代证据确认前保留 |
| `output/test_a01/TANKEI-v0.1.0.0-alpha001.2.1222.apk` | 主控独立调试包，带 Alpha 斜幅与离线柔雾参考，不随 Git 分发 | 核对[版本日志](版本日志.md)校验值；仅供隔离验收 | 本人验收或替代版本确认前保留 |
| `output/test_a01/TANKEI-v0.1.0.0-alpha001.1.1222.apk` | 主控独立调试包，不随 Git 分发 | 核对[版本日志](版本日志.md)校验值；仅供隔离验收 | 本人验收或替代版本确认前保留 |
| `contracts/submit.json` | 接口草案及内嵌虚构请求，不是用户导出 | 由接收协议测试读取 | 版本兼容窗口内保留 |
| `tools/site/verify-stage.sh` | 本机维护的发布前运维工具，不随工程分发 | 按本机北京服务器发布记录，在隔离暂存目录校验包和路由 | 与站点生成器和发布配置同步保留 |
| `tools/site/publish-progress.sh`、`tools/site/verify-progress.mjs` | 本机进度页发布、回退及公开字段核对，不随工程分发 | 按本机发布记录先预览和检查，再切换；`node tools/site/verify-progress.mjs --online` 核对公网 | 随开发站进度同步流程保留 |
| `tools/site/sync-progress.mjs` | 本机串联已审核的预览与单页切换，不随工程分发 | 手动核对新旧清单及候选包摘要后按本机发布记录使用 | 随开发站进度同步流程保留 |
| `output/tankei-site/tankei-static-e1714fa90b22428a.tar.gz` | 首发静态包本地回退副本，不纳入 Git | 按本机发布记录核对首发包摘要 | 本次进度更新回退窗口内保留 |
| `output/tankei-site/tankei-static-dde8fad30e5ec08b.tar.gz` | 四清单改版前的静态发布包副本，不纳入 Git | 按本机发布记录核对摘要 | 本次进度更新回退窗口内保留 |
| `output/tankei-site/tankei-static-caa101544bfe15ee.tar.gz` | A-02 文字提示确认前的静态发布包副本，不纳入 Git | 按本机发布记录核对摘要 | 本次进度更新回退窗口内保留 |
| `output/tankei-site/tankei-static-8ce2f8d4d36c694b.tar.gz` | A-03 开工前的静态发布包副本，不纳入 Git | 按本机发布记录核对摘要 | 本次进度更新回退窗口内保留 |
| `output/tankei-site/tankei-static-b5008774a381c718.tar.gz` | A-03 开工状态的静态发布包副本，不纳入 Git | 按本机发布记录核对摘要 | 本次进度更新回退窗口内保留 |
| `output/tankei-site/tankei-static-051668553469531f.tar.gz` | A-06、A-07 本人确认前的当前公开静态包回退副本，从保留的线上暂存包只读取回，不纳入 Git | 按[同步规则](../CONTRIBUTING.md#进度与-git-同步)及本机发布记录核对清单和包摘要 | 当前进度更新回退窗口结束后复核保留或清理 |
| `output/tankei-site/tankei-static-<清单摘要前16位>.tar.gz` | 从 A-04 起每次更新前核对并保留的静态包，不入 Git | 核对本机发布记录、清单和压缩包摘要 | 对应节点回退窗口内保留 |
| `output/tankei-site/` | 本机静态交付包、文件校验清单和配置，不纳入 Git | `SHA256SUMS` 对照发布记录；仅允许发布清单中的页面和标志 | 当前发布留作复核；重新生成前保留需要回退的版本 |
| `archive/checks/tmp_tagmap_mobile_20261220_004302.png` | 本机历史截图，原 `output/playwright/` 证据 | 本机查看 | 旧工具验收或替代证据确认前保留 |
| `archive/preview-20261217/` | 只读预览基线，含旧测试、截图和构建材料 | `python -B archive/preview-20261217/verify.py` | 按原 `FILES.tsv`、`SHA256SUMS.txt` 整体管理，不批量改名或清理 |

`docs/work/index.html` 是正式生成物，`docs/work/reference.local.md` 是本地生成的参考索引。一次性重建副本已清理，不作为长期测试保留。
