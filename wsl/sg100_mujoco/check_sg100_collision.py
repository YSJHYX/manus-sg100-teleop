"""Headless collision regression; run in the same environment as the live hand."""
import json
from pathlib import Path

import mujoco
import numpy as np

from sg100_collision_guard import CollisionGuard


def main():
    root = Path(__file__).resolve().parent
    model = mujoco.MjModel.from_xml_path(str(root/'scene_contact.xml'))
    data = mujoco.MjData(model)
    guard = CollisionGuard(model)
    mujoco.mj_forward(model, data)
    assert data.ncon == 0, 'Initial pose must have no modeled contacts'
    rng = np.random.default_rng(42)
    poses = [np.zeros(model.nu), model.actuator_ctrlrange[:, 1].copy(),
             model.actuator_ctrlrange[:, 0].copy()]
    poses += [rng.uniform(model.actuator_ctrlrange[:, 0], model.actuator_ctrlrange[:, 1])
              for _ in range(15)]
    minimum, times, contacts = 0.0, [], 0
    for pose in poses:
        for _ in range(65):
            before = guard.previous.copy()
            data.ctrl[:] = guard.filter(pose, .02)
            times.append(guard.last_ms)
            assert np.max(np.abs(data.ctrl-before)) <= np.deg2rad(180)*.02+1e-10
            assert guard.clear(data.ctrl), 'Guard returned a colliding target'
            for _ in range(20):
                mujoco.mj_step(model, data)
                minimum = min(minimum, min((float(c.dist) for c in data.contact), default=0))
                contacts = max(contacts, data.ncon)
            assert np.isfinite(data.qpos).all()
    assert guard.blocked > 0, 'Test did not exercise collision blocking'
    assert -minimum < .0005, 'Actual penetration exceeded 0.5 mm'
    assert not any(w.number for w in data.warning), 'MuJoCo solver warning'
    for _ in range(150):
        data.ctrl[:] = guard.filter(np.zeros(model.nu), .02)
        for _ in range(20):
            mujoco.mj_step(model, data)
    assert np.max(np.abs(data.qpos)) < np.deg2rad(.2), 'Unable to reopen'
    previous = guard.previous.copy()
    try:
        guard.filter(np.full(model.nu, np.nan), .02)
    except ValueError:
        pass
    else:
        raise AssertionError('NaN target was accepted')
    np.testing.assert_array_equal(previous, guard.previous)
    print(json.dumps(dict(result='PASS', mujoco=mujoco.__version__, poses=len(poses),
                          target_updates=len(times), physics_steps=len(times)*20+3000,
                          blocked_updates=guard.blocked, max_contacts=contacts,
                          max_penetration_mm=max(0., -minimum*1000),
                          guard_p95_ms=float(np.percentile(times, 95)),
                          guard_max_ms=max(times)), indent=2))


if __name__ == '__main__':
    main()
