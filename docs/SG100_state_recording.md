> 历史技术说明；其中补丁安装路径和旧启动步骤不再是当前安装流程。当前入口见 [项目 README](../README.md)、[Windows 仿真发送端](../windows/simulation/README.md)、[WSL 仿真端](../wsl/sg100_mujoco/README.md)。

# SG100 先记录状态、后离线渲染

安装补丁只给现有 live_manus_sg100_thumb_ik.py 添加可选记录分支，不替换现有控制文件。保留小球显示开关、IK、侧摆和碰撞保护。安装时创建 backups/state_recording_<时间>。不修改 XML、映射、IK 参数或外观。

## 安装与无窗口记录

```bash
conda activate lerobot-mujoco
python /mnt/d/Learning/Manus_sg100/sg100_state_recording/install_state_recording.py --project ~/projects/sg100_mujoco
cd ~/projects/sg100_mujoco
python -u live_manus_sg100_thumb_ik.py --headless --record "recordings/session_$(date +%Y%m%d_%H%M%S)"
```

--headless 不打开 MuJoCo 窗口，不实时渲染或编码视频。模型仍需加载，以运行物理、IK 和碰撞检查。Windows 发送程序与原来一致，目标是 WSL IPv4，角度 5005、紧凑骨架 5006。网页仍可查看状态 http://localhost:8767/ 。看到 LIVE 才说明两路输入满足当前控制条件。无窗口时不能用窗口按键 P/M。

记录期间每个主循环最多采样一次，目标 60 Hz，不保证严格固定频率。记录实际的 MuJoCo integration state（包含实际 qpos、qvel、ctrl、仿真时间等）及单调墙钟时间、控制状态。不是记录原始 MANUS 骨架或相机观测，不是完整训练数据集。调试 CSV 仍单独按原逻辑生成。

先启动记录，再按需启动 Windows 发送端。结束动作后在 WSL 按 Ctrl+C，等待 STATE SAVED。开头等待手套的时间也会录入。目录已存在时拒绝覆盖，需换新目录。不要直接关闭 WSL 或强制终止；SQLite 每秒提交，异常退出可能损失最后约一秒。metadata.complete=false 表示没有完成正常结束，已提交数据仍可尝试恢复。

## 每次录制的文件

- model.mjb：已编译的当时模型，包括银黑材质、网格、灯光、关节及物理设置。后续编辑项目 XML 不影响该快照；回放必须使用记录时完全相同版本的 MuJoCo。
- states.sqlite3：状态流与时间戳，按约一秒批量提交。采样状态为 float64，不做显示小数截断。
- metadata.json：MuJoCo 版本、状态定义、配置、代码/模型 SHA256、采样设置、默认相机与结束标记。
- sources/：当时根目录下的 Python/XML/JSON/NPZ 参考快照；不包含 SDK 或 Windows 原始数据。

本地当前银黑模型的 model.mjb 约 344 MiB，每段录制保存一份，设备上实际大小可能略有不同。完整模型快照会使每段录制目录占用一定磁盘空间；这是保留外观版本所需的一次性复制，不会逐帧复制网格。未改造为异步写入，仍有少量采样和磁盘开销。

## 停止实时控制后离线导出

先安装一次编码依赖（已有 ffmpeg 时可不装）：

```bash
conda activate lerobot-mujoco
python -m pip install imageio-ffmpeg
cd ~/projects/sg100_mujoco
python render_sg100_recording.py recordings/实际录制目录名
```

输出为该录制目录下 replay.mp4，默认 960×800、30fps、H264。拒绝覆盖已有视频，用 --output 新路径。无需 Windows 发送器，无需手套，无需连接网络。

如果默认 OpenGL 后端无法创建窗口，可在独立离线终端尝试：

```bash
MUJOCO_GL=egl python render_sg100_recording.py recordings/实际录制目录名
```

EGL 是否可用以本机测试为准。切换后端需要重新启动命令。

回放使用每个视频时刻之前最近的已记录状态，不插值，不重新积分，不重新运行 IK；记录中真实出现的停顿保留。它保留采样帧的姿态，而非每个 1ms 物理子步。相机默认采用当前控制器的初始视角；不记录鼠标转动。可更改离线视角：

```bash
python render_sg100_recording.py recordings/实际录制目录名 --azimuth 90 --elevation -8 --distance 0.45 --output recordings/实际录制目录名/palm.mp4
```

小球不会被离线渲染，因为它们是运行时调试标记，不属于冻结模型。离线导出会使用 GPU/CPU，但发生在实时控制结束后。录制数据通常不提交 Git；现有 .gitignore 已排除 recordings/。

## 验证范围

本地 MuJoCo 3.3.0 验证：状态与 ctrl 精确恢复、完整 MJB 快照加载、MP4 编码、安装备份与保留现有显示开关。另对当前银黑 SG100 模型验证控制器无窗口启动、状态写入及离线渲染。真实 MANUS 遥操作录制仍需设备端试验。

