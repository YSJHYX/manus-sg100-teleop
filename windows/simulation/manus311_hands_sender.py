"""Compatibility entry for the single shared MANUS sender."""
from pathlib import Path
import runpy
import sys
_target = Path(__file__).resolve().parents[2]/'simulation/shared/manus/manus311_hands_sender.py'
sys.path.insert(0, str(_target.parent))
if __name__ == '__main__':
    runpy.run_path(str(_target), run_name='__main__')
