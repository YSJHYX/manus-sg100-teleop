"""MANUS 3.1.1 skeleton diagnostic; preserves ergonomics UDP on port 5005."""
import argparse
import ctypes as C
import json
import math
import os
from pathlib import Path
import queue
import socket
import sys
import threading
import time
import uuid

from manus_skeleton_wire import encode as encode_compact

from manus311_bridge_base import (
    NativeSDK, Collector, CoordinateSystemVUH, ManusTimestamp, checked,
    verify_layout, find_dll, wsl_ip, drain_frames, DEFAULT_SDK, DEFAULT_GLOVE_ID,
)


class Vec3(C.Structure):
    _fields_ = [('x', C.c_float), ('y', C.c_float), ('z', C.c_float)]


class Quat(C.Structure):
    _fields_ = [('w', C.c_float), ('x', C.c_float), ('y', C.c_float), ('z', C.c_float)]


class Transform(C.Structure):
    _fields_ = [('position', Vec3), ('rotation', Quat), ('scale', Vec3)]


class SkeletonNode(C.Structure):
    _fields_ = [('id', C.c_uint32), ('transform', Transform)]


class RawSkeletonInfo(C.Structure):
    _fields_ = [('gloveId', C.c_uint32), ('nodesCount', C.c_uint32), ('publishTime', ManusTimestamp)]


class SkeletonStreamInfo(C.Structure):
    _fields_ = [('publishTime', ManusTimestamp), ('skeletonsCount', C.c_uint32)]


class NodeInfo(C.Structure):
    _fields_ = [('nodeId', C.c_uint32), ('parentId', C.c_uint32),
                ('chainType', C.c_int), ('side', C.c_int), ('fingerJointType', C.c_int)]


RawCallback = C.CFUNCTYPE(None, C.POINTER(SkeletonStreamInfo))
FINGERS = {5: 'thumb', 6: 'index', 7: 'middle', 8: 'ring', 9: 'pinky'}


def verify_skeleton_layout():
    verify_layout()
    for cls, expected in [(Vec3, 12), (Quat, 16), (Transform, 40), (SkeletonNode, 44),
                          (RawSkeletonInfo, 16), (SkeletonStreamInfo, 16), (NodeInfo, 20)]:
        if C.sizeof(cls) != expected:
            raise RuntimeError(f'ABI mismatch: {cls.__name__}={C.sizeof(cls)}, expected {expected}')
    assert SkeletonNode.transform.offset == 4
    assert RawSkeletonInfo.publishTime.offset == 8
    assert NodeInfo.fingerJointType.offset == 16


def bind_skeleton(sdk):
    signatures = {
        'CoreSdk_RegisterCallbackForRawSkeletonStream': [RawCallback],
        'CoreSdk_GetRawSkeletonInfo': [C.c_uint32, C.POINTER(RawSkeletonInfo)],
        'CoreSdk_GetRawSkeletonData': [C.c_uint32, C.POINTER(SkeletonNode), C.c_uint32],
        'CoreSdk_GetRawSkeletonNodeCount': [C.c_uint32, C.POINTER(C.c_uint32)],
        'CoreSdk_GetRawSkeletonNodeInfoArray': [C.c_uint32, C.POINTER(NodeInfo), C.c_uint32],
    }
    for name, args in signatures.items():
        fn = getattr(sdk.library, name)
        fn.argtypes, fn.restype = args, C.c_int
        setattr(sdk, name, fn)


def encode_skeleton(info, nodes, hierarchy):
    metadata = {int(n.nodeId): n for n in hierarchy}
    if len(metadata) != len(hierarchy):
        raise ValueError('Duplicate hierarchy node IDs')
    result, tips, seen = [], {}, set()
    for node in nodes:
        nid = int(node.id)
        if nid not in metadata or nid in seen:
            raise ValueError(f'Missing hierarchy or duplicate node {nid}')
        seen.add(nid)
        meta, t = metadata[nid], node.transform
        position = [float(t.position.x), float(t.position.y), float(t.position.z)]
        rotation = [float(t.rotation.w), float(t.rotation.x), float(t.rotation.y), float(t.rotation.z)]
        scale = [float(t.scale.x), float(t.scale.y), float(t.scale.z)]
        if not all(math.isfinite(x) for x in position + rotation + scale):
            raise ValueError('Non-finite skeleton transform')
        record = dict(id=nid, parent_id=int(meta.parentId), chain_type=int(meta.chainType),
                      side=int(meta.side), finger_joint_type=int(meta.fingerJointType),
                      position_m=position, rotation_wxyz=rotation, scale=scale)
        result.append(record)
        # FingerJointType_Tip=5 in the supplied 3.1.1 header. No assumed node IDs.
        if meta.fingerJointType == 5 and meta.chainType in FINGERS:
            finger = FINGERS[meta.chainType]
            if finger in tips:
                raise ValueError(f'Ambiguous fingertip: {finger}')
            tips[finger] = dict(node_id=nid, position_m=position, rotation_wxyz=rotation)
    distances = {}
    if 'thumb' in tips:
        for name, tip in tips.items():
            if name != 'thumb':
                distances[name] = math.dist(tips['thumb']['position_m'], tip['position_m'])
    return dict(type='manus_raw_skeleton_v1', sdk_version='3.1.1', id=int(info.gloveId),
                timestamp_ns=time.time_ns(), sdk_publish_time_raw=int(info.publishTime.time),
                coordinate_system=dict(view='XFromViewer', up='PositiveZ', handedness='right',
                                       world=True, unit='meter'),
                nodes=result, fingertips=tips, thumb_distances_m=distances)


