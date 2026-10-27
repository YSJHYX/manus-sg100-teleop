# Windows 入口

[返回项目首页](../README.md)

|文件夹|用途|完整步骤|
|---|---|---|
|`simulation/`|读取 MANUS，发往 WSL MuJoCo；不连接机械手串口|[仿真发送端 README](simulation/README.md)|
|`hardware/`|本机 MANUS → 约束 IK → COM 串口，控制真实 SG100 右手|[实物控制 README](hardware/README.md)|

两套都有独立依赖说明，通过 `python windows/run.py ...` 启动；以下命令均在**仓库根目录**运行。SDK 路径不要照搬其他电脑，使用自己的安装目录。

```powershell
python windows/run.py --help
python windows/run.py sim --help
python windows/run.py hardware sender --help
python windows/run.py hardware control --help
```

实物 `control` 默认预览，仅显式 `--execute --near-neutral` 执行动作。`--dry-run` 甚至不启动子进程，适合检查参数。Windows 运行代码的 Python 必须为 Windows x64，不能使用 WSL 的 Python。

旧路径迁移：根 `windows/manus311_*.py` 移入 `simulation/`；`windows/sg100_right_hardware` 改为 `hardware/`。本机 `D:\Learning\Manus_sg100\sg100_*` 旧补丁目录不会被 Git 更新，之前独立存放的日志也不会自动搬迁。
