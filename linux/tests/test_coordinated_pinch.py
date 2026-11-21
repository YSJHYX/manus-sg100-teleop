"""Conservative envelope, original-mode parity and guarded pinch coordination."""
from pathlib import Path
import sys
import unittest
import numpy as np
import mujoco

LINUX = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(LINUX))
sys.path.insert(0, str(LINUX.parent / 'simulation/shared/sg100'))
from live_manus_sg100_hands import Hand
from coordinated_pinch import CoordinatedPinch

class CoordinatedPinchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = mujoco.MjModel.from_xml_path(str(
            LINUX.parent / 'simulation/shared/sg100/sg100_hands/scene_right.xml'))

    def make(self):
        hand = Hand('right', self.model, 'right')
        return hand, CoordinatedPinch(hand.ik, hand.guard)

    def fixed_target(self, base, finger, weight):
        def target(geometry, angle):
            base.work.qpos[base.all_qadr] = angle
            mujoco.mj_kinematics(base.model, base.work)
            mujoco.mj_comPos(base.model, base.work)
            point = base.tip(base.work, finger) + np.array([0, -.006, 0])
            return point, dict(pinch_finger=finger, pinch_weight=weight,
                free_target_m=point.tolist(), target_m=point.tolist(), mode='pinch '+finger)
        base.make_target = target

    def test_palm_envelope_is_inside_original_collision_map(self):
        hand, wrapper = self.make()
        data = mujoco.MjData(self.model)
        for q1 in np.linspace(hand.ik.lo[0], hand.ik.hi[0], 121):
            for fraction in (0., .25, .5, .9, 1.):
                q, _ = wrapper.envelope.physical(np.array([q1, fraction, 0., 0., 0.]))
                data.qpos[hand.guard.palm.address] = q[:2]
                self.assertTrue(hand.guard.palm.clear(data))

    def test_envelope_jacobian_matches_finite_difference(self):
        _, wrapper = self.make()
        z = np.array([1.234, .63, .2, .4, .5])
        _, jac = wrapper.envelope.physical(z)
        numerical = np.empty((5, 5))
        for i in range(5):
            a, b = z.copy(), z.copy()
            a[i] += 1e-7
            b[i] -= 1e-7
            numerical[:, i] = (wrapper.envelope.physical(a)[0] -
                                wrapper.envelope.physical(b)[0]) / 2e-7
        np.testing.assert_allclose(jac, numerical, atol=1e-7, rtol=1e-7)

    def test_index_and_free_branches_remain_original(self):
        for finger, weight in [('index', 1.), ('middle', 0.)]:
            reference, _ = self.make()
            hand, wrapper = self.make()
            self.fixed_target(reference.ik, finger, weight)
            self.fixed_target(hand.ik, finger, weight)
            command = np.deg2rad([0, 0, 0, 0, 30, 30, 20, 48, 10, 30, 20])
            expected, _ = reference.ik.solve(None, command.copy())
            actual_command = command.copy()
            actual, _ = wrapper.solve(None, actual_command)
            np.testing.assert_allclose(actual, expected, atol=1e-12, rtol=0)
            np.testing.assert_array_equal(actual_command, command)

    def test_coordination_keeps_limits_and_other_fingers(self):
        for finger in ('middle', 'ring'):
            hand, wrapper = self.make()
            self.fixed_target(hand.ik, finger, 1.)
            command = np.deg2rad([0, 0, 0, 0, 0, 10, 20, 48, 10, 20, 42])
            before = command.copy()
            thumb, report = wrapper.solve(None, command)
            self.assertTrue(report.get('coordination', {}).get('applied'), report)
            names = wrapper.FINGERS[finger]
            aids = [mujoco.mj_name2id(self.model, mujoco.mjtObj.mjOBJ_ACTUATOR, n+'_act') for n in names]
            unmodified = [i for i in range(self.model.nu) if i not in aids]
            np.testing.assert_array_equal(command[unmodified], before[unmodified])
            self.assertLessEqual(float(np.max(np.abs(command[aids]-before[aids]))),
                                 np.deg2rad(55)+1e-8)
            command[hand.ik.aids] = thumb
            self.assertTrue(hand.guard.clear(command))
            self.assertTrue(np.all(command >= self.model.actuator_ctrlrange[:, 0]-1e-8))
            self.assertTrue(np.all(command <= self.model.actuator_ctrlrange[:, 1]+1e-8))

    def test_no_safe_endpoint_falls_back_without_finger_override(self):
        hand, wrapper = self.make()
        self.fixed_target(hand.ik, 'middle', 1.)
        hand.guard.clear = lambda command: False
        command = np.deg2rad([0, 0, 0, 0, 0, 10, 20, 48, 10, 20, 42])
        before = command.copy()
        _, report = wrapper.solve(None, command)
        self.assertFalse(report['coordination']['applied'])
        np.testing.assert_array_equal(command, before)

if __name__ == '__main__':
    unittest.main()