class SkeletonCollector:
    def __init__(self, sdk, glove_id):
        self.sdk, self.glove_id = sdk, glove_id
        self.frames = queue.Queue(maxsize=256)
        self.active = True
        self.lock = threading.Lock()
        self.received = self.bad = self.dropped = 0
        self.last_error = ''
        self.hierarchy = None
        self.callback = RawCallback(self.on_frame)

    def on_frame(self, pointer):
        if not self.active:
            return
        with self.lock:
            try:
                if not pointer or pointer.contents.skeletonsCount > 64:
                    raise ValueError('Invalid skeleton stream info')
                for index in range(pointer.contents.skeletonsCount):
                    info = RawSkeletonInfo()
                    checked(self.sdk.CoreSdk_GetRawSkeletonInfo(index, C.byref(info)), 'Get raw skeleton info')
                    if info.gloveId != self.glove_id:
                        continue
                    if not 1 <= info.nodesCount <= 256:
                        raise ValueError(f'Invalid node count {info.nodesCount}')
                    if self.hierarchy is None or len(self.hierarchy) != info.nodesCount:
                        count = C.c_uint32()
                        checked(self.sdk.CoreSdk_GetRawSkeletonNodeCount(self.glove_id, C.byref(count)), 'Count hierarchy')
                        if count.value != info.nodesCount:
                            raise ValueError('Hierarchy/frame counts differ; retry next frame')
                        hierarchy = (NodeInfo * count.value)()
                        checked(self.sdk.CoreSdk_GetRawSkeletonNodeInfoArray(self.glove_id, hierarchy, count.value), 'Get hierarchy')
                        self.hierarchy = hierarchy
                    nodes = (SkeletonNode * info.nodesCount)()
                    checked(self.sdk.CoreSdk_GetRawSkeletonData(index, nodes, info.nodesCount), 'Get raw skeleton nodes')
                    packet = encode_skeleton(info, nodes, self.hierarchy)
                    self.received += 1
                    packet['callback_seq'] = self.received
                    try:
                        self.frames.put_nowait(packet)
                    except queue.Full:
                        try:
                            self.frames.get_nowait()
                            self.dropped += 1
                        except queue.Empty:
                            pass
                        self.frames.put_nowait(packet)
            except Exception as exc:
                self.bad += 1
                self.last_error = str(exc)

    def status(self):
        with self.lock:
            return dict(received=self.received, bad=self.bad, dropped=self.dropped, last_error=self.last_error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-root', type=Path, default=DEFAULT_SDK, required=DEFAULT_SDK is None)
    parser.add_argument('--glove-id', type=int, default=DEFAULT_GLOVE_ID)
    parser.add_argument('--target-ip')
    parser.add_argument('--wsl-distro')
    parser.add_argument('--port', type=int, default=5006, help='Skeleton UDP port')
    parser.add_argument('--angle-port', type=int, default=5005)
    parser.add_argument('--seconds', type=float, default=0)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--skeleton-format', choices=['compact', 'json'], default='compact',
                        help='compact MSP1 positions (default) or legacy full JSON')
    parser.add_argument('--log', type=Path, default=Path(__file__).with_name('manus_skeleton_311.jsonl'))
    args = parser.parse_args()
    if sys.platform != 'win32' or C.sizeof(C.c_void_p) != 8:
        raise RuntimeError('Run in Windows x64 Python, not WSL')
    if not 0 < args.port < 65536 or not 0 < args.angle_port < 65536 or args.port == args.angle_port:
        raise ValueError('Use two distinct valid UDP ports')
    verify_skeleton_layout()
    path = find_dll(args.sdk_root)
    handle = os.add_dll_directory(str(path.parent))
    initialized = False
    angles = skeleton = sock = log = None
    try:
        sdk = NativeSDK(C.CDLL(str(path)))
        bind_skeleton(sdk)
        print(f'DLL: {path}\nPASS: angle + skeleton ABI and required exports checked.', flush=True)
        if args.check:
            print('DLL check only; live skeleton streaming not tested.', flush=True)
            return
        target = args.target_ip or wsl_ip(args.wsl_distro)
        socket.inet_pton(socket.AF_INET, target)
        angles = Collector(args.glove_id)
        skeleton = SkeletonCollector(sdk, args.glove_id)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        args.log.parent.mkdir(parents=True, exist_ok=True)
        log = args.log.open('a', encoding='utf-8')
        checked(sdk.CoreSdk_InitializeCore(), 'Initialize')
        initialized = True
        checked(sdk.CoreSdk_RegisterCallbackForErgonomicsStream(angles.callback), 'Register angles')
        checked(sdk.CoreSdk_RegisterCallbackForRawSkeletonStream(skeleton.callback), 'Register skeleton')
        checked(sdk.CoreSdk_InitializeCoordinateSystemWithVUH(CoordinateSystemVUH(3, 6, 2, 1.0), True), 'Coordinates')
        sdk.connect_local(30)
        print(f'Connected SDK/Core: {sdk.versions()}', flush=True)
        print(f'Angles -> {target}:{args.angle_port}; skeleton -> {target}:{args.port}', flush=True)
        print(f'Skeleton JSONL: {args.log}; UDP format={args.skeleton_format}; no zero-pose capture. Ctrl+C exits.', flush=True)
        started = last_report = time.monotonic()
        latest = None
        sent = 0
        session = uuid.uuid4().bytes
        coalesced = drained = 0
        payload_bytes = 0
        while args.seconds <= 0 or time.monotonic() - started < args.seconds:
            payload = drain_frames(angles, None)
            if payload:
                sock.sendto(payload, (target, args.angle_port))
            newest = None
            drained = 0
            for _ in range(256):
                try:
                    newest = skeleton.frames.get_nowait()
                except queue.Empty:
                    break
                drained += 1
                log.write(json.dumps(newest, allow_nan=False) + '\n')
            if newest is not None:
                coalesced += max(0, drained-1)
                encoded = (encode_compact(newest, session, sent+1) if args.skeleton_format == 'compact'
                           else json.dumps(newest, separators=(',', ':'), allow_nan=False).encode())
                payload_bytes = len(encoded)
                if len(encoded) > 60000:
                    raise ValueError('Skeleton packet exceeds UDP size budget')
                sock.sendto(encoded, (target, args.port))
                latest, sent = newest, sent + 1
            now = time.monotonic()
            if now - last_report >= 1:
                print(f'angles={angles.snapshot()["received"]}; skeleton={skeleton.status()}; UDP_skeleton={sent}; coalesced={coalesced}; bytes={payload_bytes}; session={session.hex()[:8]}', flush=True)
                if latest:
                    print('thumb distances mm: ' + str({k: round(v*1000, 2) for k, v in latest['thumb_distances_m'].items()}), flush=True)
                    if len(latest['fingertips']) != 5:
                        print('Tip metadata incomplete: inspect saved nodes before IK.', flush=True)
                else:
                    print('Waiting for skeleton. Angles working alone does not confirm skeleton access.', flush=True)
                log.flush()
                if not sdk.connected():
                    raise RuntimeError('Core disconnected; restart after reconnecting')
                last_report = now
            time.sleep(.002)
    finally:
        if angles:
            angles.active = False
        if skeleton:
            skeleton.active = False
        if initialized:
            # Keep collectors and DLL alive until SDK joins its worker threads.
            # Some installations hang here; bound shutdown for this probe.
            results = []
            worker = threading.Thread(target=lambda: results.append(sdk.CoreSdk_ShutDown()), daemon=True)
            worker.start()
            worker.join(5)
            if worker.is_alive():
                if log:
                    log.flush()
                    log.close()
                print('SDK shutdown exceeded 5 seconds; exiting this probe process.', flush=True)
                os._exit(0)
            if results and results[0]:
                print(f'SDK shutdown returned {results[0]}', flush=True)
        if log:
            log.close()
        if sock:
            sock.close()
        handle.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('Stopped.', flush=True)
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr, flush=True)
        sys.exit(1)
