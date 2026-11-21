"""CPU checks for the Linux Isaac path; no Kit, CUDA or glove initialization."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

import mujoco
import numpy as np

LINUX = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LINUX))
import run_isaac as entry
import isaac_worker as worker
from commands import Commands
from synthetic import emit, skeleton
from sg100_hands_core import geometry
from live_manus_sg100_hands import Hand
from coordinated_pinch import CoordinatedPinch
from sg100_hands_core import Streams


def ports(count):
    sockets = []
    try:
        for _ in range(count):
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(('127.0.0.1', 0))
            sockets.append(sock)
        return [s.getsockname()[1] for s in sockets]
    finally:
        for sock in sockets:
            sock.close()


class LinuxIsaacTests(unittest.TestCase):
    def test_protocol_and_hold_recovery_without_network_permissions(self):
        class Datagram:
            def __init__(self):
                self.inbox = []
            def bind(self, address):
                channels[address[1]] = self
            def setsockopt(self, *unused):
                pass
            def setblocking(self, *unused):
                pass
            def recvfrom(self, *unused):
                if not self.inbox:
                    raise BlockingIOError
                return self.inbox.pop(0), ('127.0.0.1', 12345)
            def sendto(self, raw, address):
                channels[address[1]].inbox.append(raw)
            def close(self):
                pass
        channels = {}
        with patch('sg100_hands_core.socket.socket', side_effect=lambda *a: Datagram()):
            streams = Streams('127.0.0.1', 5005, 5006)
        tx = Datagram()
        session = uuid.uuid4().bytes
        with tempfile.TemporaryDirectory() as folder:
            hands = worker.setup('both', Path(folder))
            emit(tx, 5005, 5006, 1, session, .3, 'both')
            streams.poll()
            now = time.monotonic()
            live = [worker.update_hand(h, streams, now) for h in hands]
            self.assertTrue(all(h['status'] == 'LIVE' for h in live))
            emit(tx, 5005, 5006, 2, session, .4, 'both', offset_ns=300_000_000)
            streams.poll()
            unsynced = [worker.update_hand(h, streams, time.monotonic()) for h in hands]
            self.assertTrue(all(h['status'] == 'UNSYNCED' for h in unsynced))
            held = [worker.update_hand(h, streams, time.monotonic()+1) for h in hands]
            self.assertTrue(all(h['status'] == 'STALE' for h in held))
            self.assertEqual([h['positions_rad'] for h in live], [h['positions_rad'] for h in held])
            emit(tx, 5005, 5006, 3, session, .5, 'both')
            streams.poll()
            recovered = [worker.update_hand(h, streams, time.monotonic()) for h in hands]
            self.assertTrue(all(h['status'] == 'LIVE' for h in recovered))
            tx.sendto(b'[]', ('127.0.0.1', 5005))
            tx.sendto(b'MSP1garbage', ('127.0.0.1', 5006))
            streams.poll()
            self.assertEqual(streams.bad, 2)
        streams.close()

    def test_venv_interpreter_keeps_symlink_path(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'venv/bin/python'
            exe.parent.mkdir(parents=True)
            exe.symlink_to(sys.executable)
            self.assertEqual(entry.python_path(str(exe)), str(exe))

    def test_local_plan_does_not_require_remote_transport_or_preview(self):
        a = entry.parser().parse_args(['--hand', 'both', '--left-id', '12', '--right-id', '34'])
        a.ik_python = a.isaac_python = sys.executable
        plan = entry.commands(a, Path('/tmp/isaac-example'))
        self.assertNotIn('--headless', plan['simulation'])
        for name in ('worker', 'sender'):
            for flag, value in (('--left-id', '12'), ('--right-id', '34'), ('--hand', 'both')):
                self.assertEqual(plan[name][plan[name].index(flag)+1], value)
        self.assertNotIn('--seconds', plan['sender'])
        self.assertNotIn('--seconds', plan['worker'])
        for cmd in plan.values():
            self.assertNotIn('--bridge-port', cmd)
            self.assertNotIn('--stream', cmd)
        self.assertEqual(plan['worker'][plan['worker'].index('--pinch-mode')+1], 'coordinated')

    def test_generated_models_match_linux_mapping_and_keep_shared_assets_read_only(self):
        shared = worker.MODEL
        before = {p: p.stat().st_mtime_ns for p in shared.rglob('*') if p.is_file()}
        with tempfile.TemporaryDirectory() as folder:
            hands = worker.setup('both', Path(folder))
            self.assertEqual([h.side for h in hands], ['left', 'right'])
            self.assertIsInstance(hands[1].ik, CoordinatedPinch)
            self.assertNotIsInstance(hands[0].ik, CoordinatedPinch)
            for actual in hands:
                model = mujoco.MjModel.from_xml_path(str(shared / 'sg100_hands' / f'scene_{actual.side}.xml'))
                expected = Hand(actual.side, model, actual.side)
                expected.config['ik_rate_hz'] = 100.
                if actual.side == 'right':
                    expected.ik = CoordinatedPinch(expected.ik, expected.guard)
                geo = geometry(skeleton(time.time_ns(), 1, actual.side, .6), actual.side)
                angle = np.array([10.,20.,20.,20.,0.,42.,33.,35.,0.,40.,31.,32.,0.,42.,34.,35.,0.,0.,0.,0.])
                class Frame:
                    def hand(self, *unused):
                        return 'LIVE', {'id': 42, 'geometry': geo}, angle
                now = time.monotonic()
                actual.last = expected.last = now - .01
                for step in range(5):
                    stamp = now + step * .01
                    expected.next = stamp
                    if isinstance(expected.ik, CoordinatedPinch):
                        expected.ik.previous_full = expected.command.copy()
                    expected.update(Frame(), stamp, False)
                    state = worker.update_hand(actual, Frame(), stamp)
                    self.assertEqual(state['status'], 'LIVE')
                    np.testing.assert_allclose(actual.command, expected.command, atol=1e-10, rtol=0)
            worker.write_reference(Path(folder) / 'fk.json', hands)
            ref = json.loads((Path(folder) / 'fk.json').read_text())
            self.assertEqual(set(ref['hands']), {'left', 'right'})
            self.assertTrue(all(len(v) == 14 for v in ref['hands'].values()))
        self.assertEqual(before, {p: p.stat().st_mtime_ns for p in shared.rglob('*') if p.is_file()})

    def test_local_worker_live_unsynced_stale_hold_recovery_and_socket_release(self):
        try:
            aa, ss, cp = ports(3)
        except PermissionError:
            self.skipTest('This session blocks loopback sockets; run on the desktop host')
        rx = Commands(cp, 'both')
        with tempfile.TemporaryDirectory() as folder:
            with (Path(folder) / 'worker.log').open('w+') as log:
                proc = subprocess.Popen([sys.executable, '-B', '-u', str(LINUX / 'isaac_worker.py'),
                    '--hand', 'both', '--angle-port', str(aa), '--skeleton-port', str(ss),
                    '--command-port', str(cp), '--output', folder], stdout=log, stderr=subprocess.STDOUT)
                sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    end = time.monotonic() + 15
                    while rx.poll() is None and time.monotonic() < end:
                        self.assertIsNone(proc.poll())
                        time.sleep(.02)
                    self.assertIsNotNone(rx.latest)
                    session, seq = uuid.uuid4().bytes, 0
                    def until(status, send=True, offset=0):
                        nonlocal seq
                        end = time.monotonic() + 5
                        while time.monotonic() < end:
                            self.assertIsNone(proc.poll())
                            if send:
                                seq += 1
                                emit(sender, aa, ss, seq, session, seq/90, 'both', offset_ns=offset)
                            packet = rx.poll()
                            if packet and all(h['status'] == status for h in packet['hands'].values()):
                                return packet
                            time.sleep(.01)
                        self.fail(f'Did not reach {status}: {rx.latest}')
                    until('LIVE')
                    until('UNSYNCED', offset=300_000_000)
                    held = until('STALE', send=False)
                    targets = {s: h['positions_rad'] for s, h in held['hands'].items()}
                    end = time.monotonic() + .15
                    while time.monotonic() < end:
                        self.assertEqual(targets, {s: h['positions_rad'] for s, h in rx.poll()['hands'].items()})
                        time.sleep(.01)
                    until('LIVE')
                    sender.sendto(b'[]', ('127.0.0.1', aa))
                    sender.sendto(b'MSP1garbage', ('127.0.0.1', ss))
                    until('LIVE')
                finally:
                    sender.close()
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    rx.close()
                    log.seek(0)
                    self.assertNotIn('Traceback', log.read())
        for port in (aa, ss, cp):
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.bind(('127.0.0.1', port))


if __name__ == '__main__':
    unittest.main()
