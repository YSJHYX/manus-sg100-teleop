# WSL MuJoCo 左手 / 右手 / 双手

[项目首页](../../../README.md) · [WSL 导航](../../../wsl/README.md) · [Windows 配套发送端](../manus/README.md)

以下命令从**仓库根目录**运行。模型包含原始高面数银黑外观；左右手原始 URDF/STL、运行 XML、视觉 OBJ、映射/IK 和掌部碰撞 NPZ 已提交，无需重新上传建模文件。同时包含2026-10-27上传的本机左手减面版本，通过 `--visual lite` 选择。

## 安装与检查

```bash
# 在本机WSL仓库根目录执行
conda activate sg100-sim
# 未创建环境时，先按项目首页安装；也可以使用已有 lerobot-mujoco
python -m pip install -r simulation/shared/sg100/requirements.txt
python simulation/mujoco/run.py check
# 深度检查：编译五个场景（左/右/双手原版及左/双手减面版），不需要手套或图形窗口，可能较慢且占用较多内存
python simulation/mujoco/run.py check --compile
# 更完整的模型、左右流隔离及碰撞回归
python simulation/mujoco/run.py check --regression
```

MuJoCo固定3.3.0；NumPy/SciPy版本区间见 requirements。首次运行自动生成 `sg100_hands/scene_left.xml`、`scene_right.xml`、`scene_both.xml` 和两个控制场景，不需要单独下载这些生成文件。

## 实时画面

先按照[发送端说明](../manus/README.md)在 Windows 启动相同手侧的发送器，再在 WSL 选一个：

```bash
python simulation/mujoco/run.py sim --hand left
python simulation/mujoco/run.py sim --hand right
python simulation/mujoco/run.py sim --hand both
# 左手/双手使用减面视觉资源
python simulation/mujoco/run.py sim --hand left --visual lite
python simulation/mujoco/run.py sim --hand both --visual lite
```

默认手心视角，隐藏指尖小球，P暂停/恢复。窗口关闭或Ctrl+C结束；默认不限时。网页 http://localhost:8767/ 显示每手 LIVE/WAITING/STALE、频率与目标/反馈角度。GUI依赖WSLg/OpenGL；没有显示环境先用 `--headless --no-web` 验证加载。

双手各11关节、固定掌座间隔60cm；没有腕部追踪。模型命名 little 的链由手套无名指驱动，手套小指不驱动该模型。两手独立流、IK和保护，共享循环及渲染。原有左手脚本保留，但新文档统一使用 hands 入口。

## 无窗口录制 → 离线视频

Windows 发送端继续运行。WSL：

```bash
session="recordings/right_$(date +%Y%m%d_%H%M%S)"
python simulation/mujoco/run.py sim --hand right --headless --record "$session"
```

左手/双手改 `--hand left/both`。结束按Ctrl+C并等待 `STATE SAVED`。`--record-hz 60` 是目标采样频率，实际受循环性能影响。数据包含模型快照MJB、状态SQLite、元信息；不等于完整训练用的多模态采集。录制目录存在时拒绝覆盖。

同一终端保留 `$session`；若重新开终端，先手动设置为已保存的目录：

```bash
python -m pip install -r simulation/shared/sg100/requirements-video.txt
python simulation/mujoco/run.py replay "$session" --output "$session/palm.mp4"
# 左右角度默认90/-8；可覆盖相机，双手默认沿用录制的距离
python simulation/mujoco/run.py replay "$session" --azimuth 90 --elevation -8 --output "$session/palm_alt.mp4"
# 在 Windows 文件管理器打开该目录，复制视频到 Windows
explorer.exe "$(wslpath -w "$session")"
```

回放要求与录制相同的MuJoCo版本，不需要手套、SDK或Windows发送器。默认960×800、30fps。已存在输出不会覆盖。它按已录制时间取状态，不重新运行IK或动力学；录制漏掉的动作无法在回放补回。缺少OpenGL时需要配置WSLg或适合本机的EGL/OSMesa，单纯安装FFmpeg不能解决渲染后端问题。

## 路径与性能

启动器不依赖执行时的子目录，所有脚本按自身位置定位模型；`--record`、`--output`、回放目录按命令执行时的目录解析。日志默认在 `simulation/shared/sg100/logs/`，自动生成场景也在该模型目录中。不能同时运行多个占用默认UDP端口的仿真。

左手原始外观比右手面数多、加载及有窗口运行可能较慢；`--visual lite` 使用已经减面的38个左手外观网格，右手、碰撞网格、关节限位与动力学参数不变；不需要安装减面生成工具。默认仍为 `--visual original`，便于保持原有启动行为及对比。录制会保存所选模型MJB和 `visual_lod` 元信息，离线回放沿用该快照。碰撞表是有限采样保护，不能证明任意姿态无穿模。详见[模型与依赖审计](../../../docs/REPRODUCIBILITY.md)。

## 减面一致性检查

```bash
# 从仓库根目录运行；比较物理参数、碰撞网格和2000步状态
python simulation/shared/sg100/check_visual_lite.py --hand left
python simulation/shared/sg100/check_visual_lite.py --hand both
# 可选：还测渲染耗时，需要可用OpenGL后端
python simulation/shared/sg100/check_visual_lite.py --hand left --render
```

原版/减面版同时加载的检查会比单次仿真更占内存。加载器验证原始与减面网格SHA256；发现缺失或修改时直接报错，不静默替换其他模型。资源来源与本地同步范围见[本地快照说明](../../../docs/LOCAL_SNAPSHOT_20261027.md)。
