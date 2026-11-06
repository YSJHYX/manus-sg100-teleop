"""One SDK connection, native40 angles and compact skeleton packets for each glove."""
import argparse
import ctypes as C
import json
import math
import os
from pathlib import Path
import queue
import socket
import sys
import time
import uuid
from manus311_position_sender import (NativeSDK,Collector,CoordinateSystemVUH,checked,
    verify_skeleton_layout,find_dll,wsl_ip,DEFAULT_SDK,bind_skeleton,SkeletonCollector,
    RawSkeletonInfo,NodeInfo,SkeletonNode,encode_skeleton,encode_compact)


class Angles(Collector):
    def __init__(self):super().__init__(0)
    def on_ergonomics(self,pointer):
        if not self.active:return
        try:
            if not pointer or pointer.contents.dataCount>32:raise ValueError('Invalid ergonomics count')
            stream=pointer.contents
            for i in range(stream.dataCount):
                item=stream.data[i]
                if item.isUserID:continue
                values=[float(v) for v in item.data]
                if not all(map(math.isfinite,values)):raise ValueError('Invalid angle')
                gid=int(item.id)
                packet=dict(timestamp_ns=time.time_ns(),id=gid,isUserID=False,data=values,
                    sdk_publish_time_raw=int(stream.publishTime.time),sdk_version='3.1.1',ergonomics_schema='manus_3_1_1_native40')
                with self.lock:self.received+=1;self.seen_ids.add(gid)
                try:self.frames.put_nowait(packet)
                except queue.Full:
                    self.frames.get_nowait();self.dropped+=1;self.frames.put_nowait(packet)
        except Exception as exc:
            with self.lock:self.bad+=1;self.last_error=str(exc)


class Skeletons(SkeletonCollector):
    def __init__(self,sdk):
        super().__init__(sdk,0);self.hierarchies={};self.counts={}
    def on_frame(self,pointer):
        if not self.active:return
        with self.lock:
            try:
                if not pointer or pointer.contents.skeletonsCount>64:raise ValueError('Invalid skeleton count')
                for i in range(pointer.contents.skeletonsCount):
                    info=RawSkeletonInfo();checked(self.sdk.CoreSdk_GetRawSkeletonInfo(i,C.byref(info)),'Skeleton info')
                    gid=int(info.gloveId)
                    if not 1<=info.nodesCount<=256:raise ValueError('Invalid node count')
                    old=self.hierarchies.get(gid)
                    if old is None or len(old)!=info.nodesCount:
                        count=C.c_uint32();checked(self.sdk.CoreSdk_GetRawSkeletonNodeCount(gid,C.byref(count)),'Hierarchy count')
                        if count.value!=info.nodesCount:continue
                        old=(NodeInfo*count.value)();checked(self.sdk.CoreSdk_GetRawSkeletonNodeInfoArray(gid,old,count.value),'Hierarchy');self.hierarchies[gid]=old
                    nodes=(SkeletonNode*info.nodesCount)();checked(self.sdk.CoreSdk_GetRawSkeletonData(i,nodes,info.nodesCount),'Skeleton data')
                    packet=encode_skeleton(info,nodes,old)
                    sides={n['side'] for n in packet['nodes']}
                    if len(sides)!=1 or next(iter(sides)) not in [1,2]:raise ValueError('Mixed or unknown hand side')
                    self.counts[gid]=self.counts.get(gid,0)+1;packet['callback_seq']=self.counts[gid]
                    self.received+=1
                    try:self.frames.put_nowait(packet)
                    except queue.Full:
                        self.frames.get_nowait();self.dropped+=1;self.frames.put_nowait(packet)
            except Exception as exc:self.bad+=1;self.last_error=str(exc)


