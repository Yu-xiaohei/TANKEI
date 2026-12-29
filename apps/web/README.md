# TANKEI Web · 独立 Alpha

**A-11 设备配对。** 打开[本地配对演练](alpha/pairing.html)。仅使用虚构设备和模拟指纹；确认、设备完成绑定、收到心跳分别显示。上报中断保留旧采样，暂停请求阻断上报但不代替回执，撤销后清空读数。主控 Alpha 共用这份离线页面，不接入 Core。根目录运行 `node tests/test_pairing_web.cjs`，布局截图仅保存在 `output/playwright/test_a11/`。

**A-11 隔离管理页。** [管理页源码](console/index.html)只通过[本机 HTTPS 联测](../../services/core/README.md#本人验证与浏览器联测)加载，不是离线预览或公开站点。实验身份通过密码、模拟短信和动态码登录后可生成单次邀请、核对设备指纹、确认或拒绝配对、请求暂停和撤销。会话由服务端签发，前端不在本地存储中保存凭据。请勿输入真实账号或验证码。

**A-09 双聊计时。** 本地打开[双聊计时页](alpha/a09.html)，按[计时对照单](../../docs/quality/a-09-conversations.md#双聊计时)标记原测试旁聊的发送和结果可见时间。没有聊天接入或联网功能；只在获准窗口内由本人向 Muse 发送。报告只含相对时间。浏览器回归：`node tests/test_muse_clock_web.cjs`。

**H-01。** 本地打开[权限与预算](alpha/h01.html)，按[合测对照单](../../docs/quality/h-01.md)核对两项独立结果。无需启动服务；[记录](alpha/h01-data.js)来自隔离库，须按对照单重新生成，不手改。根目录运行 `node tests/test_h01_web.cjs`，截图在 `output/playwright/test_h01/`。

**A-02。** 直接打开[设备状态](alpha/status.html)。桌面用左侧单选列表，窄屏用下拉框切换九个虚构场景；仅供本地验收，不连接设备。修改[共享样例](../../packages/design/status.json)后在项目根目录执行 `node scripts/prepare.mjs --write`，不要手改 `alpha/status-data.js`。使用下述 Chrome 和 Playwright 环境运行 `node tests/test_device_web.cjs`，截图在 `output/playwright/test_a02/`。详见[验收记录](../../docs/quality/a-02-status.md)。

## A-01 外观参考

界面设计维护，2026-12-22。直接用浏览器打开 [B 柔雾 30% · 界面预览](alpha/theme.html)，保留项目相对目录。不需要服务器、账号、外部字体或运行依赖。预览并非正式应用入口。

默认以暖白打开「完整调整」：常驻搜索、快捷筛选和任务卡片共享一层大面积粉紫、冰蓝与浅青混色。「轻度调整」保留统计栏、紧凑列表和按需搜索。两版的明暗主题均保留 30% 光源强度，背景彩色层混入量调至上一版的 80%。切换方案沿用任务、查询和讨论草稿。可在文件地址后加 `?variant=soft` 打开轻度版，或用 `?mode=app&theme=dark` 查看完整调整的深色 APP。

Web 与 APP 都有主页、碳涟、状态、设置和任务详情。APP 在宽屏并列三屏，窄屏通过底栏切换；任务、讨论和心跳为虚构示例。回复及草稿只在页面内存中，刷新后清除。参数页提供色彩、文字和间距对照。本轮调整纳入 A-01，仅作样式参考，未定稿，不修改已交付的 001.1 资源。运行 `node tests/test_theme_preview.cjs` 检查布局、混色、动效与交互，截图位于 `output/playwright/test_a01_mist_subtle/`。

[外观对照](alpha/examples.html)是独立单文件样例，可离线切换碳岩灰与暖白、比较 16 阶中性灰。顶部滑杆同步调节微光、柔雾、浮光三版的彩光强度；默认和重置均为 30%，调至零仍可比较磨砂。每版的字号、磨砂、字重和对比度独立调整。使用相同的 Chrome 和 Playwright 环境运行 `node tests/test_theme_examples.cjs`，截图位于 `output/playwright/test_a01_opal/`。

[原 Alpha 验收页](alpha/baseline.html)可切换系统、浅色和深色，选择 100% 至 200% 字号。色号取自当前主题，文字右侧是浏览器实际计算的字号与行高，间距中间的空隙为实际像素宽度。缩放和主题选择仅用于当前页面。关闭页面即可停用。

[theme.css](theme.css) 由[设计源](../../packages/design/tokens.json)生成。未设置 `data-theme` 时跟随系统；手动设置根元素 `data-theme="light"` 或 `data-theme="dark"` 固定主题。字号用 `rem`，行高用无单位比例。颜色与测量数据不写死在验收页。

根目录执行 `node scripts/design.mjs --write` 重新生成两端资源，运行 `node scripts/prepare.mjs` 校验。浏览器回归另需本机 Chrome 和可供 Node.js 解析的 `playwright`，不需要 `@playwright/test`。在项目根目录执行 `node tests/test_theme_web.cjs`，截图写入 `output/playwright/test_a01/`。详见[实测环境和结果](../../docs/quality/a-01-theme.md)。
