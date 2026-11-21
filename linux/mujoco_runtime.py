"""Linux scheduling/rendering wrapper around the unmodified original SG100 Hand.

Base mapping, free/index IK, guards, limits and physics come from the original
backend. An optional right middle/ring pinch coordinator lives only in linux/.
"""
import argparse
from collections import deque
import json
import math
from pathlib import Path
import signal
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / 'simulation/shared/sg100'
sys.path.insert(0, str(SHARED))
import mujoco
import numpy as np
import live_manus_sg100_hands as original
sys.path.insert(0, str(Path(__file__).resolve().parent))
from coordinated_pinch import CoordinatedPinch


class Deadline:
    """Absolute deadlines; drop missed slots rather than issuing catch-up bursts."""
    def __init__(self, hz, now):
        self.period = 1.0 / hz
        self.next = now
        self.skipped = 0

    def advance(self, now):
        self.next += self.period
        if self.next < now:
            missed = math.floor((now - self.next) / self.period) + 1
            self.next += missed * self.period
            self.skipped += missed
        return max(0.0, self.next - now)


class Control:
    def __init__(self, args):
        self.args = args
        original.build(SHARED)
        scene = SHARED / 'sg100_hands' / f'scene_{args.hand}.xml'
        self.model = mujoco.MjModel.from_xml_path(str(scene))
        self.data = mujoco.MjData(self.model)
        sides = ('left', 'right') if args.hand == 'both' else (args.hand,)
        self.hands = [original.Hand(side, self.model, args.hand) for side in sides]
        for hand in self.hands:
            # Runtime-only scheduling override; configuration files stay intact.
            hand.config['ik_rate_hz'] = args.control_hz
            if args.pinch_mode == 'coordinated' and hand.side == 'right':
                hand.ik = CoordinatedPinch(hand.ik, hand.guard)
            self.data.ctrl[hand.aids] = hand.command
        mujoco.mj_forward(self.model, self.data)
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.paused = threading.Event()
        self.error = None
        self.snapshot = {}
        self.pose = (self.data.qpos.copy(), self.data.qvel.copy(),
                     self.data.ctrl.copy(), float(self.data.time))
        self.thread = threading.Thread(target=self.run, name='sg100-control')

    def run(self):
        streams = None
        try:
            streams = original.Streams(self.args.host, self.args.angle_port,
                                       self.args.skeleton_port,
                                       {'left': self.args.left_id, 'right': self.args.right_id})
            began = previous = last_report = time.monotonic()
            next_report = began
            deadlines = Deadline(self.args.control_hz, began)
            accumulator = clipped = 0.0
            physics_steps = 0
            totals = {hand.side: 0 for hand in self.hands}
            packets = {hand.side: (0, 0) for hand in self.hands}
            previous_status = {}
            cycle_ms = []
            while not self.stop.is_set():
                cycle_start = now = time.monotonic()
                wall = now - previous
                previous = now
                clipped += max(0.0, wall - .05)
                accumulator += min(wall, .05)
                streams.poll()
                for hand in self.hands:
                    # This thread supplies the deadlines. Hand.update remains the
                    # original method, including its original time-based limits.
                    hand.next = now
                    if isinstance(hand.ik, CoordinatedPinch):
                        hand.ik.previous_full = hand.command.copy()
                    hand.update(streams, now, self.paused.is_set())
                    self.data.ctrl[hand.aids] = hand.command
                    if previous_status.get(hand.side) != hand.status:
                        gid = None if hand.frame is None else hand.frame['id']
                        print(hand.side.upper(), hand.status, 'glove', gid, flush=True)
                        previous_status[hand.side] = hand.status
                while accumulator >= self.model.opt.timestep:
                    mujoco.mj_step(self.model, self.data)
                    physics_steps += 1
                    accumulator -= self.model.opt.timestep
                with self.lock:
                    self.pose = (self.data.qpos.copy(), self.data.qvel.copy(),
                                 self.data.ctrl.copy(), float(self.data.time))
                cycle_ms.append((time.monotonic() - cycle_start) * 1000)
                if now >= next_report:
                    elapsed = max(now - last_report, 1e-9)
                    state = {hand.side: hand.snapshot(self.data) for hand in self.hands}
                    for hand in self.hands:
                        side, frame = hand.side, hand.frame
                        state[side]['control_hz_1s'] = round((hand.total - totals[side]) / elapsed, 2)
                        state[side]['control_target_hz'] = self.args.control_hz
                        totals[side] = hand.total
                        if frame:
                            received = (frame['angles'], frame['skeletons'])
                            state[side]['angle_input_hz_1s'] = round((received[0] - packets[side][0]) / elapsed, 2)
                            state[side]['skeleton_input_hz_1s'] = round((received[1] - packets[side][1]) / elapsed, 2)
                            packets[side] = received
                            if frame['angle']:
                                state[side]['angle_callback_age_ms'] = round((time.time_ns() - frame['angle']['timestamp_ns']) / 1e6, 3)
                            if frame['skeleton']:
                                state[side]['skeleton_callback_age_ms'] = round((time.time_ns() - frame['skeleton']['timestamp_ns']) / 1e6, 3)
                            if self.args.diagnostics and frame['angle'] and frame['geometry']:
                                values = np.asarray(frame['angle']['data'], float)
                                values = values[:20] if side == 'left' else values[20:40]
                                state[side]['input_angles_deg'] = values.round(3).tolist()
                                state[side]['direct_map_target_deg'] = np.rad2deg(hand.mapper.targets(values)).round(3).tolist()
                                state[side]['ik_report'] = hand.report
                                hand.ik.work.qpos[hand.ik.all_qadr] = self.data.qpos[hand.qadr]
                                mujoco.mj_kinematics(hand.model, hand.ik.work)
                                mujoco.mj_comPos(hand.model, hand.ik.work)
                                thumb_tip = hand.ik.tip(hand.ik.work, 'thumb')
                                state[side]['actual_tip_distances_mm'] = {f: round(float(np.linalg.norm(
                                    thumb_tip-hand.ik.tip(hand.ik.work, f))*1000), 3)
                                    for f in ('index', 'middle', 'ring')}
                        for label, samples in (('ik', hand.solve_samples), ('guard', hand.guard_samples)):
                            if samples:
                                state[side][label + '_p95_ms_1s'] = round(float(np.percentile(samples, 95)), 3)
                                samples.clear()
                    state.update(mode=self.args.hand, runtime='responsive', pinch_mode=self.args.pinch_mode,
                                 wall_s=round(now - began, 3), sim_s=round(self.data.time, 3),
                                 physics_steps_per_wall_s=round(physics_steps / max(now - began, 1e-9), 2),
                                 sim_time_clipped_s=round(clipped, 4), bad_packets=streams.bad,
                                 last_error=streams.last_error, skipped_control_slots=deadlines.skipped,
                                 cycle_p95_ms=round(float(np.percentile(cycle_ms, 95)), 3))
                    cycle_ms.clear()
                    with self.lock:
                        self.snapshot = state
                    next_report = now + 1
                    last_report = now
                self.stop.wait(deadlines.advance(time.monotonic()))
        except BaseException as exc:
            self.error = exc
            self.stop.set()
        finally:
            if streams:
                streams.close()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=10)
        if self.thread.is_alive():
            raise RuntimeError('Control worker did not stop')


