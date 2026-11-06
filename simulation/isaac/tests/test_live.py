import argparse
import base64
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'live'))
from transport import BridgeServer, client, receive_message, send_message
from commands import Commands
from model import NAMES, prepare
from synthetic import emit


def port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class LiveTests(unittest.TestCase):
    def test_fragmented_framing_and_size_limit(self):
        a, b = socket.socketpair()
        try:
            data = json.dumps({'seq': 7}).encode()
            raw = struct.pack('!I', len(data))+data
            def send():
                for byte in raw:
                    a.send(bytes([byte]))
            t = threading.Thread(target=send)
            t.start()
            self.assertEqual(receive_message(b), {'seq': 7})
            t.join()
            a.sendall(struct.pack('!I', 99999999))
            with self.assertRaises(ValueError):
                receive_message(b)
        finally:
            a.close(); b.close()

    def test_server_rejects_expired_and_replayed_lease(self):
        server = BridgeServer(0)
        try:
            with socket.create_connection(('127.0.0.1', server.port)) as s:
                lease = receive_message(s)
                raw = base64.b64encode(b'hello').decode()
                send_message(s, dict(token=lease['token'], seq=0,
                    frames=[dict(age_s=.01, id=1, channel='angle', raw=raw)]))
                receive_message(s)
                session, frames = server.drain()
                self.assertTrue(session)
                self.assertEqual(frames, [(('angle', 1), b'hello')])
                send_message(s, dict(token=lease['token'], seq=1, frames=[]))
                time.sleep(.05)
                self.assertGreaterEqual(server.rejected, 1)
            with socket.create_connection(('127.0.0.1', server.port)) as s:
                lease = receive_message(s)
                send_message(s, dict(token=lease['token'], seq=0,
                    frames=[dict(age_s=1., id=1, channel='angle', raw=raw)]))
                receive_message(s)
                self.assertEqual(server.drain()[1], [])
        finally:
            server.close()

    def test_tcp_worker_dual_live_unsynced_stale_and_reconnect(self):
        # Use non-default ports so an active real simulation can keep running.
        ports = set()
        while len(ports) < 5:
            ports.add(port())
        aa, ss, wa, ws, cp = ports
        server_port = port()
        rx = Commands(cp, 'both')
        args = argparse.Namespace(server='127.0.0.1', port=server_port, angle_port=aa,
                                  skeleton_port=ss, seconds=6)
        with tempfile.TemporaryDirectory(dir=ROOT/'outputs') as out:
            with open(Path(out)/'log', 'w+') as log:
                proc = subprocess.Popen([sys.executable, '-u', str(ROOT/'live/worker.py'), '--hand', 'both',
                    '--bridge-port', str(server_port), '--angle-port', str(wa), '--skeleton-port', str(ws),
                    '--command-port', str(cp), '--output', out], stdout=log, stderr=subprocess.STDOUT)
                bridge_thread = None
                sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    deadline = time.monotonic()+12
                    while rx.poll() is None and time.monotonic() < deadline:
                        self.assertIsNone(proc.poll())
                        time.sleep(.02)
                    self.assertIsNotNone(rx.latest)
                    bridge_thread = threading.Thread(target=client, args=(args,), daemon=True)
                    bridge_thread.start()
                    session = uuid.uuid4().bytes
                    seq = 0
                    def send_for(duration, offset=0, shift=0):
                        nonlocal seq
                        deadline = time.monotonic()+duration
                        seen = []
                        while time.monotonic() < deadline:
                            seq += 1
                            emit(sender, aa, ss, seq, session, seq/90, offset_ns=offset, time_shift_ns=shift)
                            value = rx.poll()
                            if value:
                                seen.append(value)
                            time.sleep(.01)
                        return seen
                    live = send_for(1.5)
                    self.assertTrue(any(all(h['status'] == 'LIVE' for h in v['hands'].values()) for v in live))
                    unsynced = send_for(.7, offset=300000000)
                    self.assertTrue(any(all(h['status'] == 'UNSYNCED' for h in v['hands'].values()) for v in unsynced))
                    # Keep consuming commands during input loss, as Isaac does. Sleeping
                    # without reads can fill UDP buffers with expired packets and make
                    # one poll return a cached UNSYNCED state instead of fresh STALE.
                    deadline = time.monotonic()+1.5
                    while time.monotonic() < deadline:
                        held = rx.poll()
                        if all(h['status'] == 'STALE' for h in held['hands'].values()):
                            break
                        self.assertIsNone(proc.poll())
                        time.sleep(.01)
                    self.assertTrue(all(h['status'] == 'STALE' for h in held['hands'].values()), held)
                    targets = {side: h['positions_rad'] for side, h in held['hands'].items()}
                    deadline = time.monotonic()+.15
                    while time.monotonic() < deadline:
                        self.assertEqual(targets, {side: h['positions_rad'] for side, h in rx.poll()['hands'].items()})
                        time.sleep(.01)
                    recovered = send_for(1.3)
                    self.assertTrue(any(all(h['status'] == 'LIVE' for h in v['hands'].values()) for v in recovered))
                    bridge_thread.join(2)
                    self.assertFalse(bridge_thread.is_alive())
                    args.seconds = 2.5
                    bridge_thread = threading.Thread(target=client, args=(args,), daemon=True)
                    bridge_thread.start()
                    session = uuid.uuid4().bytes
                    reconnected = send_for(1.2, shift=-10000000000)
                    self.assertTrue(any(all(h['status'] == 'LIVE' for h in v['hands'].values()) for v in reconnected))
                    # Malformed inputs cannot terminate the worker.
                    sender.sendto(b'[]', ('127.0.0.1', aa))
                    sender.sendto(b'MSP1garbage', ('127.0.0.1', ss))
                    sender.sendto(json.dumps(dict(id=1, data=[float('nan')]*40,
                        timestamp_ns=time.time_ns())).encode(), ('127.0.0.1', aa))
                    time.sleep(.1)
                    self.assertIsNone(proc.poll())
                finally:
                    sender.close()
                    if bridge_thread:
                        bridge_thread.join(11)
                    proc.terminate()
                    try:proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:proc.kill();proc.wait()
                    rx.close()
                    log.seek(0)
                    self.assertNotIn('Traceback', log.read())

    def test_both_urdf_fk_mass_and_inertia(self):
        import mujoco
        import numpy as np
        from scipy.spatial.transform import Rotation
        from worker import setup
        for hand in setup('both'):
            with tempfile.TemporaryDirectory(dir=ROOT/'generated') as temp:
                root = ET.parse(prepare(hand.side, Path(temp))).getroot()
                data = mujoco.MjData(hand.model)
                rng = np.random.default_rng(2026)
                maximum = 0.
                lo, hi = hand.model.actuator_ctrlrange.T
                for _ in range(20):
                    q = rng.uniform(lo, hi)
                    data.qpos[hand.ik.all_qadr] = q
                    mujoco.mj_forward(hand.model, data)
                    poses = {'base_link': np.eye(4)}
                    for link in root.findall('link'):
                        bid = mujoco.mj_name2id(hand.model, mujoco.mjtObj.mjOBJ_BODY, link.get('name'))
                        inertia = link.find('inertial')
                        self.assertAlmostEqual(float(inertia.find('mass').get('value')), hand.model.body_mass[bid], places=9)
                    remaining = list(root.findall('joint'))
                    while remaining:
                        progressed = False
                        for joint in remaining[:]:
                            parent = joint.find('parent').get('link')
                            if parent not in poses:
                                continue
                            origin = joint.find('origin')
                            t = np.eye(4)
                            t[:3, :3] = Rotation.from_euler('xyz', list(map(float, origin.get('rpy').split()))).as_matrix()
                            t[:3, 3] = list(map(float, origin.get('xyz').split()))
                            motion = np.eye(4)
                            axis = np.array(list(map(float, joint.find('axis').get('xyz').split())))
                            motion[:3, :3] = Rotation.from_rotvec(axis*q[list(NAMES).index(joint.get('name'))]).as_matrix()
                            child = joint.find('child').get('link')
                            poses[child] = poses[parent]@t@motion
                            bid = mujoco.mj_name2id(hand.model, mujoco.mjtObj.mjOBJ_BODY, child)
                            maximum = max(maximum, np.max(np.abs(poses[child][:3, 3]-data.xpos[bid])),
                                np.max(np.abs(poses[child][:3, :3]-data.xmat[bid].reshape(3,3))))
                            inertia = root.find(f"link[@name='{child}']/inertial")
                            r = Rotation.from_euler('xyz', list(map(float, inertia.find('origin').get('rpy').split()))).as_matrix()
                            iq = Rotation.from_quat(hand.model.body_iquat[bid][[1,2,3,0]]).as_matrix()
                            diag = np.array([float(inertia.find('inertia').get(k)) for k in ['ixx','iyy','izz']])
                            np.testing.assert_allclose(r@np.diag(diag)@r.T,
                                iq@np.diag(hand.model.body_inertia[bid])@iq.T, atol=1e-12)
                            remaining.remove(joint)
                            progressed = True
                        self.assertTrue(progressed)
                self.assertLess(maximum, 1e-9)
                print('CURRENT_URDF_CHECK', hand.side, '20 poses, max_transform_error=', maximum)


if __name__ == '__main__':
    (ROOT/'outputs').mkdir(exist_ok=True)
    (ROOT/'generated').mkdir(exist_ok=True)
    unittest.main(verbosity=2)
