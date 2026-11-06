> 历史技术说明；其中补丁安装路径和旧启动步骤不再是当前安装流程。当前入口见 [项目 README](../README.md)、[Windows 仿真发送端](../simulation/shared/manus/README.md)、[WSL 仿真端](../simulation/shared/sg100/README.md)。

# SG100 左手 MANUS→MuJoCo 映射与规范差异说明

日期：2026-10-23。范围：MANUS Core SDK 3.1.1、左手手套 2838203984、SG100 左手 MuJoCo 检查场景。本说明基于用户上传的仓库快照（初始提交 79f6ee5）及本次侧摆补丁，不代表远端仓库或用户电脑上的文件已经更新。

## 1. 结论和适用边界

当前采用混合重定向：拇指使用 MANUS Raw Skeleton 的位置数据，通过我们实现的 SG100 三关节 IK 求解；其他手指使用 MANUS Ergonomics 角度映射。本次把原先固定 0° 的食指和无名指侧摆接入。没有新增张开/闭合标定、零点偏置或姿态记忆；MANUS Core 自身所需的手套校准仍属于上游设备流程。

这不是直接使用 MANUS 官方 SG100 重定向器，也不是复刻其内部手部解算器。SG100 IK、坐标转换、近距离目标混合和控制约束均来自本项目代码。

模型有四条手指链。代码名 `little` 在本项目由人的无名指 Ring 驱动，并非人的小指 Pinky。人的小指通道 16–19 未用于控制，中指 spread 通道 8 也未使用。

此场景关闭重力和接触求解，用于姿态检查；不能据此认定已经验证真实接触、抓取稳定性或实体电机协议。

## 2. 数据与单位

Windows：`windows/manus311_position_sender.py` 和 `windows/manus311_bridge_base.py`。MuJoCo：下文路径相对 `simulation/shared/sg100/`。

角度流走 UDP 5005，数据保留 MANUS native Ergonomics 顺序；左手前 20 项，每根手指四项，依次 Thumb、Index、Middle、Ring、Pinky。当前桥接程序的四项名称为 MCPSpread、MCPStretch、PIPStretch、DIPStretch；不要把不同 SDK 版本中的 CMC/MCP 名称直接替换。角度单位是度，Python 浮点格式和打印两位小数不是传感器精度声明。

骨架流走 UDP 5006。MSP1 是本项目自定义的紧凑传输格式，不是 MANUS 官方网络协议；保留骨架节点位置和流序号/时间戳等，位置单位米。Raw Skeleton 是 MANUS 已解算的人手骨架，不能称为完全未处理的传感器原始读数。我们使用节点位置计算指尖目标，当前 SG100 IK 不以骨架四元数作为优化目标。

配置、显示和 CSV 中标注 deg 的量为度；MuJoCo `qpos`、位置执行器 `ctrl` 和 IK 变量为弧度，转换为 `rad = deg × π/180`。模型和执行器限位取交集后裁剪。`ctrl` 是目标角度，`qpos` 是物理积分后的实际角度。

## 3. 当前完整映射

下表通道索引从 0 开始。C[i] 为 MANUS 角度，映射结果单位为度，随后转换弧度并裁剪。阈值判断使用未放大的输入，严格大于才触发。

| SG100 关节 | 当前输入或求解 | 本次变化 |
|---|---|---|
| thumb_j1 | 位置 IK；角度初始候选为 4×C[0] | 无 |
| thumb_j2 | 位置 IK；角度初始候选为 −C[1] | 无 |
| thumb_j3 | 位置 IK；角度初始候选为 (C[2]+C[3])/2 | 无 |
| index_j1 | −C[4]，1 倍、无偏置 | 从固定 0° 改为食指侧摆 |
| index_j2 | C[5]；C[5]>25° 时 ×1.5 | 无 |
| index_j3 | (C[6]+C[7])/2 | 无 |
| middle_j1 | C[9]；C[9]>30° 时 ×1.5 | 无 |
| middle_j2 | (C[10]+C[11])/2 | 无 |
| little_j1 | −C[12]，1 倍、无偏置；来源为 Ring MCPSpread | 从固定 0° 改为无名指侧摆 |
| little_j2 | C[13]；C[13]>30° 时 ×1.5 | 无 |
| little_j3 | (C[14]+C[15])/2 | 无 |

