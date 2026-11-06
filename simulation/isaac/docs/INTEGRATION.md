# Isaac 整合来源与新布局验证

本记录保留此前条件/结果；本次重组检查见 [重组报告](../../../docs/REORGANIZATION.md)。目录文字已按新布局更新，旧输出路径仅用于追溯，不意味着本轮重做真实设备验收。

日期：2026-11-05（Asia/Shanghai）。[返回 Isaac 说明](../README.md) · [真实右手历史验收](VALIDATION.md)。

## Git 历史与来源

- 目标仓库：`ZhuWeiwen315/manus-sg100-teleop`，默认分支 `main`。先检查本机仓库，未找到其 clone，因此单独 clone 原仓库并 fetch；未创建 GitHub 仓库、未更改可见性或默认分支。
- 基点：`4873f8d9206bced855563f659873883cab8a5fa0`，fetch 后的 `origin/main`。远端当时没有 `feat/isaac-eva-teleop`。独立 worktree 建立该分支，以原仓库历史为父，不使用 unrelated-histories、强推或合并 main。
- 功能来源：EVA 已验证的独立工程 `/share/zhuweiwen-local/projects/sg100-isaac-live`，来源 HEAD **`1472cd3abf45e14d8fdf97795bd6fed96926d99a`**。这是迁入来源，不是远端可获取的上游 commit；整合提交有新的 SHA。
- 来源工程的算法/模型快照原本就取自同一基点，因此改为直接引用原仓库公共文件。保留原源码、注释、归属和现有文档，不推送独立工程的整段历史，不复制模型、旧试运行包或运行环境。原仓库没有根级 LICENSE，本次未擅自新增许可证或重新许可已有源码；厂商 SDK 仍不分发。

|来源独立工程|整合位置/处理|
|---|---|
|`live/`|`simulation/isaac/live/`；模型和 MSP1 解码路径指向仓库公共目录|
|`config/`|`simulation/isaac/config/`，保留测试驱动设置及独立 IK 依赖清单|
|启动、打包和诊断 `scripts/`|`simulation/isaac/scripts/`；修正包内路径，外部 Isaac Python 显式配置|
|`tests/`|`simulation/isaac/tests/`；支持全新目录，修正断流测试的接收时序|
|README、WINDOWS、环境/验证说明|`isaac/` 及 `isaac/docs/`，根 README/文档导航新增入口|
|`src/manus-sg100-teleop/`、旧试运行包|不迁入；直接复用根 `windows/` 和 `simulation/shared/sg100/`|
|`.graphics`、venv、缓存、生成文件、日志/录像|不迁入 Git；外部环境准备和 EVA 复用方式见 [环境说明](ENVIRONMENT.md)|

根目录只增补 `.gitignore`、README 和文档导航；不改原 `windows/`、`wsl/` 或根 `tests/` 的内容。运行生成的 MuJoCo `control_*.xml` 本来已被忽略。代码从自身路径定位公共资产；不依赖来源工程的源码软链接。

## 新布局实际回归

下列检查在独立整合 worktree 内执行，环境复用来源工程已有解释器和匹配驱动库。使用新生成/输出目录及独立端口；不把旧目录通过视为新布局已通过。

