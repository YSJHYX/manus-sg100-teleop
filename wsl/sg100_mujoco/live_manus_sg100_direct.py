"""MANUS absolute degrees -> SG100 control. No pose capture or calibration."""
import argparse
from collections import deque
import json
from pathlib import Path
import socket
import time

import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parent

JOINT_BOOST_RULES = {
    'index_j2': (25.0, 1.5),
    'middle_j1': (30.0, 1.5),
    'little_j2': (30.0, 1.5),
}


def parse_packet(raw, glove_id):
    packet = json.loads(raw.decode("utf-8"))
    if not isinstance(packet, dict):
        raise ValueError("Expected a JSON object with a data array")
    if packet.get("isUserID") is True:
        raise ValueError("Received a user-ID stream, not a glove-ID stream")
    if "id" in packet and int(packet["id"]) != glove_id:
        raise ValueError(f"Different glove ID: {packet['id']}")
    values = np.asarray(packet["data"], dtype=float)
    if values.ndim != 1 or len(values) < 16 or not np.isfinite(values).all():
        raise ValueError("Expected at least 16 finite left-hand degree values")
    # Existing senders may trim unused pinky channels. They do not drive any
    # joint in this map; pad only those unused positions to retain a fixed-size packet vector.
    left = np.zeros(20)
    left[:min(len(values), 20)] = values[:20]
    return packet, left


class Receiver:
    def __init__(self, host, port, glove_id):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind((host, port))
        except OSError:
            self.sock.close()
            raise
        self.sock.setblocking(False)
        self.glove_id = glove_id
        self.latest = None
        self.last_receive = 0.0
        self.accepted = 0
        self.rejected = 0
        self.last_error = ""
        self.last_timestamp = None

    def poll(self):
        newest = None
        # Bound work even if datagrams arrive continuously. Drain queued input;
        # only the last valid frame drives the controller.
        for _ in range(512):
            try:
                raw, peer = self.sock.recvfrom(65535)
            except BlockingIOError:
                break
            try:
                packet, values = parse_packet(raw, self.glove_id)
                stamp = packet.get("timestamp_ns")
                if stamp is not None:
                    stamp = int(stamp)
                    if self.last_timestamp is not None and stamp <= self.last_timestamp:
                        raise ValueError("Duplicate or out-of-order timestamp_ns")
                    self.last_timestamp = stamp
            except (ValueError, TypeError, KeyError, OverflowError, UnicodeError) as exc:
                self.rejected += 1
                self.last_error = str(exc)
                continue
            received = time.monotonic()
            if self.latest is None:
                print(f"First valid packet: peer={peer}, keys={list(packet)}, "
                      f"channels={len(packet['data'])}, id={packet.get('id', 'absent')}", flush=True)
                if "id" not in packet:
                    print("NOTE: packets have no id; glove identity cannot be verified.", flush=True)
            self.latest = (packet, values)
            self.last_receive = received
            self.accepted += 1
            newest = values
        return newest

    def close(self):
        self.sock.close()


