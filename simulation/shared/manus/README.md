# Windows → WSL 仿真发送端

[项目首页](../../../README.md) · [Windows 导航](../../../windows/README.md) · [WSL 接收端](../sg100/README.md)

需要 Windows x64 Python（推荐3.12）、MANUS Core 3.1.1 和匹配 SDK 3.1.1。发送器本身只使用 Python 标准库，无需 MuJoCo。Core 内完成设备配对及厂商要求的手套设置；应用不做每次运行的自然张手/握拳端点校准。

## 每次启动：PowerShell

从 Windows 仓库根目录执行。先打开 MANUS Core，确认所选手套在线。不要假设重启后发送程序还在运行。

```powershell
# 在本机仓库根目录打开PowerShell
$manusSdk = Read-Host '输入MANUS Core 3.1.1 SDK文件夹路径'
# 首次或更换 SDK 时，检查 DLL/ABI，不开始发送
python simulation/shared/manus/run.py --sdk-root "$manusSdk" --check
# 自动取得默认 WSL 发行版 IP，每次 WSL 重启后重新获取
$wslIp = (wsl.exe hostname -I).Trim().Split(' ', [System.StringSplitOptions]::RemoveEmptyEntries)[0]
# 左手（以下三种只运行一种）
python -u simulation/shared/manus/run.py --hands left --sdk-root "$manusSdk" --target-ip "$wslIp"
```

右手 / 双手分别改为：

```powershell
python -u simulation/shared/manus/run.py --hands right --sdk-root "$manusSdk" --target-ip "$wslIp"
python -u simulation/shared/manus/run.py --hands both --sdk-root "$manusSdk" --target-ip "$wslIp"
```

使用 venv 且未激活时，将 `python` 替换成 `.\.venv\Scripts\python.exe`。多个 WSL 发行版时，使用 `wsl.exe -d Ubuntu-22.04 hostname -I` 获取目标发行版 IP（名称按 `wsl.exe -l -v` 显示替换）；也可省略 `--target-ip`，指定 `--wsl-distro Ubuntu-22.04` 自动发现。

随后在 WSL 的仓库根目录执行对应命令：

```bash
conda activate sg100-sim
python simulation/mujoco/run.py sim --hand left
# 对应右手：python simulation/mujoco/run.py sim --hand right
# 对应双手：python simulation/mujoco/run.py sim --hand both
```

## 通道与故障定位

- 默认 UDP：角度5005、紧凑骨架5006；需要两路都新鲜才进入 LIVE。
- 默认按手套的左右标记自动发现 ID。同侧多只手套时，可两端显式加 `--left-id 2838203984 --right-id 1805207501`，ID 换成自己的。
- 改端口时两端统一用 `--angle-port`、`--skeleton-port`。启动器自动转换旧发送器的骨架 `--port` 参数。
- WSL 网页默认 http://localhost:8767/ 。仅用于仿真状态；实物控制不使用这个网页。
- 发送端 Ctrl+C 退出；仿真端 Ctrl+C 或关闭窗口。断流时仿真保持该手命令，不代表实物控制的停止逻辑。
- 如果一直 WAITING：确认 WSL IP、左右手选择、Core 在线状态、两路端口、防火墙 UDP 通行及无旧进程占用。

可用 `--log logs/sim_skeleton.jsonl` 保存完整骨架原始包（额外磁盘开销），相对路径以执行命令时的目录为准。默认不保存原始包。SDK DLL 必须从传入目录找到匹配的 Windows x64 `ManusSDK.dll`；不需要向仓库上传 SDK。
