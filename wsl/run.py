"""Compatibility CLI for the shared MuJoCo backend."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from simulation.mujoco.run import main, parser, plans, subprocess

if __name__ == '__main__':
    raise SystemExit(main())
