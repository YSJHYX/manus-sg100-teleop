"""Linux MANUS SDK 3.2 sender for the existing MuJoCo native40/MSP1 receiver.

This module never opens SG100 serial or changes glove calibration/firmware.
The proprietary SDK stays outside the repository.
"""
import argparse
import importlib
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import socket
import sys
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'simulation/shared/manus'))
from manus_skeleton_wire import encode as encode_compact

COORDINATES = dict(world=True, unit='meter', view='XFromViewer',
                   up='PositiveZ', handedness='right')
SIDES = {1: 'left', 2: 'right'}


def sdk_paths(root):
    root = Path(root).expanduser().resolve()
    python_dir = root / 'Python' if (root / 'Python/manus_sdk').is_dir() else root
    if not (python_dir / 'manus_sdk').is_dir():
        raise ValueError('SDK root must contain Python/manus_sdk (MANUS Linux SDK 3.2).')
    arch = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'aarch64',
            'arm64': 'aarch64'}.get(platform.machine().lower())
    if arch is None:
        raise ValueError('Unsupported Linux architecture: ' + platform.machine())
    # The 3.2.1 distribution includes an older native library in Python/.
    # Prefer its C++ SDK library, which also uses the Dashboard's 3.2.1 settings.
    package = python_dir.parent
    candidates = [package / 'C++/SDKClient/ManusSDK/lib' / arch,
                  python_dir / 'manus_sdk/linux' / arch]
    for native in candidates:
        if (native / f'libManusSDK-{arch}.so').is_file():
            return python_dir, native
    raise ValueError('No matching Linux MANUS native library beneath SDK root.')


