"""Record concrete runtime versions without importing/starting Isaac."""
from datetime import datetime
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from zoneinfo import ZoneInfo

root = Path(__file__).resolve().parents[1]
versions = {}
for name in ['isaacsim', 'isaaclab', 'torch', 'numpy', 'scipy', 'mujoco', 'pillow', 'imageio-ffmpeg', 'starlette']:
    try:
        versions[name] = metadata.version(name)
    except metadata.PackageNotFoundError:
        versions[name] = None
report = dict(time=datetime.now(ZoneInfo('Asia/Shanghai')).isoformat(), python=sys.version,
    executable=sys.executable, hostname=platform.node(), os=platform.platform(), packages=versions,
    gpu=subprocess.check_output(['nvidia-smi', '--query-gpu=index,name,driver_version,memory.used,memory.free',
        '--format=csv,noheader'], text=True).strip().splitlines(),
    graphics={k: os.environ.get(k) for k in ['VK_ICD_FILENAMES', '__EGL_VENDOR_LIBRARY_FILENAMES', 'XDG_CACHE_HOME', 'CUDA_CACHE_PATH', 'TMPDIR']})
destination = Path(sys.argv[1])
destination.write_text(json.dumps(report, indent=2))
print(destination)