class DirectMapper:
    def __init__(self, model, config):
        self.entries = []
        self.initial = np.zeros(model.nu)
        seen = set()
        for name, spec in config['joints'].items():
            jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
            aid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, name + '_act')
            if jid < 0 or aid < 0 or model.actuator_trnid[aid, 0] != jid or aid in seen:
                raise ValueError(f'Invalid joint/actuator: {name}')
            seen.add(aid)
            if not model.jnt_limited[jid] or not model.actuator_ctrllimited[aid]:
                raise ValueError(f'Missing limits: {name}')
            lo = max(model.jnt_range[jid, 0], model.actuator_ctrlrange[aid, 0])
            hi = min(model.jnt_range[jid, 1], model.actuator_ctrlrange[aid, 1])
            if lo > hi:
                raise ValueError(f'Disjoint limits: {name}')
            item = dict(name=name, aid=aid, jid=jid, lo=lo, hi=hi, spec=spec)
            if 'fixed_deg' in spec:
                fixed = float(spec['fixed_deg'])
                if not np.isfinite(fixed) or not lo <= np.deg2rad(fixed) <= hi:
                    raise ValueError(f'Invalid fixed angle: {name}')
                self.initial[aid] = np.deg2rad(fixed)
            else:
                channels = np.asarray(spec['channels'], dtype=int)
                weights = np.asarray(spec['weights'], dtype=float)
                sign, gain = float(spec['sign']), float(spec['gain'])
                if (channels.ndim != 1 or len(channels) == 0 or channels.shape != weights.shape
                        or np.any(channels < 0) or np.any(channels >= 16)
                        or not np.isfinite(weights).all() or not np.isclose(weights.sum(), 1)
                        or sign not in (-1, 1) or not np.isfinite(gain) or gain < 0):
                    raise ValueError(f'Invalid direct mapping: {name}')
                item.update(channels=channels, weights=weights, scale=sign * gain)
                self.initial[aid] = np.clip(0, lo, hi)
            self.entries.append(item)
        if seen != set(range(model.nu)):
            raise ValueError('Configuration must cover every actuator')

    @staticmethod
    def feature(values, item):
        return float(values[item['channels']] @ item['weights'])

    @staticmethod
    def mapped_degrees(raw, item, values):
        degrees = raw * item['scale']
        if item['name'] == 'thumb_j1':
            return degrees * 4.0
        rule = JOINT_BOOST_RULES.get(item['name'])
        factor = rule[1] if rule is not None and raw > rule[0] else 1.0
        degrees *= factor
        return degrees

    def targets(self, values):
        values = np.asarray(values, dtype=float)
        if values.ndim != 1 or len(values) < 16 or not np.isfinite(values[:16]).all():
            raise ValueError('Expected at least 16 finite degree values')
        target = self.initial.copy()
        for item in self.entries:
            if 'channels' in item:
                degrees = self.mapped_degrees(self.feature(values, item), item, values)
                target[item['aid']] = np.clip(np.deg2rad(degrees), item['lo'], item['hi'])
        return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT / 'manus_sg100_direct_map.json')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int)
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--no-monitor', action='store_true', help='Disable the degree monitor')
    parser.add_argument('--monitor-port', type=int, default=8765)
    parser.add_argument('--seconds', type=float, default=0)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    timeout = float(config['stream_timeout_s'])
    if not np.isfinite(timeout) or timeout <= 0:
        raise ValueError('stream_timeout_s must be positive')
    model = mujoco.MjModel.from_xml_path(str(ROOT / 'scene.xml'))
    data = mujoco.MjData(model)
    mapper = DirectMapper(model, config)
    command = mapper.initial.copy()
    data.ctrl[:] = command
    rx = Receiver(args.host, args.port if args.port is not None else config['port'], int(config['glove_id']))
    viewer = None
    monitor = None
    commands = deque()
    try:
        if not args.no_monitor:
            from sg100_degree_monitor import DegreeMonitor, make_snapshot
            try:
                monitor = DegreeMonitor(args.monitor_port)
                print(f'Degree monitor (open in Windows browser): {monitor.url}', flush=True)
            except OSError as exc:
                print(f'Degree monitor unavailable: {exc}. Control continues; try --monitor-port 8766.', flush=True)
        if not args.headless:
            import mujoco.viewer as mj_viewer
            viewer = mj_viewer.launch_passive(model, data, key_callback=commands.append)
            with viewer.lock():
                viewer.cam.lookat[:] = [-0.005, -0.025, 0.105]
                viewer.cam.distance = 0.45
                viewer.cam.azimuth = -90
                viewer.cam.elevation = -8
                viewer.opt.geomgroup[3] = 0
        print(f"UDP {args.host}:{rx.sock.getsockname()[1]}; glove={config['glove_id']}", flush=True)
        print('DIRECT degrees: sign * gain * input, then mechanical limits. P=pause/resume.', flush=True)
        print('No pose capture, offsets, endpoint normalization, smoothing or calibration files.', flush=True)
        start = previous = next_report = time.monotonic()
        accumulator = 0.0
        paused = False
        last_status = None
        next_monitor = 0.0
        while viewer is None or viewer.is_running():
            now = time.monotonic()
            if args.seconds > 0 and now - start >= args.seconds:
                break
            dt = min(now - previous, 0.05)
            previous = now
            rx.poll()
            live = rx.latest is not None and time.monotonic() - rx.last_receive < timeout
            while commands:
                if commands.popleft() == 80:
                    paused = not paused
            if live and not paused:
                command = mapper.targets(rx.latest[1])
            data.ctrl[:] = command
            accumulator += dt
            while accumulator >= model.opt.timestep:
                mujoco.mj_step(model, data)
                accumulator -= model.opt.timestep
            if viewer:
                viewer.sync()
            status = 'PAUSED' if paused else ('LIVE' if live else 'WAITING / STALE: holding last target')
            if monitor and now >= next_monitor:
                monitor.update(make_snapshot(model, data, mapper, command,
                                             rx.latest[1] if rx.latest else None,
                                             status, rx.accepted, rx.rejected,
                                             rx.latest[0] if rx.latest else None))
                next_monitor = now + 0.1
            if status != last_status:
                print(status, flush=True)
                last_status = status
            if now >= next_report:
                print(f'valid={rx.accepted}, rejected={rx.rejected}', flush=True)
                if rx.latest:
                    packet = rx.latest[0]
                    raw_data = packet['data']
                    print(f"MANUS id={packet.get('id')} timestamp_ns={packet.get('timestamp_ns')} "
                          f"channels={len(raw_data)} (raw degrees; latest frame)", flush=True)
                    print('data[0:20] LEFT = ' + json.dumps(raw_data[:20]), flush=True)
                    print('data[20:40] RIGHT = ' + json.dumps(raw_data[20:40]), flush=True)
                next_report = now + 1
            time.sleep(0.002)
    finally:
        rx.close()
        if monitor:
            monitor.close()
        if viewer:
            viewer.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
