# MANUS → SG100：仿真与右手实物遥操作

按运行平台分为 `windows/` 和 `wsl/`。Windows 有两个独立用途：向 WSL 发手套数据，或在 Windows 本机控制 SG100 **灵巧手**（不包含机械臂运动控制）。WSL 用于 MuJoCo 左手/右手/双手仿真及离线视频。

新增 Isaac 入口实现 **MANUS 真实右手 → EVA Isaac Sim SG100 → Windows 网页实时画面**。真实右手张手、握拳、三指对指、断流恢复，以及退出后的端口/子进程/GPU/信号量释放已验证，重复手指问题已修复。60 秒网页绘制帧率中位数 **21.6 FPS**，通常约 **22 FPS**；这是本次环境测量结果，不是通用性能保证。真实左手/双手与官方 WebRTC Streaming Client 尚未验收。

## 四个运行入口

|用途|详细文档|统一命令（仓库根目录执行）|
|---|---|---|
|Windows → WSL 手套数据发送|[windows/simulation](windows/simulation/README.md)|`python windows/run.py sim --hands left --sdk-root "MANUS SDK路径" --target-ip WSL_IP`|
|Windows → 真实右手|[windows/hardware](windows/hardware/README.md)|`python windows/run.py hardware --help`|
|WSL MuJoCo 仿真/录制/回放|[wsl/sg100_mujoco](wsl/sg100_mujoco/README.md)|`python wsl/run.py sim --hand left`|
|EVA Isaac 实时仿真/Windows 网页|[isaac](isaac/README.md)|准备独立环境后 `bash isaac/scripts/run.sh --hand right --gpu 0`|

平台导航：[Windows](windows/README.md) · [WSL](wsl/README.md)。历史算法分析放在 [docs](docs/README.md)，新安装从本页开始，不需要执行旧补丁安装器。

## Isaac 实时入口

此功能位于开发分支，新的 Isaac 使用者可这样取得源码（原 MuJoCo/实物使用者继续按下节操作）：

```bash
git clone --branch feat/isaac-eva-teleop https://github.com/ZhuWeiwen315/manus-sg100-teleop.git
cd manus-sg100-teleop
```

按 [Isaac 环境准备](isaac/docs/ENVIRONMENT.md) 配置 EVA 的 Isaac Python、独立 IK 环境及图形库，再按 [Windows 联调](isaac/WINDOWS.md) 建立 SSH 隧道、启动桥接器和 MANUS 发送器，浏览器访问 `http://127.0.0.1:8080/`。控制为 Windows UDP → 长度前缀 JSON/TCP → SSH → EVA IK → 本机 UDP → Isaac；图像采用 HTTP multipart JPEG 经 SSH 返回网页，当前验收方案不使用官方 WebRTC 客户端。

MuJoCo 仍在独立 CPU 进程负责原算法的 FK、雅可比、IK 和目标碰撞保护；Isaac 负责 PhysX 和 RTX。Isaac 直接复用本仓库 Windows 发送器及 MuJoCo 模型，不改变下方原实物控制和 MuJoCo 入口。实测与限制见 [验证记录](isaac/docs/VALIDATION.md)，迁入来源与新布局回归见 [整合记录](isaac/docs/INTEGRATION.md)。

## 下载与安装

这是私有仓库：协作者需要仓库读取权限。可以 Git clone，或在 GitHub 下载整个 ZIP 后解压；不要仅下载 Python 文件，模型和控制器同样需要。

Windows PowerShell（已安装 Git）：

```powershell
# 在你希望存放仓库的文件夹中打开PowerShell
git clone https://github.com/ZhuWeiwen315/manus-sg100-teleop.git
Set-Location .\manus-sg100-teleop
py -3.12 -m venv .venv
# 无需修改 PowerShell 执行策略或激活环境，直接使用此 Python：
.\.venv\Scripts\python.exe windows/run.py --help
```

如果目录已存在，先进入现有仓库；干净工作区可 `git pull --ff-only`，不要重新覆盖本机未提交工作。后面的 Windows 示例使用 `python`，未激活环境时请替换成上面的 `.\.venv\Scripts\python.exe`。Windows Python 与 WSL Python 是两套环境。

