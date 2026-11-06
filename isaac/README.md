# Isaac 兼容入口

实际实现已迁入 [simulation/isaac](../simulation/isaac/README.md)。使用 [已验收右手流程](../simulation/isaac/right/README.md)。

旧 `isaac/scripts/run.sh`、`eva_env.sh`、Python 调度/分析/打包入口、`isaac/live/transport.py` 及两项测试脚本保留为薄转发。新的生成文件、缓存和输出位于 `simulation/isaac/`；不复制旧运行目录或环境。左手和双手真实流程未验收。
