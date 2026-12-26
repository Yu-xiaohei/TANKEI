# TANKEI Controlled

这是 A-11 的被控端协议层最小 Android 模块。当前只负责在设备本地生成并校验严格的连接、心跳和只读上报帧，不打开网络、不保存真实密钥，也不声明无障碍、调试或远程控制权限。

## 本地复现

在本目录使用 JDK 17、Android SDK Platform 35 和 Build Tools 36：

```powershell
gradle --offline --no-daemon --console=plain assembleDebug assembleDebugAndroidTest
adb -s emulator-5554 install -r .\build\outputs\apk\debug\controlled-debug.apk
adb -s emulator-5554 install -r .\build\outputs\apk\androidTest\debug\controlled-debug-androidTest.apk
adb -s emulator-5554 shell am instrument -w -r `
  -e class com.yunobase.tankei.controlled.test_controlled_protocol `
  com.yunobase.tankei.controlled.alpha.test/com.yunobase.tankei.controlled.test_controlled_protocol
```

真实 WSS、设备凭据存储、采集器、Core 路由和 N8P 真机仍是后续准入项。
