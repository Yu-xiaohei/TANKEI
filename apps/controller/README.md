# TANKEI 主控 · Android

`v0.1.0.0-alpha010.16.1229`：在原生设备状态页选择「设备配对演练」。仅调试包内嵌[离线配对页](../web/alpha/pairing.html)，与 Web 共用 15 种场景；不绑定实体设备，不把演练动作写入 Core。WebView 仅返回包内白名单文件，禁止网络和本地文件访问。

`A-02` / `002.1` 首屏展示[只读设备状态](../../docs/features/device-status/README.md)，通过「模拟场景」切换九个虚构样例。下方保留原生[设计基线](../../docs/design/README.md)，右上角「柔雾参考」打开离线 APP 样例。验收页及启动入口仅在 `src/debug/`，调试包 `com.yunobase.tankei.console.alpha` 不申请权限，不连接设备或服务。`src/main/` 提供主题、`Typography` 和 `DeviceSummaryView`，没有正式产品入口。

## 构建

使用 JDK 17、Gradle 9.3.1、Android Gradle Plugin 9.1.1、Android SDK Platform 35、Build-Tools 36.0.0。最低 API 33，目标 API 35。设置 `JAVA_HOME`、`ANDROID_HOME`，将 Gradle 加入当前终端的 `PATH`。在仓库根目录用 Node.js 24 核对[设计源](../../packages/design/tokens.json)和生成资源：

```powershell
node scripts/prepare.mjs
```

切换到 `apps/controller/`。已有插件缓存、但缺少 Maven 版 AAPT2 时，使用以下经过验证的离线命令。`android.aapt2FromMavenOverride` 是单次构建参数，插件会提示实验性选项；缓存齐全时可以省略它。

```powershell
gradle --offline --no-daemon --max-workers=2 "-Pandroid.aapt2FromMavenOverride=$env:ANDROID_HOME\build-tools\36.0.0\aapt2.exe" assembleDebug assembleDebugAndroidTest
```

应用内沿用[主控品牌包](../../assets/brand/02-app/)明暗两版 192 像素原图。[Alpha 启动图标](../../assets/brand/README.md#alpha-应用图标)独立叠加右下角小写 `alpha` 斜幅。`copyAlphaPreview` 仅为调试包同步两套 WebView 参考资源和一份原生视图使用的状态样例；WebView 不读取状态样例。调试制品不提交到仓库。更改设计变量时，在仓库根目录运行 `node scripts/design.mjs --write` 并复测，不手改 `tk_*.xml`。

## 验收

在 `apps/controller/` 下，先把 `$serial` 设置为已核实的专用模拟器序列号，确保 `adb` 可用。下列原生测试会重启此模拟器中的 Alpha 应用；测试 APK 不随主控交付。

```powershell
adb -s $serial install -r build/outputs/apk/debug/controller-debug.apk
adb -s $serial install -r build/outputs/apk/androidTest/debug/controller-debug-androidTest.apk
adb -s $serial shell am instrument -w com.yunobase.tankei.console.alpha.test/com.yunobase.tankei.console.test_device_summary
```

确认返回 `PASS: 9 native scenarios + strict device frames`，另按 [A-02 验收记录](../../docs/quality/a-02-status.md)核对场景、切换、授权及长文案。

切换「系统 / 浅色 / 深色」，检查六类色样和色值、七档字号与行高、六档实际长度及底部版本。另测窄屏、横屏、200% 字号和系统栏安全区。构建通过不等于界面或真机验收通过。

检查桌面和应用列表中的斜幅是否完整。进入「柔雾参考」默认查看完整调整，可切换轻度调整与明暗主题。从任务详情按系统返回应先回到样例主页，再回到设计基线。样例使用虚构数据，仅供比较，UI 未定稿。
