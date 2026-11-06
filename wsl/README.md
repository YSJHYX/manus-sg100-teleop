# Linux/WSL 兼容导航

使用 [MuJoCo 总览](../simulation/mujoco/README.md) 的左手/右手/双手入口；共享模型、IK、录制/回放在 `simulation/shared/sg100/`，Windows 配套发送器在 [共享 MANUS 目录](../simulation/shared/manus/README.md)。

`python wsl/run.py sim --hand left/right/both`、`check`、`replay` 继续由薄入口转发到同一 MuJoCo 实现。新文档优先使用各模式 `run.py`，根依赖文件指向共享模型目录。Windows 与 WSL 不共用虚拟环境。
