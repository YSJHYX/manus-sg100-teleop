"""Transport and routing regression checks without proprietary SDK or USB."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as Obj
import tempfile
import subprocess
import threading
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch

LINUX = Path(__file__).resolve().parents[1]


def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, LINUX / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sender = load('linux_manus_sender', 'manus_sender.py')
entry = load('linux_sim_entry', 'run.py')
from manus_skeleton_wire import decode


class LinuxSimulation(unittest.TestCase):
    def test_angles_keep_native_order_and_actual_sdk_metadata(self):
        packet = sender.angle_packet(range(40), 42, 1234, 1, '3.2.1')
        self.assertEqual(packet['data'][20:24], [20., 21., 22., 23.])
        self.assertEqual(packet['sdk_version'], '3.2.1')
        self.assertFalse(packet['isUserID'])
        json.dumps(packet, allow_nan=False)
        for values in ([0.] * 39, [float('nan')] * 40):
            with self.assertRaises(ValueError):
                sender.angle_packet(values, 42, 1, 1, '3.2.1')

    def test_wire_uses_node_ids_and_right_hand_metadata(self):
        nodes = [Obj(id=i, transform=Obj(position=Obj(x=.01*i, y=.02, z=.03))) for i in (17, 23)]
        hierarchy = [Obj(nodeId=i, parentId=17, chainType=5, side=2, fingerJointType=joint)
                     for i, joint in ((17, 1), (23, 5))]
        packet = sender.skeleton_packet(42, 1234, 55, 8, nodes, hierarchy, '3.2.1')
        decoded = decode(sender.encode_compact(packet, b'a' * 16, 8))
        self.assertEqual([n['id'] for n in decoded['nodes']], [17, 23])
        self.assertEqual(decoded['nodes'][1]['side'], 2)
        self.assertEqual(decoded['transport']['callback_seq'], 8)
        hierarchy[1].side = 1
        with self.assertRaises(ValueError):
            sender.skeleton_packet(42, 1, 1, 1, nodes, hierarchy, '3.2.1')

    def test_prefers_cpp_native_library_over_older_python_copy(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'Python/manus_sdk').mkdir(parents=True)
            cpp = root / 'C++/SDKClient/ManusSDK/lib/amd64'
            cpp.mkdir(parents=True)
            (cpp / 'libManusSDK-amd64.so').touch()
            py = root / 'Python/manus_sdk/linux/amd64'
            py.mkdir(parents=True)
            (py / 'libManusSDK-amd64.so').touch()
            with patch.object(sender.platform, 'machine', return_value='x86_64'):
                self.assertEqual(sender.sdk_paths(root), (root / 'Python', cpp))

    def test_integrated_version_fallback_still_rejects_explicit_mismatch(self):
        self.assertEqual(sender.resolve_version('', '', False, '3.2.1', 'integrated'), '3.2.1')
        for arguments in [('3.1.1', '3.2.1', False, '3.2.1', 'integrated'),
                          ('', '', False, '3.2.1', 'local'),
                          ('', '', False, '3.1.1', 'integrated'),
                          ('', '', False, None, 'integrated')]:
            with self.assertRaises(RuntimeError):
                sender.resolve_version(*arguments)

    def test_each_fixed_hand_script_and_override_rejection(self):
        for side in ('left', 'right', 'both'):
            script = LINUX / ('run_' + side + '.sh')
            result = subprocess.run(['bash', str(script), '--dry-run', '--sdk-root', '/sdk'],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            plan = json.loads(result.stdout)
            for command in plan.values():
                self.assertEqual(command[command.index('--hand') + 1], side)
            self.assertEqual(Path(plan['simulation'][2]),
                             LINUX / 'mujoco_runtime.py')
            for override in (['--hand', 'both'], ['--hand=left'], ['--ha', 'right']):
                rejected = subprocess.run(['bash', str(script), '--dry-run', *override],
                                          capture_output=True, text=True)
                self.assertNotEqual(rejected.returncode, 0)

    def calibration_sender(self, file, active, side='right'):
        instance = sender.Sender.__new__(sender.Sender)
        instance.args = Obj(hand=side, right_calibration=file, left_calibration=None,
                            right_id=None, left_id=None, startup_timeout=.2)
        instance.lock = threading.Lock()
        instance.gloves = {42: 'right'}
        instance.angles, instance.skeletons = {42: 'old'}, {42: 'old'}
        instance.read_calibration = lambda gid: active
        return instance

    def test_calibration_is_read_only_and_requires_exact_match(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'right.mcal'
            file.write_bytes(b'calibration payload')
            instance = self.calibration_sender(file, file.read_bytes())
            output = io.StringIO()
            with redirect_stdout(output):
                instance.verify_calibrations()
            record = json.loads(output.getvalue().split(' ', 1)[1])
            self.assertTrue(record['exact_match'])
            self.assertFalse(record['device_write'])
            self.assertEqual(instance.angles, {})
            self.assertGreater(instance.ready_after_ns, 0)
            instance = self.calibration_sender(file, b'other active calibration')
            with self.assertRaisesRegex(RuntimeError, 'differs'):
                instance.verify_calibrations()
            self.assertEqual(instance.angles, {42: 'old'})

    def test_right_calibration_is_not_used_for_left_mode(self):
        instance = self.calibration_sender(Path('/does/not/exist'), b'', side='left')
        instance.read_calibration = lambda gid: self.fail('Must not read right calibration in left mode')
        with redirect_stdout(io.StringIO()):
            instance.verify_calibrations()

    def test_original_runtime_remains_available_for_comparison(self):
        args = entry.parser().parse_args(['--runtime', 'original', '--sim-only'])
        _, sim = entry.commands(args)
        self.assertEqual(Path(sim[2]), LINUX.parent / 'simulation/shared/sg100/live_manus_sg100_hands.py')
        self.assertNotIn('--control-hz', sim)

    def test_new_entry_only_routes_to_simulation(self):
        args = entry.parser().parse_args(['--sdk-root', '/sdk', '--hand', 'both',
            '--left-id', '41', '--right-id', '42', '--angle-port', '6105', '--skeleton-port', '6106'])
        send, sim = entry.commands(args)
        for command in (send, sim):
            self.assertEqual(command[command.index('--hand')+1], 'both')
            self.assertIn('6105', command)
            self.assertIn('6106', command)
            self.assertNotIn('--execute', command)
            self.assertFalse(any('practical_operation' in value for value in command))
        self.assertIn('127.0.0.1', sim)


if __name__ == '__main__':
    unittest.main()
