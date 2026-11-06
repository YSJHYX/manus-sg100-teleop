> 历史技术说明；其中补丁安装路径和旧启动步骤不再是当前安装流程。当前入口见 [项目 README](../README.md)、[Windows 仿真发送端](../simulation/shared/manus/README.md)、[WSL 仿真端](../simulation/shared/sg100/README.md)。

# SG100 实时处理耗时修复 V1

适用：已有侧摆、防碰撞 V2、银黑外观、小球开关、状态记录功能的本地项目，对应仓库 4135894 之后的运行版本。安装器检查源代码锚点，遇到不同版本拒绝修改，安装前备份四份文件。

## 本次修改

1. sg100_thumb_ik.py：make_target 和 least_squares 的 place 中，将完整 mj_forward 改为 mj_kinematics + mj_comPos。原来每次 IK 评估都在不必要地执行碰撞、约束与动力学；这里仅需要刚体位置、姿态及雅可比。正式 mj_step 保留。
2. sg100_collision_guard.py：先查只依赖 qpos 的拇指/手掌表；只有通过后再执行原 mj_fwdPosition 与接触距离检查。拒绝条件、1mm 间距、采样路径、回退路线和速度限制不变。
3. live_manus_sg100_thumb_ik.py、sg100_ik_diagnostics.py：增加 guard_filter_ms、record_ms、control_updates_total、physics_steps_total、sim_time_s 字段。保留原 CSV 字段。
4. 增加 check_timing_fix.py 对比测试与 report_timing.py 摘要工具。

没有修改 XML、外观、角度映射、IK 目标/正则/初值/迭代次数、50Hz 目标频率、180deg/s 防碰撞限速或 SQLite 录像格式。尚未把 IK 拆成独立线程/进程；先消除已确认的冗余计算并实测剩余瓶颈。没有保证任意硬件达到 50Hz 或复刻任意速度动作。

## 当前使用方式

性能改动已经集成，不需要历史补丁安装器。按[WSL README](../simulation/shared/sg100/README.md)安装依赖、选择左/右/双手、无头录制及回放；配套Windows发送命令见[发送端README](../simulation/shared/manus/README.md)。两端均从各自仓库根目录运行。

旧单手`report_timing.py`用于其对应CSV格式，运行时先进入`simulation/shared/sg100`目录；不要把旧单手抽样指标等同于新双手循环或真机频率。

## 本地验证

MuJoCo 3.3.0、当前银黑模型：
- 80 组随机关节姿态，指尖位置及雅可比与完整 mj_forward 一致，误差阈值 1e-12。
- 36 次包含开合与不可达目标的 IK 对比，新旧解逐次完全一致，nfev 相同；本地中位耗时约 8.3→2.7ms，P95 约 23.1→7.6ms，仅为本机测试结果。
- 120 次新旧碰撞保护输出逐值相同。
- 原防碰撞回归 26400 物理步通过；拇指/手掌回归 10400 步通过。有限测试不构成任意动作无穿模保证。
- 合成 110Hz 左右 UDP、2Hz 周期开合，带 IK、防碰撞、SQLite 记录和正常退出。修改后本地控制约 46.4Hz、物理约 999步/现实秒；此测试只验证链路和处理频率，不声称目标限速下完整追踪 2Hz 大幅动作。

真实设备快速动作效果仍需重录对比。如果控制频率改善但快速大幅开合仍缩短，需要另外评估速度限制、执行器跟踪和采样策略，而非直接关闭碰撞保护。

参考：MuJoCo 官方说明 mj_jac 所需最小阶段为 mj_kinematics 与 mj_comPos：https://mujoco.readthedocs.io/en/stable/APIreference/APIfunctions.html#mj-jac

## 历史回退

旧安装器的备份仅适用于当时的本地补丁目录。仓库用户通过Git版本回退；不要对当前仓库执行未包含的历史安装脚本。停止相关程序后再切换版本。
