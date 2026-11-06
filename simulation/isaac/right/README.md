# Isaac 右手：真实手套驱动虚拟 SG100

[Isaac 总览](../README.md) · [EVA 环境](../docs/ENVIRONMENT.md) · [Windows 完整操作](../WINDOWS.md) · [真实验收记录](../docs/VALIDATION.md)

本流程是 Windows MANUS 真实右手 → EVA Isaac Sim 虚拟 SG100 → Windows 网页，不连接真实机械手串口。2026-11-05 已验证张手、握拳、三指对指、停止发送器约 2 秒后恢复；重复手指修复及退出资源释放检查通过。640×480、公网 SSH、60 秒测试网页绘制中位 21.6 FPS，用户通常观察约 22 FPS，仅代表该次环境。官方 WebRTC 客户端尚未验收。

## 依赖与启动

所有命令从仓库根目录运行。EVA 按环境说明准备 Isaac Sim 5.1/Python 3.11、独立 MuJoCo IK Python 和匹配驱动的图形库；模型/IK 直接复用 `simulation/shared/sg100/`。先选择空闲 GPU，不重复启动已有正式实例：

```bash
# 先按环境说明设置 SG100_ISAAC_PYTHON、SG100_IK_PYTHON、SG100_GRAPHICS
bash simulation/isaac/right/run.sh --gpu 0
```

本入口固定 `--hand right`。输出默认 `simulation/isaac/outputs/run_*/`，看到 `ISAAC_READY` 才连接客户端。Windows 需 x64 Python、Core/SDK 3.1.1、在线右手套、OpenSSH 和浏览器，无需 Isaac/MuJoCo。三个终端依次执行（变量在新终端中重新设置）：

```powershell
# 终端1：已配置、可登录 EVA 容器的 SSH 别名
$EvaHost = 'eva12-zhuweiwen'
ssh -N -o ExitOnForwardFailure=no -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:5500:127.0.0.1:5500 -L 127.0.0.1:8080:127.0.0.1:8080 $EvaHost
```

此选项兼容现场既有 `RemoteForward 10090` 冲突；它也不会因本地转发失败自动退出，必须在另一终端请求 `/status`，重复确认 seq 增长。无该反向转发冲突可用 `ExitOnForwardFailure=yes`。详见 Windows 排障。

```powershell
Invoke-RestMethod 'http://127.0.0.1:8080/status' | Select-Object seq,control
# 终端2：进入本仓库或 Windows 客户端小包的解压根目录
py -3.12 simulation/isaac/live/transport.py --server 127.0.0.1 --port 5500
```

```powershell
# 终端3：先打开 Core，替换为完整 SDK 目录
$manusSdk = Read-Host 'MANUS SDK 3.1.1 目录'
py -3.12 simulation/shared/manus/run.py --hands right --sdk-root "$manusSdk" --target-ip 127.0.0.1 --check
py -3.12 simulation/shared/manus/run.py --hands right --sdk-root "$manusSdk" --target-ip 127.0.0.1
Start-Process 'http://127.0.0.1:8080/'
```

Windows 下载包、SDK/ID、非默认端口和异常排查见完整 Windows 说明；同侧多手套用 EVA/发送器一致的 `--right-id ID`。URL 指 Windows 回环，要求 EVA 默认 preview 服务和 SSH 转发均存在。桥接连接成功不代表输入有效，页面 `right:LIVE` 才表示角度/骨架配对有效。

## 数据与停止

原始角度/骨架先走 Windows 回环 UDP 5005/5006，桥接为 4 字节大端长度 JSON（负载 base64）的 TCP 5500，经 SSH 到 EVA；worker 通过本机 UDP 5005/5006 复用原 Streams 和 `Hand.update`，命名弧度目标经 UDP 5010 到 Isaac。MuJoCo 仍做 FK/雅可比/IK/目标保护，Isaac 做 PhysX/RTX。图像通过 TCP 8080 的持续 HTTP multipart JPEG 返回 Canvas，不是官方 WebRTC。

停止发送器约 2 秒应 STALE 并保持目标，重启后恢复 LIVE；不积压回放旧动作。整条公网 SSH 断开再恢复的专项手工验收尚未完成。停止顺序：发送器 Ctrl+C → 桥接器 Ctrl+C → 关页面 → EVA 启动器 Ctrl+C → SSH Ctrl+C。EVA 回收本次自有进程；不要向历史 PID 发信号。后台运行先核对本次 supervisor 身份。

只控制手指，不控制腕部；模型 little 链由无名指驱动，小指不驱动模型。固定掌座、无重力/接触，是映射检查场景，不是抓取或完整避碰。左手与双手真实流程未验收，不从本右手流程推断其已通过。