拇指三项角度候选不是最终控制值。`live_manus_sg100_thumb_ik.py` 用 IK 结果替换拇指三关节目标，并限制拇指速度 240°/s。纯角度程序 `live_manus_sg100_direct.py` 才直接使用这些候选值。历史的 j1/j2 条件放大补丁已经不在当前实现中。

本次配置 `manus_sg100_direct_map.json` 中 index_j1 和 little_j1 均设 channels=[4]/[12]、weights=[1]、sign=-1、gain=1。两个入口共用该配置，直接角度程序也会启用侧摆。使用同份配置的 EVA worker 以后也会继承此变化；本次未部署到 EVA。

## 4. 与 sg100_joint_semantics.yaml 的差异

核对的是用户提供的 7511 字节 YAML，其内容包含 AVP canonical 映射、pinch_coordination 和 power_grasp_thumb_lock。该文件不是当前 MANUS 程序实际加载的配置。下表为弧度范围；方向解释必须连同 joint axis 和父级坐标变换比较。

| 关节 | YAML range | 当前 MuJoCo range | 差异 |
|---|---|---|---|
| thumb_j1 | [0,2.182] | [0,2.182] | 硬范围相同；没有使用 YAML 的 teleop_range=[0,1.5708] 和 gamma=1.5 |
| thumb_j2 | [−2.6005405855,−0.5235987756] | [−2.62,0] | 当前允许到 0；没有 YAML 的 −30° 端点限制和 teleop_range=[−2,−0.5236] |
| thumb_j3 | [−1.048,1.57] | [−1.05,1.57] | 下限相差 0.002 rad，约 0.115° |
| index_j1 | [0,1.57] | [−1.57,0] | 数值符号相反；当前负方向为食指向外展开 |
| index_j2 | [0,2.18] | [0,2.18] | 范围相同；当前另有 MANUS 阈值放大 |
| index_j3 | [−1.05,1.57] | [−1.05,1.57] | 范围相同，输入为两个人手远端角度均值 |
| middle_j1 | [−2.18,0] | [0,2.18] | 数值符号相反；当前正值弯曲，另有阈值放大 |
| middle_j2 | [−1.05,1.57] | [−1.05,1.57] | 范围相同，输入为两个人手远端角度均值 |
| little_j1 | [−3.14,0] | [0,3.14] | 数值符号相反；当前正方向向外，来源为人的 Ring |
| little_j2 | [0,2.18] | [0,2.18] | 范围相同；当前另有 MANUS 阈值放大 |
| little_j3 | [−1.05,1.57] | [−1.05,1.57] | 范围相同，输入为两个人手远端角度均值 |

YAML 的 index_j1 含“机械锁定”旧注释，但有效 range 是非零区间，不能凭该注释判定当前模型没有侧摆自由度。

YAML 的 pinch gate 使用 canonical thumb opposition/abduction 以及非拇指 flexion 的几何均值，含 thumb_j1 锚点、thumb_j2=−30° pinch 分支；power_grasp_thumb_lock 还会按抓握上下文给 thumb_j1 加最多 40°偏置。这些逻辑没有进入当前 MANUS 程序。我们用的是骨架几何距离驱动的目标混合和拇指 IK；没有导入 YAML 的抓握锁定偏置。

这些差异意味着当前 MuJoCo qpos 不能未经转换就交给使用 YAML canonical 语义的下游模块。应定义明确的中间表示和轴向转换；本次不改原规范或模型轴。

## 5. 与 joint_angle_map_v3.0.json 的差异

