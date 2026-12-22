# 第一次运行 · DEV-LOCAL

当前可以运行**工程自检**及 [A-02 设备状态](../../apps/web/alpha/status.html)。按[主控说明](../../apps/controller/README.md)构建 `002.1`，切换「模拟场景」对照[验收记录](../quality/a-02-status.md)。[A-01 设计基线](../features/theme/README.md)仍在下方，右上角可看「柔雾参考」。Web 保留 [B 柔雾 30%](../../apps/web/alpha/theme.html) 和[原版验收页](../../apps/web/alpha/baseline.html)。两端只展示本地样例，不连接业务服务或控制手机。

**A-03 本地 Core** 可独立运行[启动保护及 PostgreSQL 联测](../../services/core/README.md#复现)。夹具自建空库和临时角色，测试结束后关闭并移除。无需真实账号；不与 A-02 联机。见[实测记录](../quality/a-03-core.md)。

## 环境和命令

| 环境 | 本次状态 | 用途 |
|---|---|---|
| Windows / PowerShell、Node.js 24.13.0（x64） | 已核对 | 内置模块运行检查及生成进度页，不要求 `npm install` |
| Git 2.52.0.windows.1 | 本地仓库启用 | 检查私有路径排除；无仓库时明确跳过，不表示隐私检查通过 |
| Python 3.14.2 | 可选，完整工作区已验证 | 仅用于归档原有校验程序 |
| 其他系统、Node 版本 | 未验证 | 不作为已支持环境 |
| JDK 17、Gradle 9.3.1、AGP 9.1.1、Android SDK 35 | 主控独立 Alpha 已验证 | 仅主控构建需要；[主题实测](../quality/a-01-theme.md)与[状态实测](../quality/a-02-status.md) |
| uv 0.11.7、Python 3.13.13、PostgreSQL 16.16 | 本机独立环境已验证 | 仅 Core 测试需要，不随 Node 工程检查自动启动 |
| 生产数据库、模型及连接器 | 未接入 | 不影响本轮检查 |

使用完整本地工作区或经审查的独立工程副本。进入同时含 `README.md`、`docs/`、`scripts/` 和 `tests/` 的项目根目录。第一条查看版本，第二条为日常只读检查。

```powershell
node --version
node scripts/prepare.mjs
```

看到“工程检查通过”并返回 0 后，打开[本地进度页](../work/index.html)。在工作节点展开 [A-02](../work/index.html#A-02)，沿 `SELF-04` 查看主控模拟器自测，沿 `INT-10` 查看真机复验条件。切到[产品验收](../work/index.html#acceptance)，按 A 阶段筛选、搜索“计算器”，展开 `C02` 对照联测。清单独立计数，筛选条数不是通过数。

页面无需服务器，浅色、深色或跟随系统的偏好仅存浏览器本地，禁用存储时只在本页有效。关页即可结束，无需停止服务或删除数据。

仅需单独跑测试或更新产物时，再使用以下命令：

```powershell
node --test tests/*.test.mjs
node scripts/prepare.mjs --write
node scripts/prepare.mjs
```

依次为单独测试、按源文件更新产物、复核生成结果。`prepare.mjs --write` 生成 `docs/work/index.html`、`apps/web/alpha/status-data.js` 及原始清单存在时的本地对照表，不重建本地表单或画布。设计变量变更先运行 `node scripts/design.mjs --write`，再核对差异。浏览器回归见 [Web 说明](../../apps/web/README.md)，不随工程自检启动。

## 配置与排障

- 工程自检不加载 `.env`，没有密钥或联网配置。输入示例见[合成请求](../../contracts/submit.json)，进度配置见[工具说明](../../scripts/README.md)。不要往示例填个人资料。
- 执行失败先确认工作目录和 Node 版本；出现依赖循环或缺证据时按任务号检查，不能直接把状态改为已完成。若仅提示产物过期，检查源文件后再用 `--write`。
- 无本地参考材料会跳过清单映射；完整工作区应看到 223 项。`git check-ignore` 检查异常时停止提交，核对根目录及排除规则。私有原件未附带时不要补造。
- 完整工作区可另运行 `python -B archive/preview-20261217/verify.py`。应检查 1,059 项，缺失或变化 0。出现异常先对照校验清单，不要重写清单使其通过。
