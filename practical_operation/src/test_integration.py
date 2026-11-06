"""Real Linux SDK + PTY fake hand + UDP glove; no physical hardware."""
import concurrent.futures,csv,json,math,os,pty,select,signal,socket,struct,subprocess,time,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
SDK=Path(os.environ['SG100_TEST_SDK_ROOT']).resolve()
SIGN=[1,1,-1,-1,1,-1,1,-1,-1,1,-1]
sys.path.insert(0,str(ROOT))
from fixed_retarget_constrained import fingerprint
CONFIG_PATH=ROOT/'right_hand_constrained.json'
FINGERPRINT=fingerprint(CONFIG_PATH.read_bytes())
CFG=json.loads(CONFIG_PATH.read_text())
def crc(data):
 c=0xffffffff
 for n in data:
  c^=n<<24
  for _ in range(8):c=((c<<1)^(0x04c11db7 if c&0x80000000 else 0))&0xffffffff
 return c^0xffffffff

def run(kind):
 master,slave=pty.openpty();udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
 probe=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);probe.bind(('127.0.0.1',0));udpport=probe.getsockname()[1];probe.close()
 folder=ROOT/'test_output'/kind;folder.mkdir(parents=True,exist_ok=True)
 args=[str(ROOT/'bin/sg100_right_all_linux'),'--sdk-root',str(SDK),'--config',str(CONFIG_PATH),'--port',os.ttyname(slave),'--udp-port',str(udpport),'--seconds','11']
 if kind in ('continuous','interrupt','input_lost'):args[-1]='0'
 if kind=='continuous':args=args[:-2] # Omit flag: default must also be unlimited.
 if kind!='preview':args+=['--execute']
 if kind!='missing_neutral':args+=['--near-neutral']
 modes=[0]*11;q=[600.]*11;commands=[];frames=[];buffer=b'';enabled=None;seq=0;last_send=0;sent_interrupt=False;last_active=None;plant_targets=[]
 begin=time.monotonic();latest_goal=None
 with (folder/'console.txt').open('w') as log:
  proc=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,cwd=folder)
  def response(cmd,data,addr=0xfd):
   msg=b'HM'+bytes([len(data),0xfe,addr,cmd])+data;os.write(master,msg+struct.pack('<I',crc(msg)))
  def status():
   now=time.monotonic();parts=[]
   for i in range(11):
    mode=modes[i];pos=q[i];cur=3
    if kind=='all_zero':pos=0;cur=0
    if kind=='mode_lost' and enabled and now-enabled>.5 and i==7:mode=1
    if kind=='current' and enabled and now-enabled>.5 and i==9:cur=7000
    if kind=='current_j1' and enabled and i==0:
     if now-enabled>2.4:cur=7000
     elif now-enabled>2.2:cur=3200
    if kind=='soft_current' and enabled and now-enabled>2.15 and i==0:cur=3400
    if kind=='short_current' and enabled and now-enabled>2.15 and i==0:cur=5000
    parts.append(struct.pack('<BBfHHH',i+1,mode,math.radians(pos),0,cur,0))
   return b''.join(parts)
  try:
   while time.monotonic()-begin<80:
    now=time.monotonic()
    if now-last_send>=.015:
     last_send=now
     if not(kind=='input_lost' and enabled and now-enabled>.7):
      if not(kind=='replay' and enabled and now-enabled>.7):seq+=1
      angles=[10.]*20
      if enabled and now-enabled>=2:
       angles=[10.+25.+k for k in range(20)]
      if kind=='moving_neutral' and enabled is None:angles=[50*math.sin(20*now)]*20
      stamp=time.time();side='R';gid=1805207501;session='a'*32
      if enabled and now-enabled>.7:
       if kind=='stale':stamp-=2
       if kind=='wrong_side':side='L'
       if kind=='wrong_glove':gid+=1
       if kind=='changed_session':session='b'*32
       if kind=='nan_input':angles[0]=float('nan')
      sk_stamp=time.time();sk_seq=seq;ikq=[12.,-120.,15.] if enabled and now-enabled>=2 else [0.,CFG['joints'][1]['max_deg'],0.]
      if kind=='ik_startup' or (kind=='ik_late_startup' and commands):ikq=[10.,CFG['joints'][1]['max_deg'],0.]
      if enabled and now-enabled>.7:
       if kind=='stale_skeleton':sk_stamp-=2
       if kind=='replay_skeleton':sk_seq=1
       if kind=='ik_outside':ikq=[120.,-39.,0.]
       if kind=='ik_nan':ikq=[float('nan'),0.,0.]
       if kind=='unsynced':sk_stamp=stamp-.15
      magic='SGRIGHTCON4';profile=FINGERPRINT
      if enabled and now-enabled>.7:
       if kind=='config_mismatch':profile='0'*16
       if kind=='old_protocol':magic='SGRIGHTIK1'
      packet=f'{magic} {profile} {session} {seq} {stamp:.9f} {gid} {side} '+' '.join(map(str,angles))+f' {sk_stamp:.9f} {sk_seq} '+' '.join(map(str,ikq))+' 1.0'
      udp.sendto(packet.encode(),('127.0.0.1',udpport))
    if select.select([master],[],[],.002)[0]:buffer+=os.read(master,65536)
    while len(buffer)>=10:
     at=buffer.find(b'HM')
     if at<0:buffer=b'';break
     buffer=buffer[at:];length=buffer[2]+10
     if len(buffer)<length:break
     msg,buffer=buffer[:length],buffer[length:];assert struct.unpack('<I',msg[-4:])[0]==crc(msg[:-4])
     cmd=msg[5];frames.append(cmd)
     lost=kind=='feedback_lost' and enabled and now-enabled>.5
     if cmd==0x24:response(0xa4,b'\5' if kind=='pause_fail' else b'\0')
     elif cmd==0x25:
      assert commands and all(c[1] for c in commands),'STOP must precede RESUME'
      response(0xa5,b'\5' if kind=='resume_fail' else b'\0')
     elif cmd in (0x17,0x18):
      jid=msg[3] if 1<=msg[3]<=11 else msg[4]
      if kind=='direct_missing' and jid==11:continue
      if cmd==0x17:
       mode=7 if kind=='direct_mode7' and jid==11 else 0
       fault=1 if kind=='direct_fault' and jid==11 else 0
       response(0x17,struct.pack('<9BI7f',jid,1,fault,3,mode,1,0,1,0,1,0,0,0,0,0,0,.75),jid)
      else:response(0x18,struct.pack('<7H10f',1,2,3,4,5,6,7,0,0,0,.001,.002,1.9,.05,5.8,4.,0.),jid)
     elif cmd==0x26:
      if not lost:response(0xa6,status())
     elif cmd==5:
      assert msg[2]==176
      js=[struct.unpack_from('<BBfHHHH',msg,6+16*i) for i in range(11)]
      stop=all(j[1]==0 for j in js);targets=[]
      for i,j in enumerate(js):
       assert j[0]==i+1
       if stop:assert j[2]==0 and j[3:]==(0,0,0,0)
       else:
        assert j[1]==7 and j[3:]==(32767,0,0,1638)
        target=math.degrees(j[2])/SIGN[i];targets.append(target)
        m=CFG['joints'][i];assert m['min_deg']-.0001<=target<=(0 if i==1 else m['max_deg'])+.0001
        if last_active:
         dt=min(.05,now-last_active[0]+.003)
         assert abs(target-last_active[1][i])<=m['speed_deg_s']*.0501+.0001
        if enabled is None:assert abs(target)<.0001
        if kind!='delayed':q[i]=math.degrees(j[2])
       if not(kind=='stop_refused' and enabled and stop):modes[i]=j[1]
      if not stop:
       if enabled is None:
        enabled=now
        if kind=='delayed':q=[0.]*11
       if kind=='delayed':
        plant_targets.append((now,[math.degrees(j[2]) for j in js]));old=[v for t,v in plant_targets if t<=now-.15]
        wanted=old[-1] if old else [0.]*11;dt=now-(last_active[0] if last_active else now)
        for i in range(11):q[i]+=(wanted[i]-q[i])*(1-math.exp(-dt/.6))
       if kind=='nan_feedback':q[7]=float('nan')
       if kind=='outside':q[7]=math.degrees(3.)
       if kind=='outside_soft':q[5]=-20.
       last_active=(now,targets)
      commands.append((now,stop,targets))
      if not lost:response(0x85,status())
     else:raise AssertionError(('unexpected cmd',cmd))
    if kind in ('interrupt','continuous') and enabled and now-enabled>(61 if kind=='continuous' else 1) and not sent_interrupt:proc.send_signal(signal.SIGINT);sent_interrupt=True
    if proc.poll() is not None:break
   assert proc.poll() is not None,'process timeout'
   proc.wait()
  finally:
   if proc.poll() is None:proc.kill();proc.wait()
   udp.close();os.close(master);os.close(slave)
 text=(folder/'console.txt').read_text();active=[x for x in commands if not x[1]]
 early=('preview','missing_neutral','pause_fail','direct_missing','direct_mode7','direct_fault')
 if kind in early:
  assert not commands and not active,text
  assert proc.returncode==(0 if kind=='preview' else 10),text
 elif kind in ('resume_fail','all_zero'):
  assert commands and not active and proc.returncode!=0,text
 else:
  assert active and commands[0][1] and commands[-1][1],text
  if kind in ('success','delayed','interrupt','continuous','outside_soft','ik_startup','ik_late_startup','moving_neutral','short_current'):assert proc.returncode==0,text
  else:assert proc.returncode!=0,text
 if commands:
  rp=max((folder/'logs').glob('*_result.txt'),key=lambda p:p.stat().st_mtime)
  expected='STOP NOT CONFIRMED: remove actuator power' if kind in ('feedback_lost','mode_lost','nan_feedback','stop_refused','all_zero') else 'STOP CONFIRMED: all 11 mode0'
  assert rp.read_text().strip().splitlines()[-1]==expected,text
 if kind in ('success','delayed','outside_soft','ik_startup','ik_late_startup','moving_neutral','short_current'):
  cp=max((p for p in (folder/'logs').glob('*.csv') if not p.name.endswith('_feedback_trace.csv')),key=lambda p:p.stat().st_mtime)
  with cp.open() as f:rows=list(csv.DictReader(f))
  last=rows[-1]
  for r in rows:
   if float(r['elapsed_s'])<2:assert all(abs(float(r[f'J{j}_target']))<1e-6 for j in range(1,12))
  for i,m in enumerate(CFG['joints']):
   raw=sum(w*(35+ch-20) for ch,w in zip(m['channels'],m['weights']))
   fixed=max(m['min_deg'],min(m['max_deg'],m['gain']*raw*(m['boost_factor'] if raw>m['boost_threshold_deg'] else 1)))
   expected=([10.,CFG['joints'][1]['max_deg'],0.] if kind in ('ik_startup','ik_late_startup') else [12.,-120.,15.])[i] if i<3 else fixed
   assert abs(float(last[f'J{i+1}_goal'])-expected)<1e-4,(i,last)
   assert abs(float(last[f'J{i+1}_target'])-expected)<.1,(i,last)
   if abs(expected)>1:assert any(abs(float(r[f'J{i+1}_target']))>1 for r in rows),i
  following=[r for r in rows if r['phase']=='following']
  assert following and all(-150.0001<=float(r['J2_target'])<=CFG['joints'][1]['max_deg']+.0001 for r in following)
  baseline_rows=[r for r in rows if r['phase']=='j2_baseline']
  assert baseline_rows and float(baseline_rows[0]['J2_target']) >= -CFG['joints'][1]['speed_deg_s']*.0501, 'Startup snapped to baseline'
  assert all(abs(float(r[f'J{i}_target']))<1e-6 for r in baseline_rows for i in range(1,12) if i!=2)
  assert any(abs(float(r['J2_target'])-CFG['joints'][1]['max_deg'])<.011 for r in baseline_rows)
  assert 'DURATION_COMPLETED' in rp.read_text(),text
 if kind!='preview' and kind!='missing_neutral':
  diagpath=max((folder/'logs').glob('*_diagnostic.json'),key=lambda p:p.stat().st_mtime)
  diagnostic=json.loads(diagpath.read_text())
  assert diagnostic['current_limit_A']==1.0
  tracepath=diagpath.with_name(diagpath.name.replace('_diagnostic.json','_feedback_trace.csv'))
  with tracepath.open() as f:trace=list(csv.DictReader(f))
  assert len(trace)==diagnostic['callbacks_retained'] and len(trace)<=2048
  assert all((float(x[f'J{i}_actual_mode7'])==float(x[f'J{i}_sdk_position_mode_dependent']) or (math.isnan(float(x[f'J{i}_actual_mode7'])) and math.isnan(float(x[f'J{i}_sdk_position_mode_dependent'])))) if x[f'J{i}_mode']=='7' else math.isnan(float(x[f'J{i}_actual_mode7'])) for x in trace for i in range(1,12))
  if kind in ('current','current_j1'):
   tr=diagnostic['trigger'];jid=1 if kind in ('current_j1',) else 10
   assert tr['joint']==jid and tr['iq_A']>=1.0 and len(tr['joints'])==11,diagnostic
   exact=[x for x in trace if int(x['feedback_seq'])==tr['feedback_seq']]
   assert len(exact)==1 and abs(float(exact[0][f'J{jid}_iq_A'])-tr['iq_A'])<1e-7
   assert diagnostic['stop_confirmed'] and 0<=tr['detection_to_stop_request_ms']<100
   assert any(x['phase']=='stopping' for x in trace)
   assert all(x[f'J{i}_mode']=='0' for i in range(1,12) for x in trace[-1:])
 if kind=='short_current':
  assert diagnostic['trigger'] is None and diagnostic['hold_events']==0,diagnostic
 if kind in ('success','short_current','delayed'):
  baseline=[x for x in trace if x['phase']=='j2_baseline']
  assert baseline and all(abs(float(x[f'J{i}_actual_mode7']))<.01 for x in baseline for i in range(1,12) if i!=2)
  assert 'J2 BASELINE COMMAND READY' in text
 if kind=='continuous':
  assert active[-1][0]-enabled>60 and 'USER_STOP' in text and 'DURATION_COMPLETED' not in text,text
  assert diagnostic['stop_confirmed']
 return {'case':kind,'exit':proc.returncode,'active_frames':len(active),'result':'PASS'}
if __name__=='__main__':
 cases=['continuous','interrupt','input_lost','success']
 results=[]
 with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
  for r in pool.map(run,cases):results.append(r);print(r,flush=True)
 (ROOT/'mock_validation.json').write_text(json.dumps(results,indent=2))
