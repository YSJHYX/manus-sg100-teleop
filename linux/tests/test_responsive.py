"""Check timing boundaries and exact parity with original Windows packet encoding."""
import ctypes as C
import importlib.util
from pathlib import Path
import unittest

LINUX = Path(__file__).resolve().parents[1]

def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, LINUX / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

runtime = load('responsive_runtime', 'mujoco_runtime.py')
sender = load('responsive_sender', 'manus_sender.py')
from manus311_hands_sender import Angles as OriginalAngles
from manus311_bridge_base import ErgonomicsStream
from manus311_position_sender import RawSkeletonInfo, SkeletonNode, NodeInfo, encode_skeleton
from manus_skeleton_wire import encode

class ResponsiveRuntime(unittest.TestCase):
    def test_deadlines_skip_overruns_without_a_burst(self):
        clock = runtime.Deadline(100, 0)
        self.assertAlmostEqual(clock.advance(.003), .007)
        self.assertAlmostEqual(clock.advance(.035), .005)
        self.assertEqual(clock.skipped, 2)
        self.assertAlmostEqual(clock.next, .04)

    def test_original_control_class_is_imported_directly(self):
        self.assertEqual(Path(runtime.original.__file__).resolve(),
                         LINUX.parent / 'simulation/shared/sg100/live_manus_sg100_hands.py')
        self.assertEqual(runtime.original.Hand.__module__, 'live_manus_sg100_hands')

    def test_native40_payload_matches_original_windows_collector(self):
        stream = ErgonomicsStream()
        stream.dataCount = 1
        stream.publishTime.time = 99
        stream.data[0].id = 42
        for i in range(40):
            stream.data[0].data[i] = i * .125 - 2
        collector = OriginalAngles()
        collector.on_ergonomics(C.pointer(stream))
        old = collector.frames.get_nowait()
        new = sender.angle_packet(stream.data[0].data, 42, old['timestamp_ns'], 99, '3.2.1')
        for key in ('id', 'isUserID', 'data', 'timestamp_ns', 'sdk_publish_time_raw'):
            self.assertEqual(old[key], new[key])

    def test_msp1_bytes_match_original_windows_encoder(self):
        info = RawSkeletonInfo(42, 2)
        info.publishTime.time = 99
        nodes = (SkeletonNode * 2)()
        hierarchy = (NodeInfo * 2)()
        for i, (nid, joint) in enumerate(((17, 1), (23, 5))):
            nodes[i].id = nid
            nodes[i].transform.position.x = .01 * nid
            nodes[i].transform.position.y = .02
            nodes[i].transform.position.z = .03
            nodes[i].transform.rotation.w = 1
            nodes[i].transform.scale.x = nodes[i].transform.scale.y = nodes[i].transform.scale.z = 1
            hierarchy[i].nodeId = nid
            hierarchy[i].parentId = 17
            hierarchy[i].chainType = 5
            hierarchy[i].side = 2
            hierarchy[i].fingerJointType = joint
        old = encode_skeleton(info, nodes, hierarchy)
        old['callback_seq'] = 7
        new = sender.skeleton_packet(42, old['timestamp_ns'], 99, 7, nodes, hierarchy, '3.2.1')
        self.assertEqual(encode(old, b'a' * 16, 7), encode(new, b'a' * 16, 7))

if __name__ == '__main__':
    unittest.main()
