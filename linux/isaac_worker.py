"""Local CPU retargeter: Linux mapping -> named Isaac PhysX drive targets.

No MuJoCo dynamics or viewer runs here. MuJoCo supplies FK/IK and the existing
collision guard. All generated XML, references and logs belong to this run.
"""
import argparse
import json
import math
from pathlib import Path
import signal
import socket
import sys
import time
import uuid
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / 'simulation/isaac/live'))
from model import MODEL, NAMES, mjcf, sides
from worker import write_reference
from sg100_hands_models import hand_xml
from live_manus_sg100_hands import Hand
from sg100_hands_core import Streams
import mujoco
import numpy as np
sys.path.insert(0, str(HERE))
from coordinated_pinch import CoordinatedPinch
from mujoco_runtime import Deadline


def setup(mode, destination, control_hz=100., pinch_mode='coordinated'):
    destination.mkdir(parents=True, exist_ok=True)
    hands = []
    for side in sides(mode):
        path = destination / f'control_{side}.xml'
        tree = hand_xml(mjcf(side), path, control=True)
        ET.SubElement(tree, 'compiler', angle='radian', meshdir='.')
        ET.ElementTree(tree).write(path, encoding='utf-8', xml_declaration=True)
        model = mujoco.MjModel.from_xml_path(str(path))
        names = [mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, int(j))
                 for j in model.actuator_trnid[:, 0]]
        if names != list(NAMES):
            raise ValueError('Unexpected actuator names/order')
        hand = Hand(side, model, side)
        hand.config['ik_rate_hz'] = control_hz
        if pinch_mode == 'coordinated' and side == 'right':
            hand.ik = CoordinatedPinch(hand.ik, hand.guard)
        hands.append(hand)
    return hands


def update_hand(hand, streams, now):
    # Match linux/mujoco_runtime.Control.run, including the coordinator prior.
    hand.next = now
    if isinstance(hand.ik, CoordinatedPinch):
        hand.ik.previous_full = hand.command.copy()
    hand.update(streams, now, False)
    frame = hand.frame or {}
    return dict(status=hand.status, id=frame.get('id'),
                positions_rad=hand.command.tolist(), updates=hand.total,
                ik_ms=hand.solve_ms, guard_ms=hand.guard_ms,
                angles=frame.get('angles', 0), skeletons=frame.get('skeletons', 0))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='right')
    p.add_argument('--left-id', type=int)
    p.add_argument('--right-id', type=int)
    p.add_argument('--pinch-mode', choices=['original', 'coordinated'], default='coordinated')
    p.add_argument('--control-hz', type=float, default=100.)
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--command-port', type=int, default=5010)
    p.add_argument('--reference', type=Path, help='Write FK reference and exit; no sockets or USB')
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args(argv)
    if (not math.isfinite(a.control_hz) or not 10 <= a.control_hz <= 200
            or any(not 1024 <= n <= 65535 for n in (a.angle_port, a.skeleton_port, a.command_port))
            or len({a.angle_port, a.skeleton_port, a.command_port}) != 3):
        p.error('Use control-hz 10..200 and three distinct ports 1024..65535')
    hands = setup(a.hand, a.output / 'generated', a.control_hz, a.pinch_mode)
    if a.reference:
        write_reference(a.reference, hands)
        return 0
    streams = None
    try:
        streams = Streams('127.0.0.1', a.angle_port, a.skeleton_port,
                          {'left': a.left_id, 'right': a.right_id})
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
            session, seq = uuid.uuid4().hex, 0
            start = report = time.monotonic()
            deadline = Deadline(a.control_hz, start)
            previous = {h.side: (0, 0, 0) for h in hands}
            print(f'WORKER_READY hand={a.hand} pinch={a.pinch_mode} local_udp=true', flush=True)
            while True:
                streams.poll()
                states = {h.side: update_hand(h, streams, time.monotonic()) for h in hands}
                # Stamp before sending, AFTER solving; no cross-machine clocks.
                packet = dict(type='sg100_targets_v2', session=session, seq=seq,
                              created_monotonic_ns=time.monotonic_ns(),
                              joint_names=list(NAMES), hands=states)
                tx.sendto(json.dumps(packet, allow_nan=False).encode(), ('127.0.0.1', a.command_port))
                seq += 1
                now = time.monotonic()
                if now - report >= 1:
                    metrics = dict(elapsed_s=now-start, pinch_mode=a.pinch_mode,
                                   control_target_hz=a.control_hz,
                                   skipped_control_slots=deadline.skipped,
                                   bad_packets=streams.bad, last_error=streams.last_error, hands={})
                    for h in hands:
                        state = states[h.side]
                        current = (h.total, state['angles'], state['skeletons'])
                        rates = [(cur-old)/(now-report) for cur, old in zip(current, previous[h.side])]
                        metrics['hands'][h.side] = dict(state, control_hz=rates[0],
                            angle_hz=rates[1], skeleton_hz=rates[2],
                            guard_blocks=h.guard.blocked, ik_report=h.report)
                        previous[h.side] = current
                        h.solve_samples.clear()
                        h.guard_samples.clear()
                    text = json.dumps(metrics, allow_nan=False)
                    (a.output / 'worker_status.json').write_text(text)
                    print(text, flush=True)
                    report = now
                time.sleep(deadline.advance(time.monotonic()))
    finally:
        if streams:
            streams.close()


if __name__ == '__main__':
    def interrupted(*unused):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        pass
