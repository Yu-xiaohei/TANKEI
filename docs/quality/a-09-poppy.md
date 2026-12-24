# A-09 · Poppy 只读接入验证

2026-12-23 · 连接适配 / Codex Desktop / GPT-5 / A-09 · 基线 `3a1a9cd`，分支 `codex/a-03-core`。独立验证工具，补充 `SELF-11`，不改 `009.2` 的产品代码、接口或验收条件。

**本机合成验证通过；一次真实 Muse Poppy 只读试点已完成。** A、B、B、A 四次真实签名请求各有不同请求标记，但会话标记全部相同，判为 `shared`，没有证明聊天隔离。试点已自动结束并恢复原站路由；没有真实任务或聊天收件。`INT-07` 仍受阻，`B01` 未通过。详见[决策与约束](../decisions/0002-muse-cloud.md#poppy-优先验证)。

2026-12-24 后续：[方案 4 · Conversations](a-09-conversations.md)使用独立的本机对话端点，未扩大本页只读试点权限。

## 两类证据

| 位置 | 实际检查 | 不能证明 |
|---|---|---|
| 官网公开材料 | 2026-12-23 北京时间约 18:00。本机 Node 直连超时，改用 Windows 正常网络、HTTPS 且不跟随重定向读取 [Muse 代理声明](https://muse.ai/poppy/agent.json)和[公开验证密钥](https://muse.ai/poppy/jwks.json)。声明含 1.0；当时两把不同编号的 ES256 公钥均由 `jose` 成功导入，未写入仓库 | 不代表收到 Muse 的签名，不是登录或聊天测试；公钥会轮换，数量不是固定条件 |
| 本机测试 | Node 24.13.0、OpenSSL 3.6.2、Windows x64。仅监听 `127.0.0.1` 随机 HTTPS 端口；临时证书仅本轮客户端信任，官方校验器生成测试身份，服务只信任预登记的本轮公开验证键 | 不代表真实 Muse 可发现自建服务、真实提交、主动推送或用户已读 |

本次使用 [Poppy 1.0 定版文本](https://github.com/personal-agent-protocol/personal-agent-protocol/blob/1eef4ecc98c8f6e3b7199e644a1dc8e9a95c293e/content/versions/1.0/spec.mdx)。同一提交的 1.1 标作草案。按[官方测试说明](https://github.com/personal-agent-protocol/personal-agent-protocol/blob/1eef4ecc98c8f6e3b7199e644a1dc8e9a95c293e/kit/company/validate/README.md#testing-locally)预登记的是测试代理，测试端的两份公开身份文档不属于 TANKEI 接口。未从请求头动态取回任何外部文档。

## 复现

在仓库根目录，使用原始换行的官方源码副本，设置 `TANKEI_POPPY_KIT` 指向包含 `kit/company/` 的根。已有副本时将 `$dir` 设为其路径并跳过前四行。首次联网准备后，[专项](../../tests/test_muse_poppy.mjs)和[试点边界测试](../../tests/test_muse_poppy_trial.mjs)只访问回环，和 `node scripts/prepare.mjs` 分开。

```powershell
$ref = '1eef4ecc98c8f6e3b7199e644a1dc8e9a95c293e'
$dir = Join-Path $PWD ('.agent-tmp/tmp_a09_poppy_' + (Get-Date -Format 'yyyyMMdd_HHmmss'))
git -c core.autocrlf=false clone --no-checkout https://github.com/personal-agent-protocol/personal-agent-protocol.git $dir
git -C $dir -c core.autocrlf=false restore --source=$ref --worktree -- kit/company/validate kit/company/schemas LICENSE
$env:TANKEI_POPPY_KIT = $dir
npm.cmd ci --prefix scripts/muse-poppy --ignore-scripts --no-audit --no-fund
node --test tests/test_muse_poppy.mjs tests/test_muse_poppy_trial.mjs
```

首次对照 GitHub 定版目录逐项核实校验器和 Schema 共 58 个运行文件，测试在导入前重核组合摘要。使用 [jose 6.3.1](../../scripts/muse-poppy/package-lock.json) 核对委托与请求签名。工具未引入 Core、产品数据库或 SDK，不读外部账户。本地临时身份和证书随测试目录一起移除。停止时先关闭本轮监听；不把 `.poppy/`、请求头、原始身份或密钥复制到仓库、聊天或报告。

## 实测

[实验处理器](../../scripts/muse-poppy/probe.mjs)只提供发现文档、OpenAPI 描述和无参数的 `GET /probe/v1/continuity`。先看测试模块缺失；只有描述文件时读数请求返回 `404`、官方 `session.start` 失败。完成签名验证和回应后，再复现两组判读测试缺少 `compare`，补完复测。Node 报告 1 个父测试和 6 个子测试均通过。官方检查包含在最后一个子测试内，不重复计数。

| 检查 | 实测结果 |
|---|---|
| 发现与操作 | 只声明一个 GET，无提交、取件、回执或后台入口。初测错误主机名在 TLS 即被拒，无法观察 HTTP。拆分复测后，证书不匹配时握手失败；证书匹配但 Host 缺指定端口时返回 `403` |
| A、B、B、A | 同一个模拟用户、两个协议会话，第二次 B 换委托密钥。四个请求标记均不同；两组会话标记分别稳定、相互不同 |
| 对照 | 同一 `sid` 换模拟用户后标记不同。四次共用同一组、同一路发生变化、交错返回分别识别。标记比较的是本轮 `client_id + sub + sid`，不是裸 `sid` |
| 不完整证据 | 缺一条、打乱顺序、替换标记、换实例、第五次有效请求均不能得到“两组分开”的结论。核对只在本机调用，没有远程查询入口 |
| 入口和重复 | 拒绝登录材料、重复版本头、查询参数和写入；并发提交同一已签名的 GET，仅一次成功。只保留本进程限时去重摘要，不能替代跨进程任务去重 |
| 官方校验器 | 选择 `discovery.`、`openapi.`、`session.`，启用 `--probe-session`，37 项通过，失败、警告和无法判定均为 0。跳过 4 项：无多版本声明及跨版本对照、无扩展、没有需要另测的对话、反馈或浏览器端点。未检验登录、业务写入、其他协议接口或生产合规 |

另在 `services/core/` 按[原连接器专项命令](a-09-muse.md#复现)复跑 `test_core_muse*.py`，合成会话、隔离库与侧聊检查 22 项通过。未重跑设备 SDK 或完整 Core 套件。

## 真实试点预检

2026-12-23，本机 Node 24.13.0 完成试点启动边界补充。新增启动器只接受不超过 5 分钟的 Muse `agent.json` / `jwks.json` 操作者快照，核对固定 Muse `client_id`、Poppy 1.0 和 ES256 公钥；请求处理只挂本机 Unix socket，不开公网 TCP。单轮最多 32 次元数据读取、4 次有效签名 GET，最长 30 分钟；未验签、重复请求或异常版本会关闭本轮进程。日志只写序号、分组号和标记摘要，不保留请求头或原始会话标识。

19:55 北京时间仅 GET Muse 声明的 JWKS 地址，HTTP 200、420 字节、2 把签名公钥；字段为 `alg/crv/kid/kty/use/x/y`，没有密钥落盘。本机协议公告声明 Poppy `1.0`、`0.4`、`0.3`；仅证明可读取公开密钥材料，不代表 Muse 实际发出签名请求。

`node --test tests/test_muse_poppy.mjs tests/test_muse_poppy_trial.mjs` 共 15 项通过，其中官方校验器 37 项通过、4 项不适用，试点边界 8 项通过。服务器系统 Node 18 未改动；试点使用隔离 Node 24 运行时。

### 真实只读试点结果

2026-12-23，北京时间约 22:33 至 22:43。本人一次性授权在开发站运行最长 30 分钟、最多 4 次有效签名读取的 Poppy 只读检查；本次豁免异地第三方监测，不代表共用主机准入通过，也不授权后续或正式部署。入口仅转发发现文档、OpenAPI 和无参数 `GET /probe/v1/continuity`，不接 Core、业务库、用户账号或手机。

本人在同一 A、B 两个空白聊天中按 A、B、B、A 各调用一次。四个响应中的 `request_marker` 均不同；四个 `session_marker` 均为 `8f85b92b7e04d9ed553fca60395fabf9`。本地标记是对 Poppy `client_id + sub + sid` 的带密钥摘要，因此这四次观察到同一个协议会话身份，分类为 `shared`，不是 `separate`。它不暴露原始声明，也没有给出可验证的原生聊天 ID。

第四次有效读取后，试点进程正常退出，临时 Nginx 路由恢复到原配置摘要 `941a3954c6309c68`；主站未关闭，只有试点入口关闭。不同请求标记只说明请求各自不同。相同会话标记不能证明 Muse 的原聊天身份绑定、跨聊权限控制、结果回投或收件回执；因此 Poppy 路线当前不能用于私人任务，`INT-07` 受阻，`B01` 未通过。

## 进度站发布

2026-12-23 20:17 北京时间，提交 `23c5fa2` 已推送并与 GitHub 工作分支核对一致。仅将开发站 `/progress/` 从清单 `da311d984423d1a8` 切至 `0e4d71ba1ab199fa`；静态包 SHA-256 为 `7e38c2ce3fc0f4e82f8ed0d56c51f767ac0d8b4a47ccf75cdff978cf1b50b967`，页面 67,245 字节，SHA-256 为 `f357d63110f794d53bf641ae701d31a6468180788b4be0a637621198b06dcc39`。独立 Nginx 预览、路由与文件隔离检查通过；HTTPS 回读与候选页字节一致。既有 Playwright 交互回归未运行，本机缺少 `playwright` 模块，未临时安装依赖。此次只是进度页发布，没有启动 Muse 端点；真实签名请求仍为 0，30 分钟 / 4 次试点预算未开始，`INT-07` 仍阻塞，`B01` 未通过。

## 真实试点条件

**下述是后续试点提案，不是当前运行的服务或操作指令。** 本次临时入口已关闭。任何再次试点或正式部署须重新授权并单独审核真实服务地址、固定的 Muse 签名来源与密钥轮换、拒绝未知来源、限流、数据最小化、停用与恢复。

1. 获准后先过[共用主机准入](../development/scope.md#资源与外部依赖)，使用隔离测试入口，单独核对 TLS、网络、负载、原站、恢复与停用。不得将进度站或测试身份当作业务入口。不改业务库，不连接手机，不启用循环或后台任务。
2. 仅开放三条只读路径，建议首轮最长 30 分钟，最多 4 次有效诊断读取，元数据读取单列并限制次数。只核对按顺序返回的成对随机标记，不向模型索要请求头、会话号、账号资料或私聊正文。请求只验签，原值不记日志；公网与本机不共用密钥或状态。
3. 两条已批准的空白测试聊天依次 A、B、B、A，每轮只取一次。先看 A 真实签名和匹配标记；若仅有网页浏览、未签名、出现登录或付费要求即停。记录本轮是否显示、各次耗时与平台已有用量依据。外部付费 API 预算为零；Muse 用量不能核对则记未决。测试完毕或到期关闭入口，复核原站。
4. `shared` 共用、`changed` 变化、`inconclusive` 证据不足，均不能用来路由聊天。`separate` 只表示这四次出现两组稳定且不同的联合值。即使如此，仍需可信宿主提供原聊天绑定、可核对的稳定委托和收件证据，再考虑[业务联测](a-09-muse.md#int-07-与-b01)。不自动进入 A-10。
