#!/usr/bin/env bash
# Source this file after selecting your external Isaac Python and graphics libraries.
sg100_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
: "${SG100_ISAAC_PYTHON:?Set SG100_ISAAC_PYTHON to your Isaac Sim 5.1 Python executable}"
export SG100_ISAAC_PYTHON
export SG100_IK_PYTHON="${SG100_IK_PYTHON:-$sg100_root/.retarget-venv/bin/python}"
export SG100_GRAPHICS="${SG100_GRAPHICS:-$sg100_root/.graphics}"
export LD_LIBRARY_PATH="$SG100_GRAPHICS/system/usr/lib/x86_64-linux-gnu:$SG100_GRAPHICS/nvidia${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export VK_ICD_FILENAMES="$SG100_GRAPHICS/vulkan.json"
export __EGL_VENDOR_LIBRARY_FILENAMES="$SG100_GRAPHICS/egl.json"
export XDG_CACHE_HOME="$sg100_root/cache"
export CUDA_CACHE_PATH="$sg100_root/cache/cuda"
export TMPDIR="$sg100_root/kit-runtime/tmp"
export PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OMP_NUM_THREADS=2
mkdir -p "$XDG_CACHE_HOME" "$CUDA_CACHE_PATH" "$TMPDIR"
unset sg100_root
