"""Check palm blocking and release without extra geometry dependencies."""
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
    final = []
    for q1,q2 in [(90,0),(90,-60),(90,0),(0,0)]:
        target = np.zeros(model.nu)
        target[guard.palm.aids] = np.deg2rad([q1,q2])
        for _ in range(130):
            command = guard.filter(target,.02)
            assert guard.clear(command)
            data.ctrl[:] = command
            for _ in range(20):
                mujoco.mj_step(model,data)
            assert np.isfinite(data.qpos).all()
        final.append(np.rad2deg(data.qpos[guard.palm.address]).tolist())
    assert final[0][0]<80, 'Dangerous straight-thumb target was not blocked'
    assert final[1][0]>80, 'Safe bent-thumb target was incorrectly locked'
    assert final[2][1]<-10, 'Thumb was allowed to straighten through palm'
    assert np.max(np.abs(final[3]))<.2, 'Unable to release'
    assert not any(w.number for w in data.warning)
    print(json.dumps(dict(result='PASS', physics_steps=10400,
                          actual_j1_j2_deg=final,
                          note='Sampled mesh map validation; offline FCL actual-mesh check is documented separately'),indent=2))


if __name__=='__main__':
    main()
