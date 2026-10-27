"""Offline numerical checks; no SDK, UDP, serial or physical device."""
from pathlib import Path
import copy,json,time
import numpy as np
from fixed_retarget_constrained import Retarget,geometry,rotation
ROOT=Path(__file__).resolve().parent

def packet():
    f={(13,0):[0,0,0],(7,2):[0,0,.08],(6,2):[.025,0,.075],(8,2):[-.025,0,.075],
       (5,1):[.025,0,.025],(5,2):[.045,0,.035],(5,4):[.065,0,.055],(5,5):[.085,0,.075],
       (6,5):[.025,0,.17],(7,5):[0,0,.18],(8,5):[-.025,0,.17]}
    return {'type':'manus_raw_skeleton_v1','id':1805207501,'coordinate_system':{'world':True,'unit':'meter','view':'XFromViewer','up':'PositiveZ','handedness':'right'},'nodes':[{'id':i,'side':2,'chain_type':k[0],'finger_joint_type':k[1],'position_m':v} for i,(k,v) in enumerate(f.items())]}

def main():
    r=Retarget(ROOT/'right_hand_constrained.json');r.j2_gain=1.0;r.j2_offset_deg=0.0;  # Isolate raw IK accuracy; gain tested by test_j2_gain.py.
    rng=np.random.default_rng(43)
    assert np.allclose(np.rad2deg(r.lo[:3]),[0,-150,-30])
    assert np.allclose(np.rad2deg(r.hi[:3]),[125,r.config['joints'][1]['max_deg'],90])
    assert np.allclose(np.rad2deg(r.hi),[125,r.config['joints'][1]['max_deg'],90,0,125,90,125,90,15,125,90])
    # Large finite glove inputs saturate the new finger caps, not the old 90/60 caps.
    saturated=np.rad2deg(r.direct(np.full(20,100.)))
    for i in (4,5,6,7,9,10):
        assert abs(saturated[i]-np.rad2deg(r.hi[i]))<1e-8
    jacerr=0
    for _ in range(80):
        q=rng.uniform(r.lo[:3],r.hi[:3]);_,J=r.model.thumb(q)
        numeric=np.column_stack([(r.model.thumb(q+np.eye(3)[i]*1e-6)[0]-r.model.thumb(q-np.eye(3)[i]*1e-6)[0])/2e-6 for i in range(3)])
        jacerr=max(jacerr,float(np.max(np.abs(J-numeric))))
    assert jacerr<1e-8
    fits=[];times=[];below90=0
    for q in [np.deg2rad([110,-120,20]),np.deg2rad([120,-145,50])]+[rng.uniform(r.lo[:3]+.01,r.hi[:3]-.01) for _ in range(60)]:
        target=r.model.thumb(q)[0];g=geometry(packet(),r.config['glove_id'])
        scale=r.model.thumb_length/g['thumb_length']*r.mult
        g['tips']['thumb']=g['origin']+g['basis']@((target-r.model.origin)/scale)
        for i,f in enumerate(('index','middle','ring')):g['tips'][f]=g['tips']['thumb']+np.array([.1+i*.01,0,0])
        r.previous=None;t=time.perf_counter();cmd,report=r.solve(g,np.zeros(20));times.append((time.perf_counter()-t)*1000)
        assert np.all(cmd>=np.rad2deg(r.lo)-1e-7) and np.all(cmd<=np.rad2deg(r.hi)+1e-7)
        actual_fit=np.linalg.norm(r.model.thumb(np.deg2rad(cmd[:3]))[0]-target)*1000
        assert abs(actual_fit-report['fit_error_mm'])<1e-8
        assert actual_fit<2,(cmd,actual_fit)
        fits.append(actual_fit);below90+=int(cmd[1]<-90)
    assert below90>0
    # Same goal: the old post-solve offset changes FK; no offset preserves the solved pose.
    cmd=np.deg2rad([80,-60,15]);target=r.model.thumb(cmd)[0]
    shifted=cmd.copy();shifted[1]=np.deg2rad(max(-90,-60-40))
    legacy_error=float(np.linalg.norm(r.model.thumb(shifted)[0]-target)*1000)
    assert legacy_error>1
    # Unreachable target remains bounded, without silently relaxing J2 constraint.
    g=geometry(packet(),r.config['glove_id']);g['tips']['thumb']+=np.array([1,1,1]);out,report=r.solve(g,np.zeros(20))
    assert -150<=out[1]<=-40 and np.isfinite(out).all()
    # Rigid hand translation/rotation does not change anatomical target.
    p=packet();a=geometry(p,p['id']);direct=r.direct(np.zeros(20));t0,_=r.make_target(a,direct)
    R=rotation(np.array([1.,0.,0.]),.7)
    for n in p['nodes']:n['position_m']=(R@np.asarray(n['position_m'])+np.array([.2,.1,-.3])).tolist()
    t1,_=r.make_target(geometry(p,p['id']),direct);assert np.max(np.abs(t0-t1))<1e-10
    result=dict(result='PASS',tested_j2_gain=1.0,jacobian_samples=80,jacobian_max_difference=jacerr,reachable_targets=len(fits),max_goal_fit_mm=max(fits),solutions_J2_below_minus90=below90,old_offset_example_error_mm=legacy_error,solve_median_ms=float(np.median(times)),solve_p95_ms=float(np.percentile(times,95)),physical_validation=False)
    print(json.dumps(result,indent=2))
    output=ROOT/'logs';output.mkdir(exist_ok=True)
    (output/'math_validation.json').write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
