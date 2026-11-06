#!/usr/bin/env bash
set -euo pipefail
sg100_script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$sg100_script_dir/eva_env.sh"
exec python3 "$sg100_script_dir/run.py" "$@"
