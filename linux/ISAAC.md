# Linux 本机 MANUS → SG100 → Isaac Sim

新增入口 `bash linux/run_isaac.sh`，默认右手、原生 Isaac Sim 窗口。
沿用 `linux/manus_sender.py` 的 Integrated SDK 接入和标定核验，以及
`linux/mujoco_runtime.py` 所用的 Hand、CoordinatedPinch、限速和 CollisionGuard。
Windows / SSH / TCP bridge / 网页视频发送不参与本机链路。

## 当前机器

- 桌面 `~/桌面/Manus` 当前只有授权及 `HarryCali.mcal`，SDK 本体由现有
  `linux/.local.json` 的 `sdk_root` 指向外部已解压的 3.2.1 SDK。
- 继续使用 `.local.json` 中的右手标定路径。启动时发送器只读比对，不导入标定。
- SDK 和 IK 使用现有 `linux/.venv`（Python 3.12）；Isaac 使用独立 Python 3.11。
- 优先使用 `--isaac-python` / `SG100_ISAAC_PYTHON` / `.local.json` 的
  `isaac_python`；否则检查当前 Conda 环境，再检查
  `~/miniconda3/envs/isaaclab-heyman/bin/python` 和 `isaaclab/bin/python`。
- 不需要重新安装 Isaac、改变驱动、SDK、系统图形库或原 MuJoCo 环境。

## 使用顺序

在本机桌面终端执行，当前目录为 `~/manus-sg100-teleop`。

```bash
cd ~/manus-sg100-teleop

# 仅检查依赖、模型、FK 参考生成、SDK ABI；不启动 Kit、不访问 USB
bash linux/run_isaac.sh --check

# 先检查本机 Isaac 窗口和自动关节运动；不连接手套
bash linux/run_isaac.sh --demo --seconds 15

# 退出其他 MANUS Dashboard / Integrated 程序，开启已标定的手套，再运行
bash linux/run_isaac.sh --seconds 15

# 正式右手遥操，关闭 Isaac 窗口或 Ctrl+C 结束本次所有进程
bash linux/run_isaac.sh
```

窗口初始化和每手 14 姿态 FK 校验完成后才输出 `ISAAC_READY`、启动 Manus。
SDK 超时从此时才开始，默认需在 20 秒内出现所选手侧的角度＋骨架输入。
Isaac 首次初始化的超时单独为 300 秒，可用 `--startup-timeout 600` 调整。
`--seconds` 从 Isaac 完成初始化后计算，不把模型加载时间算进 15 秒。

终端应出现 `RIGHT LIVE glove=... control=...Hz input=...Hz`；只有窗口打开
不能说明手套输入有效。标定比对信息位于本次输出目录的 `sender.log`，应包含
`CALIBRATION_VERIFIED`。看 `worker_status.json` 的输入计数是否增加。
SDK 报错请读 `sender.log`；加载/显卡报错读 `simulation.log` 和 `failure.txt`。

显式指定已调试好的 Isaac 环境：

```bash
bash linux/run_isaac.sh \
  --isaac-python /home/heymandex2025/miniconda3/envs/isaaclab-heyman/bin/python
```

无需激活 Conda，也不使用项目旧 EVA 的 `eva_env.sh`。
启动器继承当前终端图形设置，不重写 Vulkan/EGL/LD_LIBRARY_PATH。
SDK 自己所需的原生库路径只在独立 sender 进程中添加。

## 算法与本机通信

1. `manus_sender.py`：本机 Integrated MANUS Core，接收 ErgonomicsStream 和
   RawSkeletonStream；仍使用 native40 角度和 MSP1 骨架双通道。
2. `isaac_worker.py`：复用原 Hand、DirectMapper、HandIK、CollisionGuard。
   右手默认包装现有 `CoordinatedPinch`，每次求解前设置 `previous_full`，与
   Linux responsive 路径一致。左手不启用右手协调。
3. `isaac_runtime.py`：沿用原 Isaac 的模型转换、关节名映射、视觉网格检查、
   FK 核验和 PhysX 位置驱动，通过原生窗口显示。无 JPEG 编码或网页预览。

