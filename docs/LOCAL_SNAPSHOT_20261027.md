# 本地版本同步与左手减面资源（2026-10-27）

[项目首页](../README.md) · [WSL仿真](../simulation/shared/sg100/README.md) · [实物右手](../practical_operation/README.md)

## 同步来源与范围

本次以用户清理后、已经现场测试正常的两个上传包为依据：`sg100_wsl_current.tar.gz` 和 `sg100_windows_current.zip`。包SHA256及逐文件核对结果见 [快照清单](local_snapshot_20261027.json)。基线为 `3f75a3760f63ab7b2dd8633299c5533b52301541`。

- WSL既有模型、映射、IK、碰撞表和右手资源与仓库原基线逐字节一致；新的hands脚本仅增加视觉档位选择和录制元信息。
- 新增38个 `sg100_visual_lite/*.obj`、生成时误差/哈希manifest、`sg100_visual_lod.py`、`check_visual_lite.py`；更新 `live_manus_sg100_hands.py`。以上直接来自上传包，没有再次减面。
- Windows仿真发送端、实物Python发送/重定向代码、实际配置及持续运行EXE与仓库匹配。`sg100_continuous/src/sg100_right_ik.cpp` 与仓库持续版源码也完全匹配。
- `sg100_constrained_ik/src/sg100_right_ik.cpp` 仍是旧限时版，不覆盖仓库持续版。旧EXE、补丁安装器、备份、预览图、录制路径指针和旧校准试验脚本不作为当前入口补入。
- 两份包的运行文件有208条匹配记录，对应203个不同仓库路径；同一文件在连续补丁和运行目录中重复时分别记录来源。此清单限定到已匹配文件，**不表示两个目录树所有文件都一样**。
- README、统一启动器、检查工具和发行清单属于仓库维护层；文件布局与用户旧运行目录不同。厂商SDK/DLL仍需外部安装，日志和个人录制不提交。

## 发行清单修复

旧清单错误引用未纳入Git的根目录 `math_validation.json`，全新下载可能无法通过prepare；且重复数学测试会改写计时结果。现将该生成文件从发行校验清单排除，数学测试输出移到 `logs/math_validation.json`，清单刷新工具也忽略旧根目录结果。测试断言、IK代码、C++、EXE和配置均不变。新增回归逐项验证全部发行文件存在且哈希匹配。

## 使用

从仓库根目录启动（Windows发送端按[配套说明](../simulation/shared/manus/README.md)选择相同手侧）：

```bash
# 原版仍为默认；以下任选一个
python simulation/mujoco/run.py sim --hand left --visual lite
python simulation/mujoco/run.py sim --hand both --visual lite
python simulation/mujoco/run.py sim --hand right
# 对比/回退原始视觉，只需换参数
python simulation/mujoco/run.py sim --hand left --visual original
```

减面仅替换左手照片外观网格；右手选择lite时仍返回原始右手场景。原始网格和全部碰撞几何保留。录制时MJB保存实际选用的模型，元信息记录visual_lod；回放不会重新计算IK。

## 验证

MuJoCo 3.3.0、NumPy 2.3.5、SciPy 1.17.0；本次验证环境为Linux工具环境，耗时不是用户笔记本上的性能保证。

- 153项资产字节哈希通过；138个STL/OBJ网格完整（100个原始网格+38个减面网格）。
- 左/右/双手原版、左/双手减面版，共五种场景编译及一次forward通过，关节/执行器数量为11/11/22/11/22。
- 左手和双手分别完成2000步原版/减面版对照；碰撞网格与物理设置一致，qpos/qvel最大差异为0，逐步接触数量一致。对应[左手结果](validation/visual_lite_left_20261027.json)、[双手结果](validation/visual_lite_both_20261027.json)。这是有限姿态回归，不证明任意姿态无穿模。
- 左/右/双手模型及左右UDP数据流隔离回归通过；右手碰撞保护8000物理步通过，有限测试中接触穿透为0。
- 减面左手新入口1秒无窗口录制保存58帧，EGL导出64×64、5fps短视频成功，见[录制/回放结果](validation/lite_record_replay_20261027.json)。测试无手套、状态WAITING，仅验证启动与数据保存链路。
- 12项启动器与发行清单测试通过，覆盖手侧、视觉档位、预览与执行参数、收发端口和缺失资产等。
- 实物IK数学与报告测试通过：80组雅可比，62个合成可达目标，最大模型目标误差1.863mm。实物代码/参数/EXE未修改，未重新触发机械手动作。
- 用户此前30秒实物日志正常到时结束且11关节STOP；该现场结果不能替代无限时长或全部姿态的验证。

|左手比较项|原版|减面版|
|---|---:|---:|
|外观OBJ三角面数|900642|507050|
|整个编译模型三角面数（含其余网格）|1801284|1407692|
|MuJoCo编译模型大小|343.28 MiB|266.88 MiB|
|本次单次加载耗时|12.671 s|10.374 s|

外观三角面减少约43.7%，整个编译模型大小减少约22.3%；实际进程RSS还包含Python、渲染器等开销。以上未测实时窗口FPS，不应直接当作帧率提升比例。

## 同步到自己的Git工作区

在WSL的Git仓库执行 `git pull --ff-only` 会更新 `manus-sg100-teleop`，不会更新旧运行目录 `sg100_mujoco`。Windows原有补丁目录也不会自动变化。以后从Git仓库根目录使用统一入口；本次不覆盖已能工作的旧目录。
