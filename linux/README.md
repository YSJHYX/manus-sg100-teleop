# Linux 本机 MANUS → MuJoCo

这是新增的独立入口，复用 `simulation/mujoco/` 和 `simulation/shared/sg100/`。
原 Windows、WSL、Isaac 和实物入口及映射保持不变。本目录不连接真实 SG100 串口。

## 准备

需要 Linux x86_64/ARM64、Python 3.12、MANUS Linux SDK 3.2、已启用 SDK / Integrated / Linux 的 dongle，及已配对、标定并开机的手套。先按 SDK 的 `install-dependencies.sh` 安装系统依赖/设备规则，然后拔插 dongle。

在仓库根目录创建专用环境，不修改其他 Conda 环境：

```bash
/usr/bin/python3 -m venv linux/.venv
linux/.venv/bin/python -m pip install -r linux/requirements.txt
export MANUS_SDK_ROOT='/path/to/MANUS_Core_3.2.1_SDK_Linux'
bash linux/run.sh --check
```

SDK 根目录必须包含 `Python/manus_sdk` 和（推荐）`C++/SDKClient/ManusSDK/lib/amd64`。SDK 保留在仓库外，不提交第三方二进制、授权或标定数据。

本机可在被忽略的 `linux/.local.json` 中配置：

```json
{"sdk_root": "/absolute/path/to/MANUS_Core_3.2.1_SDK_Linux"}
```

也可每次加 `--sdk-root /path/to/sdk`。`--check` 验证模型资源、MuJoCo 3.3.0、SDK 导入与部分 ABI，不初始化 SDK、不访问 USB。

## 每次运行

先退出 MANUS Dashboard/其他 Integrated 程序，保持 dongle 和手套开机。
发送器直接连接 dongle，沿用 SDK 已保存标定。配置了按手侧的 mcal 文件时，启动前只读导出该侧手套的当前标定并逐字节比对；不一致就停止发送，不自动导入或重新标定。

```bash
# 从仓库根目录，一条命令启动发送端与原 MuJoCo 右手接收端
bash linux/run_right.sh
# 左手或双手（需要相应已连接手套）
bash linux/run_left.sh
bash linux/run_both.sh
```

这三个脚本固定手侧，拒绝额外手侧参数覆盖；仍可传入窗口、端口、ID、检查等参数。

默认只监听/发送到本机 `127.0.0.1`；角度 UDP 5005、骨架 UDP 5006、网页 TCP 8767。
在 MuJoCo 窗口看手指，浏览器 `http://localhost:8767/` 查看状态，`/state` 是 JSON。
出现 `RIGHT LIVE` 且数据计数增加才表示右手输入有效。头部/腕部运动不控制机械臂。

同侧多只手套时指定 `--right-id 你的ID` / `--left-id 你的ID`；两端自动使用相同设置。ID 是十进制 glove ID，不是 dongle ID。

无窗口的有限时长联调：

```bash
bash linux/run.sh --headless --seconds 15
```

Ctrl+C 或关闭 MuJoCo 窗口会停止本次发送与接收进程，释放 dongle 和端口。手套断流时沿用原仿真的 STALE/保持最后目标行为；该行为不用于实物。

## 跟手与频率

默认使用 responsive 运行循环，控制目标 100 Hz、窗口同步目标 60 Hz。控制/物理计算与窗口同步放到独立线程，频率只在内存中覆盖。原 Hand、DirectMapper、模型、关节限位、速度限制和 CollisionGuard 继续复用；右手默认额外启用下节的中指/无名指对指协调，因此这两种动作的最终映射有变化。

    bash linux/run_right.sh
    bash linux/run_left.sh
    bash linux/run_both.sh

可设 --control-hz 100 --render-hz 60；控制目标允许 10～200 Hz，但实际频率取决于 IK、碰撞计算和输入频率。100 Hz 控制不意味着手套产生了 100 个以上的新样本；页面同时报告 angle_input_hz_1s 和 skeleton_input_hz_1s。viewer_sync_hz_1s 是同步调用频率，不是显示器实测 FPS。

