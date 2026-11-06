# Windows：MANUS 控制真实 SG100 右手

[项目首页](../README.md) · [Windows导航](../windows/README.md) · [当前版本详细说明](../docs/SG100_CURRENT_RELEASE.md)

当前版本：**J2启动基准−65°，IK范围[−150°,−65°]**。求解后不再修改J2；取消下压软偏好，关闭指尖吸附。其余手指固定映射，不做每次张手/握拳端点校准。只支持真实右手；左右手/双手仿真请使用另一套入口。

## 1. 安装与检查

以下命令全部从仓库根目录执行；打开PowerShell时可直接在仓库文件夹内选择“在终端中打开”。无需作者电脑的盘符。需要Windows x64 Python（推荐3.12）、MANUS Core及SDK 3.1.1、匹配SG100 SDK、串口驱动和设备供电。

```powershell
python -m pip install -r practical_operation/requirements.txt
$handSdk = Read-Host '输入SG100_SDK_Publish文件夹路径（不要输入外围引号）'
python practical_operation/run.py prepare --sdk-root "$handSdk"
if ($LASTEXITCODE -ne 0) { throw '准备失败，请检查SDK与文件校验输出' }
python practical_operation/run.py test
if ($LASTEXITCODE -ne 0) { throw '离线测试失败' }
```

使用项目venv时将`python`换成`.\.venv\Scripts\python.exe`。`prepare`不打开串口，它验证发行文件与SDK DLL哈希，并将SDK的`lib/win-mingw32/libsg100_sdk.dll`复制到`practical_operation/bin/`。SDK还必须包含`joint_angle_map_v3.0.json`的RIGHT映射；不使用MSVC版DLL。匹配DLL的SHA256见[复现审计](../docs/REPRODUCIBILITY.md)。

## 2. 每次都启动两个PowerShell终端

先打开MANUS Core，确认右手套在线。当前默认右手套ID为1805207501；复现者应在配置中换成自己的右手套ID。两端必须使用同一份配置和UDP端口。

**终端A：发送端，保持运行。**

```powershell
$manusSdk = Read-Host '输入MANUS Core 3.1.1 SDK文件夹路径'
python -u practical_operation/run.py sender --sdk-root "$manusSdk"
```

应显示`J2_POLICY=hard_bound upper_deg=-65`。SDK布局检查可先加`--check`，此模式检查完就退出，不会持续传输。

**终端B：接收端，先预览再按需执行。**

```powershell
$handSdk = Read-Host '输入SG100_SDK_Publish文件夹路径'
# 预览不打开机械手串口；退出预览后再执行下一条
python practical_operation/run.py control --sdk-root "$handSdk"
```

上位机释放COM口，确认实物接近此前伸直启动姿态后：

```powershell
python practical_operation/run.py control --sdk-root "$handSdk" --port COM3 --seconds 0 --near-neutral --execute
```

COM3只是当前设备默认值，按设备管理器中的实际USB串口更改。应显示`command=[-150,-65]`和`J2 STARTUP -65deg`。

启动顺序是：核查11关节停止状态 → 缓存STOP并恢复实时调度 → 绝对零位命令保持2秒 → J2单独平滑到−65° → 整手跟随。等`J2 BASELINE COMMAND READY: -65`后做动作；这表示命令到位，不是实物已经无误差到位。启动过渡会经过0到−65°，跟随阶段才受[−150°,−65°]约束。

停止时在接收端按Q/Esc，等`STOP CONFIRMED`，再Ctrl+C关闭发送端。`--seconds 0`默认不限时；正数1～600用于定时试验。退出进程不等于电机已确认停止。

## 3. 参数速查

|关节|跟随角度范围（度）|命令速度上限（度/秒）|
|---|---|---|
|J1 Thumb CMC|0～125|100|
|J2 Thumb MCP|−150～−65|100（启动基准同样限速）|
|J3 Thumb IP|−30～90|100|
|J4 Index侧摆|−15～0|100|
|J5/J7/J10 PIP|0～125|100|
|J6/J8/J11 DIP|0～90|100|
|J9 Ring侧摆|0～15|100|

kp=10、ki=kd=0、output=0.5；每关节|iq|≥1A触发软件停止。保留250ms输入/反馈超时、模式检查和SDK反馈角度包络。跟踪误差只记录，不按旧1°阈值停机。J2限位不等于完整避碰；无法保证所有对指动作可达。

**100Hz是主机控制调用目标频率，100°/s是关节命令限速，二者不是同一个量。**结束打印`CONTROL_RATE`并写`_rate.json`；瞬时`peak_hz`是最短相邻调用间隔的倒数，不能当作持续吞吐率。实际性能和已知限制见[详细说明](../docs/SG100_CURRENT_RELEASE.md)。

## 4. 配置、日志与回退

默认配置`practical_operation/right_hand_constrained.json`，两端UDP127.0.0.1:5019。自定义配置用两端一致的`--config`；自定义端口用两端一致的`--udp-port`。配置路径在启动器切换工作目录前解析，相对路径以你执行命令时的位置为准；配置中的`model_file`则相对配置文件本身。

```powershell
python practical_operation/run.py report
```

日志在`practical_operation/logs/`。记录MANUS原始数据、IK目标、实际命令、mode7反馈、电流、时序和停止原因。mode0位置不可直接当作关节角目标。当前关闭吸附时`source_distances_mm={}`表示未计算，不是距离为0。

回到−40°基准和IK上限可使用[详细说明中的独立配置示例](../docs/SG100_CURRENT_RELEASE.md#回到40基准)。不要运行历史倍率、偏移或偏好补丁安装器覆盖当前仓库。Git拉取只更新这个仓库，不更新同级旧`sg100_constrained_ik`运行目录。

## 5. 验证与开发

`hardware test`运行原始IK数学、J2边界、无吸附目标及报告回归，不打开SDK或设备。`--dry-run`仅显示启动计划。源码、EXE与发行校验清单配套。

从`practical_operation`目录编译（SDK路径换成自己的）：

```bash
sg100_sdk_root=/path/to/SG100_SDK_Publish
g++ -std=c++14 -O2 -pthread -I "$sg100_sdk_root/include" src/sg100_right_ik.cpp -L "$sg100_sdk_root/lib/linux-x86_64" -lsg100_sdk -Wl,-rpath,"$sg100_sdk_root/lib/linux-x86_64" -o bin/sg100_right_all_linux
SG100_TEST_SDK_ROOT="$sg100_sdk_root" python3 src/test_integration_full.py
SG100_TEST_SDK_ROOT="$sg100_sdk_root" python3 src/test_control100_integration.py
x86_64-w64-mingw32-g++-posix -std=c++14 -O2 -static -static-libgcc -static-libstdc++ -pthread -I "$sg100_sdk_root/include" src/sg100_right_ik.cpp "$sg100_sdk_root/lib/win-mingw32/libsg100_sdk.dll.a" -lws2_32 -lwinmm -o bin/sg100_right_continuous.exe
x86_64-w64-mingw32-strip bin/sg100_right_continuous.exe
python refresh_checksums.py
```

正常用户不需要编译，也不要通过重生成校验清单掩盖未知文件变化。本次−65°版本完成数值与模拟设备检查、Windows交叉编译；尚未验证真实Windows设备上的所有姿态。测试证据及边界见[版本说明](../docs/SG100_CURRENT_RELEASE.md)。
