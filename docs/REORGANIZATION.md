# 2026-11-06 目录重组、兼容与验证

[项目首页](../README.md) · [MuJoCo](../simulation/mujoco/README.md) · [Isaac 右手](../simulation/isaac/right/README.md) · [实物操作](../practical_operation/README.md)

## 基线与历史

目标仓库保持 `ZhuWeiwen315/manus-sg100-teleop`。检查适用目录无 AGENTS.md，原仓库工作区干净、无已有 PR；fetch 后 main 仍为 `4873f8d9206bced855563f659873883cab8a5fa0`，没有额外 main 更新需要整合。远端 `feat/isaac-eva-teleop` 包含 `b32cf05835818f917a6f2794dbbc982b120f8e17`；从该分支在独立 worktree 创建 `feat/reorganize-teleop-layout`，承接原 Isaac 实现，而非重建无共同祖先历史。

该 Isaac 实现来源于旧独立工程 `1472cd3abf45e14d8fdf97795bd6fed96926d99a`，来源关系、此前真实右手验收及合成测试继续保留于 [整合记录](../simulation/isaac/docs/INTEGRATION.md)和[历史验证](../simulation/isaac/docs/VALIDATION.md)。本次 PR 目标 main，因此包含此前尚未合入的 Isaac 功能与此次重组；不直接推送或合并 main。

## 实际迁移与共享边界

|旧路径|新归属|
|---|---|
|`wsl/sg100_mujoco/`|`simulation/shared/sg100/`：唯一模型、映射/IK、保护、MuJoCo实现、录制/回放|
|`windows/simulation/`|`simulation/shared/manus/`：唯一 MANUS SDK 绑定、native40/MSP1 发送器/协议|
|`isaac/` 实现|`simulation/isaac/`：Isaac 专用运行、配置、测试与文档|
|`windows/hardware/`|`practical_operation/`：真实右手控制、既有配置/源码/EXE/测试|
|`windows/run.py` 实现|`shared/windows_entry.py`：两用途公用路由，新旧 CLI 均调用它|
|`wsl/run.py` 实现|`simulation/mujoco/run.py`：MuJoCo 后端和录制/回放路由|

使用 `git mv` 迁移，模型/保护表/视觉网格不复制、不重下载；153 项模型清单仍相对同一模型根目录解析，路径和 Git blob 哈希全部匹配。原硬件 EXE 字节保持一致（SHA256 `88eb86c21d311aad80f3c6e01de69bfd4f5476f5797a8e19d5f93506662ba82e`），没有新编译 SDK 或硬件二进制；原 J2 策略、限速和反馈/STOP 逻辑未改变。

实物目录原有四份 MANUS 绑定/发送器/骨架协议与仿真版本逐字节相同，现改为薄适配，实际代码只在共享 MANUS 目录维护；MuJoCo 原有的同份骨架解码器也改为共享引用。`practical_operation/checksums.json` 同步更新已知的迁移/说明/适配器变化，加入共享绑定与公用路由的相对路径校验，不删除 SDK DLL 的原精确哈希要求。校验清单不用于掩盖未知二进制变化。

MuJoCo 三个模式目录各有说明和 `run.py`，统一调用 `simulation/shared/mode_entry.py`，固定 left/right/both 并拒绝 `--hand` 覆盖。Isaac `right/run.sh` 固定 right；`left/`、`both/` 各自只有 `.gitkeep`，不提供未验收的真实流程。

## 可用模式与验收范围

|用途|代码/入口|真实设备结论|
|---|---|---|
|MuJoCo left/right/both|各自入口、模型加载和通道回归通过|本轮不做真实 MANUS 联调，当前记录不提供三模式完整真实验收结论|
|Isaac right|独立流程；本轮新入口限时 GPU/FK/RGB/JPEG/退出通过|沿用 2026-11-05 的真实右手验收，不冒称本轮重做|
|Isaac left/both|底层代码与此前合成/FK/驱动验证保留|真实手套未验收，目录只保留占位|
|真实 SG100 右手|已有实物操作流程和四组离线测试保留|不将仿真结果等同于实物；真实 Windows/手体全部姿态仍未验收|

## 本轮重组检查

检查在独立 worktree 和临时 checkout/解压目录进行，使用独立端口，不占用正式实例默认端口。