原循环仍可完整对照：

    bash linux/run_right.sh --runtime original

original 模式使用原配置中的 50 Hz，control-hz / render-hz 参数只对 responsive 生效。默认模型外观、相机和关节顺序保持原版；新窗口显示物理状态快照，不做动作预测或直接把手套角度写入 qpos。P 键仍切换暂停。

加 --diagnostics 后，状态页包含当前 20 个输入角度、原 DirectMapper 目标和 IK 拟合报告，便于区分输入问题、限幅、IK 不可达和延迟。callback_age_ms 指 SDK Python 回调到采样的时间，不是手部动作到屏幕的端到端延迟。

## 数据来源与原版双通道

Linux Integrated 模式在发送进程内运行 MANUS Core；同原 Windows 发送器一样注册 ErgonomicsStream 和 RawSkeletonStream。仍通过角度 JSON/UDP 5005、MSP1 骨架/UDP 5006 输入原 Streams，不是未经 Core 解算的设备传感器流。新旧封包回归验证了相同输入的 native40 角度值和 MSP1 字节完全一致。

Windows 原版为 Core/SDK 3.1.1，本机为 3.2.1。标定内容一致不能证明不同版本的 Core 解算输出相同；3.2 更新了校准/求解器、拇指语义和补偿行为。发送器启动只读打印 MANUS_SKELETON_SETTINGS，未自动更改这些设置。若要定位静态手型差异，需要同一手势下比较两版 Core 的角度和骨架，而不是只比较 control_hz。

若有可运行原 Windows 发送器的机器，可用原项目发送器直接给新 Linux 接收循环做 A/B：

    bash linux/run_right.sh --sim-only --host 0.0.0.0 --diagnostics

Windows 运行原 simulation/shared/manus/run.py，选择 --hands right，并将 --target-ip 设为 Linux 局域网地址，角度/骨架端口仍为 5005/5006。此时不启动 Linux SDK，不占用 dongle；输入和标定由 Windows Core 负责。此跨机器 Windows 输入路径本次没有现场验收；跨机器解释 callback_age_ms 需要时钟同步。

## 标定来源核验

--right-calibration /path/to/right.mcal 和 --left-calibration /path/to/left.mcal 分别指定两侧的标定文件；也可在被忽略的 .local.json 中配置 right_calibration、left_calibration。

本机 right_calibration 已设为 /home/heymandex2025/桌面/Manus/HarryCali.mcal。已从真实右手套 1805207501 读出标定，确认与该文件 746,766 字节完全一致，SHA-256 为 c99789ee5a7236760dab1dbe246520729e1a5be78a7e8b32e5d781fad6aef35e。

右手启动应先打印 CALIBRATION_VERIFIED（含路径、手侧、glove ID、文件/读回哈希、device_write=false），之后才发送数据。比较不符、文件缺失或无法确定唯一手套均报错退出。没有为某侧指定文件时打印 CALIBRATION_SOURCE，明确表示只使用该侧 SDK 已保存设置。

HarryCali 本次仅与右手做过比对，不能据此认定适用于左手。左手/双手模式需要正确的左手标定；需要核验左手具体文件时提供 --left-calibration，不把右手文件复用于左手。

## 版本与映射

3.2.1 安装包的 Python 目录和 C++ 目录包含不同的原生库。本入口优先加载 C++ SDK 的当前架构库，并打印库目录和运行时版本。包内 Integrated 的远程版本查询可能返回成功但输出为空，此时使用 Landscape 的 3.2 版本字段；若返回明确的不兼容结果则拒绝启动。CFFI 扩展来自官方 Python SDK，不沿用 Windows ctypes DLL 加载。

native40 角度顺序和 MSP1 骨架协议保持兼容原接收端；数据携带真实运行时版本，不把 3.2 输入标记成 3.1.1。原 MSP1 解码器自身仍使用旧版本标签，该标签不能用于判断 SDK 来源。

