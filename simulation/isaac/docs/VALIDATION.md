# EVA12 MANUS → SG100 Isaac 验证记录

本记录保留此前条件/结果；本次重组检查见 [重组报告](../../../docs/REORGANIZATION.md)。目录文字已按新布局更新，旧输出路径仅用于追溯，不意味着本轮重做真实设备验收。

日期：2026-11-05（Asia/Shanghai）。本次验收状态：**真实Windows右手实时闭环已实测通过：手指重复显示已修复，用户确认网页约22 FPS，张手、握拳、三指对指以及停止发送器后恢复均正常。** 左手/双手真实设备、官方WebRTC客户端及断开整条公网SSH后的专项验收尚未完成。本文中合成输入、离屏图像和本机解码均不代替真实闭环。60 秒网页 FPS 中位数为 21.6，通常约 22；仅为该机器和网络的测试结果。退出端口、子进程、GPU、信号量释放检查通过。

本文来自旧独立工程，代码已迁入原仓库的 `isaac/`，共享模型/算法改用原仓库的 `simulation/shared/sg100/`，发送器改用 `windows/`。下文旧 `src/`、`scripts/`、`tests/` 和 `outputs/` 路径指来源工程现场，不能原样作为整合后的启动命令；新命令见 [Isaac README](../README.md)。本文为历史验证记录，出现的 EVA 绝对路径、PID 和运行目录只描述当时现场，不是通用安装路径或服务持续运行保证。原始 `outputs/` 日志、JSON/JSONL、图像、CSV 和录像不随 Git 分发；下文保留来源文件名用于现场追溯，clone 后请按 [README](../README.md)、[环境准备](ENVIRONMENT.md) 和 [Windows 说明](../WINDOWS.md) 使用新输出目录复测。

## 盘点与路径选择

先进行了只读现场盘点，再复现已有入口，最后开发。未先创建目录、克隆、下载模型或重装环境。

|检查项|现场结果|
|---|---|
|用户/主机|zhuweiwen，eva12-zhuweiwen；UID1446|
|项目盘|`/share/zhuweiwen-local`，本地 `/dev/sdb` XFS；盘点时约2.1 TiB可用|
|根盘|ZFS，99 GB配额，盘点时约95 GB可用|
|GPU|4×RTX3090 24GB，盘点时全部0 MiB、无GPU进程；未停止他人进程|
|驱动|宿主机535.179；内核模块与已有项目用户态图形库版本一致|
|网络|容器10.1.12.25/16；已有SSH跳板路径；未更改网络/防火墙|
|目标目录|已有试运行源码ZIP、解包源码、IK venv、`.graphics`、FK/URDF和历史CSV/日志；没有Git仓库|
|可复用工程|RBench-Isaac环境和图形修复，IsaacLab-rbench源码；SG100旧试运行包|
|外部项目修改|RBench-Isaac原有docs修改、IsaacLab setup.py修改均保留；没有向其环境安装依赖|
|AGENTS.md|项目祖先路径与目标工程无适用文件；参考仓库树也没有AGENTS.md；其他RBench输出worktree里的说明不适用于本项目|

已阅读本机两份参考资料。GPU PDF中的535.129.03是历史记录，当前实际是535.179。EVA_RBENCH_SETUP记录的2026-10-15渲染成功不能直接推断当前WebRTC成功。报告不复制参考资料中的认证信息。

可复用内容：既有独立环境、左手STL/URDF、匹配图形库、旧控制器和FK检查。需复测内容：当前Isaac运行、RGB、跟踪、编码与串流。确实缺失内容：当前左右手算法/保护、小部分资产、SSH协议桥、实时浏览器预览和真实客户端验收。

最短路线：精确补齐当前仿真源代码和缺失资产；原算法在独立MuJoCo计算进程运行，Isaac承担PhysX和RTX；Windows原发送器→UDP转TCP→SSH；图像经最新帧队列、独立JPEG服务、SSH→浏览器。不为删除MuJoCo依赖重写算法。

## 源码与资产来源