- **入口与兼容：**`python3 tests/test_entrypoints.py`，16 项通过。覆盖原 13 项路由/发行清单检查，以及含空格的无关当前目录启动、三个固定 MuJoCo 手侧/禁止覆盖、新旧 Windows 两用途计划一致、Isaac 未验收目录无操作流程。
- **MuJoCo 资产：**独立环境运行 `simulation/mujoco/run.py check --compile`，153 项通过；left/right/both 原版和 left/both 减面共五场景编译通过，分别为 11/11/22/11/22 自由度。
- **MuJoCo 实际模式：**三种新入口分别从树外目录、独立 UDP 端口运行 `--headless --no-web --seconds .3`，实际加载对应模型并退出，端口可重新绑定；无手套输入，不能据此宣称真实 LIVE。
- **共享模型/通道/保护：**`check_sg100_hands.py` 通过，覆盖三模型、左右解剖坐标、native40 切片、ID隔离、独立 STALE/歧义选择、右手 8000 物理步与目标保护；153 次保护阻止更新，最大接触穿透 0 mm。保留有限采样条件，不声称任意姿态避碰。
- **Isaac CPU：**迁移后 `simulation/isaac/tests/test_live.py` 4 项通过（14.23 秒），双手各 20 随机姿态、质量/惯量、TCP 长度边界、旧/过期租约、LIVE/UNSYNCED/STALE 保持、恢复、重连与发送时钟回拨均覆盖。最大变换误差约 2.24e-11。
- **JPEG/HTTP：**`test_preview.py` 1 项通过，解码 16 帧、慢客户端、重连、编码子进程等待父清理。
- **Isaac 右手 GPU：**从树外目录调用新 `right/run.sh`，空闲 GPU1、五个独立端口、合成 demo 配置 4 秒。实际 READY 明确为 right，CSV 只有右手、覆盖 3.991 秒；12 链节各一份视觉、14 姿态 FK 最大 0.000070 mm；RGB 640×480，JPEG 编码 100 帧。完成 PASS、返回 0，五端口释放，无新 `sem.mp-*` 遗留，无 Traceback/信号量泄漏警告，GPU1 回到 261 MiB 验证前基线。已有 NGX/OptiX 警告保留，未升级驱动。
- **实物离线：**`practical_operation/run.py test` 的原 IK 数学、J2 边界、无吸附、报告四组均通过；不加载厂商 SDK、不连接串口、不代表本轮真实 SG100 验收。
- **Windows 包：**11 条目 ZIP 校验及逐字节比对通过；解压到含空格临时目录后，从树外启动桥接器，MSP1 导入、独立 UDP 监听、限时重连及新旧发送器 dry-run 均通过。包保留仓库相对布局，不含模型、SDK、DLL、环境或运行数据。
- **全新源码快照：**将暂存的完整 Git 文件导出到临时目录，不带忽略目录；运行入口回归、资产清单、客户端打包与包内路径检查。临时源码和生成物在检查后清理。
- **静态：**维护的 README 链接、bash 代码块/脚本语法、迁移 Python 语法、参数与源/目标路径核对通过；不提交缓存、个人采集、密钥、SDK 或运行输出。

原始本轮日志位于该 worktree 的 `simulation/isaac/outputs/layout_validation/` 和 `layout_right_smoke/`，被 Git 忽略。表内保留紧凑检查结果，不随仓库附带原始数据。其他机器使用新输出目录和自己的解释器/驱动配置。

## 此前真实右手结果（与本轮回归分开）

2026-11-05，Windows MANUS 真实右手驱动 EVA 中虚拟 SG100，用户确认张手、握拳、拇指对食指/中指/无名指，以及停止发送器约 2 秒后的 STALE→LIVE 恢复正常；重复手指已修复，退出资源释放已验证。640×480、公网 SSH 链路、60 秒网页绘制中位数 21.5506 FPS（写作 21.6），用户通常观察约 22 FPS；不保证所有机器/网络性能，也不是本次重新测得的数据。

控制仍为 native40/MSP1 UDP → 长度前缀 JSON/TCP → SSH → 独立 MuJoCo IK/保护 → 本机 UDP 命名目标 → Isaac。图像仍为 SSH 内 HTTP multipart JPEG；官方 WebRTC 客户端、真实左手/双手、整条公网 SSH 断开重建专项手工验收和精确动作到屏幕单向延迟均未完成。

## 兼容入口与运行实例

- `windows/run.py sim ...` / `hardware ...` 转到同一公用路由。
- `wsl/run.py sim/check/replay ...` 转到新 MuJoCo 后端，旧依赖文件是单行 include。
- `isaac/scripts/run.sh`、`eva_env.sh`、原 Python 调度/打包/分析/诊断、桥接器及测试路径为薄兼容入口；新的缓存、生成物和输出在 `simulation/isaac/`。
- `windows/simulation/manus311_hands_sender.py` 保留旧直接发送命令；模型目录等内部实现路径不再复制一份，调用方应使用新文档。

本次未移动、更改或重启 `/share/zhuweiwen-local/projects/sg100-isaac-live/` 及其环境/图形库，原 HEAD 保持 `1472cd3`、工作区干净；原 IK/Isaac/网页端口仍持续运行并等待输入。旧 supervisor 在开始检查时已不在，本轮保持原状，不通过历史 PID 发信号。新功能 PR 不自动切换正式服务。
