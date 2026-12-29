# TANKEI Node · 本机急停

A-11 / DEV-11，`v0.1.0.0-alpha010.16.1229`。这是独立的 Android 被控端。当前始终未绑定、未连接，未接入真实身份、读数采集、网络或设备执行。应用不声明权限。

点「本机急停」会立即禁止生成连接、心跳和只读上报帧，并在应用私有的 `noBackupFilesDir` 保存停止标记。重新打开或重启应用不会解除暂停。保存异常时继续拦截并提示重试。界面显示的「本机已暂停」只确认本地结果，Core 回执仍为「未确认」。应用没有恢复开关。

未配置身份时，客户端默认拒绝生成帧。仅 `androidTest` 在隔离目录中提供合成授权以核对原有签名协议和停止前后的行为。连接代次和序号限 `1..9007199254740991`，绑定标识须为小写规范非零 UUID，指标名须匹配 `[a-z][a-z0-9_]{0,31}`。每帧最多 8192 个 UTF-8 字节，拒绝时不推进序号。

## 本地复现

在本目录使用 JDK 17、Gradle 9.3.1、Android SDK Platform 35 和 Build Tools 36。最低安装版本为 API 30，目标版本为 API 35。只使用已核实的隔离模拟器。首次测试会实际触发本机急停，再次运行会核对暂停状态。需要手动点击时，请在首次安装后、运行测试前操作。

```powershell
gradle --offline --no-daemon --console=plain assembleDebug assembleDebugAndroidTest
adb -s emulator-5554 emu avd name
adb -s emulator-5554 install -r .\build\outputs\apk\debug\controlled-debug.apk
adb -s emulator-5554 shell am start -W -n com.yunobase.tankei.controlled.alpha/com.yunobase.tankei.controlled.LocalStopActivity
adb -s emulator-5554 install -r .\build\outputs\apk\androidTest\debug\controlled-debug-androidTest.apk
adb -s emulator-5554 shell am instrument -w -r com.yunobase.tankei.controlled.alpha.test/com.yunobase.tankei.controlled.test_controlled_protocol
adb -s emulator-5554 shell am force-stop com.yunobase.tankei.controlled.alpha
adb -s emulator-5554 shell am start -W -n com.yunobase.tankei.controlled.alpha/com.yunobase.tankei.controlled.LocalStopActivity
```

核对 `PASS`、`INSTRUMENTATION_CODE: -1`，再检查冷启动后的暂停状态和禁用按钮。不要在真机上运行这组测试。

构建时从 `apps/controller/` 复用主题资源，从 `assets/brand/05-node/` 读取细框标志。仅 Debug 使用右下角 `alpha` 斜幅。常规检查为 `gradle --offline lintDebug assembleRelease`。若本机缺少默认 Lint 32.1.1 而已有 32.5.3，可在当次命令附加 `"-Pandroid.experimental.lint.version=9.5.3"`，无需更改项目依赖。

## 本地验证

2026-12-29，API 36 独立模拟器已验证严格字段、非法 UTF-16、UTC 年份、8192 字节、组帧中途急停、新代次、存储失败及重开，进程冷启动后第二轮同样通过。已检查浅色常规字号、深色 320dp 宽和 200% 字号。与主控共用 [ReportValue](../../packages/device-wire/src/main/java/com/yunobase/tankei/wire/ReportValue.java)，实验端仅接收整数电量（0 至 100）和布尔供电状态。未验证 API 30 实机兼容性、系统重启、设备 WSS、远端回执或 N8P 真机。
