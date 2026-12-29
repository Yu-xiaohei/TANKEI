# PREP · 工程检查与进度页生成

维护：工程维护；主审：项目所有者。根目录执行 `node scripts/prepare.mjs`。只用 Node.js 24 内置模块；本地已有 Git 仓库时还会检查排除规则。工具不访问网络、不执行产品任务、不自动提交。

| 入口 | 输入 | 输出与边界 |
|---|---|---|
| [prepare.mjs](prepare.mjs) | 工程 Markdown、Git 路径、任务表、注册测试 | 核对本地相对文件链接、现行 Markdown 的 `#` 标题锚点与表格列数、生成结果以及测试。跳过外部地址和 HTML 锚点；旧阶段总结仅核文件链接，历史知识库快照不做内容校订 |
| [markdown.mjs](markdown.mjs) | 由 `prepare.mjs` 提供的 Markdown 与待生成文件 | 跳过围栏代码，按文件和行号报告相对链接、标题锚点和表格列数问题 |
| [work.mjs](work.mjs) | [任务表](../docs/work/tasks.json) 与 [页面模板](board.html) | 校验工作节点及四份清单的依赖、环境、版本和结论，生成四份 Markdown 和独立 HTML，不嵌入证据正文 |
| [reference.mjs](reference.mjs) | 原始 223 项检查清单（完整工作区可选） | 映射起步入口及后续触发条件，仅本地 `docs/work/reference.local.md`。原表结构变化先审映射 |
| [theme.mjs](theme.mjs) | [色表](../docs/design/palette.css) 与 [网页标志](../assets/brand/03-web/tankei-web-auto-theme.svg) | 生成可离线使用的共享样式，不改原图 |
| [design.mjs](design.mjs) | [设计变量](../packages/design/tokens.json)与[工具栏样式](../packages/design/frost.css) | `node scripts/design.mjs --write` 先校验，再生成工程色表、Web CSS 和 Android 资源。工程自检核对生成物，不自动改写它们 |
| [sync-tools.mjs](sync-tools.mjs) | 完整工作区内的三个表单和画布模板 | 只在更新主题时运行 `node scripts/sync-tools.mjs`，再按本机索引重建画布和进度页。独立工程无需本地工具 |

`node scripts/prepare.mjs --write` 先检查再落盘，亦将[状态样例](../packages/design/status.json)生成为[离线脚本](../apps/web/alpha/status-data.js)。日常只读命令不带 `--write`，产物和源不一致时会退出并指出文件。四份清单和进度页内容来自任务表，布局来自 `board.html`，共享外观由 `theme.mjs` 内嵌；不手改生成物。生成时核对报告标记，打开页面不读报告、不实时运行测试。

**定位失败。** 任务、依赖与证据先查 `work.mjs` 的 `validate`，页面字段查 `renderBoard`，原表映射查 `reference.mjs` 的 `reference`。在根目录执行 `node --test tests/test_work_index.test.mjs` 可单独验证任务工作流。`prepare.mjs` 自动发现 `tests/` 顶层的 `test_<名称>.test.mjs`，需在[验证文件登记](../docs/agent-files.md)列出路径；新框架或子目录另行确认发现方式，不能只登记不运行。

