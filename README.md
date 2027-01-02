# TANKEI · 碳壳

TANKEI（碳壳）是供本人自用的多端个人助理系统。目标是从 Muse 发出任务，在明确的权限和预算内调用工具，必要时使用一台受控 Android 手机，把可核实的结果带回原会话。不是共享在线服务。

英文项目名统一写作 **TANKEI**。只有在无法使用大写或平台规范不宜使用大写时，才写作 `tankei`。详见[项目命名与文字标识](assets/brand/README.md#项目命名与文字标识)。

**当前：A-11 正在开发。** A-09 仅虚构任务验收通过，A-10 的[一次委托自动回报](docs/quality/a-10-muse.md#双聊核对)已在真实 Muse 上通过。本人已批准 A-10 开发阶段通过；`INT-08` 的真实断线重连和云端环境更换保留为长期验收。

12 月 26 日 [Muse 自定义连接器 INT-36](docs/quality/a-09-custom.md#int-36-联测)首次验证经批准，此后两笔提交均未再弹卡。A 手动查回，B 另行安排一次性定时查询后自动回原聊，两笔结果均匹配。上轮观察不证明跨日免审批或一句话委托后自动安排回报。

原生 Poppy 的虚构任务 [INT-07 联测与 B01 用例](docs/quality/a-09-muse.md#int-07-与-b01)另行通过。12 月 25 日 [22:18 轮](docs/quality/a-09-conversations.md#真实双聊计时结果)真实 Muse 双聊经远端隔离 Core 各自取回结果，查回至本人看到回复分别为 A 11.007 秒、B 24.911 秒。四码匹配，未重复执行。[20:59 轮](docs/quality/a-09-conversations.md#真实双聊手动查回) B 需手动补取，不能推断自动回报稳定。

[Muse 原生续接规则](docs/quality/a-09-muse.md#原生续接与回执)限定原私人聊天，不等于服务端能验证聊天身份或收到独立回执。[查回后结束](docs/quality/a-09-conversations.md#查回后结束)仅在隔离环境验证。私人业务往返 `0/2`，启用前仍须验证原聊身份、跨聊隔离和独立回执。虚构任务的 [Muse 逐笔费用](docs/quality/a-09-conversations.md#本轮用量核对)单独记录，不作为通过条件。

A-11 的[本机三重登录与注销联测](docs/quality/a-11-pairing.md#01030-本机三重登录联测)已由本人确认通过。[服务器隔离联测](docs/quality/a-11-pairing.md#服务器隔离联测)用合成身份和模拟设备验证了重启恢复、配对与撤销；最新隔离前置复测另有 47/47 通过。测试已结束，未开放公网接口或绑定真机。正式设计中被控手机主动连接远端 Core，不经过个人电脑。

[身份密钥托管与恢复方案](docs/plans/2026-12-30-owner-custody.md)将运行密钥与离线恢复密钥分开。本人已选择 A · 服务器本机保护作为主线，并已用合成材料验证宿主加密交付；免费 B 仅在有独立第二主机时评估。[服务器隔离恢复](docs/quality/a-11-pairing.md#服务器托管复测)通过 26 项检查，恢复的是登录服务，不会自动登录或恢复旧会话。[服务器权限复测](docs/quality/a-11-pairing.md#服务器权限复测)验证了 2 次读取和 17 次拒绝。宿主介质未加密风险已由本人知情接受，正式密钥仍未启用。

[H-01 权限与预算](docs/quality/h-01.md)已由本人分别确认通过，[A-08 本地执行](docs/quality/a-08-execution.md)已通过隔离验证。A-01 设计基线已确认，A-02 仅文字提示通过，UI 未定稿。[主站](https://tankei.yunobase.com/)和[开发站](https://dev.tankei.yunobase.com/)只展示开发状态和经过审核的进度快照。尚无对外业务服务或应用发布版本。旧预览只供设计对照。

| 我要做什么 | 入口 |
|---|---|
| 看进度、阻塞和验收安排 | [公开进度快照](https://dev.tankei.yunobase.com/progress/) · [本地进度页](docs/work/index.html) · [任务源文件](docs/work/tasks.json) |
| 对照四份清单 | [开发任务](docs/work/development.md) · [开发自测](docs/work/self.md) · [集成测试](docs/work/integration.md) · [产品验收](docs/work/acceptance.md) · [判定规则](docs/quality/README.md) |
| 了解首版范围和实际交付 | [阶段与风险](docs/development/scope.md) · [版本日志](docs/版本日志.md) |
| 第一次运行 | [快速开始](docs/development/quickstart.md) · [工程自检记录](docs/quality/preparation.md) |
| 复现 A-03 至 A-11 本地验证 | [本地测试手册](services/core/README.md) · [验证记录](docs/README.md) · [人工合测](docs/quality/README.md#人工合测) |
| 查看 A-11 隔离开发结果 | [离线配对演练](apps/web/alpha/pairing.html) · [验证器自检](services/core/README.md#本机验证器自检) · [三重登录联测](services/core/README.md#本机三重登录联测) · [浏览器联测](services/core/README.md#本人验证与浏览器联测) · [被控端配对和急停](apps/controlled/README.md) · [复测记录](docs/quality/a-11-pairing.md) |
| 体验 A-02 离线设备状态 | [Web 体验页](apps/web/alpha/status.html) · [主控构建](apps/controller/README.md) · [功能说明](docs/features/device-status/README.md) · [两端自测](docs/quality/a-02-status.md) |
| 查看 A-01 设计基线 | [Web 验收页](apps/web/alpha/baseline.html) · [设计基线](docs/design/README.md) · [两端实测](docs/quality/a-01-theme.md) |
| 查看 A-01 样式参考 | [APP 与 Web 预览（未定稿）](apps/web/alpha/theme.html) · [调整记录](docs/features/theme/README.md) |
| 使用碳壳 Logo | [品牌资源](assets/brand/README.md) · [图标总览](assets/brand/preview.png) · [动效预览](assets/brand/06-motion-v2/tankei-motion-v2-preview.html) |
| 理解任务如何流转 | [工程地图](docs/architecture/map.md) · [接收任务的功能卡](docs/features/task-receipt/README.md) |
| 找文档、测试或协作规则 | [文档导航](docs/README.md) · [贡献指南](CONTRIBUTING.md) · [安全边界](SECURITY.md) |

在项目根目录，用已核验的 Node.js 24 执行：

```powershell
node scripts/prepare.mjs
```

无需安装额外依赖、登录账号或连接外部服务。自检结果显示在终端；进度页展示任务清单的只读快照，不会因执行自检而自动改变任务状态。自检通过只说明工程资料和离线约定一致，不计作真实设备、模型或数据库联调。

**[公开仓库](https://github.com/Yu-xiaohei/TANKEI)仅收录经审查的工程资料。** 项目未授予开源或再分发许可，第三方材料遵循各自的许可。提交前逐项检查差异，不上传私人记录、运行配置、原始附件及历史预览。
