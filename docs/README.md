# 技术文档

[返回项目首页](../README.md)

当前安装与启动的唯一入口是 [Windows 仿真发送端](../windows/simulation/README.md)、[Windows 实物控制](../windows/hardware/README.md)、[WSL MuJoCo](../wsl/sg100_mujoco/README.md)。

- [复现完整性与本次验证](REPRODUCIBILITY.md)
- [2026-10-27本地版本同步与减面资源](LOCAL_SNAPSHOT_20261027.md)
- [实物控制算法演进](SG100_right_hardware.md)
- [映射语义与参考算法](SG100_MANUS_mapping_notes.md)
- [根部防碰撞](README_root_fix.md)
- [左右手模型设计](SG100_hands_modes.md)
- [状态记录设计](SG100_state_recording.md)
- [性能修复设计](SG100_timing_fix.md)

最后五份保留历史背景，可能提及作者机器上的补丁路径；新安装无需那些补丁或个人目录。运行以三个入口README为准。
