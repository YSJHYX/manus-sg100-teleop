"""Check shipped assets and Python dependencies without a glove or display."""
import argparse
import gc
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent


def inspect_assets(root=ROOT, inventory=None):
    """inventory is used by repository audits; normal installs inspect disk."""
    manifest = json.loads((root/'assets_manifest.json').read_text())
    errors = []
    for item in manifest['files']:
        name = item['path']
        if inventory is not None:
            got = inventory.get(name)
            if got != (item['size'], item['git_blob_sha1']):
                errors.append('Missing/different repository asset: '+name)
            continue
        p = root/name
        if not p.is_file():
            errors.append('Missing asset: '+name)
            continue
        data = p.read_bytes()
        digest = hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
        if digest != item['git_blob_sha1']:
            errors.append('Asset differs from documented baseline: '+name)
    return errors, len(manifest['files'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compile', action='store_true')
    a = p.parse_args()
    errors, count = inspect_assets()
    versions = {}
    for package in ['mujoco', 'numpy', 'scipy']:
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            errors.append('Missing Python package: '+package)
    if versions.get('mujoco') not in [None, '3.3.0']:
        errors.append('Expected MuJoCo 3.3.0; replay requires the recording version')
    print(json.dumps({'assets_checked': count, 'versions': versions, 'errors': errors}, indent=2))
    if errors:
        print('Install dependencies from simulation/shared/sg100/requirements.txt and restore listed assets.')
        return 1
    if a.compile:
        import mujoco
        from sg100_hands_models import build
        from sg100_visual_lod import lite_scene
        build(ROOT)
        for side, visual, expected in [('left', 'original', 11), ('right', 'original', 11),
                                       ('both', 'original', 22), ('left', 'lite', 11),
                                       ('both', 'lite', 22)]:
            scene = (lite_scene(ROOT, side) if visual == 'lite'
                     else ROOT/'sg100_hands'/f'scene_{side}.xml')
            model = mujoco.MjModel.from_xml_path(str(scene))
            if model.nq != expected or model.nu != expected:
                raise RuntimeError(f'{side}: unexpected DOF count')
            data = mujoco.MjData(model)
            mujoco.mj_forward(model, data)
            print(f'COMPILE PASS {side}/{visual}: {model.nq} joints, {model.nu} actuators', flush=True)
            del data, model
            gc.collect()
    print('INSTALL CHECK PASS; live SDK/network/GUI/hardware are separate device checks.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
