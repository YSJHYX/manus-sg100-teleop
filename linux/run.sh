#!/usr/bin/env bash
set -euo pipefail
linux_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ ! -x "$linux_root/.venv/bin/python" ]]; then
  echo '请先按 linux/README.md 创建 linux/.venv 并安装依赖。' >&2
  exit 1
fi
exec "$linux_root/.venv/bin/python" "$linux_root/run.py" "$@"