def parser():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='right')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--left-id', type=int)
    p.add_argument('--right-id', type=int)
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--web-port', type=int, default=8767)
    p.add_argument('--pinch-mode', choices=['original', 'coordinated'], default='coordinated')
    p.add_argument('--control-hz', type=float, default=100)
    p.add_argument('--render-hz', type=float, default=60)
    p.add_argument('--headless', action='store_true')
    p.add_argument('--no-web', action='store_true')
    p.add_argument('--diagnostics', action='store_true')
    p.add_argument('--seconds', type=float, default=0)
    return p


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if (not math.isfinite(args.control_hz) or not 10 <= args.control_hz <= 200
            or not math.isfinite(args.render_hz) or not 5 <= args.render_hz <= 120
            or not math.isfinite(args.seconds) or args.seconds < 0):
        p.error('Use control-hz 10..200, render-hz 5..120, seconds >= 0')
    control = Control(args)
    render_data = mujoco.MjData(control.model)
    viewer = web = None
    keys = deque()
    frames = 0
    old_signal = signal.signal(signal.SIGTERM, lambda *unused: control.stop.set())
    control.thread.start()
    try:
        if not args.no_web:
            web = original.Dashboard(args.host, args.web_port)
        if not args.headless:
            from mujoco import viewer as mjviewer
            viewer = mjviewer.launch_passive(control.model, render_data, key_callback=keys.append)
            with viewer.lock():
                viewer.cam.lookat[:] = [0, -.025, .105]
                viewer.cam.distance = 1.05 if args.hand == 'both' else .45
                viewer.cam.azimuth, viewer.cam.elevation = 90, -8
                viewer.opt.geomgroup[3] = 0
                viewer.opt.sitegroup[5] = 0
        print(f'HANDS {args.hand}; runtime=responsive; control_target={args.control_hz}Hz; '
              f'render_target={args.render_hz}Hz; pinch={args.pinch_mode}; original Hand/guard; UDP {args.angle_port}/{args.skeleton_port}', flush=True)
        began = last_report = time.monotonic()
        render_deadline = Deadline(args.render_hz, began)
        old_frames = 0
        while not control.stop.is_set() and (viewer is None or viewer.is_running()):
            now = time.monotonic()
            if args.seconds and now - began >= args.seconds:
                break
            while keys:
                if keys.popleft() in (ord('p'), ord('P')):
                    control.paused.clear() if control.paused.is_set() else control.paused.set()
            if viewer:
                with control.lock:
                    qpos, qvel, ctrl, sim_time = control.pose
                # The renderer gets a snapshot, never the worker's mutable MjData.
                with viewer.lock():
                    render_data.qpos[:] = qpos
                    render_data.qvel[:] = qvel
                    render_data.ctrl[:] = ctrl
                    render_data.time = sim_time
                    mujoco.mj_forward(control.model, render_data)
                viewer.sync()
                frames += 1
            if now - last_report >= 1:
                with control.lock:
                    state = dict(control.snapshot)
                state['viewer_sync_hz_1s'] = round((frames - old_frames) / (now - last_report), 2)
                state['render_target_hz'] = args.render_hz
                if web:
                    web.update(state)
                print(json.dumps(state, ensure_ascii=False, allow_nan=False), flush=True)
                last_report, old_frames = now, frames
            control.stop.wait(render_deadline.advance(time.monotonic()))
    except KeyboardInterrupt:
        pass
    finally:
        control.close()
        if viewer:
            viewer.close()
        if web:
            web.close()
        signal.signal(signal.SIGTERM, old_signal)
    if control.error:
        raise RuntimeError('Control worker failed: ' + str(control.error)) from control.error
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError, OSError) as exc:
        print('LINUX_RUNTIME_ERROR: ' + str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1)
