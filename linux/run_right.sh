#!/usr/bin/env bash
set -euo pipefail
linux_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
for argument in "$@"; do
  case "$argument" in
    --hand|--hand=*) echo '本脚本固定手侧；请改用对应的左手、右手或双手脚本。' >&2; exit 2 ;;
  esac
done
exec bash "$linux_root/run.sh" --hand right "$@"
