"""Versioned little-endian position transport; no quantization of SDK float32.

Header: magic, random session UUID, sent sequence, callback sequence,
callback wall timestamp ns, opaque SDK publish time, glove ID, node count.
Node: ID, parent ID, chain, side, joint type, pad, XYZ meters (float32).
Rotations/scales remain in the sender's full JSONL; IK uses positions only.
"""
import json
import math
import struct

MAGIC = b'MSP1'
HEADER = struct.Struct('<4s16sQQQQIH')
NODE = struct.Struct('<IIBBBx3f')
MAX_BYTES = 1200


def encode(packet, session, sequence):
    coord = packet['coordinate_system']
    if (coord.get('world') is not True or coord.get('unit') != 'meter'
            or coord.get('view') != 'XFromViewer' or coord.get('up') != 'PositiveZ'
            or coord.get('handedness') != 'right'):
        raise ValueError('Unexpected coordinate convention')
    nodes = packet['nodes']
    if not 1 <= len(nodes) <= (MAX_BYTES-HEADER.size)//NODE.size or len(session) != 16:
        raise ValueError('Skeleton exceeds compact packet budget or invalid session')
    parts = [HEADER.pack(MAGIC, session, sequence, packet['callback_seq'],
                         packet['timestamp_ns'], packet['sdk_publish_time_raw'],
                         packet['id'], len(nodes))]
    for n in nodes:
        if len(n['position_m']) != 3 or not all(map(math.isfinite, n['position_m'])):
            raise ValueError('Invalid node position')
        parts.append(NODE.pack(n['id'], n['parent_id'], n['chain_type'], n['side'],
                               n['finger_joint_type'], *n['position_m']))
    return b''.join(parts)


def decode(raw):
    if not raw.startswith(MAGIC):
        # Backward-compatible original full JSON sender.
        return json.loads(raw)
    if len(raw) < HEADER.size or len(raw) > MAX_BYTES:
        raise ValueError('Invalid compact skeleton size')
    _, session, seq, callback_seq, stamp, publish, glove, count = HEADER.unpack_from(raw)
    if not seq or not callback_seq or not stamp or not count or len(raw) != HEADER.size+count*NODE.size:
        raise ValueError('Invalid compact skeleton header/length')
    nodes = []
    for offset in range(HEADER.size, len(raw), NODE.size):
        nid, parent, chain, side, joint, x, y, z = NODE.unpack_from(raw, offset)
        if not all(map(math.isfinite, (x, y, z))):
            raise ValueError('Non-finite skeleton position')
        nodes.append(dict(id=nid, parent_id=parent, chain_type=chain, side=side,
                          finger_joint_type=joint, position_m=[x,y,z]))
    return dict(type='manus_raw_skeleton_v1', id=glove, timestamp_ns=stamp,
                sdk_publish_time_raw=publish, sdk_version='3.1.1', nodes=nodes,
                coordinate_system=dict(world=True, unit='meter', view='XFromViewer',
                                       up='PositiveZ', handedness='right'),
                transport=dict(format='MSP1', session=session.hex(), sequence=seq,
                               callback_seq=callback_seq, payload_bytes=len(raw)))
