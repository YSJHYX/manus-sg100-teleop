"""Canonical sim entry; implementation lives in shared/windows_entry.py."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from shared.windows_entry import main

if __name__ == '__main__':
    raise SystemExit(main(['sim', *sys.argv[1:]]))
