# Isaac Sim 仿真

本入口实现 **MANUS 真实右手 → EVA Isaac Sim SG100 → Windows 实时网页画面**。2026-11-05 真实右手已通过张手、握拳、拇指对食指/中指/无名指和停止发送器约 2 秒后恢复验证。重复手指显示问题已修复，退出后的端口、子进程、GPU、信号量释放检查通过。

60 秒测试网页绘制帧率中位数 **21.6 FPS**，用户通常看到约 **22 FPS**。这是当次机器、640×480 分辨率和公网 SSH 链路的测量结果，不是通用性能保证。**真实左手/双手、官方 Isaac Sim WebRTC Streaming Client 尚未验收**；整条公网 SSH 断开后重建也尚未完成专项手工验收。新布局回归与旧真实设备验收分别记录。

导航：[项目首页](../../README.md) · [环境/资产准备](docs/ENVIRONMENT.md) · [Windows 联调](WINDOWS.md) · [真实验收历史](docs/VALIDATION.md) · [整合与回归](docs/INTEGRATION.md)。原 [Windows 实物](../../practical_operation/README.md) 和 [MuJoCo 仿真/录制/回放](../shared/sg100/README.md) 入口继续保留。

## 布局与复用

```text
simulation/shared/manus/     原 MANUS native40/MSP1 发送器，原文件不改
simulation/shared/sg100/    原左右手模型、映射、IK、目标保护，直接复用
simulation/isaac/live/                      Isaac、独立 IK worker、TCP 桥、JPEG 网页预览
simulation/isaac/config/                    驱动/图像配置及 IK 依赖版本
simulation/isaac/scripts/                   启动、打包、分析和诊断
simulation/isaac/tests/                     无 GPU 网络/模型/预览回归
simulation/isaac/docs/           环境、验收来源及新布局回归
```

迁入来源是独立工程提交 `1472cd3abf45e14d8fdf97795bd6fed96926d99a`。整合分支建立在原仓库 `4873f8d9206bced855563f659873883cab8a5fa0` 历史上，不引入无共同祖先的历史，不复制整个 Windows/MuJoCo 工程或模型，保留原文件、说明和源码归属。

## 实际链路与协议

```text
Windows MANUS Core + SDK 3.1.1 / 真实手套
  → 回环 UDP 5005 native40 角度 + UDP 5006 MSP1 骨架
  → simulation/isaac/live/transport.py（各通道/手套仅保留最新样本）
  → 4字节大端长度 + JSON（原UDP负载base64）/ TCP 5500
  → SSH -L / 既有跳板 → EVA 回环 TCP 5500
  → worker 转发 EVA 回环 UDP 5005/5006 → 原 Hand.update
  → EVA 回环 UDP 5010（关节名称/弧度）→ Isaac PhysX + RTX
  → 容量1 RGB队列 → 独立进程 JPEG 编码和 HTTP/1.1 :8080
  → SSH -L → Windows http://127.0.0.1:8080/ → Canvas
```

|位置|端口/协议|用途|
|---|---|---|
|Windows 回环|UDP 5005/5006|原发送器 → 数据桥|
|Windows 回环，经 SSH 到 EVA 回环|TCP 5500|数据桥；SSH 不直接转发 UDP|
|EVA 回环|UDP 5005/5006|转交原 Streams 接收器|
|EVA 回环|UDP 5010|IK → Isaac 命名关节目标|
|Windows 回环，经 SSH 到 EVA 回环|TCP 8080|HTTP 网页、图像、状态和客户端统计|

自建服务仅监听回环。图像 `/stream` 为 `multipart/x-mixed-replace; boundary=sg100`，每部分是 `image/jpeg`，JavaScript 解析持续响应并绘制最新完整帧；不是 H.264、WebSocket 或 WebRTC。`/frame.jpg` 为单帧诊断，`/status` 返回状态，`POST /client` 接收绘制统计。JPEG 编码在独立进程，不依赖 NVENC；RGB 采集仍在 Isaac 渲染上下文执行。服务器限制缓冲和写入超时，客户端状态轮询独立、画面自动重连，画面停更超过 1 秒显示 STALE。

## EVA 启动与顺序