def drain(collector):
    newest={};coalesced=0
    for _ in range(512):
        try:packet=collector.frames.get_nowait()
        except queue.Empty:break
        if packet['id'] in newest:coalesced+=1
        newest[packet['id']]=packet
    return newest,coalesced


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sdk-root',type=Path,default=DEFAULT_SDK, required=DEFAULT_SDK is None);p.add_argument('--target-ip');p.add_argument('--wsl-distro')
    p.add_argument('--hands',choices=['left','right','both'],default='both');p.add_argument('--left-id',type=int);p.add_argument('--right-id',type=int)
    p.add_argument('--angle-port',type=int,default=5005);p.add_argument('--port',type=int,default=5006)
    p.add_argument('--check',action='store_true');p.add_argument('--seconds',type=float,default=0)
    p.add_argument('--log',type=Path,help='Optional full skeleton JSONL; off by default')
    a=p.parse_args()
    if sys.platform!='win32' or C.sizeof(C.c_void_p)!=8:raise SystemExit('Run Windows x64 Python')
    if not 0<a.port<65536 or not 0<a.angle_port<65536 or a.port==a.angle_port:p.error('Distinct UDP ports required')
    verify_skeleton_layout();path=find_dll(a.sdk_root);dll_dir=os.add_dll_directory(str(path.parent))
    sdk=NativeSDK(C.CDLL(str(path)));bind_skeleton(sdk)
    print('DLL/ABI PASS:',path,flush=True)
    if a.check:return
    target=a.target_ip or wsl_ip(a.wsl_distro);socket.inet_pton(socket.AF_INET,target)
    angles=Angles();skeleton=Skeletons(sdk);initialized=False;sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    log=None;side_by_id={};last_angles={};session=uuid.uuid4().bytes;seq={};sent_a={};sent_s={};coalesced=0
    selected={'left':a.left_id,'right':a.right_id}
    try:
        if a.log:a.log.parent.mkdir(parents=True,exist_ok=True);log=a.log.open('a',encoding='utf-8')
        checked(sdk.CoreSdk_InitializeCore(),'Initialize');initialized=True
        checked(sdk.CoreSdk_RegisterCallbackForErgonomicsStream(angles.callback),'Register angles')
        checked(sdk.CoreSdk_RegisterCallbackForRawSkeletonStream(skeleton.callback),'Register skeleton')
        checked(sdk.CoreSdk_InitializeCoordinateSystemWithVUH(CoordinateSystemVUH(3,6,2,1.),True),'Coordinates')
        sdk.connect_local(30);print('Connected:',sdk.versions(),'; selection=',a.hands,flush=True)
        start=last_report=time.monotonic();last_counts={}
        while not a.seconds or time.monotonic()-start<a.seconds:
            frames,c=drain(angles);last_angles.update(frames);coalesced+=c
            frames,c=drain(skeleton);coalesced+=c
            for gid,packet in frames.items():
                side='left' if packet['nodes'][0]['side']==1 else 'right'
                if side_by_id.get(gid)!=side:print('DISCOVERED',side,'glove_id=',gid,flush=True)
                side_by_id[gid]=side
                if a.hands not in ['both',side] or selected[side] not in [None,gid]:continue
                seq[gid]=seq.get(gid,0)+1
                sock.sendto(encode_compact(packet,session,seq[gid]),(target,a.port));sent_s[gid]=sent_s.get(gid,0)+1
                if log:log.write(json.dumps(packet,allow_nan=False)+'\n')
            for gid,packet in list(last_angles.items()):
                side=side_by_id.get(gid)
                if side and a.hands in ['both',side] and selected[side] in [None,gid]:
                    sock.sendto(json.dumps(packet,separators=(',',':'),allow_nan=False).encode(),(target,a.angle_port));sent_a[gid]=sent_a.get(gid,0)+1;del last_angles[gid]
            now=time.monotonic()
            if now-last_report>=1:
                report={}
                with skeleton.lock:counts=skeleton.counts.copy()
                for gid,side in side_by_id.items():
                    report[str(gid)]=dict(hand=side,sdk_skeleton_callbacks=counts.get(gid,0),udp_angles=sent_a.get(gid,0),udp_skeleton=sent_s.get(gid,0),udp_skeleton_hz=round((sent_s.get(gid,0)-last_counts.get(gid,0))/(now-last_report),2))
                print(json.dumps(dict(gloves=report,angles=angles.snapshot(),skeleton=skeleton.status(),coalesced=coalesced),ensure_ascii=False),flush=True)
                last_counts=sent_s.copy();last_report=now
                if log:log.flush()
                if not sdk.connected():raise RuntimeError('Core disconnected')
            time.sleep(.002)
    finally:
        angles.active=skeleton.active=False
        if initialized:sdk.CoreSdk_ShutDown()
        sock.close()
        if log:log.close()
        dll_dir.close()

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:pass
