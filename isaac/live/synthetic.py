"""Clearly labelled synthetic native40 + MSP1 input for server integration tests."""
import argparse
import json
import math
from pathlib import Path
import socket
import sys
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'windows/simulation'))
from manus_skeleton_wire import encode


def skeleton(stamp, seq, side, flex=0.):
    points = {(13, 0): [0, 0, 0], (7, 2): [0, 0, .08],
        (6, 2): [-.025, 0, .075], (8, 2): [.025, 0, .075],
        (5, 1): [-.03, 0, .025], (5, 2): [-.05, 0, .045],
        (5, 4): [-.065+flex*.015, 0, .065], (5, 5): [-.075+flex*.04, -flex*.015, .085],
        (6, 5): [-.025, -flex*.04, .17-flex*.05],
        (7, 5): [0, -flex*.04, .18-flex*.05], (8, 5): [.025, -flex*.04, .17-flex*.05]}
    return dict(type='manus_raw_skeleton_v1', id=2838203984 if side == 'left' else 987654321,
        timestamp_ns=stamp, callback_seq=seq, sdk_publish_time_raw=0,
        coordinate_system=dict(world=True, unit='meter', view='XFromViewer', up='PositiveZ', handedness='right'),
        nodes=[dict(id=i, parent_id=0, chain_type=c, side=1 if side == 'left' else 2,
                    finger_joint_type=j, position_m=p) for i, ((c, j), p) in enumerate(points.items())])


def emit(sock, angle_port, skeleton_port, seq, session, elapsed, mode='both', offset_ns=0, time_shift_ns=0):
    wave = .5-.5*math.cos(elapsed*1.2)
    for side in (['left', 'right'] if mode == 'both' else [mode]):
        stamp = time.time_ns()+time_shift_ns
        skel = skeleton(stamp+offset_ns, seq, side, wave)
        values = [10., 20., 20., 20., 0., 15+35*wave, 10+35*wave, 10+35*wave,
                  0., 15+35*wave, 10+35*wave, 10+35*wave, 0., 15+35*wave, 10+35*wave, 10+35*wave, 0, 0, 0, 0]
        native = values+[0.]*20 if side == 'left' else [0.]*20+values
        angle = dict(id=skel['id'], isUserID=False, timestamp_ns=stamp, data=native,
                     ergonomics_schema='manus_3_1_1_native40')
        sock.sendto(json.dumps(angle).encode(), ('127.0.0.1', angle_port))
        sock.sendto(encode(skel, session, seq), ('127.0.0.1', skeleton_port))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--seconds', type=float, default=30)
    p.add_argument('--hz', type=float, default=90)
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='both')
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--faults', action='store_true', help='Pause input at 10..12 s, unsync at 20..22 s')
    a = p.parse_args()
    print('SYNTHETIC INPUT — NO REAL GLOVE', flush=True)
    session, seq = uuid.uuid4().bytes, 0
    start = next_frame = time.monotonic()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            while time.monotonic()-start < a.seconds:
                now = time.monotonic()
                seq += 1
                elapsed = now-start
                if not (a.faults and 10 <= elapsed < 12):
                    emit(sock, a.angle_port, a.skeleton_port, seq, session, elapsed, a.hand,
                         offset_ns=300000000 if a.faults and 20 <= elapsed < 22 else 0)
                next_frame += 1/a.hz
                time.sleep(max(0, next_frame-time.monotonic()))
        except KeyboardInterrupt:
            pass
