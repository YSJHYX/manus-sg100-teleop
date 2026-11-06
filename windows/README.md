# Windows 兼容导航

新的按用途入口：[仿真发送器](../simulation/shared/manus/README.md) · [真实 SG100 操作](../practical_operation/README.md) · [Isaac 右手](../simulation/isaac/right/README.md)。

`windows/run.py sim ...` 和 `windows/run.py hardware ...` 仅作为旧命令兼容路由；实现集中在 `shared/windows_entry.py`。新文档使用 `python simulation/shared/manus/run.py ...` 或 `python practical_operation/run.py ...`。模型/SDK绑定不在此重复存放，SDK仍由使用者提供。
