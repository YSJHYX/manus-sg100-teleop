"""MuJoCo right mode; shared backend and assets."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'shared'))
from mode_entry import mujoco_main

if __name__ == '__main__':
    raise SystemExit(mujoco_main('right'))
