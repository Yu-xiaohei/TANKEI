# A-09 · 方案 4：Poppy Conversations 回程

2026-12-24 · A-09 / 连接适配 / Codex Desktop / GPT-5 · 基线 `81aa03c`，分支 `codex/a-03-core`。仅补充 `SELF-11`，不改 `009.2` 的产品版本和验收门槛。

**本机两条虚构任务均完成，真实 Muse 业务往返仍为 `0/2`。** 本人只在 Muse 发一次指令是目标。测试用官方代理身份和回环 HTTPS 客户端代替 Muse，实际经过隔离 Core、PostgreSQL 16 和本地样例工具。没有公网部署，没有访问真实旁聊、手机、付费 API 或个人数据。

## 结果

| 问题 | 实际证据 | 限制 |
|---|---|---|
| 同一协议 Session 是否可以有不同对话？ | 两次创建分别获得服务端生成的 `conversation_id`，即使内容相同，完成核对码也不同 | 协议对话不是 Muse 旁聊。相同代理和用户换 Session 后仍能读同一对话；其他用户读返回 404 |
| 先受理、后完成是否可行？ | 第一次 POST 返回受理快照。A 保持事件流，B 按游标等待读取。隔离 Core 先完成 B，再完成 A；客户端各收到自己的唯一结果，无需再发用户消息 | `accepted` 只指测试代理受理。测试客户端主动保持读取，不表示真实 Muse 会保持订阅或自行重连 |
| 如何判断确实读到了完成事件？ | 只有通过样例校验后才生成随机 `data.verification`，同一事件重读保持不变。结果缺失、错配或失败则只返回 `unknown`，不泄露原因，不重试 | 核对码不是凭据、路由标识或签收证明，不用于授予权限 |
| 重放、掉线、关闭会怎样？ | 相同签名请求拒绝重复；换签名重发相同业务 ID 与正文只回原响应，改路径或正文返回 409。断线后凭 `Last-Event-ID` 续读，优先于查询游标。关闭后不写迟到结果 | 状态只在单个进程内；关闭对话不等于取消 Core 任务，不保证服务重启后恢复 |
| 读取是否触发签收？ | 两条任务、两次本地工具执行、零手机请求；客户端读完后两个收件箱各有一条待投递事件，确认表为零 | 本机不调用 `collect()` 或 `/ack`。真实收件、延迟和费用尚无证据 |

## 实现范围

[代理处理器](../../scripts/muse-poppy/conversations.mjs)仅接受同一回环 HTTPS 端口和预登记测试身份，不自启监听。复用[原探针](../../scripts/muse-poppy/probe.mjs)的请求验证，将方法和路径绑定到实际操作。旧只读试点入口仍只允许原 GET。未增加公网启动参数、第三方包或产品路由。

会话按代理和用户归属，请求号在该归属内跨路径去重。`sid` 不作聊天号；消息内容不决定收件人。只把 `sample-a`、`sample-b` 交给测试适配器，其他文本不执行。请求体至多 16 KiB，每实例至多保留 64 条已接受请求，每个对话最多 8 条等待读取；长轮询至多 5 秒，事件流至多 8 秒。只验证无业务登录的消息子集，不提供人工接管、直接对话、扩展和生产级存储。

[隔离适配器](../../tests/test_muse_poppy_core.py)由 [Node 专项](../../tests/test_muse_poppy.mjs)显式启动。两个 `Origin` 都是本地测试夹具，不从 Muse 参数创建真实授权。每个测试对话独立配对，走 `MuseConnector.submit`、一次性测试批准、`execute`、任务详情和收件箱核对；只把对应样例的地点交还测试代理。串行反序是测试安排，不是生产调度策略。

依据：[Poppy 1.0 定版规范](https://github.com/personal-agent-protocol/personal-agent-protocol/blob/1eef4ecc98c8f6e3b7199e644a1dc8e9a95c293e/content/versions/1.0/spec.mdx) 第 8.2 至 8.7 节。`working` 表示正在组织当前回复，不能拿它表示耗时业务一直在执行。回完受理后为 `false`，完成结果另写消息。第 9 节的 `tasks.endpoint` 用于说明任务覆盖、技能或反馈，不提供原聊天投递。

## 复现

先按[只读实验](a-09-poppy.md#复现)准备固定版工具、依赖和 `TANKEI_POPPY_KIT`，并按 [Core 手册](../../services/core/README.md)准备项目虚拟环境和隔离 PostgreSQL 16。仓库根执行：

```powershell
$env:TANKEI_POPPY_CORE = '1'
node --test tests/test_muse_poppy.mjs tests/test_muse_poppy_trial.mjs
```

未设 `TANKEI_POPPY_CORE=1` 时跳过隔离 Core 专项，不可据此声称接通 Core。另在 `services/core/` 执行：

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s ..\..\tests -p 'test_core_muse*.py' -v
```

Windows 实测：从新增模块缺失开始，修复测试端 GET 误带正文和接收端未兼容分块 POST 后，通过官方校验。增加独立完成码前复现缺失和同文不可区分。最终 Node 22 项通过，5 项仅 Linux 套接字或 Nginx 检查未运行；原 Core / Muse 回归 22 项通过。两组官方检查嵌套在 Node 测试内，不重复计数：

- Conversations：76 项通过，其中 `conversations.*` 40 项全部通过；多版本与扩展发现 3 项不适用。
- 原只读探针：37 项通过，4 项不适用。该入口不处理对话 POST。

## 下一步

仅在另行确认共用主机准入或本轮监测例外后，准备独立、限时的虚构试点。不得将本机测试身份、Core 测试批准或数据库搬上公网。先核对隔离和撤回，最长 30 分钟，原 A/B 各一条虚构委托，异常即撤回。不使用 GET 写状态、不接真实 Core、不控制手机。

关键观察是：Muse 是否创建两条独立协议对话，先回复已受理并结束当前轮，在服务器稍后完成后，无追加消息、手动查询或新建提醒，仍把各自的完成核对码送回原旁聊。分别记录创建、读取方式、完成、展示、延迟和费用。只看到受理、同轮等待、连接成功或事件被读都要单独记录，不能代替原聊展示。即使虚构样例成功，仍须单独验证可信绑定、跨聊拒绝和回执，不能直接开放私人任务或通过 `B01`。
