"""Update package manifest after a deliberate local rebuild."""
import hashlib,json
from pathlib import Path
root=Path(__file__).resolve().parent
files=[]
for p in root.rglob('*'):
    if not p.is_file():continue
    rel=p.relative_to(root)
    if any(x in ('__pycache__','logs','recordings','backups','test_output') for x in rel.parts):continue
    if p.name in ('checksums.json','math_validation.json') or p.suffix in ('.pyc','.dll'):continue
    if p.match('right_hand_local*.json'):continue
    if rel.parts[0]=='bin' and p.name!='sg100_right_continuous.exe':continue
    files.append(p)
manifest={'sdk_mingw_dll_sha256':'b8964e77a84c8b4539ee4cb2c31ee4779b35c15f0a689857aa084a8aeb14f265','files':{p.relative_to(root).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(files)}}
(root/'checksums.json').write_text(json.dumps(manifest,indent=2)+'\n')
print('Updated checksums for',len(files),'files')
