"""Select left-hand visual assets only; the physical scene is untouched."""
from pathlib import Path
import hashlib,os
import xml.etree.ElementTree as ET
import json


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def lite_scene(project,hand):
    root=Path(project).resolve();original=root/'sg100_hands'/f'scene_{hand}.xml'
    if hand=='right':return original
    assets=root/'sg100_visual_lite';manifest=json.loads((assets/'manifest.json').read_text())
    for item in manifest['files']:
        name=item['file']
        if Path(name).name!=name:raise ValueError('Invalid visual filename')
        if digest(root/'sg100_photo_visuals'/name)!=item['source_sha256']:
            raise ValueError('Original visual changed: '+name+'. Use --visual original; regenerate lite assets before reuse.')
        if digest(assets/name)!=item['output_sha256']:raise ValueError('Lite visual checksum mismatch: '+name)
    tree=ET.parse(original);out=original.with_name(original.stem+'_lite.xml');changed=set()
    allowed={item['file'] for item in manifest['files']}
    source_parent=os.path.abspath(root/'sg100_photo_visuals')
    for mesh in tree.findall('asset/mesh'):
        file=mesh.get('file')
        if file is None:continue
        path=Path(os.path.abspath(original.parent/file))
        if str(path.parent)!=source_parent:continue
        if path.name not in allowed:raise ValueError('Unrecognized left visual: '+path.name)
        mesh.set('file',os.path.relpath(assets/path.name,out.parent));changed.add(path.name)
    if changed!=allowed:raise ValueError('Expected all left photo assets; refusing partial substitution')
    ET.indent(tree);payload=ET.tostring(tree.getroot(),encoding='unicode')
    if not out.exists() or out.read_text()!=payload:out.write_text(payload,encoding='utf-8')
    return out
