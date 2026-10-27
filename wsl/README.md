# WSL 入口

[返回项目首页](../README.md) · [MuJoCo 完整说明](sg100_mujoco/README.md) · [配套 Windows 发送端](../windows/simulation/README.md)

`sg100_mujoco/` 包含仿真代码、左右手模型、状态录制与离线回放。统一命令在仓库根目录执行：

```bash
python wsl/run.py --help
python wsl/run.py check
python wsl/run.py sim --hand left
python wsl/run.py sim --hand right
python wsl/run.py sim --hand both
# 可选：左手或双手减面视觉，原始模型保留
python wsl/run.py sim --hand left --visual lite
python wsl/run.py sim --hand both --visual lite
```

三个仿真命令按需选一个；共享默认 UDP 5005/5006，不能直接同时启动三个进程。双手使用 `--hand both`。

`--headless` 关闭实时窗口；`--seconds 0` 默认持续运行；Ctrl+C 停止仿真。实物手的控制位于 Windows，不由此目录直接驱动。
