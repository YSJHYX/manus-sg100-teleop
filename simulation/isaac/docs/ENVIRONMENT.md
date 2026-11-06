# 环境、资产和可复现性

以下命令从原仓库根目录执行。项目可以放在任意可写的本地 Linux 目录；EVA 的现场路径只列在末尾。Git checkout 提供代码/模型，不提供 Isaac 环境、厂商 SDK、图形驱动、缓存或运行日志。已有正式实例时只读检查，勿为准备文档重复启动。

## 依赖来源与边界

|内容|来源和准备方式|
|---|---|
|Isaac Python|NVIDIA Isaac Sim 5.1.0，使用 Python 3.11 的独立环境，按[官方 Python 安装说明](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/install_python.html)安装所需组件并接受许可；本次复用已安装环境|
|GPU/图形|NVIDIA RTX、可用 Vulkan/EGL，驱动须满足[官方环境要求](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html)；容器须获得宿主 GPU 及 graphics 驱动库挂载|
|IK Python|单独 Python 3.11 venv，使用本仓库 [requirements-ik.txt](../config/requirements-ik.txt) 的实测版本；不要装进 Isaac 环境|
|JPEG 预览|Isaac Python 内 Pillow（实测 11.3.0）；HTTP、队列和 Windows 桥接器使用标准库|
|Windows|x64 Python 3.12、OpenSSH、浏览器、MANUS Core/SDK 3.1.1 和真实手套，见 [WINDOWS.md](../WINDOWS.md)；SDK 从 MANUS 官方/授权分发渠道获取|
|算法/模型|本仓库 `simulation/shared/sg100/` 和 `simulation/shared/manus/`，直接复用原提交 `4873f8d9206bced855563f659873883cab8a5fa0` 的模型/算法/发送器，来源关系见 [整合记录](INTEGRATION.md)|

本入口不依赖 IsaacLab、RBench 源码、外部 FFmpeg 或原仓库的 hardware 目录。此次只借用了 RBench 现有的 Isaac Python 和驱动库。FFmpeg 只在历史 NVENC 探测中使用，默认 JPEG 预览不需要 NVENC。本次 IK 使用 `simulation/isaac/config/requirements-ik.txt`，原 MuJoCo GUI 的完整依赖仍由其原说明管理。

## Python 环境

已有环境先检查，不重复安装；新机器按官方说明先准备 Isaac Sim 5.1 Python 环境，再设置它的解释器路径：

```bash
export SG100_ISAAC_PYTHON=/your/isaac-environment/bin/python
# 仅在尚无 IK 环境时创建并安装
python3.11 -m venv simulation/isaac/.retarget-venv
simulation/isaac/.retarget-venv/bin/python -m pip install -r simulation/isaac/config/requirements-ik.txt
export SG100_IK_PYTHON="$PWD/simulation/isaac/.retarget-venv/bin/python"
"$SG100_IK_PYTHON" -m pip check
"$SG100_IK_PYTHON" -c 'import mujoco,numpy,scipy; print(mujoco.__version__,numpy.__version__,scipy.__version__)'
"$SG100_ISAAC_PYTHON" -c 'import importlib.metadata as m; print(m.version("isaacsim"),m.version("Pillow"))'
```

若新建的 Isaac 环境缺 Pillow，仅在自己的新环境安装 `Pillow==11.3.0`；已在使用的共享环境不要为本文无条件重装依赖。两套 NumPy/SciPy 版本有意隔离：实测 IK 为 2.4.6/1.17.1，Isaac 为 1.26.0/1.15.3。

## 图形库配置

`simulation/isaac/scripts/eva_env.sh` 是现有 EVA 的环境包装：即使设置了 Python 路径，仍会把 Vulkan/EGL 指向 `SG100_GRAPHICS/vulkan.json` 和 `egl.json`。它不会自动下载驱动或构造此目录。`simulation/isaac/.graphics/` 被 Git 忽略，**clone 后不能直接假定它存在**。

若机器已有一份可用的匹配驱动库目录，可在 `source simulation/isaac/scripts/eva_env.sh` 或运行 `simulation/isaac/scripts/run.sh` **之前**设置：

```bash
export SG100_GRAPHICS=/your/prepared/graphics
```

该目录约定：

```text
$SG100_GRAPHICS/
  nvidia/                              # 与宿主内核驱动匹配的 NVIDIA 用户态库
  system/usr/lib/x86_64-linux-gnu/       # 容器缺失的 GL/EGL/Vulkan 等系统库（可为空）
  vulkan.json                          # ICD.library_path 指向实际 libGLX_nvidia
  egl.json                             # ICD.library_path 指向实际 libEGL_nvidia
```

新机器优先通过正常的宿主驱动安装和 NVIDIA 容器运行时提供库，不把 EVA 的 535.179 复制给不同版本宿主。若需构造此包装目录：从机器已安装/容器挂载的匹配 NVIDIA 库建立 `nvidia` 目录或符号链接；系统依赖使用该发行版软件包提供的现有库；以系统的 `nvidia_icd.json`、`10_nvidia.json` 为模板复制成上述两个 JSON，将各自 `ICD.library_path` 改为当前机器实际库文件的绝对路径。若系统驱动已完整挂载，`nvidia` 可链接到对应目录，`system/usr/lib/x86_64-linux-gnu` 可为空。不要把这些机器专用软链接或驱动二进制提交到仓库。

