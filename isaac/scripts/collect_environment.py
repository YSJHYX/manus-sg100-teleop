"""Compatibility entry; canonical code is under simulation/isaac."""
from pathlib import Path
import runpy
import sys
_target = Path(__file__).resolve().parents[2]/'simulation/isaac/scripts/collect_environment.py'
sys.path.insert(0, str(_target.parent))
if __name__ == '__main__':
    runpy.run_path(str(_target), run_name='__main__')
