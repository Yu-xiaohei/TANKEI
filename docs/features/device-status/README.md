# UI-STATUS-SUMMARY · 只读设备状态

`A-02` / 功能 `002` · 界面设计 · 2026-12-22 · [独立 Alpha 待本人确认离线体验](../../quality/a-02-status.md)。依据[设计基线](../../design/README.md)与[实施计划](../../plans/2026-12-22-design-baseline.md)。

**入口。** 打开[离线 Web](../../../apps/web/alpha/status.html)或[主控调试版](../../../apps/controller/README.md)，切换「模拟场景」。桌面左侧列表与手机选择器仅用于验收。设备摘要本身无控件，展示设备别名、连接、最近上报、执行条件及原因、最近任务和各项读数。不推断许可、不读真实手机、不自动重试。

**输入。** [虚构样例与文案](../../../packages/design/status.json)由 `node scripts/prepare.mjs --write` 生成 Web 离线数据，Android 仅在 debug 构建时复制原文件。这是测试数据格式，不是服务端契约。正式接口仍需分别核验设备、任务和各读数的查看权。

**边界。** [Web](../../../apps/web/device-summary.js)和[原生视图](../../../apps/controller/src/main/java/com/yunobase/tankei/console/DeviceSummaryView.java)切换时先清掉旧内容，只接受当前请求、当前目标的一次响应。未显式允许查看时不显示设备信息。任务为 `null` 表示无任务；未授权的任务省略；可见但缺结果时显示“结果未知”。读数没有采样时间则显示“未获取”，过期读数保留时间。连接中断不改写上次结果。

**停止与后续。** 关闭页面或退出应用即可停止。外观仍是参考。时间范围、趋势、详细日志、联网、认证、指令与重连均不在本次范围。[两端离线自测](../../work/self.md#self-03)通过，A-02 经本人确认后才进入 A-03。真实上报在 A-11 的 [INT-10](../../work/integration.md#int-10) 另验。