|检查|本轮结果|
|---|---|
|原项目入口/完整性回归|`python3 tests/test_entrypoints.py`，13 项通过，包含 MuJoCo/实物路由、原资产和实物发布指纹检查|
|Isaac CPU 模型/网络|`"$SG100_IK_PYTHON" simulation/isaac/tests/test_live.py`，4 项通过，13.70 秒；左右各 20 随机姿态，变换误差均约 2.24e-11，质量/惯量通过；长度边界、租约过期/重放、双手 LIVE、UNSYNCED、STALE 保持、恢复、TCP 重连和发送时钟回拨均覆盖|
|独立 JPEG/HTTP|`"$SG100_ISAAC_PYTHON" simulation/isaac/tests/test_preview.py`，1 项通过；解码 16 帧、慢客户端、重连、子进程等待父清理|
|Windows 小包|生成 8 条目 ZIP，逐条字节与源文件匹配；解压到含空格临时目录，树外启动桥接器完成解码导入/独立 UDP 监听/限时重连，原 Windows 发送器 dry-run 路由正确；无 SDK/环境/模型/日志|
|Isaac GPU 启动/渲染|空闲 GPU1、5 个独立端口，`--hand both --demo --seconds 5`；启动、FK、PhysX、RGB/JPEG 和正常退出通过。CSV 观测 4.987 秒，392 行，编码 125 帧；首张 RGB 640×480，已查看，双手各四指|
|网格/FK|每手 12 链节，每链节一份视觉；14 姿态×4 指尖，左最大 0.000059 mm、右 0.000071 mm，均小于 0.2 mm|
|GPU 验证退出|完成 PASS、启动器返回 0；自有 worker/Isaac 无残留，五个端口可重新绑定，GPU1 回到验证前 261 MiB 基线；无 Traceback/信号量泄漏警告，无验证期间新建的 `sem.mp-*` 遗留。共享机器原有信号量及 Carbonite 共享对象保留，不宣称全系统信号量为零|
|静态与提交检查|54 个维护文档相对链接、14 段 bash 语法、5 个入口 help、8 组命令参数和全部新增 Python 语法通过；74 个复用公共文件与原快照 Git blob 完全匹配。无新增软链接/二进制模型/SDK/凭据/采集数据；上游历史最大 blob 8,153,484 字节，无超过 50 MiB 文件，现有属性无 LFS 规则，本次不改资产管理方式|

GPU 运行日志、首帧和完整 CSV 在该 worktree 的 `simulation/isaac/outputs/integration_gpu_smoke/`，原始数据被忽略，不随 Git 分发；上述表格保留紧凑结果，其他机器请生成自己的新目录。新布局 GPU 测试是合成输入，**本轮未重做 Windows 真实设备验收**，不重新声称远端显示性能。21.6 FPS 来自来源工程的 60 秒真实 Windows 记录，详见历史验证。

首次 CPU 回归有一项 STALE 断言失败：旧测试暂停读取命令 UDP 0.7 秒，缓冲区可能填满过期包，单次 poll 返回先前缓存的 UNSYNCED。改为持续读取、在 1.5 秒内等待 STALE，再持续断言目标保持，贴近 Isaac 实际接收行为；同样保留恢复/重连断言，完整 4 项复跑通过。未改变生产控制逻辑。GPU 的已有 NGX/OptiX 警告仍存在，未升级共享驱动。

复跑命令（从仓库根目录，先按环境说明配置三个 `SG100_*` 变量）：

```bash
python3 tests/test_entrypoints.py
"$SG100_IK_PYTHON" simulation/isaac/tests/test_live.py
"$SG100_ISAAC_PYTHON" simulation/isaac/tests/test_preview.py
python3 simulation/isaac/scripts/package_windows.py
bash -n simulation/isaac/scripts/run.sh simulation/isaac/scripts/eva_env.sh
git diff --check
```

GPU 验证需要空闲卡、新输出目录，以及不同于其他实例的 `--bridge-port`、`--angle-port`、`--skeleton-port`、`--command-port`、`--preview-port`；不能直接并行运行默认参数。验证脚本仅回收自己的进程组。

## 正式实例与发布边界

整合期间原工程 HEAD 保持 `1472cd3`、工作区干净，原 IK/Isaac PID 保留，未移动或改写其依赖文件，未重启/切换其 5500/8080 服务。开始检查时旧 supervisor 已不在，原 worker/Isaac 仍由 PID1 托管并持续产帧、等待真实输入；这一既有状态未在本轮修复，以免中断。应将“未打断、画面仍输出”与“启动器监督完整”区分，勿根据历史 `supervisor.pid` 发送信号。

真实左手/双手、官方 WebRTC 客户端、整条公网 SSH 断开再恢复的专项手工验收，以及精确动作到屏幕延迟，仍未验收。本次只普通推送原仓库开发分支，不创建 PR、不合并 main。发布后由远端分支 SHA 与本地 HEAD 一致性检查确认，不将本地 commit 当成推送成功。
