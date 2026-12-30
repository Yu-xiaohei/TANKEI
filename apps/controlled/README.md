# TANKEI Node · 本机急停

A-11 / DEV-11，`v0.1.0.0-alpha010.20.1230`。这是独立的 Android 被控端。常规 Debug 和 Release 不声明权限，应用入口始终未绑定、未连接，不采集读数或执行任务。另有[专用模拟器实验包](#模拟器与管理页联测)，不提供给真机安装。

点「本机急停」会立即禁止生成连接、心跳和只读上报帧，并在应用私有的 `noBackupFilesDir` 保存停止标记。重新打开或重启应用不会解除暂停。保存异常时继续拦截并提示重试。界面显示的「本机已暂停」只确认本地结果，Core 回执仍为「未确认」。应用没有恢复开关。

未配置身份时，客户端默认拒绝生成帧。仅 `androidTest` 在隔离目录中提供合成授权以核对原有签名协议和停止前后的行为。连接代次和序号限 `1..9007199254740991`，绑定标识须为小写规范非零 UUID，指标名须匹配 `[a-z][a-z0-9_]{0,31}`。每帧最多 8192 个 UTF-8 字节，拒绝时不推进序号。

## 隔离配对

[PairingCode](src/main/java/com/yunobase/tankei/controlled/PairingCode.java) 接收手输码或至多 2048 × 2048 的二维码像素，严格匹配同一份邀请。解析器不打开 URL、不读剪贴板，也不能指定服务地址。[DeviceBinding](src/main/java/com/yunobase/tankei/controlled/DeviceBinding.java) 在申请前保存本机身份，申请答复丢失时只用原身份查证，找不到记录不重发。仍待确认或旧设备占用时不消费绑定机会；只有原申请处于可绑定状态才记录尝试并提交一次。重连先使旧流失效，核对原绑定后原子写入下一代次。

只有 Lab 加载[配对面板](src/lab/java/com/yunobase/tankei/controlled/PairingPanel.java)。未配置服务时可在本机核对格式，不能提交。手输可用连续 32 位或每 4 位用短横线分组。点「扫描二维码」才申请相机权限；[取景器](src/lab/java/com/yunobase/tankei/controlled/PairingCamera.java)只用后置相机，在内存解析亮度平面，识别后回填，仍须单独提交。拒绝、相机不可用或超时可改手输。取消、切后台或急停会关闭取景器，离开页面清空配对码和指纹，不保存表单状态。

[BindingVault](src/main/java/com/yunobase/tankei/controlled/BindingVault.java) 在应用专属 `noBackupFilesDir` 原子写入加密记录，保护密钥由 Android Keystore 生成。记录损坏、密钥丢失或授权不可用均停止，不自动生成替代身份。仅测试包提供合成服务端，正式应用默认拒绝，真实认证和远端服务仍未接入。

`DeviceBinding.syncStop` 仅核对原申请的停止状态，不生成连接。即使尚未保存绑定答复，也要先持久化本机暂停，才能确认停止。回执丢失时保持未确认，下次先读回原记录，不重发已记录的确认。无法保存、身份失效或查证失败均阻断现有上报。只有仪器测试接入合成端点或回环服务；Lab 面板需查回确认后才显示回执「已确认」。

## 本地复现

在本目录使用 JDK 17、Gradle 9.3.1、Android SDK Platform 35 和 Build Tools 36。首次构建需从 Maven Central 解析 `com.google.zxing:core:3.6.0`，缓存后可离线运行。最低安装版本为 API 30，目标版本为 API 35。只使用已核实的隔离模拟器，下文序列号按实际专用实例替换。首次测试会实际触发本机急停，再次运行会核对暂停状态。需要手动点击时，请在首次安装后、运行测试前操作。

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

核对 `PASS`、`INSTRUMENTATION_CODE: -1`，再检查冷启动后的暂停状态和禁用按钮。不要在真机上运行这组测试。独立恢复探针只在专用可丢弃模拟器使用：在仪器测试 `-w -r` 后加入 `-e binding_probe <阶段>`。依次 `seed`、重启应用或模拟器、`reopen`、同签名同版覆盖安装、`upgrade`，期望代次 1、2、3。`discard` 只删除探针密钥和记录，`cleared` 核对二者均不存在。另测清除应用数据只在无个人数据的专用实例操作。

跨版回归：在上一版依次执行 `cleared`、`seed`、`reopen`，保留数据；同签名覆盖安装本版应用与仪器测试包，核对 `versionCode=6` 后执行 `upgrade`、`discard`、`cleared`。随后运行不带参数的完整测试，检查本机停止标记和回执丢失、重复确认、保存失败等路径。

构建时从 `apps/controller/` 复用主题资源，从 `assets/brand/05-node/` 读取细框标志。Debug 和 Lab 都使用右下角 `alpha` 斜幅。常规检查为 `gradle --offline lintDebug assembleRelease`。若本机缺少默认 Lint 32.1.1 而已有 32.5.3，可在当次命令附加 `"-Pandroid.experimental.lint.version=9.5.3"`，无需更改项目依赖。

## 模拟器与管理页联测

仅在可丢弃的 Android 36 模拟器 `test_tankei_36` 上使用。先按 [Core 浏览器联测](../../services/core/README.md#本人验证与浏览器联测)设置当前进程的 `JAVA_HOME`、`NODE_PATH` 和 `TANKEI_TEST_ZXING`；`ANDROID_HOME` 指向本机 SDK。以下从 `apps/controlled/` 执行，示例序列号须换为所建实例，安装前逐项核对模拟器名称、系统和包名。

```powershell
gradle --offline --no-daemon -PtankeiDeviceLab=true assembleLab assembleLabAndroidTest lintLab
$env:TANKEI_TEST_AVD = 'emulator-5554'
adb -s $env:TANKEI_TEST_AVD emu avd name
adb -s $env:TANKEI_TEST_AVD shell getprop ro.kernel.qemu
adb -s $env:TANKEI_TEST_AVD shell getprop ro.build.version.sdk
```

仅当依次为 `test_tankei_36`、`1`、`36` 且实例归本次试验时，安装新建的 Lab 应用和仪器测试包。两包都不是常规 Alpha。

```powershell
adb -s $env:TANKEI_TEST_AVD install -r .\build\outputs\apk\lab\controlled-lab.apk
adb -s $env:TANKEI_TEST_AVD install -r .\build\outputs\apk\androidTest\lab\controlled-lab-androidTest.apk
$runner = 'com.yunobase.tankei.controlled.alpha.lab.test/com.yunobase.tankei.controlled.test_device_https'
adb -s $env:TANKEI_TEST_AVD shell am instrument -w -r -e phase form $runner
Set-Location -LiteralPath ../../services/core
uv run --locked --offline python -B -m unittest discover -s ../../tests -p test_device_console_browser.py -v
```

仅 `com.yunobase.tankei.controlled.alpha.lab` 声明联网和可选相机权限，禁止明文；HTTPS 实现只在 `androidTestLab`。模拟器经宿主回环别名访问临时端口，只信任本次测试证书。测试夹具把 Chrome 的虚构邀请图片交给指定仪器进程，对照像素与带行填充的亮度平面，再通过实际输入框提交，不把配对材料放在命令行。通过面板查回原申请、核对指纹、确认绑定、先持久急停再查证，最后验证撤销，销毁测试密钥与记录。不产生设备执行权限，不连接远端。

**单独验证相机。** 同一专用模拟器使用 `-camera-back emulated -camera-front none`，不连接电脑摄像头。用上面的仪器命令将 `form` 改为 `deny`，在初始未授权状态下验证拒绝后能手输；再仅在模拟器为 Lab 允许相机，运行 `camera` 核对首帧、取消、离开和急停。各阶段须返回 `PASS` 和 `-1`。撤回模拟相机权限后关闭专用模拟器；在未设置 `TANKEI_TEST_AVD` 的独立进程复测默认合成读数路径。虚拟预览和测试图解码均不能替代真实光学扫码。

## 本地验证

2026-12-29，API 36 独立模拟器已验证严格字段、非法 UTF-16、UTC 年份、8192 字节、组帧中途急停、新代次、存储失败及重开，进程冷启动后第二轮同样通过。已检查浅色常规字号、深色 320dp 宽和 200% 字号。与主控共用 [ReportValue](../../packages/device-wire/src/main/java/com/yunobase/tankei/wire/ReportValue.java)，实验端仅接收整数电量（0 至 100）和布尔供电状态。`010.17` 另通过合成二维码识别、加密存储、进程重开、模拟器系统重启、同版覆盖和清数据后失效。未验证 API 30 兼容性、跨版本升级、相机、设备 WSS、远端回执或 N8P 真机。
