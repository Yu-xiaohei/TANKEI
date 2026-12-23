# TANKEI · A-09 Windows 蓝牙桥

仅用于在开发机验证 **主控手机上的 Muse** 能否发现并配对一个测试 Gadget。它不是手机控制服务，不运行于 N8P，不启动 Core，不对外监听网络端口。

| 用途 | 路径 | 退出后 |
|---|---|---|
| 本地实验 | 主控手机 Muse → Windows BLE → 本机管道 → WSL Ubuntu 的 Meta SDK | 关闭窗口即结束本次实验，不常驻 |
| 正式设计 | N8P 经 Wi-Fi 或移动网络主动连远端 Core，Core 经这条连接下发获准步骤 | 须在个人电脑关机时工作，与上面的蓝牙桥无关 |

正式的 Muse 接入也必须独立于个人电脑。此次不验证远端部署，不能假定本机配对能移植到服务器，不能将开发机上的配对文件复制到服务器。见[工程地图](../../docs/architecture/map.md#谁连接谁)。

## 首次发现

本机已经构建时，双击 [Discover.cmd](Discover.cmd)，准备好主控手机后按 `Y`，出现 `BLE Started` 再打开 Muse 的「设备 → +」。在 120 秒内查看是否出现新候选设备。Windows 可能展示电脑名，终端显示的是 SDK 标签，不能用名字证明设备身份。只看列表，不确认配对、不输入凭据。按 `N` 取消启动，运行中按 `Ctrl+C` 退出。

发现模式使用随机临时标识，只处理一次公开设备信息查询，其余动作直接结束。它不会读取账号、保存配对或启动命令服务。`SUBSCRIBED` 代表有通知订阅，`INFO` 代表设备信息已返回；两者都不代表本人、配对或聊天已验证。未收到请求时窗口到期以 `3` 退出，不自动重试。`BLE stop requested` 表示已请求停止但在等待期内未收到系统确认。

## 构建与复测

从仓库根目录运行。实测 Windows x64、.NET SDK 9.0.310、Windows SDK 引用包 10.0.19041.57、WSL 2 的 `Ubuntu`、系统 Python 3.14.4，发行版提供 `cryptography`、`dbus` 和 `gi`。测试工具不修改 Core 依赖。

先核对 [Meta SDK 固定提交](https://github.com/meta/muse-gadget-sdk/tree/dfff3ea5e2b97b493b0b6495cb290dd2221662ed/linux)，仅将原版 `LICENSE`、`linux/README.md`、`linux/pyproject.toml` 和 `linux/src/musegadget` 按原结构放在本机 `output/test_a09/sdk-dfff3ea5/`。不要运行其常驻服务安装器。此副本不进 Git。下列命令使用本地已有的 Windows SDK 引用包：

```powershell
dotnet build tests/test_muse_ble/test_muse_ble.csproj --artifacts-path output/test_a09/dotnet -c Release -p:RestoreSources="$HOME\.nuget\packages"
wsl.exe -d Ubuntu --exec /usr/bin/python3 -I -B -m unittest discover -s tests -p test_muse_ble.py
.\output\test_a09\dotnet\bin\test_muse_ble\release\test_muse_ble.exe
.\output\test_a09\dotnet\bin\Tankei.MuseBle\release\Tankei.MuseBle.exe --check
```

`--check` 不广播，只核对本机往返和 GATT 创建。`--radio-check` 用随机服务标识试播约 2 秒，允许连接但没有任何特征。`--discover` 使用 SDK 服务标识，有写入和读取、通知特征，窗口可选 1 至 120 秒。只在准备好时启动一个实例。窗口退出后不应再有当前工具或对应的 `muse_bridge.py` 子进程。

## 配对边界

`--pair` 是独立的后续入口，不由启动器调用。仅在发现确认后，由本人在受控环境中另行准备测试授权。Linux 程序只检查当前用户独立目录 `~/.local/state/tankei/muse-a09/` 与 SDK 本地 `sdk_token` 文件；目录和文件不得向组或其他用户开放。缺令牌、有旧配对或目录权限不符均不广播。凭据不经聊天或命令行传入。Windows 只转发 SDK 的蓝牙帧，不解析或保存授权材料；实际配对由原版 SDK 完成。真实账号配对、撤销、两条测试会话和离线恢复均未验证。

Windows 提供的蓝牙名称与 Linux 默认广播字段不一定相同。若 Muse 列表没有新增候选，记录系统状态与应用显示，不修改系统设备名，不改用其他设备或开始配对。
