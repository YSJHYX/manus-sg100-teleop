"""Select native SG100 left/right/both; independent streams, IK and collision guards."""
import argparse
from collections import deque
import json
from pathlib import Path
import threading
import time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import mujoco
import numpy as np
from live_manus_sg100_direct import DirectMapper
from sg100_collision_guard import CollisionGuard
from sg100_state_recorder import StateRecorder
from sg100_hands_core import HandIK,Streams
from sg100_hands_models import build

ROOT=Path(__file__).resolve().parent


class Dashboard:
    def __init__(self,host,port):
        self.value={};self.lock=threading.Lock();outer=self
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path=='/state':
                    with outer.lock:payload=json.dumps(outer.value,ensure_ascii=False).encode()
                    kind='application/json'
                else:
                    payload='''<!doctype html><meta charset="utf-8"><title>SG100 hands</title><style>body{background:#151b24;color:#e6edf5;font:18px monospace;padding:24px}pre{white-space:pre-wrap}</style><h2>SG100 左手 / 右手 / 双手</h2><pre id="s">Waiting...</pre><script>setInterval(async()=>{try{s.textContent=JSON.stringify(await(await fetch('/state')).json(),null,2)}catch(e){}},200)</script>'''.encode();kind='text/html; charset=utf-8'
                self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer((host,port),Handler);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def update(self,value):
        with self.lock:self.value=value
    def close(self):self.server.shutdown();self.server.server_close();self.thread.join()


