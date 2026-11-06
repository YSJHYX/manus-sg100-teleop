"""J2 bound is part of IK, with no post-solve angle modification or preference."""
import copy,json,tempfile
from pathlib import Path
import numpy as np
from fixed_retarget_constrained import Retarget
from test_constrained import packet,geometry
ROOT=Path(__file__).resolve().parent

def main():
 cfg=json.loads((ROOT/'right_hand_constrained.json').read_text());rng=np.random.default_rng(65)
 with tempfile.TemporaryDirectory() as d:
  def make(cap,**settings):
   c=copy.deepcopy(cfg);c['joints'][1]['max_deg']=cap;c['thumb_ik'].update(settings)
   c['thumb_ik']['model_file']=str((ROOT/c['thumb_ik']['model_file']).resolve())
   p=Path(d)/'config.json';p.write_text(json.dumps(c));return Retarget(p)
  worst=0.;count=0
  for cap in (-65,-40):
   r=make(cap);geo=geometry(packet(),cfg['glove_id']);scale=r.model.thumb_length/geo['thumb_length']*r.mult
   for i in range(60):
    q=rng.uniform(r.lo[:3],r.hi[:3]);target=r.model.thumb(q)[0]
    if i>=50:target=r.model.origin+np.array([.5,.3,-.4])
    g=copy.deepcopy(geo);g['tips']['thumb']=g['origin']+g['basis']@((target-r.model.origin)/scale)
    cmd,report=r.solve(g,np.zeros(20));count+=1
    np.testing.assert_array_equal(cmd[:3],report['ik_solution_deg'])
    np.testing.assert_allclose(r.previous,np.deg2rad(cmd[:3]),atol=1e-12)
    assert -150-1e-8<=cmd[1]<=cap+1e-8
    assert report['j2_policy']=='hard_bound' and report['j2_upper_deg']==cap
    assert 'preference_attempts' not in report
    error=np.linalg.norm(r.model.thumb(np.deg2rad(cmd[:3]))[0]-target)*1000
    assert abs(error-report['fit_error_mm'])<1e-8
    if i<50:worst=max(worst,error)
  for cap,settings in [(-25,{}),(-90,{}),(-65,{'j2_gain':1.2}),(-65,{'j2_offset_deg':-25}),(-65,{'j2_preference_weight_mm_per_rad':3})]:
   try:make(cap,**settings)
   except ValueError:pass
   else:raise AssertionError('Invalid/legacy configuration accepted')
 print(json.dumps(dict(result='PASS',samples=count,upper_bounds_tested=[-65,-40],no_post_IK_edits=True,no_soft_preference=True,finite_bounded_unreachable_targets=True,max_reachable_fit_mm=worst,physical_validation=False),indent=2))
if __name__=='__main__':main()
