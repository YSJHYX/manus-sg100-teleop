#!/usr/bin/env bash
set -euo pipefail
sg100_repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
exec bash "$sg100_repo/simulation/isaac/scripts/run.sh" "$@"
