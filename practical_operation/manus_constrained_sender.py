"""MANUS absolute anatomical retarget sender. No pose capture and no serial access."""
import argparse
import ctypes as C
import json
import os
from pathlib import Path
import socket
import sys
import time
import uuid
from fixed_retarget_constrained import Retarget, geometry
from manus311_hands_sender import Angles, Skeletons, drain
from manus311_position_sender import NativeSDK, CoordinateSystemVUH, checked, verify_skeleton_layout, find_dll, DEFAULT_SDK, bind_skeleton


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sdk-root',type=Path,default=DEFAULT_SDK, required=DEFAULT_SDK is None)
    p.add_argument('--config',type=Path,default=Path(__file__).with_name('right_hand_constrained.json'))
    p.add_argument('--port',type=int,default=5019)
    p.add_argument('--check',action='store_true')
    a=p.parse_args();retarget=Retarget(a.config);gid=int(retarget.config['glove_id'])
    if not 1024<=a.port<=65535:p.error('Invalid port')
    if sys.platform!='win32' or C.sizeof(C.c_void_p)!=8:raise SystemExit('Use Windows x64 Python')
    verify_skeleton_layout();path=find_dll(a.sdk_root);directory=os.add_dll_directory(str(path.parent))
    sdk=NativeSDK(C.CDLL(str(path)));bind_skeleton(sdk)
    print('MANUS DLL/ABI + fixed config PASS:',path,flush=True)
    if a.check:directory.close();return
    angles=Angles();skeleton=Skeletons(sdk);initialized=False;sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    session=uuid.uuid4().hex;seq=0;latest_a=latest_s=None;last_sk=0;last_report=0
    folder=Path('logs');folder.mkdir(exist_ok=True);logpath=folder/f'constrained_sender_{time.time_ns()}.jsonl'
    log=logpath.open('w',encoding='utf-8')
    try:
        log.write(json.dumps({'event':'session','session':session,'config':retarget.config,'config_sha256':retarget.config_sha256,'config_fingerprint':retarget.fingerprint,'model':retarget.model.model,'model_sha256':retarget.model_sha256,'post_ik_offset_deg':0,'fit_semantics':'IK goal model fit; receiver smoothing can create transient command error','calibration':'none_in_application','timestamp_semantics':'host SDK callback arrival; not sensor exposure time'})+'\n');log.flush()
        checked(sdk.CoreSdk_InitializeCore(),'Initialize');initialized=True
        checked(sdk.CoreSdk_RegisterCallbackForErgonomicsStream(angles.callback),'Angles')
        checked(sdk.CoreSdk_RegisterCallbackForRawSkeletonStream(skeleton.callback),'Skeleton')
        checked(sdk.CoreSdk_InitializeCoordinateSystemWithVUH(CoordinateSystemVUH(3,6,2,1.),True),'Coordinates')
        sdk.connect_local(30)
        print(f'RIGHT {gid}; NO POSE CALIBRATION. UDP 127.0.0.1:{a.port}; profile={retarget.fingerprint}; log={logpath}',flush=True)
        print(f'J2_POLICY=hard_bound upper_deg={retarget.config["joints"][1]["max_deg"]}; post-IK gain=1 offset=0; soft preference OFF.',flush=True)
        while True:
            af,_=drain(angles);sf,_=drain(skeleton)
            latest_a=af.get(gid,latest_a);latest_s=sf.get(gid,latest_s)
            now=time.time();clock=time.monotonic()
            fresh=latest_a and latest_s and 0<=now-latest_a['timestamp_ns']/1e9<.2 and 0<=now-latest_s['timestamp_ns']/1e9<.2 and abs(latest_a['timestamp_ns']-latest_s['timestamp_ns'])<=100_000_000
            if not sdk.connected():raise RuntimeError('MANUS disconnected; receiver will stop on stale input')
            if fresh and latest_s['callback_seq']>last_sk:
                last_sk=latest_s['callback_seq'];geo=geometry(latest_s,gid);values=latest_a['data'][20:40]
                before=time.perf_counter();goals,report=retarget.solve(geo,values);solve_ms=(time.perf_counter()-before)*1000
                after=time.time();astamp=latest_a['timestamp_ns']/1e9;sstamp=latest_s['timestamp_ns']/1e9
                sent=after-astamp<.2 and after-sstamp<.2
                if sent:
                    seq+=1
                    fields=['SGRIGHTCON4',retarget.fingerprint,session,str(seq),format(astamp,'.9f'),str(gid),'R']+[format(v,'.9g') for v in values]+[format(sstamp,'.9f'),str(last_sk)]+[format(v,'.9g') for v in goals[:3]]+[format(report['fit_error_mm'],'.9g')]
                    sock.sendto(' '.join(fields).encode('ascii'),('127.0.0.1',a.port))
                log.write(json.dumps({'event':'solution','wall_s':after,'monotonic_s':time.monotonic(),'packet_sent':sent,'packet_seq':seq if sent else None,'source_sk_seq':last_sk,'angle_source_s':astamp,'skeleton_source_s':sstamp,'solve_ms':solve_ms,'angles':latest_a,'skeleton':latest_s,'goals_deg':goals.tolist(),**report},allow_nan=False)+'\n')
                if clock-last_report>=1:
                    print(f'FIXED sent={seq} thumb_deg='+','.join(f'{v:.1f}' for v in goals[:3])+f' mode={report["mode"]} J2_IK/goal={report["ik_solution_deg"][1]:.1f}/{goals[1]:.1f} fit_mm={report["fit_error_mm"]:.1f} limit={report["at_limit"]} solve_ms={solve_ms:.1f}',flush=True)
                    last_report=clock;log.flush()
            elif not fresh and clock-last_report>=1:
                print('WAITING/STALE/UNSYNCED right angles+skeleton; no packet sent',flush=True);last_report=clock
            time.sleep(.002)
    finally:
        angles.active=skeleton.active=False
        if initialized:sdk.CoreSdk_ShutDown()
        sock.close();log.close();directory.close()


if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