**进度交付。** `prepare.mjs` 保持离线。按[节点同步规则](../CONTRIBUTING.md#进度与-git-同步)另行推送 Git、发布并回读开发站 `/progress/`，不能直接上传本地 HTML。完整工作区的发布与回退方法见本机索引，公开工程副本不包含服务器工具。

**提交前复查。** 暂存后在根目录运行 `node scripts/check-index.mjs`，检查被强制加入的排除路径。没有其他 Git 钩子时可按次用 `git -c core.hooksPath=scripts/hooks commit` 在提交时再次检查。不要用它覆盖现有钩子。路径检查不能代替对暂存内容逐项复核，也不能移除历史副本。

**推送前复查。** 在完整副本根目录运行 `node scripts/check-history.mjs`。仅核对 `HEAD` 可达的全部提交路径，包括后续已删除、合并引入的路径，不读取文件正文。按当前排除规则和保留目录判断。`0` 为路径检查通过，`1` 为命中私有路径，`2` 为无法完整核验（含浅克隆、对象缺失、超出检查容量等）。后两种都停止推送。若发生误收录，按[安全规则](../SECURITY.md#工程资料)处理，不自行重写或强推。

仅在有推送授权、确认不存在其他有效钩子时，可对该次推送使用 `git -c core.hooksPath=scripts/hooks push`。此时 [pre-push](hooks/pre-push) 从 Git 接收实际引用，逐一检查所有非删除目标的完整历史，不因上次已推送而忽略旧提交。没有常驻配置；直接使用普通 `git push` 不会自动启用此仓库内的脚本。路径检查不能替代内容审核，不能证明托管平台的缓存、分叉或其他副本已清除。

## 进度字段

- `tasks` 是工作节点，负责排期、依赖和本人确认。`development`、`self`、`integration`、`acceptance` 分别是[四份清单](../docs/quality/README.md)。四类独立计数，准备工作只保留节点。
- `updated` 北京日期。`id` 为阶段字母和两位以上序号，是工作编号，不是功能号或验收用例号。`title`、`owner`（责任角色）、`needs`（前置编号列表）、`check`（通过条件）必填。写公开程度最低的摘要，不填联系人、地址、凭据或内部部署标识。
- 尚未开始不填 `state`，根据依赖显示“可开始”或“待前置”。认领后填 `active`，受阻填 `blocked` 和 `blocker`，解释影响与解阻条件。独立工作可以并行，阻塞项不允许标成通过。
- `review: true` 表示需要本人验收，提交验收时 `state: "review"`，本人实际验收后才写 `accepted: true` 并转 `done`。`review` 和 `done` 都必须附 `evidence`，填写仓库根目录下以 `docs/` 开头的可访问 Markdown 文件路径，使用正斜线，不含空白、`..` 或锚点。证据须脱敏并能随工程副本核验。工具可查记录存在与否，不能代本人判断内容。
- `accepted` 只接受布尔值，只有需本人验收且已完成的任务可填 `true`。待验收时不计入已完成；首页依次提示受阻、待本人确认、进行中、可开始项。
- `version` 只填实际使用的完整版本，未编号时省略。进度页可按版本检索，交付详情见[版本日志](../docs/版本日志.md)。任务拆分后保留已有编号；增加子任务并更新阶段验收的 `needs`。不要让已完成项依赖未完成项。

## 清单字段

1. 每行填写唯一 `id`、所属工作号 `task`、`title` 和 `check`；`owner` 默认继承节点。`needs` 填本节点或其上游节点的清单号。工作前置和清单前置都完成、所属节点已启动，才可执行。`review` 或 `done` 节点下的全部清单行均须 `done`。
2. `DEV-` 默认 `mode: code`；`SELF-` 按端选 `web`、`emulator`、`unit`、`simulation`，须关联本节点实现。`pilot` 只做可行性或冲突小测。`INT-` 依实际环境选 `database`、`isolated`、`service`、`device`、`chain`、`restore`、`soak` 或 `shadow`。产品验收保留原 14 个用例号，默认 `audit`，须引用联测。
3. 未执行不填 `state`；执行中填 `active`；`blocked` 同时登记节点阻塞。实际失败填 `failed`，已实现或通过填 `done`。后二者须写 `proof`，含 `mode`、`version` 和 `evidence`，报告放在 `docs/quality/`。不得拿另一项的报告、版本或环境充数。
4. 报告按[质量要求](../docs/quality/README.md#记录与复测)写实测详情，并单独写一行标记，如下。结论限“已实现”（开发）、“通过”（核验）或“失败”。失败和复测依次追加，同编号、环境、版本取最后一条。标记仅供一致性检查，不能替代实测。

```markdown
- `SELF-04` · Android 模拟器 · `v0.1.0.0-alpha002.1.1222` · 通过
```

本地浏览器检查 `node tests/test_work_web.cjs`，发布候选和已授权的公网回读分别加 `--candidate`、`--online`。均须本机已有 Playwright 和 Chrome，离线工程自检不调用这些入口。
