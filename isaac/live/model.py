"""Small asset adapter; source MJCF defines joint frames, limits and inertial frames."""
import json
import math
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT.parent/'wsl/sg100_mujoco'
NAMES = ('thumb_j1', 'thumb_j2', 'thumb_j3', 'index_j1', 'index_j2', 'index_j3',
         'middle_j1', 'middle_j2', 'little_j1', 'little_j2', 'little_j3')


def sides(mode):
    return ['left', 'right'] if mode == 'both' else [mode]


def source(side):
    return MODEL if side == 'left' else MODEL/'sg100_hands/right'


def mjcf(side):
    return MODEL/'sg100_left_contact.xml' if side == 'left' else source(side)/'hand.xml'


def config(side):
    return json.loads((MODEL/'sg100_thumb_ik.json' if side == 'left' else source(side)/'ik.json').read_text())


def limits(side):
    joints = {j.get('name'): list(map(float, j.get('range').split())) for j in ET.parse(mjcf(side)).findall('.//joint')}
    return [joints[n] for n in NAMES]


def rpy(quat):
    w, x, y, z = map(float, quat.split())
    norm = math.sqrt(w*w+x*x+y*y+z*z)
    w, x, y, z = (v/norm for v in (w, x, y, z))
    return (math.atan2(2*(w*x+y*z), 1-2*(x*x+y*y)),
            math.asin(max(-1, min(1, 2*(w*y-z*x)))),
            math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z)))


def prepare(side, destination):
    urdf = MODEL/'source/SG100V3.0_L_URDF_3D.urdf' if side == 'left' else source(side)/'original_right.urdf'
    tree = ET.parse(urdf)
    root = tree.getroot()
    root.set('name', 'sg100_'+side)
    bodies = {b.get('name'): b for b in ET.parse(mjcf(side)).findall('.//body')}
    specs = {j.get('name'): (b, j) for b in bodies.values() for j in b.findall('joint')}
    for mesh in root.findall('.//mesh'):
        path = source(side)/'meshes'/Path(mesh.get('filename')).name
        if not path.is_file():
            raise FileNotFoundError(path)
        mesh.set('filename', str(path.resolve()))
    for link in root.findall('link'):
        for collision in list(link.findall('collision')):
            link.remove(collision)
        # Preserve the baseline inertial principal axes, including right-hand corrections.
        original = bodies[link.get('name')].find('inertial')
        if original is not None:
            inertial = link.find('inertial')
            link.remove(inertial)
            inertial = ET.SubElement(link, 'inertial')
            ET.SubElement(inertial, 'origin', xyz=original.get('pos', '0 0 0'),
                          rpy=' '.join(map(str, rpy(original.get('quat', '1 0 0 0')))))
            ET.SubElement(inertial, 'mass', value=original.get('mass'))
            xx, yy, zz = original.get('diaginertia').split()
            ET.SubElement(inertial, 'inertia', ixx=xx, iyy=yy, izz=zz, ixy='0', ixz='0', iyz='0')
    for joint in root.findall('joint'):
        body, spec = specs[joint.get('name')]
        joint.find('origin').attrib.update(xyz=body.get('pos', '0 0 0'),
            rpy=' '.join(map(str, rpy(body.get('quat', '1 0 0 0')))))
        joint.find('axis').set('xyz', spec.get('axis'))
        lo, hi = spec.get('range').split()
        joint.find('limit').attrib.update(lower=lo, upper=hi, effort='10', velocity='12')
        dynamics = joint.find('dynamics')
        if dynamics is None:
            dynamics = ET.SubElement(joint, 'dynamics')
        dynamics.attrib.update(damping='0.02', friction='0')
    ET.indent(tree)
    destination.mkdir(parents=True, exist_ok=True)
    path = destination/f'sg100_{side}.urdf'
    tree.write(path, encoding='utf-8', xml_declaration=True)
    return path
