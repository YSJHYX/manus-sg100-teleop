#!/usr/bin/env bash
set -euo pipefail
for sg100_arg in "$@"; do
  case "$sg100_arg" in --hand|--hand=*) echo 'right/ fixes --hand right' >&2; exit 2;; esac
done
sg100_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
exec bash "$sg100_dir/scripts/run.sh" --hand right "$@"