class Hand:
    def __init__(self,side,global_model,mode):
        self.side=side
        self.root=ROOT if side=='left' else ROOT/'sg100_hands/right'
        self.model=(global_model if mode!='both' else mujoco.MjModel.from_xml_path(str(ROOT/'sg100_hands'/f'control_{side}.xml')))
        config_path=ROOT/'sg100_thumb_ik.json' if side=='left' else self.root/'ik.json'
        map_path=ROOT/'manus_sg100_direct_map.json' if side=='left' else self.root/'angle_map.json'
        self.config=json.loads(config_path.read_text());self.mapping=json.loads(map_path.read_text())
        self.mapper=DirectMapper(self.model,self.mapping)
        self.ik=HandIK(self.model,self.config,side)
        self.guard=CollisionGuard(self.model,assets_root=self.root)
        self.command=self.mapper.initial.copy();self.report=None
        prefix=side+'_' if mode=='both' else ''
        self.aids=np.array([mujoco.mj_name2id(global_model,mujoco.mjtObj.mjOBJ_ACTUATOR,prefix+mujoco.mj_id2name(self.model,mujoco.mjtObj.mjOBJ_ACTUATOR,i)) for i in range(self.model.nu)])
        self.qadr=global_model.jnt_qposadr[global_model.actuator_trnid[self.aids,0]]
        if np.any(self.aids<0):raise ValueError('Missing hand actuator mapping')
        self.status='WAITING';self.last=time.monotonic();self.next=self.last;self.total=0;self.solve_ms=self.guard_ms=0.;self.solve_samples=[];self.guard_samples=[];self.frame=None
    def update(self,streams,now,paused):
        state,frame,values=streams.hand(self.side,now,self.config['stream_timeout_s'],self.config['max_pair_time_difference_s']);self.frame=frame
        self.status='PAUSED' if paused else state
        if self.status!='LIVE':self.last=now;self.next=now;return
        if now<self.next:return
        began=time.monotonic();desired=self.mapper.targets(values)
        solution,self.report=self.ik.solve(frame['geometry'],desired)
        self.solve_ms=(time.monotonic()-began)*1000
        dt=min(max(now-self.last,0.),.05)
        step=np.deg2rad(self.config['thumb_max_speed_deg_s'])*dt
        desired[self.ik.aids]=np.clip(self.command[self.ik.aids]+np.clip(solution-self.command[self.ik.aids],-step,step),self.ik.lo,self.ik.hi)
        began=time.monotonic();self.command=self.guard.filter(desired,dt);self.guard_ms=(time.monotonic()-began)*1000
        self.ik.previous=self.command[self.ik.aids].copy();self.total+=1;self.last=now;self.next=now+1/self.config['ik_rate_hz']
        self.solve_samples.append(self.solve_ms);self.guard_samples.append(self.guard_ms)
    def snapshot(self,data):
        f=self.frame or {}
        return dict(status=self.status,glove_id=f.get('id'),angles_received=f.get('angles',0),skeletons_received=f.get('skeletons',0),sequence_gaps=f.get('gaps',0),updates=self.total,ik_ms=round(self.solve_ms,3),guard_ms=round(self.guard_ms,3),collision_blocks=self.guard.blocked,mode=None if self.report is None else self.report['mode'],target_deg=np.rad2deg(self.command).round(2).tolist(),actual_deg=np.rad2deg(data.qpos[self.qadr]).round(2).tolist())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hand','--hands',choices=['left','right','both'])
    p.add_argument('--visual',choices=['original','lite'],default='original',help='Left visual mesh selection; right and physics unchanged')
    p.add_argument('--left-id',type=int);p.add_argument('--right-id',type=int)
    p.add_argument('--headless',action='store_true');p.add_argument('--no-web',action='store_true')
    p.add_argument('--host',default='0.0.0.0');p.add_argument('--angle-port',type=int,default=5005);p.add_argument('--skeleton-port',type=int,default=5006);p.add_argument('--web-port',type=int,default=8767)
    p.add_argument('--record',type=Path);p.add_argument('--record-hz',type=float,default=60);p.add_argument('--seconds',type=float,default=0)
    a=p.parse_args()
    if a.hand is None:
        choice=input('选择模式：1 左手 / 2 右手 / 3 双手 [1]: ').strip() or '1'
        if choice not in ['1','2','3']:p.error('Choose 1, 2 or 3')
        a.hand={'1':'left','2':'right','3':'both'}[choice]
    if a.angle_port==a.skeleton_port:p.error('UDP ports must differ')
    build(ROOT)
    scene_path=ROOT/'sg100_hands'/f'scene_{a.hand}.xml'
    if a.visual=='lite':
        from sg100_visual_lod import lite_scene
        scene_path=lite_scene(ROOT,a.hand)
    print('Loading',a.hand,'model; visual=',a.visual,flush=True)
    model=mujoco.MjModel.from_xml_path(str(scene_path));data=mujoco.MjData(model)
    sides=['left','right'] if a.hand=='both' else [a.hand]
    hands=[Hand(side,model,a.hand) for side in sides]
    for hand in hands:data.ctrl[hand.aids]=hand.command
    mujoco.mj_forward(model,data)
    viewer=web=streams=recorder=None;keys=deque();paused=False
    camera=dict(lookat=[0,-.025,.105],distance=1.05 if a.hand=='both' else .45,azimuth=90,elevation=-8)
    try:
        streams=Streams(a.host,a.angle_port,a.skeleton_port,{'left':a.left_id,'right':a.right_id})
        if not a.no_web:
            web=Dashboard(a.host,a.web_port);print(f'Hands dashboard: http://localhost:{web.server.server_port}/',flush=True)
        if a.record:
            recorder=StateRecorder(a.record,model,ROOT,{'mode':a.hand,'hands':{h.side:h.config for h in hands}}, {h.side:h.mapping for h in hands},a.record_hz)
            recorder.meta['camera']=camera;recorder.meta['hand_modes']=sides;recorder.meta['visual_lod']=a.visual;recorder.write_meta()
        if not a.headless:
            from mujoco import viewer as mjviewer
            viewer=mjviewer.launch_passive(model,data,key_callback=keys.append)
            with viewer.lock():
                viewer.cam.lookat[:]=camera['lookat']
                for name in ['distance','azimuth','elevation']:setattr(viewer.cam,name,camera[name])
                viewer.opt.geomgroup[3]=0;viewer.opt.sitegroup[5]=0
        print(f'HANDS {a.hand}; UDP {a.angle_port}/{a.skeleton_port}; auto glove IDs; P=pause. Finger markers hidden.',flush=True)
        start=previous=time.monotonic();next_report=start;accumulator=0.;steps=0;clipped=0.;old_totals={h.side:0 for h in hands};last_report=start;last_status={};record_times=[]
        while viewer is None or viewer.is_running():
            now=time.monotonic()
            if a.seconds and now-start>=a.seconds:break
            wall=now-previous;previous=now;clipped+=max(0,wall-.05);accumulator+=min(wall,.05)
            while keys:
                if keys.popleft() in [ord('p'),ord('P')]:paused=not paused
            streams.poll()
            for hand in hands:
                hand.update(streams,now,paused);data.ctrl[hand.aids]=hand.command
                if last_status.get(hand.side)!=hand.status:
                    print(hand.side.upper(),hand.status,'glove',None if hand.frame is None else hand.frame['id'],flush=True);last_status[hand.side]=hand.status
            while accumulator>=model.opt.timestep:mujoco.mj_step(model,data);steps+=1;accumulator-=model.opt.timestep
            if recorder:
                t=time.monotonic();recorder.observe(data,('LIVE' if any(h.status=='LIVE' for h in hands) else 'HOLD')+' '+','.join(h.side+'='+h.status for h in hands));record_times.append((time.monotonic()-t)*1000)
            if viewer:viewer.sync()
            now=time.monotonic()
            if now>=next_report:
                snapshot={h.side:h.snapshot(data) for h in hands};snapshot.update(mode=a.hand,visual_lod=a.visual,bad_packets=streams.bad,last_error=streams.last_error,wall_s=round(now-start,3),sim_s=round(data.time,3),physics_steps_per_wall_s=round(steps/max(now-start,1e-9),2),sim_time_clipped_s=round(clipped,4))
                for hand in hands:
                    hz=(hand.total-old_totals[hand.side])/max(now-last_report,1e-9);old_totals[hand.side]=hand.total
                    snapshot[hand.side]['control_hz_1s']=round(hz,2)
                    if hand.solve_samples:snapshot[hand.side]['ik_p95_ms_1s']=round(float(np.percentile(hand.solve_samples,95)),3);hand.solve_samples.clear()
                    if hand.guard_samples:snapshot[hand.side]['guard_p95_ms_1s']=round(float(np.percentile(hand.guard_samples,95)),3);hand.guard_samples.clear()
                if record_times:snapshot['record_p95_ms_1s']=round(float(np.percentile(record_times,95)),3);record_times.clear()
                if web:web.update(snapshot)
                print(json.dumps(snapshot,ensure_ascii=False),flush=True);next_report=now+1;last_report=now
            time.sleep(.002)
    finally:
        if recorder:
            recorder.meta['glove_ids']={h.side:None if h.frame is None else h.frame['id'] for h in hands};recorder.close()
        if streams:streams.close()
        if viewer:viewer.close()
        if web:web.close()

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
