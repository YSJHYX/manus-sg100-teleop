"""Compatibility CLI; use simulation/shared/manus or practical_operation."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shared.windows_entry import main, parser, plans, subprocess

if __name__ == '__main__':
    raise SystemExit(main())
