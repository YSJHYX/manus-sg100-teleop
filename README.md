# MANUS → SG100 遥操作

Windows MANUS Core SDK 3.1.1 → UDP → WSL MuJoCo 3.3.0。左手默认 ID 2838203984；角度端口 5005，MSP1 骨架端口 5006，网页端口 8767。

## 当前版本（2026-10-23）

- 拇指三个关节联合位置 IK，并使用平滑对指辅助；其他手指使用角度映射。
- 食指与无名指侧摆启用。模型 little 链由手套无名指驱动；手套小指不驱动模型。
- 无手套零点、张开/握拳标定；输入显示为度，MuJoCo 内部使用弧度。
- 默认接触求解与目标路径碰撞保护开启；拇指根部与手掌另用离线三角网格碰撞表及安全路径限制。
- 碰撞表采用有限采样，并非连续碰撞保证；拇指根部保护属于控制层，外力或直接修改 qpos 可绕过保护。固定基座、零重力；抓取及训练数采尚未验证。
- 银色框架、黑色胶垫/指尖/电机外观；视觉网格增加加载和绘制开销，尚未轻量化。
- 黄色目标球和绿色指尖球默认隐藏，可通过 --show-markers 显示。

## 启动

Windows 另行安装同版本 MANUS Core / SDK，连接左手手套。64 位 Python：

```powershell
cd <仓库路径>\windows
python .\manus311_position_sender.py --check
python .\manus311_position_sender.py --target-ip <WSL_IP> --skeleton-format compact
```

SDK 默认 D:\Learning\Manus_sg100\MANUS_Core_3.1.1_SDK；其他位置用 --sdk-root 指定。--check 只检查 DLL/ABI，不验证实时手套数据。

WSL 配置好图形显示和 Python 环境后：

```bash
python -m pip install -r requirements.txt
cd wsl/sg100_mujoco
hostname -I
python -u live_manus_sg100_thumb_ik.py
```

网页 http://localhost:8767/ 。按 P 暂停/恢复，M 标记卡顿；日志自动写入 logs/。首次加载视觉模型可能较慢。--inspection 使用接触关闭的原检查场景，跳过碰撞保护。

## 验证和说明

```bash
cd wsl/sg100_mujoco
python check_sg100_collision.py
python check_sg100_thumb_palm.py
```

两份检查验证限定测试姿态，不保证任意姿态都不穿模。实时遥操作、外观加载由设备端验证；当前运行时延迟的来源仍待诊断。未添加卡尔曼滤波。

映射差异与算法来源见 [映射说明](docs/SG100_MANUS_mapping_notes.md)；碰撞表范围见 [根部防碰撞说明](docs/README_root_fix.md)。上述映射说明的碰撞关闭描述属于碰撞补丁前的历史状态，以本 README 与防碰撞说明为准。

SDK、原始 JSONL/CSV、环境、日志和备份不纳入仓库。模型为项目提供资产，仓库没有声明 SDK 或模型再分发许可。学长复现仿真需安装依赖；连接手套还需自行取得 MANUS Core 与匹配 SDK。EVA/Isaac 串流仍未完成端到端验证，不视为本次稳定运行入口。

## 状态记录与离线视频

支持无窗口记录实际仿真状态，结束后使用录制时的模型快照离线导出视频。
完整步骤见 [状态记录与离线渲染](docs/SG100_state_recording.md)。

手心视角导出使用 `--azimuth 90 --elevation -8`。
离线编码需要系统 ffmpeg，或另外安装 `imageio-ffmpeg`。
录制目录和视频不提交 Git。

## 实时处理性能修复

IK 内部改用所需的运动学计算，避免重复执行完整动力学；
碰撞保护提前排除拇指/手掌碰撞表中的不安全目标。
增加碰撞检查、状态写入和物理步频的独立诊断。

设备端无头模式测试：控制更新约 45.18 Hz，
物理步频约 999.93 步/现实秒，未发生仿真时间截断。
用户反馈无头模式改善；有窗口模式仍有明显卡顿，尚未解决。
这些结果不代表所有动作或设备上的性能保证。

安装、验证与回退说明见 [性能修复说明](docs/SG100_timing_fix.md)。


## 左手 / 右手 / 双手（减面前基线）

新入口支持选择左手、右手或双手，包含 timing fix 与独立手套分流。完整启动、SDK 外置依赖及右手模型修正说明见 [SG100_hands_modes.md](docs/SG100_hands_modes.md)。本版本保留未减面的原始外观。


## SG100 右手实物控制

新增 Windows 本机 MANUS → 拇指约束 IK / 固定手指映射 → SG100 串口控制。
J1 0～125°，J2 −150～−40°在 IK 内求解；默认持续运行，按 Q 停止。

- [运行与验证说明](windows/sg100_right_hardware/README.md)
- [算法演进与已知限制](docs/SG100_right_hardware.md)
