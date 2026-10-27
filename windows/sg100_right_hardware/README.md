# MANUS → SG100 右手实物控制

当前入口：`manus_constrained_sender.py` + `bin/sg100_right_continuous.exe`。右手套1805207501，UDP127.0.0.1:5019，机械手COM3，1000000bps。此目录独立于仓库现有MuJoCo/WSL运行代码。

## 当前算法

MANUS解剖手掌坐标系及指尖距离生成拇指目标，三关节有界IK求解；其余手指固定角度映射。应用不做逐次自然张手或闭合端点校准。J2的[-150,-40]范围直接进入IK；接收端不再对IK解减40。J1范围[0,125]。启动仍先绝对零位命令保持2秒，再只让J2按最多15°/秒到-40，随后整手跟随。

默认不限总运行时长，`--seconds 0`同义；正数1～600仍可用于定时试验。按Q/Esc请求停止并等待STOP CONFIRMED。通信失效等异常仍会停止，不能把关闭进程等同于电机已停止。

|关节|跟随角度范围(度)|命令速率上限(度/秒)|
|---|---|---|
|J1|0～125|30|
|J2|-150～-40|45（基准阶段15）|
|J3|-30～60|45|
|J4|-15～0|30|
|J5/J7/J10|0～90|60|
|J6/J8/J11|0～60|60|
|J9|0～15|30|

kp=10、ki=kd=0、output=0.5；每关节|iq|>=1A触发软件停止。保留250ms数据/反馈超时、模式检查及SDK反馈角度包络。1A是当前实验设置，不代表厂商额定堵转电流。统一J2<=-40约束不等于完整碰撞模型；PIP/DIP及侧摆仍有限幅，未宣称所有对指动作可达。

## Windows启动

在PowerShell进入本README所在目录。需要已有MANUS Core3.1.1 SDK及SG100 SDK，本仓库不分发厂商DLL、SDK头文件或密钥。

```powershell
python -m pip install -r .\requirements.txt
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\prepare.ps1
python .\test_constrained.py
```

prepare.ps1校验发行文件，然后从默认`$env:USERPROFILE\Desktop\SG100_SDK_Publish`复制已核对DLL。也可传`-SdkRoot '你的SDK目录'`。不打开串口、不发送控制。

PowerShell A：打开MANUS Core并确认右手套在线，然后：

```powershell
python -u .\manus_constrained_sender.py --sdk-root 'D:\Learning\Manus_sg100\MANUS_Core_3.1.1_SDK' --config .\right_hand_constrained.json --port 5019
```

PowerShell B：同样进入本目录。上位机释放COM3，实物接近此前伸直启动姿态，然后：

```powershell
.\bin\sg100_right_continuous.exe --sdk-root "$env:USERPROFILE\Desktop\SG100_SDK_Publish" --config .\right_hand_constrained.json --port COM3 --udp-port 5019 --seconds 0 --near-neutral --execute
```

等J2 BASELINE COMMAND READY后动作；这表示基准命令到位，不是实物跟踪误差为零。去掉--execute为纯预览，不打开串口；预览从已完成J2=-40基准状态开始。新收发协议SGRIGHTCON4不能与旧V3混用。两端须使用相同配置。

## 日志与数据采集

```powershell
python .\report_constrained.py
```

正常停止接收器和发送器后运行报告。日志保留原始MANUS输入、时间戳、目标、实际发送角度、mode7反馈及电流。报告匹配相同session及packet_seq，核对配置指纹和模型哈希，并区分：

- IK解对应的目标模型误差。
- 平滑/限速后实际命令的模型FK误差。
- 模型指尖标记距离（非表面间隙）。

它们不是实物视觉测量。mode0反馈不能直接解释为关节角或用作目标。原始日志、录制、SDK与本地备份由.gitignore排除，采集日志不应混入代码提交。

## 验证与构建

- `python test_constrained.py`：80组雅可比、62组可达目标、边界与不可达目标、刚体变换不变性。
- `python test_report.py`：日志匹配、阶段过滤、模型哈希、精确FK误差与反馈trace排除。
- `validation/constrained_sdk_22_cases.json`：基础约束版真实Linux SDK+伪串口/UDP的22项测试。
- `validation/continuous_sdk_4_cases.json`：持续版默认超过60秒后手动停止、显式0手动停止、断流停止、正数定时结束四项定向回归。
- 用户反馈约束IK版效果良好；持续版完成交叉编译与模拟测试，尚无用户实机反馈。合成目标误差不代表实物精度。

Linux构建/集成测试（从本目录运行，使用厂商SDK）：

```bash
sg100_sdk_root=/path/to/SG100_SDK_Publish
g++ -std=c++14 -O2 -pthread -I "$sg100_sdk_root/include" src/sg100_right_ik.cpp -L "$sg100_sdk_root/lib/linux-x86_64" -lsg100_sdk -Wl,-rpath,"$sg100_sdk_root/lib/linux-x86_64" -o bin/sg100_right_all_linux
SG100_TEST_SDK_ROOT="$sg100_sdk_root" python3 src/test_integration.py
# 完整基础回归（显式设置11秒）：
SG100_TEST_SDK_ROOT="$sg100_sdk_root" python3 src/test_integration_full.py
```

Windows EXE由MinGW-w64交叉编译，源码完整：

```bash
x86_64-w64-mingw32-g++-posix -std=c++14 -O2 -static -static-libgcc -static-libstdc++ -pthread -I "$sg100_sdk_root/include" src/sg100_right_ik.cpp "$sg100_sdk_root/lib/win-mingw32/libsg100_sdk.dll.a" -lws2_32 -o bin/sg100_right_continuous.exe
x86_64-w64-mingw32-strip bin/sg100_right_continuous.exe
python refresh_checksums.py
```

refresh_checksums.py仅为从审阅源码自行构建后更新清单，不应拿它绕过来源不明的文件变化。旧sg100_constrained_ik、sg100_manus_fixed_v3运行目录不受仓库整理影响，可作为本机回退。