原 JSON 有 R/L 各 11 个 a、b、min_angle、max_angle 条目，没有关节名或其消费者实现。以下按 YAML joint_order 与模型关节顺序逐项对照；若硬件 SDK 顺序不同，应以该 SDK 为准。无法仅凭此 JSON 确定先限幅还是先应用 a/b，因此以下不把它推断为完整的 MANUS→SG100 算法。

| 顺序/关节 | v3 L: a,b | v3 min,max（度） | 当前模型范围（度，约） |
|---|---|---|---|
| 1 thumb_j1 | −1,0 | 0,125 | 0,125.018 |
| 2 thumb_j2 | −1,0 | −150,0 | −150.115,0 |
| 3 thumb_j3 | +1,0 | −60,90 | −60.161,89.954 |
| 4 index_j1 | +1,0 | −90,0 | −89.954,0 |
| 5 index_j2 | −1,0 | 0,125 | 0,124.904 |
| 6 index_j3 | +1,0 | −60,90 | −60.161,89.954 |
| 7 middle_j1 | −1,0 | 0,125 | 0,124.904 |
| 8 middle_j2 | +1,0 | −60,90 | −60.161,89.954 |
| 9 little_j1 | +1,0 | 0,180 | 0,179.909 |
| 10 little_j2 | −1,0 | 0,125 | 0,124.904 |
| 11 little_j3 | +1,0 | −60,90 | −60.161,89.954 |

模型范围与 v3 总体接近，小数差异来自模型使用约略弧度值；并非逐项精确一致。特别是 YAML 另行限制了 thumb_j2，不能把 YAML 与 v3 的范围当作同一约束。

当前代码不读取该 JSON、不应用 L 的 a/b，也不使用 R 表。v3 的 a=-1 不等于 MANUS 通道必须取反：其输入域与 MuJoCo joint 坐标未在该文件中定义。当前直接按 MANUS 通道和模型轴建映射，拇指由 IK 求解，包含多通道平均、阈值放大、限幅和速度限制，不能归结为 v3 的每关节单一仿射变换。不能把 MuJoCo 输出直接当作硬件命令发送。

## 6. 拇指效果改善的实际方法

实现位置：`sg100_thumb_ik.py` 的 human_geometry、ThumbIK.make_target、ThumbIK.solve；参数位于 `sg100_thumb_ik.json`。

1. 从 MANUS Raw Skeleton 获取手腕、中指 MCP、食指/无名指 MCP 及四根手指的指尖位置。每帧建立掌坐标系，抵消手整体平移旋转。
2. 按机器人/人手拇指长度比缩放，把人手拇指指尖转换为 SG100 的自由运动目标。
3. 计算人手拇指到食指、中指、无名指指尖的距离，选择最近的一根。距离从 45 mm 到 12 mm 时，用 smoothstep 连续提高 pinch 目标权重；近处使用 6 mm 间隙参数和稳定化方向表达。该参数不是硬接触约束，距离趋近 0 时相对向量也趋近 0。
4. pinch 目标参考机器人对应手指在当前角度命令下的 FK 指尖位置；因此本次新增侧摆会自然进入拇指目标计算，无需另写手势分支。
5. 同时求解 q=(thumb_j1,thumb_j2,thumb_j3)，最小化指尖位置误差和相对上一帧的角度变化。残差为 [1000×(FK_tip(q)−target), λ×(q−prior)]，λ=1 mm/rad，带关节边界；使用 MuJoCo 解析雅可比和 SciPy least_squares。最多三个初值，每次最多 32 次函数评估；不是全局最优保证。

所以“吸附感”有明确来源：近距离会主动把自由位置目标混合到机器人另一根手指附近。这属于目标层的 pinch 辅助，不是创建 weld、固定两个指尖或施加物理吸力。最接近手指切换时仍可能出现目标变化；当前没有声称所有切换都连续或已经消除全部吸附观感。

