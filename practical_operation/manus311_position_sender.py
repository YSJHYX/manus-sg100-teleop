"""Compatibility adapter to the single shared MANUS implementation."""
from pathlib import Path
import runpy
_source = Path(__file__).resolve().parents[1]/'simulation/shared/manus/manus311_position_sender.py'
if __name__ == '__main__':
    runpy.run_path(str(_source), run_name='__main__')
else:
    globals().update({k: v for k, v in runpy.run_path(str(_source)).items() if not k.startswith('__')})
