#!/usr/bin/env bash
set -euo pipefail
linux_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
exec python3 "$linux_root/run_isaac.py" "$@"
