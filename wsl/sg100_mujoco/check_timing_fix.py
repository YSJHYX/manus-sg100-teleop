"""Compare optimized IK and guard against their original computations on this model."""
import argparse
import json
from pathlib import Path
import time

import mujoco
import numpy as np
from sg100_thumb_ik import ThumbIK
from sg100_collision_guard import CollisionGuard


def legacy_class(path, name, edits):
    text=path.read_text()
    for old,new in edits:
        if text.count(old)!=1:raise ValueError('Unexpected optimized source: '+repr(old))
        text=text.replace(old,new)
    space={'__name__':'sg100_timing_legacy','__file__':str(path)}
    exec(compile(text,str(path),'exec'),space)
    return space[name]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model-binary',type=Path)
    a=p.parse_args();root=Path(__file__).resolve().parent
    model=(mujoco.MjModel.from_binary_path(str(a.model_binary)) if a.model_binary
           else mujoco.MjModel.from_xml_path(str(root/'scene_contact.xml')))
    config=json.loads((root/'sg100_thumb_ik.json').read_text())
    LegacyIK=legacy_class(root/'sg100_thumb_ik.py','ThumbIK',[
        ('        mujoco.mj_kinematics(self.model, self.work)\n        mujoco.mj_comPos(self.model, self.work)',
         '        mujoco.mj_forward(self.model, self.work)'),
        ('            mujoco.mj_kinematics(self.model, self.work)\n            mujoco.mj_comPos(self.model, self.work)',
         '            mujoco.mj_forward(self.model, self.work)')])
    LegacyGuard=legacy_class(root/'sg100_collision_guard.py','CollisionGuard',[
        ('        # The palm lookup depends only on qpos: reject unsafe targets first.\n        if not self.palm.clear(self.work):\n            self.last_pair = self.palm.last_pair\n            return False\n        mujoco.mj_fwdPosition(self.model, self.work)\n',
         '        mujoco.mj_fwdPosition(self.model, self.work)\n        if not self.palm.clear(self.work):\n            self.last_pair = self.palm.last_pair\n            return False\n')])
    old,new=LegacyIK(model,config),ThumbIK(model,config)
    rng=np.random.default_rng(315)
    qa=model.jnt_qposadr[model.actuator_trnid[:,0]]
    low,high=model.actuator_ctrlrange.T
    full,kin=mujoco.MjData(model),mujoco.MjData(model)
    j1,j2=np.zeros((3,model.nv)),np.zeros((3,model.nv))
    for _ in range(80):
        q=rng.uniform(low,high)
        full.qpos[qa]=kin.qpos[qa]=q
        mujoco.mj_forward(model,full)
        mujoco.mj_kinematics(model,kin);mujoco.mj_comPos(model,kin)
        for finger in ['thumb','index','middle','ring']:
            np.testing.assert_allclose(old.tip(full,finger),new.tip(kin,finger),atol=1e-12,rtol=0)
        point=old.tip(full,'thumb');body=old.tips['thumb'][0]
        mujoco.mj_jac(model,full,j1,None,point,body)
        mujoco.mj_jac(model,kin,j2,None,point,body)
        np.testing.assert_allclose(j1,j2,atol=1e-12,rtol=0)
    before,after=[],[]
    max_q=0.
    # Includes transitions between full open/close target configurations.
    for i in range(36):
        q=rng.uniform(low,high) if i%3 else (low if i%2 else high).copy()
        full.qpos[qa]=q;mujoco.mj_kinematics(model,full)
        tips={f:old.tip(full,f).copy() for f in ['thumb','index','middle','ring']}
        if i%4==0:tips['thumb']+=np.array([.035,.02,-.025])
        geometry=dict(origin=old.origin.copy(),basis=np.eye(3),thumb_length=old.robot_thumb_length,tips=tips)
        t=time.perf_counter();q1,r1=old.solve(geometry,q);before.append((time.perf_counter()-t)*1000)
        t=time.perf_counter();q2,r2=new.solve(geometry,q);after.append((time.perf_counter()-t)*1000)
        np.testing.assert_allclose(q1,q2,atol=1e-9,rtol=0)
        assert r1['solver_nfev']==r2['solver_nfev']
        np.testing.assert_allclose(r1['target_m'],r2['target_m'],atol=1e-12,rtol=0)
        max_q=max(max_q,float(np.max(np.abs(q1-q2))))
    original,optimized=LegacyGuard(model),CollisionGuard(model)
    guard_times=[[],[]]
    for i in range(120):
        desired=(high if i<40 else low if i<80 else np.zeros(model.nu)).copy()
        t=time.perf_counter();a1=original.filter(desired,.02);guard_times[0].append((time.perf_counter()-t)*1000)
        t=time.perf_counter();a2=optimized.filter(desired,.02);guard_times[1].append((time.perf_counter()-t)*1000)
        np.testing.assert_array_equal(a1,a2)
        assert optimized.clear(a2)
    print(json.dumps(dict(result='PASS',mujoco=mujoco.__version__,kinematics_poses=80,IK_comparisons=36,
        max_solution_difference_rad=max_q,guard_updates=120,
        IK_before_median_ms=float(np.median(before)),IK_after_median_ms=float(np.median(after)),
        IK_before_p95_ms=float(np.percentile(before,95)),IK_after_p95_ms=float(np.percentile(after,95)),
        guard_before_p95_ms=float(np.percentile(guard_times[0],95)),
        guard_after_p95_ms=float(np.percentile(guard_times[1],95))),indent=2))

if __name__=='__main__':main()
