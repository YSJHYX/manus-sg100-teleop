# Windows 真实手套联调

已验收：MANUS 真实右手、Isaac 网页画面、张手/握拳/三指对指、停止发送器后恢复。真实左手/双手和官方 WebRTC Streaming Client 未验收。网页实测通常约 22 FPS，60 秒窗口中位 21.6 FPS；这是本次测试结果，不是性能保证。详见 EVA 项目的 `simulation/isaac/docs/VALIDATION.md`。

## 依赖和客户端准备

Windows 需要 x64 Python（实测 3.12）、OpenSSH 客户端、现代浏览器、MANUS Core 和匹配的 SDK **3.1.1**、已连接并校准的右手手套。发送器和桥接器只用 Python 标准库，无需在 Windows 安装 Isaac、MuJoCo 或 WSL。SDK/DLL 由厂商渠道获取，不含在本仓库/客户端包中。`--sdk-root` 指向完整解压的 SDK 目录，保留 SDK 内 DLL 和依赖的目录结构；单独复制一个 DLL 不够。

EVA 先在项目根目录执行：

```bash
python3 simulation/isaac/scripts/package_windows.py
```

生成 `simulation/isaac/outputs/sg100-windows-client.zip`（重复执行会覆盖同名包）。Windows 也可使用本项目完整源码副本；若使用小包，目录中只有发送器、桥接器和本说明，不包含 EVA 文档或模型。

Windows PowerShell 下载示例，**先替换变量**为自己的可登录 SSH 别名、EVA 整合仓库目录和 Windows 解压目录。`eva12-zhuweiwen` 与下面 EVA 路径仅是此次现场配置，不是所有人的固定路径。

```powershell
$EvaHost = 'eva12-zhuweiwen'
$EvaProject = '/share/zhuweiwen-local/projects/manus-sg100-reorganize'
$ClientRoot = Join-Path $env:USERPROFILE 'sg100-isaac-client'
New-Item -ItemType Directory -Force $ClientRoot | Out-Null
Set-Location $ClientRoot
scp "${EvaHost}:${EvaProject}/simulation/isaac/outputs/sg100-windows-client.zip" .\client.zip
Expand-Archive .\client.zip -DestinationPath .
py -3.12 -c "import ctypes,sys; print(sys.version); assert ctypes.sizeof(ctypes.c_void_p)==8"
```

使用新的解压目录，保留自己的旧文件。若既有 x64 Python 通过 `python` 启动，可把后文 `py -3.12` 全部换为它。PowerShell 变量不跨终端共享；每个新终端都需重新设置相关变量。

## 启动顺序和访问前提

1. EVA 按 `simulation/isaac/docs/ENVIRONMENT.md` 准备环境，在项目根目录执行 `bash simulation/isaac/right/run.sh --gpu 0`，等待 `ISAAC_READY`。已有正式实例时先查看其状态，不要重复启动抢占端口。
2. Windows 终端 1 建立隧道并保持打开。
3. Windows 终端 2 启动桥接器。
4. MANUS Core 连接并校准手套；Windows 终端 3 检查 SDK 并启动发送器。
5. 同一 Windows 机器浏览器打开 `http://127.0.0.1:8080/`。

URL 的 `127.0.0.1` 是 Windows 自己；必须先有 EVA 的默认 `--stream preview` 服务和通向它的 SSH 转发。仅下载客户端、仅启动 MANUS，或 EVA 选择 `--stream none/webrtc` 均不会提供此网页。没有手套输入时网页仍可打开，但控制显示 WAITING。

终端 1（每个示例中的路径/别名均按自己的配置设置）：

```powershell
$EvaHost = 'eva12-zhuweiwen'
ssh -N -o ExitOnForwardFailure=no -o ServerAliveInterval=15 -o ServerAliveCountMax=3 -L 127.0.0.1:5500:127.0.0.1:5500 -L 127.0.0.1:8080:127.0.0.1:8080 $EvaHost
```

SSH 别名须实际登录 EVA 容器；继续使用已有跳板配置。两个 `-L` 都是 **TCP**：5500 为手套数据桥，8080 为网页/图像/状态；原 UDP 5005/5006 由桥接器封装后通过 TCP 发送，不是 SSH 直接转发 UDP。画面为普通 HTTP multipart JPEG，不需要安装官方 Isaac Sim WebRTC Streaming Client；官方软件的 UDP 媒体路径未在当前公网 SSH 跳板条件下验收。

此次已有 SSH 配置附带 `RemoteForward 10090`，曾因旧连接占用该端口而失败。上面的 `ExitOnForwardFailure=no` 允许该非本项目反向转发失败后继续，且不抢占原服务；但它也不会因本地转发失败自动退出，必须在另一个终端验证本次路由：

```powershell
Invoke-RestMethod 'http://127.0.0.1:8080/status' | Select-Object seq,control
Test-NetConnection 127.0.0.1 -Port 5500
```

重复请求 `/status`，确认 seq 增长且是目标实例；TCP 连接成功只证明端口可达，后续还须桥接器连接和手侧 LIVE。若没有附带反向转发冲突，可使用 `ExitOnForwardFailure=yes`。5500/8080 的 `Address already in use` 必须处理，不能当作 10090 警告忽略。

终端 2：进入客户端解压根目录，启动唯一一个桥接器。先退出自己旧的 WSL 转发/接收程序，避免 Windows UDP 5005/5006 冲突。

