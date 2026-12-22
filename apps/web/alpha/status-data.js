// Generated from packages/design/status.json by scripts/prepare.mjs
const statusExamples = {
  "messages": {
    "loading": "正在读取设备状态",
    "empty": "暂无已绑定设备",
    "revoked": "暂无查看权限",
    "signedOut": "已退出登录",
    "missing": "未获取",
    "stale": "已过期",
    "unknownPermit": "执行条件未知",
    "unknownOutcome": "结果未知",
    "idle": "暂无任务",
    "reported": "最近上报",
    "permit": "执行条件",
    "task": "最近任务",
    "metrics": "设备读数"
  },
  "samples": [
    {
      "id": "expired", "label": "在线，许可过期", "access": "granted", "phase": "ready", "key": "a",
      "device": {
        "key": "a", "alias": "备用机", "model": "Redmi Note 8 Pro",
        "link": "在线", "reported": "12 月 22 日 20:30:12",
        "permit": "暂不可执行", "reason": "执行许可已过期",
        "task": { "visible": true, "title": "同步日程", "stage": "等待许可", "outcome": "尚未执行" },
        "metrics": [
          { "label": "电量", "value": "78%", "sampled": "20:30:12" },
          { "label": "网络", "value": "Wi-Fi", "sampled": "20:30:12" },
          { "label": "电池温度", "value": "32.4 °C", "sampled": "20:30:08" }
        ]
      }
    },
    {
      "id": "saving", "label": "低功耗上报", "access": "granted", "phase": "ready", "key": "a",
      "device": {
        "key": "a", "alias": "备用机", "model": "Redmi Note 8 Pro",
        "link": "在线", "reported": "12 月 22 日 20:26:00",
        "permit": "暂不可执行", "reason": "低功耗模式暂停执行，下次上报时间为 20:31:00",
        "task": null,
        "metrics": [
          { "label": "电量", "value": "14%", "sampled": "20:26:00" },
          { "label": "网络", "value": "4G", "sampled": "20:26:00" },
          { "label": "电池温度", "value": "29.1 °C", "sampled": "20:26:00" }
        ]
      }
    },
    {
      "id": "missingReceipt", "label": "中断，回执缺失", "access": "granted", "phase": "ready", "key": "a",
      "device": {
        "key": "a", "alias": "备用机", "model": "Redmi Note 8 Pro",
        "link": "连接中断", "reported": "12 月 22 日 20:28:03",
        "permit": "暂不可执行", "reason": "未收到上次操作的回执",
        "task": { "visible": true, "title": "同步日程", "stage": "操作已开始", "outcome": "结果待核对" },
        "metrics": [
          { "label": "电量", "value": "79%", "sampled": "20:28:03", "stale": true },
          { "label": "网络", "value": "Wi-Fi", "sampled": "20:28:03", "stale": true },
          { "label": "电池温度", "value": "32.3 °C", "sampled": "20:28:03", "stale": true }
        ]
      }
    },
    {
      "id": "completed", "label": "完成后离线", "access": "granted", "phase": "ready", "key": "a",
      "device": {
        "key": "a", "alias": "备用机", "model": "Redmi Note 8 Pro",
        "link": "离线", "reported": "12 月 22 日 20:18:10",
        "permit": "暂不可执行", "reason": "设备未连接",
        "task": { "visible": true, "title": "同步日程", "stage": "已完成", "outcome": "已核实成功" },
        "metrics": [
          { "label": "电量", "value": "82%", "sampled": "20:18:10", "stale": true },
          { "label": "网络", "value": "4G", "sampled": "20:18:10", "stale": true },
          { "label": "电池温度", "value": "31.8 °C", "sampled": "20:18:10", "stale": true }
        ]
      }
    },
    {
      "id": "partial", "label": "部分读数缺失", "access": "granted", "phase": "ready", "key": "b",
      "device": {
        "key": "b", "alias": "测试机", "model": "Android 设备 B",
        "link": "在线", "reported": "12 月 22 日 20:30:11",
        "permit": "可执行", "reason": "仅限已授权的日程同步",
        "task": null,
        "metrics": [
          { "label": "电量", "value": "64%", "sampled": "20:30:11" },
          { "label": "网络" },
          { "label": "电池温度", "value": "31.2 °C", "sampled": "20:15:00", "stale": true }
        ]
      }
    },
    { "id": "loading", "label": "加载中", "access": "granted", "phase": "loading" },
    { "id": "empty", "label": "无绑定设备", "access": "granted", "phase": "empty" },
    { "id": "revoked", "label": "查看权限撤销", "access": "revoked" },
    { "id": "signedOut", "label": "退出登录", "access": "signedOut" }
  ]
};
