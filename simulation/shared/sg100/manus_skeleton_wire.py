"""MuJoCo compatibility import for the single shared MANUS skeleton codec."""
from pathlib import Path
import runpy
_source = Path(__file__).resolve().parents[1]/'manus/manus_skeleton_wire.py'
globals().update({k: v for k, v in runpy.run_path(str(_source)).items() if not k.startswith('__')})
