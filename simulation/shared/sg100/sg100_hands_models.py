"""Build native left/right/dual scenes from the installed SG100 assets."""
import copy
import hashlib
import json
import os
from pathlib import Path
import xml.etree.ElementTree as ET


def write(root,path):
    ET.indent(root);ET.ElementTree(root).write(path,encoding='utf-8',xml_declaration=True)


def hand_xml(path,destination,prefix='',control=False):
    root=ET.parse(path).getroot();compiler=root.find('compiler')
    meshdir=path.parent/compiler.get('meshdir','.')
    for asset in root.findall('asset/*'):
        if asset.get('file'):
            asset.set('file',os.path.relpath(os.path.abspath(meshdir/asset.get('file')),destination.parent))
    if control:
        for body in root.findall('.//body'):
            for geom in list(body.findall('geom')):
                if '_visual_' in geom.get('name',''):body.remove(geom)
        used={g.get('mesh') for g in root.findall('.//geom') if g.get('mesh')}
        for a in list(root.find('asset')):
            if a.tag=='mesh' and a.get('name') not in used:root.find('asset').remove(a)
    if prefix:
        for e in root.iter():
            if e.get('name'):e.set('name',prefix+e.get('name'))
            for key in ['mesh','material','texture','joint','body1','body2','target']:
                if e.get(key):e.set(key,prefix+e.get(key))
    root.remove(compiler)
    return root


def scene(project,mode,control=False):
    """Names are unprefixed for one hand, left_/right_ for a dual scene."""
    out=project/'sg100_hands'/('control_'+mode+'.xml' if control else 'scene_'+mode+'.xml')
    template=ET.parse(project/'scene_contact.xml').getroot()
    for e in list(template.findall('include')):template.remove(e)
    ET.SubElement(template,'compiler',angle='radian',meshdir='.')
    if control:
        for e in list(template):
            if e.tag in ['asset','worldbody','visual','statistic']:template.remove(e)
    else:
        quality=template.find('visual/quality')
        if quality is not None:quality.set('offsamples','1');quality.set('shadowsize','1024')
    if not control and mode in ['right','both']:
        for floor in template.findall('worldbody/geom'):
            if floor.get('name')=='floor':floor.set('pos','0 0 -.08')
    world=template.find('worldbody')
    if world is None:world=ET.SubElement(template,'worldbody')
    asset=template.find('asset')
    if asset is None:asset=ET.SubElement(template,'asset')
    contact=ET.SubElement(template,'contact');act=ET.SubElement(template,'actuator')
    sides=['left','right'] if mode=='both' else [mode]
    for side in sides:
        source=project/'sg100_left_contact.xml' if side=='left' else project/'sg100_hands/right/hand.xml'
        prefix=side+'_' if mode=='both' else ''
        hand=hand_xml(source,out,prefix,control)
        for e in hand.find('asset'):asset.append(e)
        bodies=list(hand.find('worldbody'))
        if mode=='both':
            wrap=ET.SubElement(world,'body',name=side+'_mount',pos=f'{-.3 if side=="left" else .3} 0 0')
            for b in bodies:wrap.append(b)
        else:
            for b in bodies:world.append(b)
        if hand.find('contact') is not None:
            for e in hand.find('contact'):contact.append(e)
        for e in hand.find('actuator'):act.append(e)
    write(template,out);return out


def build(project):
    project=Path(project).resolve();root=project/'sg100_hands';root.mkdir(exist_ok=True)
    manifest={"builder":2}
    for name in ['scene_contact.xml','sg100_left_contact.xml']:
        manifest[name]=hashlib.sha256((project/name).read_bytes()).hexdigest()
    manifest['right_hand']=hashlib.sha256((root/'right/hand.xml').read_bytes()).hexdigest()
    stamp=root/'generated.json'
    files=[root/f'scene_{s}.xml' for s in ['left','right','both']]+[root/f'control_{s}.xml' for s in ['left','right']]
    if stamp.exists() and json.loads(stamp.read_text())==manifest and all(p.exists() for p in files):return
    for s in ['left','right','both']:scene(project,s)
    for s in ['left','right']:scene(project,s,True)
    stamp.write_text(json.dumps(manifest,indent=2))
