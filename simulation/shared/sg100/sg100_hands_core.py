"""Hand-isolated streams and native right-hand anatomical IK."""
import copy
import json
from pathlib import Path
import socket
import time
import numpy as np
from manus_skeleton_wire import decode
from sg100_thumb_ik import human_geometry,ThumbIK

SIDES={1:'left',2:'right'}


def geometry(packet,side):
    expected=1 if side=='left' else 2
    if not packet['nodes'] or any(n['side']!=expected for n in packet['nodes']):
        raise ValueError('Mixed or wrong hand side')
    if side=='left':return human_geometry(packet,packet['id'])
    # Anatomical across axis is ring-index for each hand. Reverse only the
    # cross-product axis for the right hand so its local frame is mirrored.
    normalized=dict(packet,nodes=[dict(n,side=1) for n in packet['nodes']])
    result=human_geometry(normalized,packet['id']);result['basis'][:,1]*=-1
    return result


class HandIK(ThumbIK):
    def __init__(self,model,config,side):
        super().__init__(model,config);self.side=side
    def make_target(self,geo,command):
        if self.side=='left':return super().make_target(geo,command)
        # Super transforms world vectors by basis.T. Apply native robot's
        # right-palm lateral reflection, while keeping all right URDF frames.
        mirrored=dict(geo,basis=geo['basis']@np.diag([-1.,1.,1.]))
        return super().make_target(mirrored,command)


class Streams:
    def __init__(self,host,angle_port,skeleton_port,selected=None):
        self.sockets=[]
        try:
            for port in [angle_port,skeleton_port]:
                s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);s.setsockopt(socket.SOL_SOCKET,socket.SO_RCVBUF,1024*1024);s.bind((host,port));s.setblocking(False);self.sockets.append(s)
        except BaseException:
            self.close();raise
        self.selected=selected or {};self.frames={};self.bad=0;self.last_error='';self.retired={}
    def close(self):
        for s in self.sockets:s.close()
    def entry(self,gid):
        if gid not in self.frames:
            if len(self.frames)>=16:raise ValueError('Too many glove IDs; restart with a single intended pair')
            self.frames[gid]=dict(id=gid,side=None,angle=None,skeleton=None,geometry=None,angle_rx=0.,skeleton_rx=0.,angles=0,skeletons=0,seq=None,session=None,gaps=0,callback=None)
        return self.frames[gid]
    def poll(self):
        for kind,sock in zip(['angle','skeleton'],self.sockets):
            for _ in range(512):
                try:raw,_=sock.recvfrom(65535)
                except BlockingIOError:break
                try:
                    packet=json.loads(raw) if kind=='angle' else decode(raw)
                    gid=int(packet['id']);stamp=int(packet['timestamp_ns'])
                    if stamp<=0:raise ValueError('Invalid timestamp')
                    item=self.entry(gid)
                    if kind=='angle':
                        if packet.get('isUserID') is True:raise ValueError('User stream is not a glove stream')
                        values=np.asarray(packet['data'],dtype=float)
                        if values.shape!=(40,) or not np.isfinite(values).all():raise ValueError('Expected native40 angles; use manus311_hands_sender.py')
                        if item['angle'] and stamp<=item['angle']['timestamp_ns']:raise ValueError('Out-of-order angles')
                        item['angle']=packet;item['angle_rx']=time.monotonic();item['angles']+=1
                    else:
                        side=SIDES.get(packet['nodes'][0]['side'])
                        if side is None:raise ValueError('Unknown skeleton side')
                        if item['side'] not in [None,side]:raise ValueError('Glove ID changed hand side')
                        geo=geometry(packet,side);transport=packet.get('transport',{})
                        session=transport.get('session');seq=transport.get('sequence')
                        if session in self.retired.get(gid,set()):raise ValueError('Retired sender session')
                        if session!=item['session']:
                            if item['session'] is not None:self.retired.setdefault(gid,set()).add(item['session'])
                            item['session']=session;item['seq']=None
                        if seq is not None and item['seq'] is not None:
                            if seq<=item['seq']:raise ValueError('Out-of-order skeleton')
                            item['gaps']+=seq-item['seq']-1
                        if item['skeleton'] and session is None and stamp<=item['skeleton']['timestamp_ns']:raise ValueError('Out-of-order skeleton timestamp')
                        item.update(side=side,skeleton=packet,geometry=geo,skeleton_rx=time.monotonic(),seq=seq,callback=transport.get('callback_seq'));item['skeletons']+=1
                except (ValueError,KeyError,TypeError,OverflowError,IndexError) as exc:self.bad+=1;self.last_error=str(exc)
    def hand(self,side,now,timeout=.5,pair=.1):
        matches=[v for v in self.frames.values() if v['side']==side and (not self.selected.get(side) or v['id']==self.selected[side])]
        if len(matches)>1:return 'AMBIGUOUS: select --'+side+'-id',None,None
        if not matches:return 'WAITING',None,None
        frame=matches[0]
        if frame['angle'] is None or now-frame['angle_rx']>=timeout or now-frame['skeleton_rx']>=timeout:return 'STALE',frame,None
        if abs(frame['angle']['timestamp_ns']-frame['skeleton']['timestamp_ns'])/1e9>pair:return 'UNSYNCED',frame,None
        values=np.asarray(frame['angle']['data'],float)[0:20] if side=='left' else np.asarray(frame['angle']['data'],float)[20:40]
        return 'LIVE',frame,values