本机仍保留三个回环 UDP 通道用于隔离 SDK / IK / Isaac Python 环境：

| 地址 | 数据 |
| --- | --- |
| `127.0.0.1:5005` | native40 角度 |
| `127.0.0.1:5006` | MSP1 骨架 |
| `127.0.0.1:5010` | 11 维命名关节目标，弧度 |

这三个端口只用于本机进程通信；不需要 Windows 发送端、SSH 隧道或 TCP 5500。
已打开 MuJoCo 遥操时会占用前两个端口，需要先退出，或用
`--angle-port 5105 --skeleton-port 5106 --command-port 5110` 整体换端口。

控制目标默认 100 Hz，渲染目标默认 60 Hz，物理 120 Hz。
实际速度依赖 IK 求解、手套输入与 GPU，以日志为准；没有做动作预测。
只有新鲜且 LIVE 的目标才送入 PhysX。原接收器继续拒绝不同步、过期、乱序、
越界和错误手侧/关节数据；断流保持最后有效目标，恢复经过原映射和保护。
保持目标不代表锁死物理状态。

```bash
# 与 Linux MuJoCo 使用同一协调模式
bash linux/run_isaac.sh --pinch-mode coordinated
# 关闭中指/无名指协调，保留原逐指映射和拇指 IK
bash linux/run_isaac.sh --pinch-mode original
# 指定手套 ID，避免同侧多只手套歧义
bash linux/run_isaac.sh --right-id 1805207501
# 已有本机发送器时只启动 IK + Isaac
bash linux/run_isaac.sh --sim-only
# 无窗口有限时长测试，仍然需要有效 NVIDIA 图形环境
bash linux/run_isaac.sh --headless --seconds 15
```

支持 `--hand left` / `--hand both`，但本次未做真实左手或双手验收。
`HarryCali.mcal` 的既有配置仅用于右手；左手应使用对应的 `--left-calibration`。

当前仍是固定掌座、零重力、Isaac 接触关闭的手部映射检查场景，继承原项目的
仿真驱动参数；没有机械臂、腕部追踪、抓取物体或实物串口执行。

## 文件与诊断

新增源码、测试和说明均在 `linux/`。每次运行记录位于
`linux/isaac_outputs/run_*/`：

- `launch.json`：实际进程命令；
- `simulation.log`、`worker.log`、`sender.log`：各自日志；
- `worker_status.json`：输入频率、IK/协调报告与手侧状态；
- `isaac_status.json`、`joints.csv`：PhysX 状态、目标和真实仿真关节反馈；
- `fk_reference.json`、`generated/`、`assets/`、`scene.usda`：本次模型及核验资源。

指定 Kit 缓存目录为 `linux/.isaac-cache/`，不使用 EVA 的图形库和输出路径。
没有修改原 Windows、MuJoCo、共享映射或 SDK 文件。

## 本次验证边界（2026-11-21）

- 检测到本机 Isaac Sim 包版本 `5.1.0.0`；未启动 GPU。
- 现有 Manus SDK 导入和 ABI 检查通过；读取右手标定文件并核对既有哈希，
  本次没有从真实手套读回标定，也没有连接 USB。
- `--check` 通过：左右手模型可加载、可生成 FK 参考，SDK ABI 可导入。
- Linux 回归 23 项：22 通过，1 项真实本机 UDP 集成测试因会话网络权限跳过。
- 新增测试验证了与 Linux 原算法的数值一致、共享模型文件未写入、双手协议解析、
  LIVE / UNSYNCED / STALE / 恢复、错误封包拒绝及虚拟环境 Python 路径保留。
- 当前会话禁止创建套接字，且看不到 NVIDIA 设备；因此本机窗口渲染、PhysX FK
  的实际 GPU 核验、真实 UDP、SDK 实时输入和退出释放需要在桌面终端验收。
  不应把 CPU 检查通过当作完整遥操验收。

```bash
PYTHONDONTWRITEBYTECODE=1 linux/.venv/bin/python -m unittest discover -s linux/tests -v
```
