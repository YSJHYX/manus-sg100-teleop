"""Native models, anatomical handedness, ID/channel isolation and right guard regression."""
from pathlib import Path
import copy,json,socket,time
import mujoco
import numpy as np
from sg100_hands_models import build
from sg100_hands_core import Streams,geometry,HandIK
from sg100_collision_guard import CollisionGuard

ROOT=Path(__file__).resolve().parent


def sample_packet(side,gid,stamp=None):
    nodes=[]
    def add(chain,joint,position):
        p=np.asarray(position,float)*np.array([-1,1,1]) if side=='right' else np.asarray(position,float)
        nodes.append(dict(id=len(nodes),parent_id=0,chain_type=chain,finger_joint_type=joint,side=1 if side=='left' else 2,position_m=p.tolist()))
    add(13,0,[0,0,0]);add(7,2,[0,0,.06]);add(6,2,[-.025,0,.06]);add(8,2,[.025,0,.06])
    for j,p in [(1,[-.04,0,.025]),(2,[-.055,0,.04]),(4,[-.07,0,.06]),(5,[-.085,0,.10])]:add(5,j,p)
    for c,x in [(6,-.025),(7,0),(8,.025)]:add(c,5,[x,0,.15])
    return dict(type='manus_raw_skeleton_v1',id=gid,timestamp_ns=stamp or time.time_ns(),nodes=nodes,coordinate_system=dict(world=True,unit='meter',view='XFromViewer',up='PositiveZ',handedness='right'),callback_seq=1,sdk_publish_time_raw=1)


def main():
    build(ROOT);models={}
    for side,n in [('left',11),('right',11),('both',22)]:
        model=mujoco.MjModel.from_xml_path(str(ROOT/'sg100_hands'/f'scene_{side}.xml'))
        assert model.nq==model.nu==n
        data=mujoco.MjData(model);mujoco.mj_forward(model,data)
        assert data.ncon==0,(side,data.ncon)
        assert np.isfinite(data.qpos).all()
        if side=='right':models['right']=model
        print('MODEL PASS',side,n,flush=True)
    left=sample_packet('left',101);right=sample_packet('right',202,left['timestamp_ns'])
    gl,gr=geometry(left,'left'),geometry(right,'right')
    for f in gl['tips']:
        np.testing.assert_allclose(gl['basis'].T@(gl['tips'][f]-gl['origin']),gr['basis'].T@(gr['tips'][f]-gr['origin']),atol=1e-12)
    stream=Streams('127.0.0.1',0,0);sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    for sk,values in [(left,[10]*20+[999]*20),(right,[888]*20+[25]*20)]:
        sock.sendto(json.dumps(dict(id=sk['id'],timestamp_ns=sk['timestamp_ns'],isUserID=False,data=values)).encode(),stream.sockets[0].getsockname())
        sock.sendto(json.dumps(sk).encode(),stream.sockets[1].getsockname())
    stream.poll()
    assert stream.hand('left',time.monotonic())[2].tolist()==[10]*20
    assert stream.hand('right',time.monotonic())[2].tolist()==[25]*20
    # Expire only the right stream: the left must remain LIVE.
    stream.frames[202]['skeleton_rx']=time.monotonic()-1
    assert stream.hand('right',time.monotonic())[0]=='STALE'
    assert stream.hand('left',time.monotonic())[0]=='LIVE'
    fake=copy.deepcopy(left);fake['id']=303
    sock.sendto(json.dumps(fake).encode(),stream.sockets[1].getsockname());stream.poll()
    assert stream.hand('left',time.monotonic())[0].startswith('AMBIGUOUS')
    stream.selected['left']=101;assert stream.hand('left',time.monotonic())[0]=='LIVE'
    sock.close();stream.close();print('STREAM PASS: separate IDs, native40 slices, handedness, independent stale and ambiguity',flush=True)
    model=models['right'];data=mujoco.MjData(model);guard=CollisionGuard(model,assets_root=ROOT/'sg100_hands/right')
    poses=[np.zeros(11),model.actuator_ctrlrange[:,1],model.actuator_ctrlrange[:,0],np.zeros(11)]
    minimum=0.
    for pose in poses:
        for _ in range(100):
            before=guard.previous.copy();data.ctrl[:]=guard.filter(pose,.02)
            assert guard.clear(data.ctrl)
            assert np.max(np.abs(data.ctrl-before))<=np.deg2rad(180)*.02+1e-10
            for _ in range(20):
                mujoco.mj_step(model,data);minimum=min(minimum,min((float(c.dist) for c in data.contact),default=0.))
            assert guard.palm.clear(data),(guard.palm.last_pair,data.qpos[:3].tolist())
            assert np.isfinite(data.qpos).all()
    assert -minimum<.0005
    assert not any(w.number for w in data.warning)
    print(json.dumps(dict(result='PASS',mujoco=mujoco.__version__,right_physics_steps=8000,max_contact_penetration_mm=-minimum*1000,blocked_updates=guard.blocked),indent=2),flush=True)

if __name__=='__main__':main()
