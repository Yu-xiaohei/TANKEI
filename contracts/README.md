# TASK-SUBMIT · 接收任务的最小约定

本机 Alpha v1，未对外发布。维护：核心服务；当前调用方是隔离 HTTP 夹具，接入 Muse 前另核兼容性和身份映射。业务边界见[功能卡](../docs/features/task-receipt/README.md)。

| 项 | 约定 |
|---|---|
| 操作 | `POST /v1/tasks`。来源从已配对连接取得，正文无权选择来源、授权或预算。虚构的 `caller` 和 `frozen` 是测试条件，不能作为请求字段。 |
| 最小正文 | `request_id` 来源内唯一；`thread_ref` 指向已验证的原会话；`goal` 为目标。均为非空字符串，不接受额外字段。执行建议和期限待扩展，不静默忽略。 |
| 校验顺序 | 每次提交（包括重试）先核冻结、撤权与配对身份，不通过返回 `403`。再核正文，缺项、空白、类型错误或额外字段返回 `400`。会话不可见返回 `403`，不查询或透露旧任务。拒绝请求不占用请求号。 |
| 接收 | 校验通过再按认证来源与 `request_id` 去重。首次提交时任务、首事件及必要待发记录须一同持久化，成功才返回 `201`、`task_id`、初始 `revision`。受理不等于执行或审批。 |
| 重试 | 同来源同号、字段值完全相同（字段顺序无关）返回 `200` 和原接收回执，不代表当前进度。改目标或换到另一个**可见**会话才是 `409` 冲突，不改原任务。不同来源不共用请求号空间。存储异常不得回成功，超时按原请求号核对。 |
| 查询与变更 | `GET /v1/tasks/{id}` 查当前版本；`POST /v1/tasks/{id}/changes` 变更目标或请求停止。停止禁止后续动作，已发动作另核实。 |
| 取件与回执 | `GET /v1/inbox` 只取原收件方未确认的结果，读取不删除。`POST /v1/inbox/{event_id}/ack` 只确认该事件，不表示本人已读或批准。 |
| 兼容 | 新字段先明确缺省值、旧端能力和拒绝策略，再增双向样例。改变请求号作用域或重放语义须另定迁移与回退，不直接覆盖旧约定。 |

## 传输与错误

仅本机回环。一次性隔离身份由夹具创建，单一 `Authorization: Bearer` 头传递随机 32 字节的无填充 base64url 值，服务只按摘要查有效配对。每个配对绑定一个来源和会话，冻结、撤销或到期即拒绝。不可传入真实凭据。有正文时用 `Content-Type: application/json`，UTF-8，最多 65536 字节，标识各限 512 字节。拒绝重复键、纯空白文本、字段类型不符、NUL 和无效 Unicode；字段值不自动裁剪。

接单成功返回 `{"task_id":"<UUID>","revision":1}`，失败只返回 `{"error":"<类别>"}`，均不缓存。`400 invalid` 修正参数；`403 denied` 先核对连接授权，不探测其他会话；`409 conflict` 核对请求原意，不换号重试相同委托；`503 unavailable` 或回包丢失时先查服务就绪，再用相同请求号和原文核对。异常不回显正文或存储细节。

在项目根目录执行 `node --test tests/test_task_receipt.test.mjs`。[虚构序列](submit.json)的 `expect` 简写为 `[状态码, 任务号, 初版]` 或 `[状态码, 错误类别]`。[离线脚本](../tests/test_task_receipt.test.mjs)只演练语义；[HTTP 联测](../tests/test_core_receipt.py)把实际 UUID 映射到顺序别名并逐条核对，见[实测](../docs/quality/a-04-receipt.md)。

## 查询、变更与补取

以下接口均须重新验证配对；不存在或不可见的任务、事件一律 `403`。成功均为 `200`。详见[重启与回执实测](../docs/quality/a-05-recovery.md)。

1. 查询返回 `task_id`、`thread_ref`、`revision`、`state`、`goal`、`waiting_for`、`result`。状态有 `accepted`、`running`、`unknown`、`completed`、`stopped`。结果未保存时为 `null`。执行中中断保留 `waiting_for: "reconciliation"`，即使后来停止也不清除；其他情况为 `null`。暂无费用和期限字段。
2. 变更仅接受 `{"request_id":"edit","revision":1,"goal":"新目标"}` 或 `{"request_id":"stop","revision":1,"stop":true}` 这样的正文。请求号与接单共用来源内命名空间；版本是 1 至 2147483646 的整数。只有已受理且未开始的任务能改目标。旧版、状态不允许或同号不同内容返回 `409`。成功返回 `task_id`、加一后的 `revision` 和 `state`，同号原文重试取原变更回执。
3. 取件可带 `thread_ref`、`limit`（十进制 1 至 100，默认 20）及 `after`（同一收件范围内的结果事件号）。不接受额外或重复参数。按事件时间和事件号排序，`items` 各含 `task_id`、`event_id`、`revision`、`seq`、`thread_ref`、`result`。有续页时 `next` 是本页末条事件号，否则 `null`。下一轮从头取，不能用游标代替确认。
4. 确认不带正文或查询参数，重复请求也返回 `{"received":true}`。其他结果仍可补取。开始和写入结果仅为内部测试调用，不提供 HTTP 执行、审批或计费接口。
