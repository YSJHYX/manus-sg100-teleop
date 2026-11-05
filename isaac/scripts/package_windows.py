"""Package only standard-library Windows sender, transport and operator instructions."""
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]
ISAAC = ROOT/'isaac'
files = [ISAAC/'WINDOWS.md', ISAAC/'live/transport.py', ROOT/'windows/run.py']
files += list((ROOT/'windows/simulation').glob('*.py'))
files += list((ROOT/'windows/simulation').glob('*.txt'))
output = ISAAC/'outputs/sg100-windows-client.zip'
output.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED) as z:
    for path in files:
        z.write(path, path.relative_to(ROOT))
print(output, output.stat().st_size, 'bytes')
