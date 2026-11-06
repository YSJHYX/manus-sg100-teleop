# MuJoCo 仿真

[项目首页](../../README.md) · [左手](left/README.md) · [右手](right/README.md) · [双手](both/README.md) · [模型/录制/回放细节](../shared/sg100/README.md)

三种模式共用 `simulation/shared/sg100/` 的模型和实现，每个模式目录的 `run.py` 固定手侧，拒绝覆盖 `--hand`。代码支持左手/右手/双手；本次做离线模型/入口/独立端口加载检查，不把合成输入或服务器结果写成三种真实手套验收。

从仓库根目录，在 Linux/WSL Python 环境中执行：

```bash
python -m pip install -r simulation/shared/sg100/requirements.txt
python simulation/mujoco/run.py check
python simulation/mujoco/left/run.py
python simulation/mujoco/right/run.py
python simulation/mujoco/both/run.py
```

每次只运行一种。默认原版外观，左手/双手可选 `--visual lite`。GUI 需要 WSLg/OpenGL；无显示环境可加 `--headless --no-web --seconds 2` 做加载检查，这不是实时手套验收。录制/回放通过公共 `simulation/mujoco/run.py` 的 `sim`/`replay` 子命令，保持原算法与数据格式。

Windows 使用[共享 MANUS 发送器](../shared/manus/README.md)，双方手侧和 UDP 5005/5006 一致；状态页默认 `http://localhost:8767/`。没有对应手套输入显示 WAITING，断流保持最后目标。退出发送器 Ctrl+C、仿真 Ctrl+C/关闭窗口。