本后端 [右手流程](right/README.md)已验收；`left/` 与 `both/` 各自仅保留 `.gitkeep`，真实手套未验收，不提供现场操作说明。左右手代码、合成/FK/驱动记录保留在验证报告。所有已验收右手示例从**原仓库根目录**执行。先按 [环境准备](docs/ENVIRONMENT.md) 配置外部依赖，不依赖某个永久运行的实例。默认分支尚未合并此功能时，需 checkout `feat/reorganize-teleop-layout`。

```bash
export SG100_ISAAC_PYTHON=/your/isaac-environment/bin/python
export SG100_GRAPHICS=/your/prepared/graphics
# IK 默认 simulation/isaac/.retarget-venv/bin/python，也可显式设置 SG100_IK_PYTHON
nvidia-smi --query-gpu=index,memory.used,utilization.gpu --format=csv
bash simulation/isaac/right/run.sh --gpu 0
```

选择空闲 GPU，不停止他人任务。看到 `ISAAC_READY` 后按 [Windows 操作说明](WINDOWS.md) 依次启动 SSH 隧道 → 桥接器 → MANUS Core/发送器 → 浏览器。网页要求 EVA 默认 `--stream preview` 服务已启动，且 Windows 8080 本地转发确实连到该实例。没有手套输入时仍有图像，控制为 WAITING；无需 DISPLAY 或桌面。Windows 只需 x64 Python、OpenSSH、浏览器、MANUS Core/SDK 3.1.1，不安装 Isaac/MuJoCo。

```bash
# 可选诊断；每次仅运行一个，不与正式实例并行
bash simulation/isaac/right/run.sh --gpu 0 --width 960 --height 720 --fps 25 --quality 80
# 生成 Windows 小包；输出 simulation/isaac/outputs/sg100-windows-client.zip，会覆盖同名包
python3 simulation/isaac/scripts/package_windows.py
```

`python3 simulation/isaac/scripts/run.py --help` 仅列调度器参数；`--gpu`、`--stream`、`--preview-port`、尺寸/帧率/质量、`--seconds` 等继续传给 `live/isaac.py`。配置环境后运行 `"$SG100_ISAAC_PYTHON" simulation/isaac/live/isaac.py --help` 可不启动仿真而查看参数。公共调度器仍保留多手侧代码用于回归，现场请使用 `right/run.sh` 固定右手；left/both 的真实设备未验收。

默认 640×480、渲染目标 25 FPS、无时限。输出 `simulation/isaac/outputs/run_*/`，含启动命令、FK、日志、目标/反馈 CSV、状态 JSON、首帧和 USD。`--output simulation/isaac/outputs/新目录` 按调用时当前目录解析，已有目录拒绝覆盖。缓存/临时文件在 `simulation/isaac/cache/`、`simulation/isaac/kit-runtime/`，不随 Git 分发，需自行管理长期日志空间。

## ID、算法与失联

- Windows 使用 `simulation/shared/manus/run.py --hands right`，EVA 使用 `--hand right`；SDK 目录由 Windows `--sdk-root` 提供，勿使用 hardware 入口控制此仿真。
- 骨架 side=1/2 和 glove ID 区分左右手；native40 左取 0:20、右取 20:40。同侧多手套拒绝含糊绑定，可同时给 Windows/EVA 设置相同 `--left-id` 或 `--right-id`，不要求本次设备固定 ID。
- 每手 11 关节：`thumb_j1/j2/j3`、`index_j1/j2/j3`、`middle_j1/j2`、`little_j1/j2/j3`。little 链由 MANUS 无名指驱动，小指不驱动模型；没有腕部位置/姿态追踪。输入角度度、骨架米、目标弧度、USD 限位度，按名称查询 PhysX 索引。
- MuJoCo **仍是运行依赖**：独立 CPU worker 复用原 `Hand.update`、`DirectMapper`、`HandIK`、`CollisionGuard`、`ThumbPalmGuard`，做 FK、雅可比、IK、目标保护，不推进第二套动力学、不渲染。未重调映射或加入实物 J2 −65° 后处理。
- 同一 Windows 两路回调时间差上限 100 ms，接收端 0.5 秒超时。TCP 有长度限制、序号、新连接会话和一次性租约；EVA 本机时钟拒绝超过 300 ms 的租约，样本年龄加租约年龄大于 0.5 秒也拒绝。未比较 Windows/Linux monotonic，不宣称这些是跨机器单向延迟。
- 采集与网络线程分开，最新样本覆盖旧样本，TCP 每条确认后才继续。断线自动重试，新会话清理旧时间戳；WAITING/STALE/UNSYNCED 保持最后有效目标，恢复走原算法平滑/限速/保护，不积压回放。

