# MANUS → SG100 遥操作

使用 MANUS Metagloves Pro / Core SDK 3.1.1，将左手角度与骨架位置通过 Windows UDP 发送至 WSL，用 MuJoCo 控制 SG100 左手模型。

当前状态：已跑通实时遥操作、拇指位置 IK、对指辅助、网页监视与诊断 CSV。当前场景关闭重力和接触求解，供运动映射检查；抓取任务与训练数据集采集尚未实现。

## 目录与数据流

- `windows/`：SDK 发送器与共享协议；完整骨架 JSONL 保存在发送脚本旁。
- `wsl/sg100_mujoco/`：控制器、配置、模型与网格、网页和诊断模块。
- Windows 角度 UDP 5005 + 骨架 UDP 5006 → WSL 控制器 → SG100 11 个关节；网页端口 8767。

SDK 和原始数据不纳入仓库。模型来自项目提供的 SG100 资产，仓库没有声明开放源代码或模型再分发许可。

## Windows

需要 64 位 Python、MANUS Core 3.1.1、同版本 SDK，以及已连接的左手手套。默认手套 ID `2838203984`。
默认 SDK 路径：`D:\Learning\Manus_sg100\MANUS_Core_3.1.1_SDK`。
在仓库的 `windows/` 目录运行：

```powershell
python .\manus311_position_sender.py --check
python .\manus311_position_sender.py
```

SDK 在其他位置时给两条命令加 `--sdk-root 'SDK路径'`。可用 `--target-ip WSL_IP` 覆盖自动发现。检查通过仅说明 DLL/ABI 正确，不代表已获取实时数据。

## WSL

在已配置图形显示的 Python 环境中安装根目录的依赖，再从模型目录启动：

```bash
conda activate lerobot-mujoco
cd ~/projects/manus-sg100-teleop
python -m pip install -r requirements.txt
cd wsl/sg100_mujoco
python live_manus_sg100_thumb_ik.py
```

网页：<http://localhost:8767/>。先关闭旧控制器/位置监视器以释放 UDP 端口。MuJoCo 窗口按 P 暂停/恢复；按 M 将感知到的卡顿标记到诊断 CSV。无手套查看关节可运行 `python view_sg100.py`。

如果更换手套，修改两份 JSON 的 glove_id，并给 Windows 发送器传 `--glove-id ID`。

## 控制规则与依赖

- 无零点或张开/握拳端点标定；输入角度单位度，MuJoCo 内部单位弧度。
- 拇指使用手掌局部坐标下的指尖位置目标，联合求解三个关节，并使用随距离平滑变化的对指辅助。它不是接触物理吸附。
- 其他手指保留角度规则：index_j2 >25°、middle_j1/little_j2 >30° 时 ×1.5；侧向 index_j1/little_j1 固定为 0。
- 模型链 little 由手套无名指驱动，手套小指不驱动模型。
- `live_manus_sg100_direct.py` 为 IK 主程序提供角度接收和映射类，不能删除。原角度模式的 thumb_j1 ×4 在 IK 中不直接作为最终目标。
- `manus311_bridge_base.py` 是发送器依赖，不能删除；两端都需要 `manus_skeleton_wire.py`。
- 控制器有拇指速度限制。数据超时或两路时间差超过配置阈值时保持最后目标。

## 传输与诊断

MSP1 紧凑骨架包：25 个节点时 658 字节，保留 SDK 原生 float32 位置和原回调时间戳。完整旋转/缩放等仍写入 Windows JSONL。
发送帧号与回调帧号分开：发送端可主动合并排队旧帧；WSL 的 sequence_gaps 记录收到的发送帧号缺口，可能来自丢包或乱序，不等于已证实的网络丢包。

旧约 8 KB 骨架包曾伴随 WSL 骨架断更、UNSYNCED 和保持目标。缩小包后用户测试不再感到卡顿；确切传输根因尚未直接证实。未添加卡尔曼滤波。

诊断 CSV 自动保存到 WSL 模型目录的 `logs/`，记录 IK 耗时、接收年龄、时间差、状态切换与传输帧号。`.gitignore` 排除所有 JSONL、CSV、SDK、旧压缩包与环境。

## 验证范围

紧凑格式在 420 帧已录制骨架中保持位置和时间戳精确一致；42 次连续 IK 输出与 JSON 输入完全相同。本地 UDP、MuJoCo headless、HTTP 与 CSV 集成已验证；实机手套遥操作由设备端验证。当前仓库不含测试录制数据。