WSL：建议把仿真仓库放在 Linux 文件系统（例如 `~/projects`），不要和 Windows 共用虚拟环境：

```bash
# 在希望存放仓库的Linux文件夹中执行
git clone https://github.com/ZhuWeiwen315/manus-sg100-teleop.git
cd manus-sg100-teleop
conda create -n sg100-sim python=3.12 -y
conda activate sg100-sim
python -m pip install -r wsl/sg100_mujoco/requirements.txt
python wsl/run.py check
```

已有 `lerobot-mujoco` 环境可直接激活并安装上述依赖。没有 Conda 时可用 Python 3.12 的 venv。仿真 GUI 需要 WSLg/OpenGL；无窗口模式不需要显示窗口，离线渲染仍需要可用 OpenGL 后端。

## 能否下载后直接用？

**代码和当前左右手模型已包含；安装依赖并准备外部 SDK/设备后，按对应入口 README 操作即可。不是不装任何依赖就能运行的独立软件。**

|项目|仓库状态|你还需要准备什么|
|---|---|---|
|左手模型|XML、原始 URDF、STL、银黑 OBJ、映射/IK、掌部碰撞表已包含|无需重复上传|
|右手模型|原生右手 XML/URDF、STL、OBJ、映射/IK、掌部碰撞表已包含|无需重复上传|
|左/右/双手生成场景|首次运行从仓库资产生成|无需上传生成 XML/MJB|
|左手减面版本|38个视觉OBJ、哈希清单和加载代码已补齐|使用 `--visual lite`；原始版仍保留，右手模型不变|
|MANUS|Python 发送代码已包含|MANUS Core 与匹配 SDK **3.1.1**、在线手套；SDK 路径显式传入|
|SG100 实物|C++ 源码及 Windows x64 MinGW EXE 已包含|匹配的 SG100 SDK DLL、右手 v3 角度映射、USB/串口驱动与设备供电|
|回放|渲染程序已包含|你自己的录制目录，以及 FFmpeg/OpenGL；仓库不附个人数据|

厂商 SDK/DLL 不在仓库，不应未经许可上传；可从厂商渠道分发给复现者。实物 DLL 有精确哈希检查，升级 SDK 后需要重新核对，不能仅跳过检查。

## 常用命令

```bash
# WSL：左手 / 右手 / 双手，只运行其中一个
python wsl/run.py sim --hand left
python wsl/run.py sim --hand right
python wsl/run.py sim --hand both
# WSL：左手/双手使用已验证的减面视觉资源
python wsl/run.py sim --hand left --visual lite
python wsl/run.py sim --hand both --visual lite
# WSL：不实时渲染，记录右手状态
python wsl/run.py sim --hand right --headless --record recordings/right_demo
# WSL：导出手心视角
python wsl/run.py replay recordings/right_demo --output recordings/right_demo/palm.mp4
```

这些仿真需要 Windows 发送端同时运行；完整配对命令见 [Windows 仿真发送说明](windows/simulation/README.md)。`--dry-run` 在命令末尾只打印执行计划，既不开 SDK，也不打开串口。`--help` 显示子命令参数。

## 验证与版本范围

资源清单在 [assets_manifest.json](wsl/sg100_mujoco/assets_manifest.json)，本次检查结果见 [复现审计](docs/REPRODUCIBILITY.md)。`python wsl/run.py check --compile` 会在你的安装环境实际编译左/右/双手原版及左/双手减面版共五个场景。原始高面数左手加载及 GUI 仍可能较慢。

实物当前使用固定映射与约束拇指IK：J1 0～125°、J2 −150～−65°，J2启动基准−65°；取消求解后偏移与软偏好，关闭指尖吸附。全部命令限速100°/s，主机控制调度目标100Hz（两个不同的量），默认持续运行。

完整算法、全部关节范围、时序、数据含义、路径规则、回退和已知限制见 **[当前版本详细说明](docs/SG100_CURRENT_RELEASE.md)**。新版本尚未完成真实Windows/手体全姿态验证，软件J2范围不是完整避碰。