## 物理、模型与显示

`simulation/isaac/config/control.json` 设置 PhysX 120 Hz、渲染目标、尺寸、JPEG 质量、KP=3.0/KD=0.10、armature=0.001、10 Nm 测试力矩上限；12 rad/s 同为仿真测试上限，不是厂商规格。固定掌座、零重力，Isaac 接触/自碰撞关闭，仅用于映射检查；原 MuJoCo 目标保护不构成 Isaac 完整避碰保证，不是抓取场景。

左右手分别导入独立 USD 再引用，避免共享 `/visuals` 导致重复手指。启动检查每手 12 链节各恰好一份视觉网格，再用 14 姿态×4 指尖对照 MuJoCo FK，超过 0.2 mm 退出。仅启动 FK 检查强制设置关节状态，日常遥操作和合成演示由驱动推进物理，目标与反馈分列记录。使用仓库 STL 和统一材质，未用可选银黑分件 OBJ；模型来源见环境说明。

## 停止、重连和排障

Windows 发送器 Ctrl+C → 桥接器 Ctrl+C → 关闭网页 → EVA 启动器 Ctrl+C → SSH 隧道 Ctrl+C。启动器回收本次 Isaac、IK、预览和自有进程组；后台实例先核对该次 `supervisor.pid` 的 PID 仍属于启动器，再发 SIGINT，不使用历史 PID 或 `pkill python`。停止发送器约 2 秒进入 STALE，重启后恢复 LIVE。SSH 重建后桥接器和网页自动尝试重连，仍须验证 `/status` 与手侧 LIVE。

先看本次输出目录的 `failure.txt`、`isaac.log` 第一处错误和 `worker.log`，再看 `worker_status.json`、`preview_status.json`。端口占用、10090 反向转发冲突、DLL/ABI、ID、刷新重影和网页问题详见 [WINDOWS.md](WINDOWS.md)。NGX/OptiX 警告不等于 RGB 失败；EVA 驱动限制见验证记录，不因警告直接升级共享驱动。

```bash
# 独立 CPU 回归，自动建立输出/生成目录；临时端口不占用正式默认端口
source simulation/isaac/scripts/eva_env.sh
"$SG100_IK_PYTHON" simulation/isaac/tests/test_live.py
"$SG100_ISAAC_PYTHON" simulation/isaac/tests/test_preview.py
# 可选读取运行的预览；默认 8080，可用 --port 指定独立实例
"$SG100_ISAAC_PYTHON" simulation/isaac/scripts/probe_preview.py --seconds 20 --output simulation/isaac/outputs/probe.json
python3 simulation/isaac/scripts/analyze_run.py simulation/isaac/outputs/你的运行目录
```

## 官方 WebRTC 备选（未验收）

Isaac Sim 5.1 [官方串流文档](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/manual_livestream_clients.html)和[下载页](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/download.html)列出 Windows Streaming Client 1.1.5；服务端用 `isaacsim.exp.full.streaming`、NVENC、TCP 49100 和 UDP 47998。历史上只验证了 NVENC 编码与服务启动，未完成 Windows 客户端媒体协商。

```bash
# 先设置 Windows 可达的服务器媒体地址，不与默认预览同时启动
bash simulation/isaac/right/run.sh --gpu 0 --stream webrtc --endpoint "$EVA_REACHABLE_IP"
```

仅公网 SSH 跳板不证明 UDP 媒体可达，TCP 端口成功也不证明 WebRTC 成功。本次采用已验收的 HTTP 网页链路；网页只提供固定相机画面、状态、统计，官方客户端完整 GUI、相机和菜单交互尚未验收。
