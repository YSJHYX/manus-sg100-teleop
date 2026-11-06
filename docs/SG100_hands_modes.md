> 历史技术说明；其中补丁安装路径和旧启动步骤不再是当前安装流程。当前入口见 [项目 README](../README.md)、[Windows 仿真发送端](../simulation/shared/manus/README.md)、[WSL 仿真端](../simulation/shared/sg100/README.md)。

# 左手 / 右手 / 双手仿真（减面前基线）

此版本包含原始高面数外观，供后续减面效果对比及回退。右手轴心修正和碰撞例外见 `../simulation/shared/sg100/sg100_hands/right/RIGHT_MODEL_NOTES.md`。真实右手手套仍须现场验证，本次不是厂家认证的模型标定。

## 运行

使用项目已有依赖环境（MuJoCo 3.3.0、NumPy、SciPy；离线视频另需 FFmpeg）。

WSL 中进入仓库的 `simulation/shared/sg100` 后运行：

```bash
python -u live_manus_sg100_hands.py
```

菜单选择左手/右手/双手，或指定 `--hand left` / `--hand right` / `--hand both`。可加 `--headless`，录制加 `--record recordings/session_name`。默认隐藏指尖标记。首次运行自动生成三套场景和控制模型，生成文件不需提交。原左手入口 `live_manus_sg100_thumb_ik.py` 继续保留。

Windows 打开 MANUS Core 3.1.1，连接并校准手套，在仓库 `windows` 目录执行：

```powershell
python .\manus311_hands_sender.py --check
$wslIp = (wsl.exe hostname -I).Trim().Split(' ', [System.StringSplitOptions]::RemoveEmptyEntries)[0]
python -u .\manus311_hands_sender.py --target-ip $wslIp --hands both
```

SDK 使用外置安装目录，可追加 `--sdk-root` 指定。SDK 不在仓库中。多 WSL 发行版时改用实际发行版 IP。停止旧 sender 后再运行新 sender。

角度/骨架 UDP 为 5005/5006，网页 http://localhost:8767/ 。每手独立 glove ID、通道、超时、IK 和碰撞保护；一手断流只保持该手。双手各11关节，固定掌座间隔60cm，不包含腕姿态跟踪或共同持物验证。

## 性能

包含此前 SG100_TIMING_FIX_V1。两手各自目标 IK 50Hz，但共享主循环与渲染，实际频率以终端/网页为准。RTX2050 双手 GUI 可能较慢。原始左手外观900642面，右手329142面。本基线未减面。

## 录制与回放

`sg100_state_recorder.py` 保留完整 model.mjb 和状态，旧 `render_sg100_recording.py` 可在同一 MuJoCo 版本离线回放。不将这些会话、日志、SDK 或缓存提交仓库。已有录制会话保有其自身模型快照，后续外观改动不应覆盖它们。

## 回退

本次提交后创建 `sg100-before-left-decimation-*` 标签，并推送远端。后续减面应保留原网格，使用独立资源目录和切换选项，单独提交。Git 仓库与 `sg100_mujoco` 是两个目录：Git 回退不会自动覆盖运行目录。