def load_sdk(root):
    python_dir, native = sdk_paths(root)
    # LD_LIBRARY_PATH must be set before the loader imports the CFFI extension.
    if os.environ.get('MANUS_LINUX_NATIVE_DIR') != str(native):
        env = os.environ.copy()
        env['LD_LIBRARY_PATH'] = str(native) + (
            ':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
        env['MANUS_LINUX_NATIVE_DIR'] = str(native)
        os.execve(sys.executable, [sys.executable, *sys.argv], env)
    sys.path.insert(0, str(python_dir))
    sdk = importlib.import_module('manus_sdk')
    if sdk.lib is None or sdk.ffi is None:
        raise RuntimeError('MANUS CFFI bindings unavailable; install cffi in this Python environment.')
    return sdk, native


def angle_packet(values, glove, stamp, publish, version):
    values = [float(x) for x in values]
    if len(values) != 40 or not all(math.isfinite(x) for x in values):
        raise ValueError('Expected 40 finite MANUS ergonomics angles')
    return dict(id=int(glove), timestamp_ns=stamp, isUserID=False, data=values,
                sdk_publish_time_raw=int(publish), sdk_version=version,
                ergonomics_schema='manus_3_2_native40')


def skeleton_packet(glove, stamp, publish, sequence, nodes, hierarchy, version):
    metadata = {int(n.nodeId): n for n in hierarchy}
    if not 1 <= len(nodes) <= 47 or len(metadata) != len(nodes):
        raise ValueError('Invalid skeleton/hierarchy size for MSP1')
    records, seen, sides = [], set(), set()
    for node in nodes:
        nid = int(node.id)
        if nid in seen or nid not in metadata:
            raise ValueError('Duplicate or unknown skeleton node ID')
        seen.add(nid)
        meta = metadata[nid]
        p = node.transform.position
        xyz = [float(p.x), float(p.y), float(p.z)]
        if not all(math.isfinite(x) for x in xyz):
            raise ValueError('Non-finite skeleton position')
        sides.add(int(meta.side))
        records.append(dict(id=nid, parent_id=int(meta.parentId),
                            chain_type=int(meta.chainType), side=int(meta.side),
                            finger_joint_type=int(meta.fingerJointType), position_m=xyz))
    if len(sides) != 1 or next(iter(sides)) not in SIDES:
        raise ValueError('Mixed or unknown skeleton hand side')
    return dict(type='manus_raw_skeleton_v1', id=int(glove), timestamp_ns=stamp,
                sdk_publish_time_raw=int(publish), callback_seq=sequence,
                sdk_version=version, coordinate_system=COORDINATES.copy(), nodes=records)


def calibration_file(path):
    data = Path(path).read_bytes()
    if not 0 < len(data) <= 32 * 1024 * 1024:
        raise ValueError('Calibration file must contain 1 byte to 32 MiB: ' + str(path))
    return data


def resolve_version(sdk_text, core_text, compatible, landscape_version, connection):
    if sdk_text and core_text:
        if not compatible:
            raise RuntimeError(f'SDK reports incompatible versions: SDK={sdk_text}, Core={core_text}')
        version = core_text
    elif connection == 'integrated' and landscape_version:
        version = landscape_version
    else:
        raise RuntimeError('SDK version metadata unavailable')
    if not version.startswith('3.2.'):
        raise RuntimeError('This Linux adapter requires MANUS 3.2; received ' + version)
    return version


class Sender:
    def __init__(self, sdk, args):
        self.lib, self.ffi, self.api = sdk.lib, sdk.ffi, sdk.ManusSDK()
        self.args = args
        self.lock = threading.Lock()
        self.active = True
        self.angles, self.skeletons, self.hierarchies = {}, {}, {}
        self.sides, self.sequences = {}, {}
        self.counts = dict(angle_callbacks=0, skeleton_callbacks=0, bad=0)
        self.last_error = ''
        self.version = '3.2'
        self.landscape_version = None
        self.gloves = {}
        self.ready_after_ns = 0
        self.initialized = False

    def check(self, code, operation):
        if code:
            raise RuntimeError(f'{operation}: SDK returned {code}')

    def rejected(self, exc):
        with self.lock:
            self.counts['bad'] += 1
            self.last_error = str(exc)

    def on_angles(self, stream):
        if not self.active:
            return
        try:
            stamp = time.time_ns()
            if stream.dataCount > 32:
                raise ValueError('Invalid ergonomics count')
            for i in range(stream.dataCount):
                item = stream.data[i]
                if item.isUserID:
                    continue
                packet = angle_packet(item.data, item.id, stamp, stream.publishTime.time, self.version)
                with self.lock:
                    if len(self.angles) >= 32 and packet['id'] not in self.angles:
                        raise ValueError('Too many glove IDs')
                    self.angles[packet['id']] = packet
                    self.counts['angle_callbacks'] += 1
        except Exception as exc:
            self.rejected(exc)

    def on_skeletons(self, stream):
        if not self.active:
            return
        try:
            stamp = time.time_ns()
            if stream.skeletonsCount > 32:
                raise ValueError('Invalid skeleton count')
            for i in range(stream.skeletonsCount):
                info = self.ffi.new('RawSkeletonInfo*')
                self.check(self.lib.CoreSdk_GetRawSkeletonInfo(i, info), 'Raw skeleton info')
                gid, count = int(info.gloveId), int(info.nodesCount)
                if not 1 <= count <= 47:
                    raise ValueError('Skeleton exceeds MSP1 node budget')
                if gid not in self.hierarchies or len(self.hierarchies[gid]) != count:
                    size = self.ffi.new('uint32_t*')
                    self.check(self.lib.CoreSdk_GetRawSkeletonNodeCount(gid, size), 'Hierarchy count')
                    if size[0] != count or len(self.hierarchies) >= 32:
                        raise ValueError('Invalid hierarchy count')
                    hierarchy = self.ffi.new('NodeInfo[]', count)
                    self.check(self.lib.CoreSdk_GetRawSkeletonNodeInfoArray(gid, hierarchy, count), 'Hierarchy')
                    self.hierarchies[gid] = hierarchy
                nodes = self.ffi.new('SkeletonNode[]', count)
                self.check(self.lib.CoreSdk_GetRawSkeletonData(i, nodes, count), 'Raw skeleton nodes')
                sequence = self.sequences.get(gid, 0) + 1
                packet = skeleton_packet(gid, stamp, info.publishTime.time, sequence,
                                         nodes, self.hierarchies[gid], self.version)
                with self.lock:
                    self.sequences[gid] = sequence
                    self.sides[gid] = SIDES[packet['nodes'][0]['side']]
                    self.skeletons[gid] = packet
                    self.counts['skeleton_callbacks'] += 1
        except Exception as exc:
            self.rejected(exc)

    def on_landscape(self, data):
        if not self.active:
            return
        try:
            v = data.settings.manusCoreVersion
            version = f'{v.major}.{v.minor}.{v.patch}'
            with self.lock:
                self.landscape_version = version
                self.version = version
                if data.gloveDevices.gloveCount > 32:
                    raise ValueError('Invalid landscape glove count')
                self.gloves = {int(data.gloveDevices.gloves[i].id):
                               SIDES.get(int(data.gloveDevices.gloves[i].side))
                               for i in range(data.gloveDevices.gloveCount)}
        except Exception as exc:
            self.rejected(exc)

    def start(self):
        init = self.lib.CoreSdk_InitializeIntegrated if self.args.connection == 'integrated' else self.lib.CoreSdk_InitializeCore
        self.check(init(), 'Initialize SDK')
        self.initialized = True
        # Avoid the native default log dumping the dongle's signed license JSON.
        self.check(self.api.register_log_callback(lambda *unused: None), 'Register SDK log callback')
        if self.args.settings_dir:
            if self.args.connection != 'integrated':
                raise ValueError('--settings-dir applies only to Integrated mode')
            self.check(self.lib.CoreSdk_SetSettingsLocation(str(self.args.settings_dir).encode()), 'Settings directory')
        self.check(self.api.register_landscape_callback(self.on_landscape), 'Register landscape')
        self.check(self.api.register_ergonomics_callback(self.on_angles), 'Register ergonomics')
        self.check(self.api.register_raw_skeleton_callback(self.on_skeletons), 'Register raw skeleton')
        coord = self.ffi.new('CoordinateSystemVUH*')
        coord.view, coord.up, coord.handedness, coord.unitScale = 3, 6, 2, 1.0
        self.check(self.lib.CoreSdk_InitializeCoordinateSystemWithVUH(coord[0], True), 'Coordinates')
        host = self.ffi.new('ManusHost*')
        if self.args.connection == 'local':
            self.check(self.lib.CoreSdk_LookForHosts(2, True), 'Discover local Core')
            count = self.ffi.new('uint32_t*')
            self.check(self.lib.CoreSdk_GetNumberOfAvailableHostsFound(count), 'Core count')
            if count[0] != 1:
                raise RuntimeError(f'Expected one local Core, found {count[0]}; close Dashboard and use Integrated mode.')
            self.check(self.lib.CoreSdk_GetAvailableHostsFound(host, 1), 'Local Core')
        self.check(self.lib.CoreSdk_ConnectToHost(host[0]), 'Connect SDK')
        connected = self.ffi.new('bool*')
        deadline = time.monotonic() + self.args.startup_timeout
        while time.monotonic() < deadline:
            self.check(self.lib.CoreSdk_GetIsConnectedToCore(connected), 'Connection state')
            if connected[0]:
                break
            time.sleep(.05)
        if not connected[0]:
            raise RuntimeError('MANUS connection timeout; check dongle, permissions and SDK/Integrated/Linux license.')
        sdk_version, core_version, compatible = self.ffi.new('ManusVersion*'), self.ffi.new('ManusVersion*'), self.ffi.new('bool*')
        self.check(self.lib.CoreSdk_GetVersionsAndCheckCompatibility(sdk_version, core_version, compatible), 'Versions')
        sdk_text = self.ffi.string(sdk_version.versionInfo).decode(errors='replace')
        core_text = self.ffi.string(core_version.versionInfo).decode(errors='replace')
        # In the bundled Linux Integrated library this remote-Core utility can
        # return Success with empty output strings. Landscape reports the actual
        # in-process Core version; do not interpret an unset bool as incompatibility.
        while self.landscape_version is None and time.monotonic() < deadline:
            time.sleep(.05)
        self.version = resolve_version(sdk_text, core_text, bool(compatible[0]),
                                       self.landscape_version, self.args.connection)
        settings = {}
        for name, ctype, function in (
                ('pinch_compensation', 'bool*', 'CoreSdk_GetRawSkeletonPinchCompensation'),
                ('casing_compensation', 'float*', 'CoreSdk_GetRawSkeletonCasingCompensation'),
                ('hand_motion', 'HandMotion*', 'CoreSdk_GetRawSkeletonHandMotion')):
            value = self.ffi.new(ctype)
            code = getattr(self.lib, function)(value)
            settings[name] = (bool(value[0]) if ctype == 'bool*' else float(value[0]) if ctype == 'float*' else int(value[0])) if code == 0 else {'sdk_return': int(code)}
        print('MANUS_SKELETON_SETTINGS ' + json.dumps(settings), flush=True)
        print('MANUS_CONNECTED ' + json.dumps(dict(core=self.version, sdk=sdk_text or None,
              compatibility_check='reported' if sdk_text and core_text else 'unavailable_in_integrated',
              connection=self.args.connection)), flush=True)

    def read_calibration(self, glove_id):
        size = self.ffi.new('uint32_t*')
        self.check(self.lib.CoreSdk_GetGloveCalibrationSize(glove_id, size), 'Calibration size')
        if not 0 < size[0] <= 32 * 1024 * 1024:
            raise RuntimeError('Invalid SDK calibration size')
        data = self.ffi.new('unsigned char[]', size[0])
        self.check(self.lib.CoreSdk_GetGloveCalibration(data, size[0]), 'Calibration readback')
        return bytes(self.ffi.buffer(data, size[0]))

    def verify_calibrations(self):
        required = ('left', 'right') if self.args.hand == 'both' else (self.args.hand,)
        for side in required:
            path = getattr(self.args, side + '_calibration')
            if not path:
                print('CALIBRATION_SOURCE ' + json.dumps(dict(hand=side, source='SDK saved settings',
                      explicit_file=False)), flush=True)
                continue
            data = calibration_file(path)
            digest = hashlib.sha256(data).hexdigest()
            deadline = time.monotonic() + self.args.startup_timeout
            candidates = []
            while time.monotonic() < deadline:
                with self.lock:
                    candidates = [gid for gid, hand in self.gloves.items() if hand == side
                                  and getattr(self.args, side + '_id') in (None, gid)]
                if candidates:
                    break
                time.sleep(.05)
            if len(candidates) != 1:
                raise RuntimeError(f'Need exactly one selected {side} glove to verify calibration; found {len(candidates)}')
            gid = candidates[0]
            current = self.read_calibration(gid)
            if current != data:
                raise RuntimeError(f'Active {side} calibration differs from {path}; no packets sent. Load the intended calibration in MANUS Core first.')
            print('CALIBRATION_VERIFIED ' + json.dumps(dict(hand=side, glove_id=gid, file=str(path),
                  bytes=len(data), sha256=digest, readback_sha256=hashlib.sha256(current).hexdigest(),
                  exact_match=True, device_write=False), ensure_ascii=False), flush=True)
        with self.lock:
            self.angles, self.skeletons = {}, {}
            self.ready_after_ns = time.time_ns()

    def run(self):
        self.start()
        self.verify_calibrations()
        session = uuid.uuid4().bytes
        selected = dict(left=self.args.left_id, right=self.args.right_id)
        sent_a, sent_s, seen = {}, {}, set()
        began = last_report = time.monotonic()
        required = {'left', 'right'} if self.args.hand == 'both' else {self.args.hand}
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            while not self.args.seconds or time.monotonic() - began < self.args.seconds:
                with self.lock:
                    angles, skeletons = self.angles, self.skeletons
                    self.angles, self.skeletons = {}, {}
                    sides, counts, error = self.sides.copy(), self.counts.copy(), self.last_error
                for kind, packets, port, sent in [('skeleton', skeletons, self.args.skeleton_port, sent_s),
                                                   ('angle', angles, self.args.angle_port, sent_a)]:
                    for gid, packet in packets.items():
                        side = sides.get(gid)
                        if side not in required or selected[side] not in (None, gid):
                            continue
                        if (packet['timestamp_ns'] < self.ready_after_ns
                                or time.time_ns() - packet['timestamp_ns'] > 500_000_000):
                            continue
                        payload = (encode_compact(packet, session, packet['callback_seq']) if kind == 'skeleton'
                                   else json.dumps(packet, separators=(',', ':'), allow_nan=False).encode())
                        sock.sendto(payload, ('127.0.0.1', port))
                        sent[gid] = sent.get(gid, 0) + 1
                        if gid in sent_a and gid in sent_s:
                            seen.add(side)
                now = time.monotonic()
                if now - last_report >= 1:
                    connected = self.ffi.new('bool*')
                    self.check(self.lib.CoreSdk_GetIsConnectedToCore(connected), 'Connection state')
                    if not connected[0]:
                        raise RuntimeError('MANUS disconnected; simulation will hold its last target.')
                    print('MANUS_STREAM ' + json.dumps(dict(hands=sides, angles=sent_a, skeletons=sent_s,
                          callbacks=counts, last_error=error)), flush=True)
                    last_report = now
                if now - began > self.args.startup_timeout and not required.issubset(seen):
                    raise RuntimeError('No paired angle+skeleton input for selected hand(s); check hand side, ID and glove power.')
                time.sleep(.002)
        if not required.issubset(seen):
            raise RuntimeError('Finished without paired input for selected hand(s).')

    def close(self):
        self.active = False
        if self.initialized:
            self.check(self.lib.CoreSdk_ShutDown(), 'Shutdown')
            self.initialized = False
            print('MANUS_SHUTDOWN', flush=True)


def parser():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--sdk-root', type=Path, required=True)
    p.add_argument('--connection', choices=['integrated', 'local'], default='integrated')
    p.add_argument('--settings-dir', type=lambda value: Path(value).expanduser().resolve())
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='right')
    p.add_argument('--left-id', type=int)
    p.add_argument('--right-id', type=int)
    p.add_argument('--left-calibration', type=lambda value: Path(value).expanduser().resolve())
    p.add_argument('--right-calibration', type=lambda value: Path(value).expanduser().resolve())
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--seconds', type=float, default=0)
    p.add_argument('--startup-timeout', type=float, default=20)
    p.add_argument('--check', action='store_true', help='Import/ABI check only; no SDK initialization or USB access')
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if sys.platform != 'linux':
        p.error('Use Linux Python; existing Windows entry points remain separate.')
    if (not all(1024 <= port <= 65535 for port in (args.angle_port, args.skeleton_port))
            or args.angle_port == args.skeleton_port or not math.isfinite(args.seconds)
            or args.seconds < 0 or not math.isfinite(args.startup_timeout) or args.startup_timeout <= 0):
        p.error('Invalid ports, duration or startup timeout')
    sdk, native = load_sdk(args.sdk_root)
    for side in ('left', 'right'):
        path = getattr(args, side + '_calibration')
        if path:
            data = calibration_file(path)
            print('CALIBRATION_FILE ' + json.dumps(dict(hand=side, file=str(path), bytes=len(data),
                  sha256=hashlib.sha256(data).hexdigest()), ensure_ascii=False), flush=True)
    expected = dict(ManusHost=356, ErgonomicsData=168, ErgonomicsStream=5392,
                    NodeInfo=20, SkeletonNode=44, RawSkeletonInfo=16)
    for name, size in expected.items():
        if sdk.ffi.sizeof(name) != size:
            raise RuntimeError('Unsupported SDK ABI: ' + name)
    print('MANUS_LIBRARY ' + str(native), flush=True)
    if args.check:
        print('MANUS_IMPORT_ABI_PASS (no USB opened)', flush=True)
        return 0
    sender = Sender(sdk, args)
    try:
        sender.run()
    except KeyboardInterrupt:
        pass
    finally:
        sender.close()
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError, OSError, ImportError) as exc:
        print('MANUS_ERROR: ' + str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1)