控制器约以 50 Hz 求解，骨架/角度均须新鲜且时间差≤0.10 s；超时阈值 0.5 s，不满足则保持已有目标。此同步门控也涵盖新接入的两路侧摆。

## 7. 参考方案与链接

### MANUS 官方数据接口：确实使用

- [MANUS SDK 3.1.0 Client example](https://docs.manus-meta.com/3.1.0/Plugins/SDK/SDK%20Client/)：与当前 3.1.1 邻近版本的官方接口说明，含 Ergonomics 回调、Raw Skeleton 回调、节点层级与坐标系初始化。3.1.1 实际 ABI 和枚举以用户安装的头文件及桥接程序为准。
- [MANUS Skeleton 3.1.0](https://docs.manus-meta.com/3.1.0/Software/Skeletons/)：官方 skeleton/retargeting 概念。我们读取 Raw Skeleton，在自己的 MuJoCo 模型上求解；未通过 CoreSdk_AddSkeletonSetup 将 SG100 骨架交给 Core 官方 retargeter。

### MANUS 手套驱动机器人手的公开思路：相关参考

- [LEAP / Bidex_Manus_Teleop](https://github.com/leap-hand/Bidex_Manus_Teleop)：公开展示 MANUS skeleton/ergonomics 到机器人手，并提供 IK 运行入口。它是 LEAP/Bidex 项目，不是 MANUS 官方 SG100 算法；当前 SG100 代码没有导入该仓库或使用其求解器。本次核验能支持“指尖几何+机器人 IK”这一思路关联，不能据此证明历史实现直接移植自该仓库。

### 本项目实际调用的数学工具

- [SciPy least_squares](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.least_squares.html)：有界非线性最小二乘求解。

准确表述可写为：**使用 MANUS Ergonomics 与 Raw Skeleton 数据，结合掌坐标归一化、指尖目标重定向和 SG100 拇指三关节有界 IK，实现混合手部遥操作；近距离加入连续 pinch 目标辅助。**

## 8. 本次验证与尚待确认

- MuJoCo 3.3.0：500 组随机输入验证，新增侧摆始终在限位内，其余 9 关节映射与旧配置逐值相同。
- 输入 C[4]=+20°、C[12]=−20°时，目标分别 −20°、+20°；反向输入各截为 0°，大输入截到对应机械端点。
- FK：单独施加 index_j1=−20°，其指尖 X 移动 −44.073 mm；little_j1=+20°，其指尖 X 移动 +43.778 mm。两者在当前模型中向各自外侧展开。
- 动态积分 2000 步，两个关节均跟踪到 ±20°，误差小于 0.1°。
- 未连接用户手套做实测；通道正负与实际展开动作是否一致仍需现场确认。当前配置优先对应历史观测中食指 spread 正、无名指 spread 负的展开方向。若确实反向，只改对应 sign；不建议通过 abs 丢弃方向。
- 当前限位为单侧：index_j1≤0、little_j1≥0，无法在 0°两侧双向侧摆。原始绝对角度非零时可能出现自然姿态偏摆；本次按用户要求没有设零点抵消。
- 没有声称改善了实际帧率、网络延迟或所有手势接触精度；需要用户实机验收。

## 9. 安装、回退与运行

先停止 WSL MuJoCo 程序。补丁只替换 `simulation/shared/sg100/manus_sg100_direct_map.json`，不改 XML、Python 算法、Windows SDK 或 EVA 进程。安装前另行备份用户本地配置，避免覆盖其快照之后的调整。ZIP 中的 before_side_sway 只是本次所用快照旧配置，用户本地备份才是优先回退依据。

在 WSL 运行：

```bash
conda activate lerobot-mujoco
cd simulation/shared/sg100
python live_manus_sg100_thumb_ik.py
```

Windows 数据发送程序保持原来的 compact 方式，目标填当前 WSL IP。网页默认 http://localhost:8767/ 。依次测试展开/并拢食指、展开/并拢无名指、再做拇指触指，核对方向和其他手指是否符合预期。

