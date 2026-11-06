"""Fixed-side MuJoCo mode launcher; no SDK or model import for --dry-run."""
from pathlib import Path
import argparse
import runpy
import sys

def mujoco_main(side):
    if any(arg == '--hand' or arg.startswith('--hand=') for arg in sys.argv[1:]):
        argparse.ArgumentParser().error('The mode directory fixes --hand; choose another mode directory')
    backend = runpy.run_path(str(Path(__file__).resolve().parents[1]/'mujoco/run.py'))
    return backend['main'](['sim', '--hand', side, *sys.argv[1:]])
