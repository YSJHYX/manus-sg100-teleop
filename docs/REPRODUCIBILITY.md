# 下载与复现审计（2026-10-27）

**最新：左右手/减面资产保持完整；真机当前版本已更新为J2−65°、100Hz目标调度、100°/s限速及关闭吸附。当前证据见[版本说明](SG100_CURRENT_RELEASE.md)。以下基线检查是此前目录/资产整理的历史结果，不代表本次EXE未变化。**

[项目首页](../README.md) · [仿真发送端](../simulation/shared/manus/README.md) · [实物端](../practical_operation/README.md) · [WSL仿真端](../simulation/shared/sg100/README.md)

## 资产是否齐全

审查基于远程 `09bcbdb4b63813dbbbaa561210c1842c303307d2` 的完整 Git 文件树。目录整理复用原 Git blob，不改模型、控制参数或可执行文件内容。

- 原始基线有100个STL/OBJ网格；本次补齐38个减面OBJ，共138个：左手及右手的碰撞/视觉资源均包含。
- 5 个源运行 XML 的 102 个不同文件引用，在仓库中全部可解析，没有发现缺失模型引用。
- 原有114项加38个减面网格及其manifest，共153项资源纳入 `simulation/shared/sg100/assets_manifest.json`，包含原始大小和 Git blob SHA-1。`python simulation/mujoco/run.py check` 检查实际下载字节及 Python 依赖。
- 三个场景和两个控制模型由 `sg100_hands_models.py` 在本机生成；生成文件不需要提交。
- 原始 URDF 是模型来源参考；实时运行使用提交的 XML。CAD/STEP 源工程不是当前启动所需文件。
- GitHub同时保存原始外观与上传的减面版。默认 `--visual original`；左/双手可选 `--visual lite`，生成XML仍在运行时生成。

## 外部依赖

|环节|必需内容|核对方法|
|---|---|---|
|Windows仿真发送|Windows x64 Python；MANUS Core + SDK 3.1.1；已配对手套|`python simulation/shared/manus/run.py --sdk-root "实际路径" --check` 检查DLL/ABI，随后实际发送确认回调|
|WSL仿真|Python环境及MuJoCo 3.3.0、NumPy、SciPy；GUI需要WSLg/OpenGL|`python simulation/mujoco/run.py check --compile`；手套在线时观察LIVE|
|实物发送|MANUS上述组件；hardware/requirements.txt依赖|`python practical_operation/run.py sender --sdk-root "MANUS路径" --check`|
|实物接收|SG100 SDK的 `lib/win-mingw32/libsg100_sdk.dll`、v3 RIGHT角度映射文件；串口驱动、手体供电|`hardware prepare --sdk-root "SG100路径"` 检查已审核DLL哈希；控制器执行时核对映射|
|离线回放|本人的model.mjb/states.sqlite3/metadata.json；录制时MuJoCo版本；FFmpeg；OpenGL后端|`python simulation/mujoco/run.py replay ...`|

SG100 DLL的已审核SHA256：`b8964e77a84c8b4539ee4cb2c31ee4779b35c15f0a689857aa084a8aeb14f265`。厂商SDK不随仓库分发；不能把其他版本DLL仅改名字作为替代。COM编号、WSL IP、手套ID、SDK路径由复现者按设备填写。

## 本次实际验证

- 10项无设备入口回归通过：三种手侧路由、收发端口对应、实物默认预览、持续时长、显式执行参数、相对路径与空格路径、子程序失败码传播、dry-run不启动子进程、缺失/修改资源不能误判通过。
- 所有Python文件语法解析通过；README本地链接检查通过。
- 重定位后的实物IK数学及报告测试通过：80组雅可比、62个合成可达目标、报告匹配/FK等；没有更改实物C++或重编译EXE。
- 用与远程Git blob一致的右手资源，经新WSL入口在MuJoCo 3.3.0实际完成右手无窗口启动；1秒录制保存57帧；EGL下导出64×64、5fps短MP4。该测试是WAITING状态启动与记录/回放检查，没有接入手套，不是运动精度验证。
- 本次数学/右手运行环境：NumPy 2.3.5、SciPy 1.17.0；它们落在requirements声明区间内。

本次没有重新进行左手/双手完整高面数编译，也没有Windows实机SDK、GUI或真实串口回归。左右手资产完整性通过远程文件树/引用检查确认；右手模型加载另有上述实际证据。可在目标WSL运行 `check --compile` 和 `check --regression` 完成现场验证，不能把静态资产齐全等同于任何设备都能实时流畅运行。

## 是否需要额外上传

运行**当前仓库版本**不需要重复上传左右手建模或本机减面资源；需要安装外部依赖。将来变更模型时再更新对应资产。SDK按厂商许可单独提供；原始采集数据、设备日志、备份、虚拟环境都不需要上传到代码仓库。

`.gitattributes` 保留文件原始字节，避免Windows自动CRLF转换破坏配置指纹及资产/发行清单。源码及文档编辑后，维护者需审查改动再更新hardware/checksums.json；用户不要通过重建清单来掩盖不明文件变化。