- 旧试运行包记录来源提交：`79f6ee5942b8dda61132edb1bede2dd41cb08959`。保存在`src/sg100-isaac-trial/`；本项目初始保护提交`2ff498e`，作者标注Codex。
- 现算法基准：[manus-sg100-teleop](https://github.com/ZhuWeiwen315/manus-sg100-teleop)，固定提交`4873f8d9206bced855563f659873883cab8a5fa0`。实际追踪了`windows/run.py`→`simulation/manus311_hands_sender.py`与`simulation/mujoco/run.py`→`live_manus_sg100_hands.py`→`sg100_hands_core.py`/`ThumbIK`/目标保护。
- `scripts/upstream_manifest.json`记录75个必需文件的Git blob SHA、大小和来源。21个文件、45,084,462字节可按哈希复用；54个缺失文件合计16,748,992字节，下载后全部验证大小与哈希。初次HTTP2流取消的一项按固定SHA重试成功，没有覆盖用户文件。
- 左右手模型取自上述提交；保留STL、MJCF、原URDF、映射、IK配置、掌部采样保护表。未重新下载左手STL；未下载可选照片分件OBJ、减面视觉包、实物EXE或SDK。
- 新代码在`live/`、`scripts/`和`config/`。初始实现提交`471d5df`；真实联调后的视觉隔离、持续帧流和进程回收修复提交`2ce20df`。`git log --oneline`可查看完整记录。上述开发验收阶段未 push、未创建 PR；文档收尾阶段的仓库检查见本文末节。

## 实际环境

|组件|Isaac进程|独立IK进程|
|---|---|---|
|Python|3.11.17|3.11.17|
|Isaac Sim|5.1.0.0|无|
|IsaacLab|0.54.2（环境自带，本入口不依赖Lab）|无|
|PyTorch|2.7.0+cu128|无|
|NumPy|1.26.0|2.4.6|
|SciPy|1.15.3|1.17.1|
|MuJoCo|无|3.3.0|
|Pillow|11.3.0|无|

系统Ubuntu22.04.3、Linux5.15.0-177-generic。环境快照：`outputs/environment_isaac.json`、`outputs/environment_ik.json`。IK的`pip check`通过；Isaac环境当前有IsaacLab要求starlette0.49.1、实际0.45.3的既有冲突，未修改它，也没有调用其HTTP栈。预览使用标准库HTTPServer与Pillow。

为读取参考PDF，确认本机没有PDF读取器后，仅将pypdf6.1.3安装到`cache/doc-tools/`；没有更改任一运行环境。无其他依赖安装、驱动升级、内核或共享CUDA变更。

主验证使用GPU0；WebRTC独立探测使用空闲GPU1。`multi_gpu=False`控制渲染，但Isaac启动的CUDA设备枚举/P2P检查可能在其他卡创建少量上下文，实测约260 MiB/卡；不应把它误写成其他卡完全没有显存占用。

## 分项验证结果

|能力|实际证据|结论|
|---|---|---|
|CUDA|GPU0执行torch.arange求和，结果523776.0|通过，不据此推断图形成功|
|旧Isaac入口|原launch脚本，demo、no-stream、8秒；三姿态FK误差约0.00006 mm|通过；日志`outputs/sg100_isaac_20261105_101950.log`|
|当前左右手URDF|各20随机姿态，11链节变换对比；质量、惯量主轴转换检查|通过；最大变换误差约2.24e-11；`outputs/cpu_tests_v2.log`|
|Isaac当前左右手FK|每手14姿态×4指尖，包含11逐关节小姿态|左0.000059 mm、右0.000071 mm；阈值0.2 mm|
|PhysX驱动|双手22段逐关节试验，0.12 rad、每关节2秒，总23秒|所有段方向与目标一致；最大跟踪误差0.361°；`outputs/joint_sweep/analysis.json`|
|连续驱动轨迹|双手正弦演示，实测49.97秒CSV|误差P95约1.196°、最大1.521°；无逐帧强写状态|
|RTX RGB|640×480图像、肉眼检查双手可见|通过；`outputs/demo_preview/first_rgb.png`|
|实时编码/发送|独立JPEG进程+HTTP实际解码，包含慢客户端|通过服务器侧验证，见下表；不替代Windows显示|
|NVENC|复用已有FFmpeg，GPU0编码640×480@25，1秒/25帧，约291KiB H.264|通过；`outputs/nvenc_probe.log`与`.h264`|
|官方WebRTC服务|5.1 streaming experience，GPU1；日志Streaming server started，实际监听TCP49100和附属HTTP8011|服务启动通过；无真实客户端媒体协商，不宣称UDP媒体或远程画面通过|
|真实右手闭环|Windows MANUS+浏览器实际操作，模型修复后持续实例约402秒|用户确认动作、约22FPS显示与停止发送/重启恢复正常；左右双手设备和官方客户端另列未验证|

官方依据：[Isaac5.1串流文档](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/manual_livestream_clients.html)规定TCP49100和UDP47998、NVENC；[5.1下载页](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/download.html)列Windows客户端1.1.5。[5.1要求表](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/requirements.html)列测试驱动580.65.06，本机535.179的成功仅覆盖实际执行过的功能。

实际WebRTC端口记录：`outputs/webrtc_ports/ports.txt`。未连接客户端时未观测到UDP47998监听，不能据此推断协商后的媒体会失败。公网仅有SSH跳板已知可用，Windows到10.1.12.25的直接UDP路由、防火墙和NAT条件未获证明；没有为此开放共享网络。默认采用已有SSH可承载的TCP实时预览。它不提供完整Isaac GUI交互功能。

独立系统`vulkaninfo`仍返回ERROR_INCOMPATIBLE_DRIVER；相同图形库下Isaac自带Vulkan实际识别RTX3090并产生RGB，两条结果分别记录，不能互相替代。NGX/OptiX降噪警告仍存在，但RGB有效。发现文件监听额度警告后从已安装库核实参数名，使用`/app/extensions/fsWatcherEnabled=false`，后续日志不再出现该警告；未修改共享inotify限制。

## 实测性能与断流

下表全为**合成/服务器本机**结果。

|项目|双手驱动演示|UDP→TCP→worker→PhysX→实时HTTP合成链路|
|---|---|---|
|持续输入|内部正弦，约50秒|28秒外部native40/MSP1，包含2秒暂停、2秒错配|
|本机实时解码|20.03秒，502张不同帧，25.06 FPS|27.01秒，586张不同帧，21.70 FPS|
|帧龄中位数/最大|3.20/25.39 ms|3.94/18.61 ms|
|输入接收频率|不适用|worker有效LIVE窗口中位约85.93 Hz/手/路，包含最新样本合并|
|目标更新频率|由演示逻辑推进|原Hand.update实际中位约46.90 Hz/手，未将配置50Hz当实测|
|IK耗时中位/P95|不适用|左1.30/2.19 ms，右2.24/7.11 ms|
|目标保护耗时中位/P95|不适用|左0.93/13.25 ms，右0.49/2.51 ms|
|物理推进|约120 Hz，RTF接近1|约120 Hz；启动/并发探测造成累计约0.342秒时间裁剪，随后无持续增长|
|跟踪角误差P95/最大|约1.196°/1.521°|左0.793°/6.252°，右0.693°/5.233°，含断流恢复瞬态|
|JPEG编码|约1～2 ms/帧（独立进程实测）|最终预览状态记录编码约1.14 ms，HTTP发送约0.018 ms（本机，非公网）|
|积压|最新帧，慢HTTP客户端同时存在|输入无旧动作回放；实时解码帧龄未持续增长；RGB队列没有持续积压|

帧龄从EVA提交RGB到编码队列时开始计时，未覆盖传感器/渲染的全部时延。HTTP发送耗时不等于客户端显示或WAN时延。没有比较Windows/Linux monotonic，没有虚报跨机器单向延迟。真实动作到屏幕延迟应后续通过同一录像同时拍手和屏幕估计，受相机帧率等限制。

原始证据：`outputs/demo_preview_probe.json`、`outputs/live_acceptance/preview_probe.json`、`outputs/demo_preview/analysis.json`、`outputs/synthetic_analysis_snapshot.json`、各运行`joints.csv`/`worker.csv`/日志。分析命令：`python3 scripts/analyze_run.py outputs/运行目录`。

CPU网络测试实际覆盖：分片TCP长度边界、过大消息、旧租约重放、过期样本、双手LIVE、两路错配UNSYNCED、断流STALE目标不变、恢复、TCP连接重建、发送机时间回拨10秒后新会话、非法数据不杀死worker。4项测试通过，约12.07秒；旧包原3项测试也通过。

合成全链路10～12秒停止数据后进入STALE；20～22秒两路错配进入UNSYNCED；输入恢复进入LIVE；28秒后合成源退出，STALE保持。源进程、临时本机TCP桥、解码探测均正常退出，然后才通知用户启动真实Windows发送器。

## 执行命令与复现文件

```bash
# 盘点后复现原最小入口
bash src/sg100-isaac-trial/eva/launch_isaac.sh --gpu 0 --demo --no-stream --seconds 8 --reference generated/fk_reference.json

# 当前源文件与CPU检查
python3 scripts/import_upstream.py
.retarget-venv/bin/python tests/test_live.py

# 驱动、图像、实时预览验证
bash scripts/run.sh --gpu 0 --hand both --demo --seconds 50 --output outputs/demo_preview
bash scripts/run.sh --gpu 0 --hand both --joint-sweep --seconds 23 --output outputs/joint_sweep
# 以上目录已存在，不可原样重用；复现时换一个新的输出目录名。

# 历史联调命令：未加 --demo；复现时须改用新的输出目录
bash scripts/run.sh --gpu 0 --hand both --output outputs/live_acceptance
```

合成验证在最后一条实例READY后，临时启动`live/transport.py --angle-port 45005 --skeleton-port 45006 --seconds 31`及`live/synthetic.py --angle-port 45005 --skeleton-port 45006 --seconds 28 --faults`；与Windows的5005/5006监听不冲突，现均已退出。SDK从未在EVA运行。

NVENC命令使用已有`lerobot-mujoco-imitation/bin/ffmpeg`，设置项目图形库后执行`-f lavfi -i testsrc2=size=640x480:rate=25 -t 1 -c:v h264_nvenc -gpu 0 -f h264`。Isaac环境自带imageio-ffmpeg二进制没有NVENC编码器，首次该二进制探测不支持`-gpu`；随后核实已有其他FFmpeg并实际编码，没有安装新的编码器。

限时演示、逐关节、WebRTC探测均正常退出，端口与其GPU进程释放，预览共享信号量归零。当时曾保留持续实例给用户联调；`outputs/live_acceptance/supervisor.pid`只记录那次启动器 PID，不证明现在仍在运行。退出时仅回收对应实例及其子进程。

## 真实 Windows 联调记录（2026-11-05）

用户确认现在可以操作Windows，SSH别名`eva12-zhuweiwen`可用。客户端小包约24KB，PowerShell命令见[WINDOWS.md](../WINDOWS.md)。

首次SSH命令使用`ExitOnForwardFailure=yes`，用户报告`remote port forwarding failed for listen port 10090`。现场确认EVA10090已有监听；这是用户既有SSH配置的反向转发冲突，与本次5500/8080不同。已给出`ExitOnForwardFailure=no`及`Invoke-RestMethod http://127.0.0.1:8080/status`路由验证，不停止原10090服务。5500/8080自身的冲突仍需单独处理。

随后EVA已观测到新的5500 TCP连接和新会话心跳，证明Windows数据桥经隧道到达接收端。此时角度/骨架仍为0、WAITING，浏览器显示统计仍为空；这些连接证据不足以宣称手套数据或本地画面通过。

之后真实右手进入 LIVE；用户明确确认已看到Isaac实时画面、动作基本正常。修复前实际输入观察256.01秒、12,136次IK更新，配对时间差最大32.94 ms；worker接收的有效输入中位约8.99 Hz、目标更新中位47.49 Hz。这些是经过最新数据合并的实际频率，未把Windows发送设定频率当实际到达频率。证据`outputs/live_acceptance/real_before_fix_analysis.json`。

真实联调暴露出两项合成验证没有发现的问题，已修复：

1. 用户看到一只手像有8个手指。检查USD实例代理后发现每个链节同时引用了左右两份网格；两个URDF直接导入同一stage复用了全局`/visuals`模板。FK正确不能证明视觉网格正确。改为每手独立USD文件再引用；新增每手12份视觉网格、每链节恰好一份检查。`outputs/isolated_assets/`实测左右手各12份，base网格顶点数分别342126和247950，14姿态FK误差仍为左0.000059、右0.000071 mm。用户刷新后确认手指数量正常。
2. 原网页逐帧请求图像后再请求状态，公网每次都要等待往返；Windows实测只有约1～5 FPS，尽管EVA约25 FPS。改成持续multipart JPEG流，有限发送缓冲、写超时、最新帧绘制，状态独立轮询。真实Windows回传约24 FPS，用户反馈约22 FPS。`tests/test_preview.py`实际验证持续帧流16张、慢客户端、重连以及子编码进程等待父进程完成Ctrl+C清理。

切换时已退出旧实例，观察到5500/8080/5010释放、GPU0降至约1 MiB。未停止后来出现在其他GPU上的任务。旧实例的编码子进程同时收到进程组SIGINT时出现信号量清理警告；新编码进程忽略SIGINT，由父进程通过事件退出，定向测试通过；完整退出复测见下文。

完整退出复测又发现Kit改变了Python的SIGINT处理，主仿真退出后忽略SIGINT的编码子进程可能遗留。已在SimulationApp初始化后显式恢复Python信号处理，并让启动器在父进程退出后仍回收整个自有进程组。实际复测`outputs/shutdown_verified_v2/exit_check.json`：完成状态STOPPED、残留端口0、命名信号量0、无Traceback、无信号量泄漏警告；`gpu_after_exit.csv`记录GPU释放情况。最初失败的退出检查和修复前日志仍保留，未抹去失败证据。

修复后持续实例位于`outputs/live_fixed/`，同一条Windows隧道/桥接器重新连接，真实右手再次LIVE；不再向旧实例发送数据。页面需Ctrl+F5加载新的持续帧流脚本。`outputs/live_fixed/real_60s.json`及相应JSONL用于记录真实窗口的浏览器绘制频率和状态。

最终用户反馈：修复后模型正常，页面约22 FPS；张手、握拳、拇指对食指/中指/无名指及停止发送器约2秒后恢复均正常，未报告持续增大的延迟。`outputs/live_fixed/operator_feedback.json`保存这份验收结果。当前仅佩戴右手，左手WAITING符合预期。

修复后实例记录约402.32秒CSV，右手真实LIVE时间约5分钟；实际目标更新约47 Hz。跟踪角误差P95约2.70°、最大约10.04°（含快速动作和恢复瞬态），IK中位7.37 ms、P95约9.44 ms；物理推进中位119.85 Hz、渲染中位24.66 FPS。完整数据在`outputs/live_fixed/analysis.json`，不得把目标更新频率当成新手套样本频率。

真实浏览器60.18秒采样包含31份页面回报：绘制FPS中位21.55，最低15.92、最高24.53。其间出现短暂TCP超时、STALE后自动恢复LIVE；这不是全程无中断的公网链路，已保留在日志。未发现持续累积的输入或画面队列，没有据此虚报跨机单向延迟。

用户确认Windows仅通过公网SSH跳板连接。当前官方软件的问题是未具备其UDP媒体网络路径，不是宣称服务器/GPU不能用官方软件。未新增专用UDP中继、VPN或共享网络规则；当前已验收的是SSH内TCP浏览器链路。

尚未完成：左手/双手真实设备联调；Windows断开整条SSH隧道后重建的专项手工测试；官方WebRTC软件与UDP媒体；可靠时钟同步或同步录像的动作到屏幕时延测量。服务器重启后数据桥自动重连已观测，CPU层的TCP重连、发送机时钟回拨恢复也已测试。

验收收尾时曾使用最新代码启动 `outputs/live_ready/` 持续实例，GPU0、双手显示模式，实际设备为右手。当时保留该实例供继续操作，不是遗留子进程。这个路径不代表永久服务；后续停止前须核对 PID 仍属于该次启动器，不要直接使用历史 PID。通用启动/停止方法见 README。

## 已知限制

- 固定掌座，只驱动手指；Isaac无重力/无接触，是映射检查场景，不是完整抓取环境。保留原MuJoCo碰撞目标保护，但不是Isaac完整避碰保证。
- 视觉采用STL统一银色材质；没有可选分件银黑OBJ纹理。形状、尺寸和运动学来源未变。
- 当前535.179的降噪与部分扩展警告未消除；已有环境依赖冲突未动。官方WebRTC远程UDP媒体和Windows客户端未验收。
- 启动会完成GPU检测、网格导入、FK检查；首次可能更慢。运行计时不包含启动耗时。
- 长期运行CSV和日志持续增长，全部在本地项目盘；应定期归档自有运行目录，脚本不自动删除用户文件。

## 独立工程文档收尾与 Git 检查（整合前历史）

以下记录对应来源提交 `1472cd3abf45e14d8fdf97795bd6fed96926d99a` 的独立工程阶段，不是整合仓库的当前 remote/发布状态。新布局、普通推送和回归结果见 [整合记录](INTEGRATION.md)。当时只更新中文使用说明和必要的可复现性修正，不重启完整仿真，也不重做真实手套验收。正式启动器、IK 和 Isaac 进程在检查期间保留运行。此前退出验证针对独立限时实例，不表示本次停止了正式实例。

- 仓库：分支 `feat/isaac-eva-teleop`，检查前 HEAD 为 `537c0b7`，工作区干净；项目及祖先目录无适用 AGENTS.md。此目录为独立初始化的仓库，根提交 `2ff498e`，不是上游 clone/worktree，未配置任何 remote。上游关系是 75 文件的固定提交源码快照。
- 发布限制：用户仅授权在 origin 确实指向 `ZhuWeiwen315/manus-sg100-teleop` 时普通推送。因没有 origin，本次未添加/更换 remote，无法执行 fetch、远端分支关系比较、push 或远端 SHA 核对；本地提交不等于已发布。未创建 PR、未合并 main、未 reset 或强推。
- 文档：补齐右手验收范围、21.6 FPS 实测边界、HTTP multipart JPEG 协议、MuJoCo 仍参与的计算、端口/顺序/ID、环境和模型来源；统一右手示例，分离 EVA 现场路径，保留上游实物和 MuJoCo 入口。历史 `outputs/` 引用明确不随 checkout 分发。
- 可复现性：75 个上游文件的长度及 Git blob SHA 全部匹配；已跟踪文件无缺失、无软链接。运行所需 STL/MJCF/URDF/NPZ 和算法已跟踪；外部 Python、SDK、图形库、忽略目录和可再生文件在 [环境说明](ENVIRONMENT.md) 中逐项列出。
- 必要修正：`scripts/package_windows.py` 自动创建缺失的 `outputs/`；在不含该目录的临时源码树中、从树外执行打包成功，ZIP 校验通过，8 个条目的路径和字节均与源文件一致，未夹带 SDK/DLL、环境、模型或日志。临时文件随后清理。新增独立 IK 的实测版本清单，不更改既有运行环境。
- 静态检查：本次维护的 README、WINDOWS、ENVIRONMENT、VALIDATION 全部相对 Markdown 链接存在；shell 启动脚本语法、修改的 Python 语法及五个入口 `--help` 检查通过。启动器参数和传给 Isaac 的渲染参数分别核对；`--help` 未启动 SimulationApp。本轮没有在 Windows 重跑 DLL/真实设备测试。
- 提交内容审查：无厂商 SDK/DLL/EXE、密钥、令牌、个人骨架记录、虚拟环境、缓存、大型日志、测试录像；已跟踪文本的常见凭据模式扫描无匹配。现有 Git 历史最大 blob 为 8,153,484 字节（约 7.78 MiB），无超过 50 MiB 的 blob；无 LFS 规则或指针，本次不增模型二进制。符合已核对的 [GitHub 普通文件大小限制](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)（超过 50 MiB 警告，超过 100 MiB 阻止）。
