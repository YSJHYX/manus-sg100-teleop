"""Check visual LOD physics equality; optionally compare rendered frames."""
from pathlib import Path
import argparse,json,time
import numpy as np
import mujoco
from sg100_hands_models import build
from sg100_visual_lod import lite_scene
ROOT=Path(__file__).resolve().parent


def check_models(original,lite):
    assert (original.nq,original.nv,original.nu,original.ngeom)==(lite.nq,lite.nv,lite.nu,lite.ngeom)
    same=['body_pos','body_quat','body_mass','body_inertia','body_ipos','body_iquat','jnt_pos','jnt_axis','jnt_range','jnt_limited','dof_damping','dof_armature','actuator_trnid','actuator_ctrlrange','actuator_forcerange','actuator_gainprm','actuator_biasprm','actuator_dynprm','geom_contype','geom_conaffinity','geom_friction','geom_solref','geom_solimp','geom_margin','geom_gap','geom_condim','geom_rgba','geom_matid','exclude_signature']
    for name in same:np.testing.assert_array_equal(getattr(original,name),getattr(lite,name),err_msg=name)
    for name in ['timestep','gravity','iterations','tolerance','integrator','disableflags','enableflags']:
        np.testing.assert_array_equal(getattr(original.opt,name),getattr(lite.opt,name),err_msg='opt.'+name)
    collision=(original.geom_contype!=0)|(original.geom_conaffinity!=0)
    for name in ['geom_type','geom_pos','geom_quat','geom_size','geom_rbound','geom_aabb']:
        np.testing.assert_array_equal(getattr(original,name)[collision],getattr(lite,name)[collision],err_msg=name)
    for gid in np.flatnonzero(collision):
        if original.geom_type[gid]!=mujoco.mjtGeom.mjGEOM_MESH:continue
        a=int(original.geom_dataid[gid]);b=int(lite.geom_dataid[gid]);nv=int(original.mesh_vertnum[a]);nf=int(original.mesh_facenum[a])
        assert nv==lite.mesh_vertnum[b] and nf==lite.mesh_facenum[b]
        for name,start,size in [('mesh_vert','mesh_vertadr',nv),('mesh_face','mesh_faceadr',nf)]:
            np.testing.assert_array_equal(getattr(original,name)[getattr(original,start)[a]:getattr(original,start)[a]+size],getattr(lite,name)[getattr(lite,start)[b]:getattr(lite,start)[b]+size])
    a=mujoco.MjData(original);b=mujoco.MjData(lite);rng=np.random.default_rng(20261024);error=0.
    for block in range(20):
        target=rng.uniform(original.actuator_ctrlrange[:,0],original.actuator_ctrlrange[:,1])*.6
        for step in range(100):
            a.ctrl[:]=b.ctrl[:]=target;mujoco.mj_step(original,a);mujoco.mj_step(lite,b)
            error=max(error,float(np.max(np.abs(a.qpos-b.qpos))),float(np.max(np.abs(a.qvel-b.qvel))))
            assert a.ncon==b.ncon
    assert error<1e-10,error
    return dict(physics_steps=2000,max_state_difference=error,collision_meshes_identical=True,physics_settings_identical=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--hand',choices=['left','both'],default='left');p.add_argument('--render',action='store_true');a=p.parse_args()
    build(ROOT);paths=[ROOT/'sg100_hands'/f'scene_{a.hand}.xml',lite_scene(ROOT,a.hand)]
    models=[];report={}
    for name,path in zip(['original','lite'],paths):
        t=time.perf_counter();m=mujoco.MjModel.from_xml_path(str(path));elapsed=time.perf_counter()-t;models.append(m)
        report[name]=dict(load_s=round(elapsed,3),compiled_mesh_faces=int(m.mesh_facenum.sum()),model_mib=round(mujoco.mj_sizeModel(m)/1024**2,2))
        print(name,json.dumps(report[name]),flush=True)
    report.update(check_models(*models));print('PHYSICS PASS: 2000 steps, identical collision meshes and physical settings.',flush=True)
    if a.render:
        for name,m in zip(['original','lite'],models):
            d=mujoco.MjData(m);mujoco.mj_forward(m,d);camera=mujoco.MjvCamera();camera.lookat[:]=[0,-.025,.105];camera.distance=1.05 if a.hand=='both' else .45;camera.azimuth=90;camera.elevation=-8
            opt=mujoco.MjvOption();opt.geomgroup[3]=0;opt.sitegroup[5]=0;times=[]
            with mujoco.Renderer(m,height=600,width=960) as r:
                for i in range(35):
                    t=time.perf_counter();r.update_scene(d,camera=camera,scene_option=opt);r.render()
                    if i>=5:times.append((time.perf_counter()-t)*1000)
            report[name]['frame_median_ms']=round(float(np.median(times)),3);report[name]['frame_p95_ms']=round(float(np.percentile(times,95)),3)
    report.update(result='PASS',mujoco=mujoco.__version__,hand=a.hand)
    out=ROOT/'logs';out.mkdir(exist_ok=True);path=out/('visual_lite_check_'+a.hand+'.json');path.write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2),flush=True);print('Report:',path,flush=True)

if __name__=='__main__':main()
