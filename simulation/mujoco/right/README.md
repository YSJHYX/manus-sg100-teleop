# MuJoCo 右手仿真

[MuJoCo 总览](../README.md) · [共享发送器](../../shared/manus/README.md) · [模型与回放](../../shared/sg100/README.md)

本目录固定 `right`，使用同一份模型/IK/桥接实现。代码模式已可用；本轮验证命令路由和无手套加载，不将其记作真实 MANUS 右手闭环验收。当前记录未给出此模式完整的真实手套验收结论，现场使用仍需检查实际输入。

先按总览在 Linux/WSL 安装依赖。GUI 需要 WSLg/OpenGL。从仓库根目录启动：

```bash
python simulation/mujoco/right/run.py
# 无窗口、无手套的限时加载检查
python simulation/mujoco/right/run.py --headless --no-web --seconds 2
```

Windows 先打开 MANUS Core 3.1.1、连接对应手套；x64 Python 与匹配 SDK 3.1.1 按共享说明准备。PowerShell 从仓库根目录执行，替换 SDK 路径与 WSL IP：

```powershell
$manusSdk = Read-Host 'MANUS SDK 3.1.1 目录'
$wslIp = (wsl.exe hostname -I).Trim().Split(' ', [System.StringSplitOptions]::RemoveEmptyEntries)[0]
python simulation/shared/manus/run.py --hands right --sdk-root "$manusSdk" --target-ip "$wslIp" --check
python simulation/shared/manus/run.py --hands right --sdk-root "$manusSdk" --target-ip "$wslIp"
```

默认角度/骨架 UDP 5005/5006，两端改端口时同步 `--angle-port`/`--skeleton-port`。多只同侧手套可用两端相同 `--left-id`/`--right-id` 过滤。状态页默认 `http://localhost:8767/`，不是 Isaac 预览页。无输入 WAITING；断流 STALE 保持目标。终止发送器 Ctrl+C，再仿真 Ctrl+C/关闭窗口。不要与占用默认端口的其他实例同时启动。