基础角度映射和原碰撞保护保持不变。默认 coordinated 模式额外改变右手中指/无名指对指时的关节目标，详见下节。选择 --pinch-mode original 可保留原拇指 IK 与逐指映射，仅使用新的频率/显示调度。MANUS 3.2 的拇指语义/求解器有更新，开始时应检查张手、逐指弯曲及拇指对指效果。模型 little 链对应人类无名指。代码支持左手/双手不等于这些模式已完成真实手套验收。

## 中指与无名指对指协调

用户实测食指对指正常，但中指和无名指需要明显压掌才能闭合。记录显示自然对指时原识别权重已经为 1；原 IK 固定目标手指、只优化拇指，六个代表姿态的拟合误差约 28～54 毫米，部分拇指解还被原碰撞保护拦截。因此单独提高 control_hz 不能解决这个几何问题。

responsive 默认 --pinch-mode coordinated：仅右手的中指或无名指、且原 pinch_weight >= 0.25 时，联合优化拇指三关节及目标手指两个弯曲关节。目标仍由原 make_target 的骨架、距离和混合权重构造；目标手指会额外弯曲以进入拇指可达区域。每个辅助关节相对原逐指映射最多修正 55° × pinch_weight，这是实质性的重定向变化，不保证人体关节角一一对应。食指、普通动作和左手调用原 IK；双手模式只对右手启用此协调。

拇指可行域保守取自原掌部碰撞表；新增指面距离惩罚，候选终点必须通过原 guard.clear，否则退回原 IK。所有输出仍经过原 Hand.update 的速度限制及 guard.filter 路径/碰撞检查，不提高关节速度或放宽碰撞阈值。它仅用于 MuJoCo，没有实物执行入口，也不写手套标定或补偿设置。

    bash linux/run_right.sh --pinch-mode coordinated --diagnostics
    bash linux/run_right.sh --pinch-mode original --diagnostics

第二条保留 responsive 的 100 Hz 调度并关闭协调，便于同条件比较；--runtime original 则连调度也切回原循环。--control-hz 只是目标，某些姿态计算超过 10 毫秒时达不到 100 Hz，应查看实际 control_hz_1s。

诊断报告的 coordination 包含是否应用、辅助关节修正、终点碰撞检查、预测指尖距离和求解耗时；actual_tip_distances_mm 使用实际仿真状态计算。模型的指尖参考点距离不等于表面间隙。

六个录制姿态的离线 150 步回放，最终参考指尖距离约 7.2～9.3 毫米，终点通过原碰撞检查、回放无拦截；这是有限样本验证，现场自然对指效果需另外验收。

## 排障与分开运行

- `MANUS_ERROR` / 无数据：确认已退出其他 Integrated 程序、设备规则、授权、手套电量、手侧和 ID。默认 20 秒没有所选手侧的角度/骨架配对输入会报错退出。
- `Port ... occupied`：关闭旧仿真实例，或统一使用 `--angle-port`、`--skeleton-port`、`--web-port`。
- GUI 显示问题：在本机桌面终端运行，先用 `--headless` 验证数据。原生 Linux 不需要 WSLg。
- 自定义标定目录：`--settings-dir /absolute/directory` 只用于 Integrated；确认里面包含匹配运行时版本的有效设置。默认不重定向用户现有设置。
- `--connection local` 只适用于实际提供本机 SDK 服务的 Core。包内 Linux Dashboard 的 Integrated 会话通常不发布该服务，应退出 Dashboard 后用默认 Integrated。

分开终端调试时，在两个终端使用相同手侧、端口和 ID：

```bash
bash linux/run.sh --sim-only
bash linux/run.sh --sender-only
```

回归检查：

```bash
linux/.venv/bin/python -m unittest discover -s linux/tests
linux/.venv/bin/python -m unittest discover -s tests -p test_entrypoints.py
```

这里只新增 Linux 仿真代码，没有增加 Linux 实物执行入口。
