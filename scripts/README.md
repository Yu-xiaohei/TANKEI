# PREP · 工程检查与进度页生成

维护：工程维护；主审：项目所有者。根目录执行 `node scripts/prepare.mjs`。只用 Node.js 24 内置模块；本地已有 Git 仓库时还会检查排除规则。工具不访问网络、不执行产品任务、不自动提交。

| 入口 | 输入 | 输出与边界 |
|---|---|---|
| [prepare.mjs](prepare.mjs) | 工程 Markdown、Git 路径、任务表、注册测试 | 核对本地相对文件链接、现行 Markdown 的 `#` 标题锚点与表格列数、生成结果以及测试。跳过外部地址和 HTML 锚点；旧阶段总结仅核文件链接，历史知识库快照不做内容校订 |
| [markdown.mjs](markdown.mjs) | 由 `prepare.mjs` 提供的 Markdown 与待生成文件 | 跳过围栏代码，按文件和行号报告相对链接、标题锚点和表格列数问题 |
| [work.mjs](work.mjs) | [任务表](../docs/work/tasks.json) 与 [页面模板](board.html) | 检查依赖无环、前置项和证据；只取展示字段嵌入独立 HTML，不输出私有记录正文 |
| [reference.mjs](reference.mjs) | 原始 223 项检查清单（完整工作区可选） | 映射起步入口及后续触发条件，仅本地 `docs/work/reference.local.md`。原表结构变化先审映射 |
| [theme.mjs](theme.mjs) | [色表](../docs/design/palette.css) 与 [网页标志](../assets/brand/03-web/tankei-web-auto-theme.svg) | 生成可离线使用的共享样式，不改原图 |
| [design.mjs](design.mjs) | [设计变量](../packages/design/tokens.json)与[工具栏样式](../packages/design/frost.css) | `node scripts/design.mjs --write` 先校验，再生成工程色表、Web CSS 和 Android 资源。工程自检核对生成物，不自动改写它们 |
| [sync-tools.mjs](sync-tools.mjs) | 完整工作区内的三个表单和画布模板 | 只在更新主题时运行 `node scripts/sync-tools.mjs`，再按本机索引重建画布和进度页。独立工程无需本地工具 |

`node scripts/prepare.mjs --write` 先检查再落盘，亦将[状态样例](../packages/design/status.json)生成为[离线脚本](../apps/web/alpha/status-data.js)。日常只读命令不带 `--write`，产物和源不一致时会退出并指出文件。进度页内容来自任务表，布局来自 `board.html`，共享外观由 `theme.mjs` 内嵌；不手改生成物。页面的验证摘要按任务状态显示，不读取证据正文，也不实时运行测试。

**定位失败。** 任务、依赖与证据先查 `work.mjs` 的 `validate`，页面字段查 `renderBoard`，原表映射查 `reference.mjs` 的 `reference`。在根目录执行 `node --test tests/test_work_index.test.mjs` 可单独验证任务工作流。`prepare.mjs` 自动发现 `tests/` 顶层的 `test_<名称>.test.mjs`，需在[验证文件登记](../docs/agent-files.md)列出路径；新框架或子目录另行确认发现方式，不能只登记不运行。

**进度交付。** `prepare.mjs` 保持离线。按[节点同步规则](../CONTRIBUTING.md#进度与-git-同步)另行推送 Git、发布并回读开发站 `/progress/`，不能直接上传本地 HTML。完整工作区的发布与回退方法见本机索引，公开工程副本不包含服务器工具。

## 进度字段

- `updated` 北京日期。`id` 为阶段字母和两位以上序号，是工作编号，不是功能号或验收用例号。`title`、`owner`（责任角色）、`needs`（前置编号列表）、`check`（通过条件）必填。写公开程度最低的摘要，不填联系人、地址、凭据或内部部署标识。
- 尚未开始不填 `state`，根据依赖显示“可开始”或“待前置”。认领后填 `active`，受阻填 `blocked` 和 `blocker`，解释影响与解阻条件。独立工作可以并行，阻塞项不允许标成通过。
- `review: true` 表示需要本人验收，提交验收时 `state: "review"`，本人实际验收后才写 `accepted: true` 并转 `done`。`review` 和 `done` 都必须附 `evidence`，填写仓库根目录下以 `docs/` 开头的可访问 Markdown 文件路径，使用正斜线，不含空白、`..` 或锚点。证据须脱敏并能随工程副本核验。工具可查记录存在与否，不能代本人判断内容。
- `accepted` 只接受布尔值，只有需本人验收且已完成的任务可填 `true`。待验收时不计入已完成；首页优先显示待本人验收项，其次显示进行中、可开始项。
- `version` 只填实际使用的完整版本，未编号时省略。进度页可按版本检索，交付详情见[版本日志](../docs/版本日志.md)。任务拆分后保留已有编号；增加子任务并更新阶段验收的 `needs`。不要让已完成项依赖未完成项。