库路径通过 `ldconfig -p` 和系统的 `/usr/share/vulkan/icd.d/`、`/usr/share/glvnd/egl_vendor.d/` 定位；不能仅创建空目录/伪造 JSON 就认为驱动可用。移动项目或复制 `simulation/isaac/.graphics` 后，需更新两个 JSON 中的绝对路径。EVA 原目录的 JSON 当前引用现场绝对路径，不能不修改地移植。驱动缺失时交由宿主/容器环境准备，不在共享机器上盲目安装内核驱动或替换 CUDA。

准备后检查配置文件和 Python 文件是否存在（不启动仿真）：

```bash
source simulation/isaac/scripts/eva_env.sh
test -x "$SG100_ISAAC_PYTHON" && test -x "$SG100_IK_PYTHON"
test -r "$VK_ICD_FILENAMES" && test -r "$__EGL_VENDOR_LIBRARY_FILENAMES"
"$SG100_IK_PYTHON" simulation/isaac/live/worker.py --help
"$SG100_ISAAC_PYTHON" simulation/isaac/live/isaac.py --help
```

`--help` 在加载 SimulationApp 前退出；文件存在检查不等于 Vulkan、RTX 或画面已验收。实际启动按 [Isaac README](../README.md)，先选择空闲 GPU，等 `ISAAC_READY`，再按 Windows 说明建立隧道。

## 模型、生成文件和 MuJoCo 的角色

左右手 STL、MJCF、URDF、映射/IK 配置、NPZ 保护表均由原仓库提供，无需另传模型或外部软链接。`simulation/isaac/live/model.py` 从自身位置定位仓库的 `simulation/shared/sg100/`，不依赖旧工程路径。启动生成 `simulation/isaac/generated/` 的 URDF、输出目录内独立左右 USD/FK 参考和 `simulation/shared/sg100/sg100_hands/control_*.xml`；这些是可再生文件，已被忽略。

Isaac 每手 11 关节、12 链节，little 链对应 MANUS 无名指。默认统一材质 STL；仓库的可选 OBJ/减面资源继续供原 MuJoCo 入口使用，不复制到 `isaac/`。原 Windows 实物、MuJoCo GUI/回放和完整工程说明继续可用。

MuJoCo **仍是运行依赖**：独立 worker 调用固定提交的原 `Hand.update`、`DirectMapper`、`HandIK`、`CollisionGuard`、`ThumbPalmGuard`，做 FK、雅可比、IK 和目标碰撞保护；启动也用它产生 FK 对照。不推进 MuJoCo 动力学、不用它渲染。Isaac 负责唯一的物理推进和 RTX 画面。保持原算法，未加实物 J2 −65° 后处理。

完整 checkout 已包含本入口必需的公共资产；不再需要旧独立工程的 `import_upstream.py` 或 `src/` 快照。按根 README clone 本开发分支，或在有读取权限的现有仓库获取该分支即可。厂商 SDK/驱动和 Python 环境仍须单独准备，不上传凭据或个人骨架记录。

## EVA12 专用现场配置

旧已验证工程位于 `/share/zhuweiwen-local/projects/sg100-isaac-live`，此次整合 worktree 位于 `/share/zhuweiwen-local/projects/manus-sg100-reorganize`。迁入未移动、修改旧工程，也未切换正在运行实例。新代码不再内置 EVA 的 Isaac Python 绝对路径，必须显式设置 `SG100_ISAAC_PYTHON`。EVA 已有环境可复用而不复制：

```bash
export SG100_ISAAC_PYTHON=/share/zhuweiwen-local/envs/rbench-isaac-native/bin/python
export SG100_IK_PYTHON=/share/zhuweiwen-local/projects/sg100-isaac-live/.retarget-venv/bin/python
export SG100_GRAPHICS=/share/zhuweiwen-local/projects/sg100-isaac-live/.graphics
```

这三个路径只用于本次 EVA 现场；其他人设置为自己的环境即可。复用旧解释器/图形库不等于依赖旧项目源码；它们是明确的外部环境，新的运行输出和生成文件均留在整合目录。默认 IK 解释器在 `simulation/isaac/.retarget-venv/bin/python`，图形目录在 `simulation/isaac/.graphics/`。

实测 Ubuntu 22.04.3、RTX 3090、宿主驱动 535.179；这是旧现场复用结果，不是 Isaac 5.1 官方推荐驱动。旧环境的 IsaacLab/starlette 冲突和独立 `vulkaninfo` 错误见 [验证报告](VALIDATION.md)，不因预览成功宣称整个环境无问题。

缓存、临时目录和输出分别在 `simulation/isaac/cache/`、`simulation/isaac/kit-runtime/`、`simulation/isaac/outputs/`，不随 Git 分发。这些目录可能有机器专用链接和大型数据，复现不要求复制。历史运行目录/PID 只是当时状态，停止前核对实际进程，不依赖旧实例永久运行。