```powershell
$ClientRoot = Join-Path $env:USERPROFILE 'sg100-isaac-client'
Set-Location $ClientRoot
py -3.12 .\simulation\isaac\live\transport.py --server 127.0.0.1 --port 5500
```

终端 3：先打开 MANUS Core，再检查 SDK，启动唯一一个 native40 仿真发送器。替换 `$SdkRoot` 为本地真实 SDK 目录。

```powershell
$ClientRoot = Join-Path $env:USERPROFILE 'sg100-isaac-client'
Set-Location $ClientRoot
$SdkRoot = 'D:\MANUS\MANUS_Core_3.1.1_SDK'
py -3.12 .\simulation\shared\manus\run.py --hands right --sdk-root $SdkRoot --target-ip 127.0.0.1 --check
py -3.12 .\simulation\shared\manus\run.py --hands right --sdk-root $SdkRoot --target-ip 127.0.0.1
```

`--check` 仅验证 DLL/ABI，不证明手套已发送数据。不要使用 hardware 子命令或旧 20 通道发送器。浏览器打开：

```powershell
Start-Process 'http://127.0.0.1:8080/'
```

## 手侧、ID 和端口配置

Windows 使用 `--hands right/left/both`，EVA 使用 `--hand right/left/both`；本次验收默认示例全部显式选 right，脚本不传手侧时的默认值并不相同。无须硬编码本次手套 ID，骨架提供 side 和 glove ID。若同侧连接多个手套，在 Windows 发送器和 EVA 启动器上同时指定同一实际 `--right-id ID` 或 `--left-id ID`。ID 是十进制整数，示例占位 `ID` 必须替换。

默认端口：Windows UDP 5005/5006 → 桥接器 → TCP 5500 → EVA worker → EVA UDP 5005/5006 → IK → EVA UDP 5010 → Isaac；图像经 TCP 8080 返回。Windows 和 EVA 的 UDP 是各自本机端口，无须跨机直接连通。

只改 Windows 本地转发端口时，例如 `-L 127.0.0.1:15500:127.0.0.1:5500`，桥接器相应改 `--port 15500`；`-L 127.0.0.1:18080:127.0.0.1:8080` 则浏览器 URL 改为端口 18080。改 EVA 端口须同步其 `--bridge-port`、`--preview-port` 及 SSH 远端目标；改本机 UDP 时同步发送器和桥接器的 `--angle-port`、`--skeleton-port`，EVA 内部端口可保持默认。多个实例还共享生成文件/Kit 目录，当前说明仅支持单实例运行，不承诺只改端口即可并行。

## 状态、停止和恢复

页面相应手侧显示 LIVE 才表示角度/骨架配对有效；WAITING、STALE、UNSYNCED 保持最后有效目标。若用 both 模式而只戴右手，左手 WAITING 正常。页面显示的是客户端绘制 FPS、服务端帧龄和状态请求往返耗时，不是精确的手套到屏幕单向延迟。

张手、握拳、拇指对食指/中指/无名指检查动作；模型 little 链由 MANUS 无名指驱动，小指不驱动模型。只有手指控制，没有腕部位置追踪。停止发送器约 2 秒后应 STALE 并保持目标，重启后应 LIVE、动作恢复且无持续增长的延迟；本次真实右手已通过。

桥接器断线会自动重试，页面断流也自动重连。整条 SSH 断开时重新运行同一条隧道命令，再确认 `/status` 与 LIVE；这一完整公网隧道重建操作尚未完成专项手工验收。若更新了网页脚本，Ctrl+F5 强制刷新。

停止顺序：MANUS 发送器 Ctrl+C → 桥接器 Ctrl+C → 关闭页面 → EVA 启动器 Ctrl+C → SSH 隧道 Ctrl+C。EVA 启动器回收本次 IK、Isaac 和预览进程组；历史退出复测已确认端口/子进程/GPU/信号量释放。重启 EVA 时使用新的输出目录（或省略 `--output`），不覆盖旧记录。不要对未经核实的历史 PID 发信号。

## 故障定位

- `Address already in use`：用 `Get-NetUDPEndpoint -LocalPort 5005,5006` 或 `Get-NetTCPConnection -LocalPort 5500,8080` 查占用，只关闭自己的旧接收器/隧道。
- `remote port forwarding failed ... 10090`：区分上述既有反向转发与本项目本地转发，先检查 8080/5500 路由。
- `BRIDGE_RECONNECT`：检查隧道、EVA `worker.log` 和本地 5500；桥接器 `--server` 应为 Windows 回环地址。
- DLL/ABI 失败：核对 x64 Python、完整 SDK 3.1.1 与 Core 3.1.1；按发送器检查输出补齐厂商运行库。勿改用 Linux Python 或从未知来源下载单个 DLL。
- 有角度无骨架：检查 Core 的手套和 Skeleton 数据；`--check` 通过不代表已有输入。
- WAITING/STALE：检查手侧、ID、发送器是否在运行，及 EVA 运行目录的 `worker_status.json` 计数/错误。桥接连接成功不等于配对数据有效。
- UNSYNCED：两路 Windows 回调时间差超过 100 ms，检查是否重复启动发送器；不要调整两机系统时钟来修配对。
- 网页打不开：先 `Test-NetConnection 127.0.0.1 -Port 8080`，再看 EVA 是否 `ISAAC_READY`、`isaac.log` 和 `preview_status.json`。
- 手指重影或页面仍很慢：确认使用包含独立 USD 视觉修复和持续帧流的版本，Ctrl+F5；本次修复已验收，不需要重新提供模型。
