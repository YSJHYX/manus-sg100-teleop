"""Current upstream Hand.update runs unchanged in an isolated CPU IK process."""
import argparse
import csv
import json
from pathlib import Path
import socket
import sys
import time
import uuid

from model import MODEL, NAMES, ROOT, sides
sys.path.insert(0, str(MODEL))
import mujoco
import numpy as np
from live_manus_sg100_hands import Hand
from sg100_hands_core import Streams
from sg100_hands_models import scene
from transport import BridgeServer


def setup(mode):
    hands = []
    for side in sides(mode):
        path = scene(MODEL, side, control=True)
        model = mujoco.MjModel.from_xml_path(str(path))
        names = [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, int(j)) for j in model.actuator_trnid[:, 0]]
        if names != list(NAMES):
            raise ValueError('Unexpected upstream actuator names/order')
        hands.append(Hand(side, model, side))
    return hands


def write_reference(path, hands):
    reference = {}
    for hand in hands:
        samples = []
        data = mujoco.MjData(hand.model)
        lo, hi = hand.model.actuator_ctrlrange.T
        poses = [np.zeros(11), lo*.35+hi*.65, lo*.65+hi*.35]
        poses += [np.eye(11)[i]*(.12 if hi[i] > .12 else -.12) for i in range(11)]
        for q in poses:
            data.qpos[hand.ik.all_qadr] = q
            mujoco.mj_forward(hand.model, data)
            samples.append(dict(positions_rad=q.tolist(), tips_m={
                k: hand.ik.tip(data, k).tolist() for k in hand.ik.tips}))
        reference[hand.side] = samples
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(joint_names=list(NAMES), hands=reference), indent=2))
    print('REFERENCE_WRITTEN', path, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='left')
    p.add_argument('--left-id', type=int)
    p.add_argument('--right-id', type=int)
    p.add_argument('--transport', choices=['tcp', 'udp'], default='tcp')
    p.add_argument('--bridge-port', type=int, default=5500)
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--command-port', type=int, default=5010)
    p.add_argument('--seconds', type=float, default=0)
    p.add_argument('--reference', type=Path)
    p.add_argument('--output', type=Path, default=ROOT/'outputs')
    a = p.parse_args()
    hands = setup(a.hand)
    if a.reference:
        write_reference(a.reference, hands)
        return
    a.output.mkdir(parents=True, exist_ok=True)
    streams = bridge = tx = output = None
    try:
        streams = Streams('127.0.0.1', a.angle_port, a.skeleton_port,
                          {'left': a.left_id, 'right': a.right_id})
        bridge = BridgeServer(a.bridge_port) if a.transport == 'tcp' else None
        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        session, seq, source_session = uuid.uuid4().hex, 0, None
        output = (a.output/'worker.csv').open('x', newline='')
        writer = csv.writer(output)
        writer.writerow(['elapsed_s', 'side', 'status', 'glove_id', 'ik_ms', 'guard_ms',
                         'angle_age_ms', 'skeleton_age_ms', 'pair_ms']+[n+'_target_rad' for n in NAMES])
        start = report = time.monotonic()
        old_counts = {h.side: (0, 0, 0) for h in hands}
        solve_samples = {h.side: [] for h in hands}
        last_total = {h.side: 0 for h in hands}
        print(f'WORKER_READY hand={a.hand} transport={a.transport} bridge=127.0.0.1:{a.bridge_port}', flush=True)
        while not a.seconds or time.monotonic()-start < a.seconds:
            now = time.monotonic()
            if bridge:
                new_session, frames = bridge.drain()
                if new_session and new_session != source_session:
                    streams.frames.clear()
                    streams.retired.clear()
                    source_session = new_session
                    old_counts = {h.side: (h.total, 0, 0) for h in hands}
                for (kind, _), raw in frames:
                    tx.sendto(raw, ('127.0.0.1', a.angle_port if kind == 'angle' else a.skeleton_port))
            streams.poll()
            states = {}
            for hand in hands:
                hand.update(streams, now, False)
                frame = hand.frame or {}
                states[hand.side] = dict(status=hand.status, id=frame.get('id'),
                    positions_rad=hand.command.tolist(), updates=hand.total,
                    ik_ms=hand.solve_ms, guard_ms=hand.guard_ms,
                    angles=frame.get('angles', 0), skeletons=frame.get('skeletons', 0))
                if hand.total != last_total[hand.side]:
                    solve_samples[hand.side].append(hand.solve_ms)
                    writer.writerow([now-start, hand.side, hand.status, frame.get('id'),
                        hand.solve_ms, hand.guard_ms, (now-frame['angle_rx'])*1000,
                        (now-frame['skeleton_rx'])*1000,
                        abs(frame['angle']['timestamp_ns']-frame['skeleton']['timestamp_ns'])/1e6]+hand.command.tolist())
                    last_total[hand.side] = hand.total
            packet = dict(type='sg100_targets_v2', session=session, seq=seq,
                created_monotonic_ns=time.monotonic_ns(), joint_names=list(NAMES), hands=states)
            tx.sendto(json.dumps(packet, allow_nan=False).encode(), ('127.0.0.1', a.command_port))
            seq += 1
            if now-report >= 1:
                metrics = dict(elapsed_s=now-start, bad_packets=streams.bad, last_error=streams.last_error,
                    bridge_rejected=0 if bridge is None else bridge.rejected,
                    bridge_error='' if bridge is None else bridge.error, hands={})
                for hand in hands:
                    v = states[hand.side]
                    old = old_counts[hand.side]
                    current = (hand.total, v['angles'], v['skeletons'])
                    metrics['hands'][hand.side] = dict(v,
                        control_hz=(current[0]-old[0])/(now-report),
                        angle_hz=max(0, current[1]-old[1])/(now-report),
                        skeleton_hz=max(0, current[2]-old[2])/(now-report),
                        ik_p95_ms=float(np.percentile(solve_samples[hand.side], 95)) if solve_samples[hand.side] else None,
                        guard_blocks=hand.guard.blocked)
                    solve_samples[hand.side].clear()
                    old_counts[hand.side] = current
                print(json.dumps(metrics, allow_nan=False), flush=True)
                with (a.output/'worker_status.json').open('w') as f:
                    json.dump(metrics, f)
                output.flush()
                report = now
            time.sleep(.002)
    finally:
        for resource in [bridge, streams, tx, output]:
            if resource is not None:
                resource.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
