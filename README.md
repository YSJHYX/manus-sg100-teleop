# MANUS → SG100：仿真与实物操作

本仓库按用途分为 **仿真** 和 **实物操作**。使用真实 MANUS 手套控制 MuJoCo/Isaac 中的虚拟 SG100 属于仿真；连接 SG100 SDK 和串口、驱动真实机械手才属于实物操作。不包含机械臂运动控制。

## 仿真

|后端|左手|右手|双手|
|---|---|---|---|
|[MuJoCo](simulation/mujoco/README.md)|[说明与入口](simulation/mujoco/left/README.md)|[说明与入口](simulation/mujoco/right/README.md)|[说明与入口](simulation/mujoco/both/README.md)|
|[Isaac Sim](simulation/isaac/README.md)|目录保留；真实手套未验收|[已验收右手流程](simulation/isaac/right/README.md)|目录保留；真实手套未验收|

MuJoCo 三种模式均有代码入口；模型加载、通道隔离和合成回归不等于三种真实手套流程均已验收，具体范围见各模式说明。Isaac 左手/双手只保留目录和已有合成/FK/驱动验证记录，不提供尚未验收的真实手套操作流程。

Isaac 已实现 **Windows MANUS 真实右手 → EVA Isaac Sim 虚拟 SG100 → Windows 网页实时预览**。此前已通过张手、握拳、拇指对食指/中指/无名指和断流恢复；重复手指问题修复，退出端口/子进程/GPU/信号量释放验证通过。2026-11-05 的 60 秒窗口、640×480、公网 SSH 链路下，网页绘制中位数 **21.6 FPS**，用户通常观察约 **22 FPS**；这是当次环境测量，不是性能保证。官方 WebRTC Streaming Client 尚未验收。

### 获取代码

这是私有仓库，需要读取权限。默认分支 `main` 包含下文的仿真和实物操作入口。

```bash
git clone https://github.com/ZhuWeiwen315/manus-sg100-teleop.git
cd manus-sg100-teleop
```

在原生 Linux 上直接连接 MANUS 手套并运行本机 MuJoCo 或 Isaac Sim，参见 [`Linux` 分支的使用说明](https://github.com/ZhuWeiwen315/manus-sg100-teleop/tree/Linux/linux)。

### MuJoCo 快速开始

在 Linux/WSL 本地文件系统准备独立 Python 环境（MuJoCo 3.3.0，NumPy/SciPy 范围见依赖文件）。GUI 需要 WSLg/OpenGL；Windows 与 Linux 不共用 venv。

```bash
python -m pip install -r simulation/shared/sg100/requirements.txt
python simulation/mujoco/run.py check
# 三种只启动一种，完整配对流程见对应模式 README
python simulation/mujoco/left/run.py
python simulation/mujoco/right/run.py
python simulation/mujoco/both/run.py
```

Windows MANUS 发送器使用 x64 Python、Core/SDK 3.1.1 和在线手套，不安装 MuJoCo。按[共享发送端说明](simulation/shared/manus/README.md)选择相同 `--hands left/right/both`；Linux 接收角度/骨架 UDP 5005/5006，状态网页默认 8767。模型、映射、IK、STL/OBJ 和保护表均在仓库中，首次运行生成场景。无手套仍可加载并显示 WAITING。Ctrl+C/关闭仿真窗口退出，发送器另行 Ctrl+C。

### Isaac Sim 右手快速开始

先按[环境准备](simulation/isaac/docs/ENVIRONMENT.md)设置 EVA 的 Isaac Sim 5.1 Python、独立 IK Python 及匹配宿主驱动的图形库，再从仓库根目录运行：

```bash
bash simulation/isaac/right/run.sh --gpu 0
```

等待 `ISAAC_READY`，Windows 按[右手流程](simulation/isaac/right/README.md)启动 SSH 隧道、数据桥、MANUS 发送器，再打开 `http://127.0.0.1:8080/`。网页要求 EVA 预览服务及 Windows TCP 8080 本地转发均已建立；仅下载源码或仅启动手套不能打开网页。

控制采用原 native40/MSP1 UDP → 长度前缀 JSON/TCP → SSH → EVA 独立 IK → 本机 UDP 关节目标；图像经持续 HTTP multipart JPEG 和 SSH 返回 Canvas，不是官方 WebRTC 方案。MuJoCo 仍负责 FK/雅可比/IK/目标碰撞保护；Isaac 负责 PhysX 和 RTX。停止顺序及端口/ID/SDK配置见[Windows 说明](simulation/isaac/WINDOWS.md)。

## 实物操作

[真实 SG100 右手操作说明](practical_operation/README.md)。只整理已有右手机械手流程，不把仿真验收当作实物验收。需要 Windows、匹配 MANUS/SG100 SDK、串口驱动和供电；SDK/DLL 不在仓库。

```powershell
python -m pip install -r practical_operation/requirements.txt
python practical_operation/run.py test
# 先阅读操作说明，配置 SDK 并完成 prepare；control 默认预览，不打开机械手串口
python practical_operation/run.py --help
```

保留已有 J2 −65° 启动基准、[−150°,−65°] IK 范围、100°/s 限速、100 Hz 调度目标及 STOP 确认逻辑；未改变硬件控制算法。真实 Windows/手体全部姿态尚未验收，软件约束不等于完整避碰。

## 目录与验证

```text
simulation/
  mujoco/{left,right,both}/      各模式说明及固定手侧入口
  isaac/
    right/                      已验收真实手套 → 虚拟手流程
    left/  both/                .gitkeep，真实手套未验收
    live/ config/ scripts/ tests/ docs/
  shared/
    sg100/                      唯一模型、MuJoCo/IK/保护与回放实现
    manus/                      唯一 MANUS SDK 绑定、发送器和骨架协议
    mode_entry.py               MuJoCo 固定手侧入口适配
practical_operation/            真实 SG100 控制、配置、C++及已有测试
shared/windows_entry.py         Windows 命令路由，共用一份实现
windows/  wsl/  isaac/           旧命令的薄兼容入口
```

[本次重组检查](docs/REORGANIZATION.md)与[此前真实右手验收](simulation/isaac/docs/VALIDATION.md)分开记录。[技术文档](docs/README.md)、[实物版本细节](docs/SG100_CURRENT_RELEASE.md)和原录制/回放说明继续保留。兼容入口及路径变化见重组报告；缓存、环境、SDK、个人采集数据和运行输出不提交。
