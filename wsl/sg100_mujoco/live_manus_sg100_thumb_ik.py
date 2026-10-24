"""MANUS angles + skeleton positions -> experimental SG100 thumb IK."""
import argparse
from collections import deque
import json
from pathlib import Path
import time

import mujoco
import numpy as np

from live_manus_sg100_direct import DirectMapper, Receiver
from sg100_thumb_ik import SkeletonReceiver, ThumbIK
from sg100_thumb_ik_dashboard import IKDashboard
from sg100_ik_diagnostics import IKDiagnostics
from sg100_collision_guard import CollisionGuard
from sg100_state_recorder import StateRecorder

ROOT = Path(__file__).resolve().parent


def stream_state(angles, skeleton, timeout, max_pair_difference, now, paused):
    difference = None
    if angles.latest and skeleton.latest:
        stamp = angles.latest[0].get('timestamp_ns')
        if stamp is not None:
            difference = abs(int(stamp)-int(skeleton.latest[0]['timestamp_ns']))/1e9
    if paused:
        return 'PAUSED · 保持目标', False, difference
    if angles.latest is None or now-angles.last_receive >= timeout:
        return 'WAITING / STALE · 等待角度数据，保持目标', False, difference
    if skeleton.latest is None or now-skeleton.last_receive >= timeout:
        return 'WAITING / STALE · 等待骨架数据，保持目标', False, difference
    if difference is None or difference > max_pair_difference:
        return 'UNSYNCED · 两路数据时间未对齐，保持目标', False, difference
    return 'LIVE · 拇指 IK 控制', True, difference


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=ROOT/'sg100_thumb_ik.json')
    parser.add_argument('--map', type=Path, default=ROOT/'manus_sg100_direct_map.json')
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--angle-port', type=int)
    parser.add_argument('--skeleton-port', type=int)
    parser.add_argument('--web-port', type=int)
    parser.add_argument('--headless', action='store_true')
    parser.add_argument('--no-web', action='store_true')
    parser.add_argument('--inspection', action='store_true', help='Use original contact-disabled inspection scene')
    parser.add_argument('--seconds', type=float, default=0)
    parser.add_argument('--diagnostics', type=Path, help='New diagnostic CSV path; default logs/ik_diag_<time>.csv')
    parser.add_argument('--no-diagnostics', action='store_true', help='Disable CSV writing; keep live timing display')
    parser.add_argument('--show-markers', action='store_true')
    parser.add_argument('--record', type=Path, help='New session directory; state only')
    parser.add_argument('--record-hz', type=float, default=60)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    angle_map = json.loads(args.map.read_text())
    if angle_map['glove_id'] != config['glove_id']:
        raise ValueError('Angle map and IK glove IDs differ')
    model = mujoco.MjModel.from_xml_path(str(ROOT/('scene.xml' if args.inspection else 'scene_contact.xml')))
    data = mujoco.MjData(model)
    mapper, ik = DirectMapper(model, angle_map), ThumbIK(model, config)
    guard = None if args.inspection else CollisionGuard(model)
    command = mapper.initial.copy()
    data.ctrl[:] = command
    mujoco.mj_forward(model, data)
    rx = skeleton = viewer = dashboard = diagnostics = recorder = None
    commands = deque()
    try:
        rx = Receiver(args.host, args.angle_port if args.angle_port is not None else config['angle_port'], config['glove_id'])
        skeleton = SkeletonReceiver(args.host, args.skeleton_port if args.skeleton_port is not None else config['skeleton_port'], config['glove_id'])
        if not args.no_web:
            dashboard = IKDashboard(args.web_port if args.web_port is not None else config['web_port'])
            print(f'IK dashboard: http://localhost:{dashboard.server.server_port}/', flush=True)
        if not args.headless:
            import mujoco.viewer as mj_viewer
            viewer = mj_viewer.launch_passive(model, data, key_callback=commands.append)
            with viewer.lock():
                viewer.cam.lookat[:] = [-.005, -.025, .105]
                viewer.cam.distance = .45
                viewer.cam.azimuth, viewer.cam.elevation = -90, -8
                viewer.opt.geomgroup[3] = 0
        print(f'Angle UDP {rx.sock.getsockname()[1]}, skeleton UDP {skeleton.sock.getsockname()[1]}; P=pause/resume.', flush=True)
        print('Thumb position IK + smooth pinch targets. No O/C or pose calibration. Other finger angle rules retained.', flush=True)
        print('Contact solving '+('OFF (inspection)' if guard is None else 'ON; sampled target guard ON; thumb/palm mesh map V2 ON; clearance=1 mm for MuJoCo pairs, speed<=180 deg/s')
              + '. Gravity=0. Yellow=raw IK target, green=estimated thumb tip.', flush=True)
        now = start = previous = last_ik = time.monotonic()
        diag_path = None if args.no_diagnostics else (args.diagnostics or ROOT/'logs'/f'ik_diag_{time.strftime("%Y%m%d_%H%M%S")}_{time.time_ns()%1000000000:09d}.csv')
        diagnostics = IKDiagnostics(diag_path, start, 1000/config['ik_rate_hz'])
        if diagnostics.path:
            print(f'Diagnostic CSV: {diagnostics.path}', flush=True)
        print('Timing diagnostics enabled. Focus MuJoCo and press M to mark an observed stall; P still pauses.', flush=True)
        if args.record:
            recorder = StateRecorder(args.record, model, ROOT, config, angle_map, args.record_hz)
        now = start = previous = time.monotonic()
        next_ik = next_report = next_web = now
        accumulator = 0
        control_updates_total = physics_steps_total = 0
        print("TIMING FIX V1: kinematics-only IK; detailed guard/record timings ON", flush=True)
        paused = False
        report = None
        solve_ms = None
        last_status = None
        while viewer is None or viewer.is_running():
            now = time.monotonic()
            if args.seconds > 0 and now-start >= args.seconds:
                break
            wall_dt = now-previous
            dt = min(wall_dt, .05)
            previous = now
            poll_start = time.monotonic()
            rx.poll()
            angle_poll_ms = (time.monotonic()-poll_start)*1000
            poll_start = time.monotonic()
            skeleton.poll()
            skeleton_poll_ms = (time.monotonic()-poll_start)*1000
            this_solve_ms = None
            guard_filter_ms = record_ms = 0.0
            speed_limited = None
            ik_interval_ms = None
            user_mark = False
            while commands:
                key = commands.popleft()
                if key == 80:
                    paused = not paused
                elif key == 77:
                    user_mark = True
            status, live, difference = stream_state(rx, skeleton, config['stream_timeout_s'],
                                                  config['max_pair_time_difference_s'], now, paused)
            if live and now >= next_ik:
                began = time.monotonic()
                angle_command = mapper.targets(rx.latest[1])
                solution, report = ik.solve(skeleton.latest[1], angle_command)
                solve_ms = (time.monotonic()-began)*1000
                this_solve_ms = solve_ms
                ik_interval_ms = (now-last_ik)*1000
                max_step = np.deg2rad(config['thumb_max_speed_deg_s'])*min(now-last_ik, .05)
                speed_limited = bool(np.any(np.abs(solution-command[ik.aids]) > max_step+1e-10))
                thumb = command[ik.aids] + np.clip(solution-command[ik.aids], -max_step, max_step)
                command = angle_command.copy()
                command[ik.aids] = np.clip(thumb, ik.lo, ik.hi)
                if guard is not None:
                    guard_started = time.monotonic()
                    command = guard.filter(command, now-last_ik)
                    guard_filter_ms = (time.monotonic()-guard_started)*1000
                ik.previous = command[ik.aids].copy()
                control_updates_total += 1
                last_ik = now
                next_ik = now + 1/config['ik_rate_hz']
            elif not live:
                last_ik = now
                next_ik = now
            sim_start = time.monotonic()
            data.ctrl[:] = command
            accumulator += dt
            while accumulator >= model.opt.timestep:
                mujoco.mj_step(model, data)
                physics_steps_total += 1
                accumulator -= model.opt.timestep
            sim_ms = (time.monotonic()-sim_start)*1000
            if recorder is not None:
                record_started = time.monotonic()
                recorder.observe(data, status)
                record_ms = (time.monotonic()-record_started)*1000
            actual_tip = ik.tip(data, 'thumb')
            error = None if report is None else float(np.linalg.norm(actual_tip-np.array(report['target_m']))*1000)
            viewer_start = time.monotonic()
            if viewer:
                with viewer.lock():
                    viewer.user_scn.ngeom = 0
                    if args.show_markers and report:
                        for i, (point, color) in enumerate([(report['target_m'], [1,.8,.1,1]), (actual_tip, [.15,1,.5,1])]):
                            mujoco.mjv_initGeom(viewer.user_scn.geoms[i], mujoco.mjtGeom.mjGEOM_SPHERE,
                                               [.003,.003,.003], point, np.eye(3).reshape(9), color)
                            viewer.user_scn.ngeom += 1
                viewer.sync()
            viewer_ms = (time.monotonic()-viewer_start)*1000
            observed = time.monotonic()
            diagnostics.observe(observed, status, dict(
                ik_ms=this_solve_ms,
                ik_attempts=report.get('solver_attempts') if this_solve_ms is not None else None,
                ik_nfev=report.get('solver_nfev') if this_solve_ms is not None else None,
                loop_period_ms=wall_dt*1000, loop_work_ms=(observed-now)*1000,
                angle_poll_ms=angle_poll_ms, skeleton_poll_ms=skeleton_poll_ms,
                sim_ms=sim_ms, viewer_ms=viewer_ms,
                guard_filter_ms=guard_filter_ms, record_ms=record_ms,
                control_updates_total=control_updates_total, physics_steps_total=physics_steps_total,
                sim_time_s=float(data.time),
                pair_difference_ms=None if difference is None else difference*1000,
                angle_receive_age_ms=None if rx.latest is None else max(0,observed-rx.last_receive)*1000,
                skeleton_receive_age_ms=None if skeleton.latest is None else max(0,observed-skeleton.last_receive)*1000,
                angle_packets=rx.accepted, skeleton_packets=skeleton.accepted,
                angle_rejected=rx.rejected, skeleton_rejected=skeleton.rejected,
                skeleton_wire_format=skeleton.transport_format,
                skeleton_payload_bytes=skeleton.payload_bytes, skeleton_session=skeleton.session,
                skeleton_sequence=skeleton.sequence, skeleton_callback_seq=skeleton.callback_seq,
                skeleton_sequence_gaps=skeleton.sequence_gaps, skeleton_out_of_order=skeleton.out_of_order,
                skeleton_sender_restarts=skeleton.sender_restarts,
                ik_interval_ms=ik_interval_ms, speed_limited=speed_limited, user_mark=user_mark,
                fit_error_mm=None if report is None else report['fit_error_mm'], actual_error_mm=error,
            ))
            if status != last_status:
                print(status, flush=True)
                last_status = status
            if dashboard and now >= next_web:
                dashboard.update(dict(status=status, ik=report, angle_packets=rx.accepted,
                                      skeleton_packets=skeleton.accepted, skeleton_rejected=skeleton.rejected,
                                      pair_difference_ms=None if difference is None else difference*1000,
                                      solve_ms=solve_ms, actual_tip_m=actual_tip.tolist(), actual_error_mm=error,
                                      diagnostics=diagnostics.snapshot(), transport=skeleton.transport_stats(),
                                      collision=None if guard is None else guard.report(data),
                                      joints=[dict(name=item['name'], target_deg=float(np.rad2deg(command[item['aid']])),
                                                   actual_deg=float(np.rad2deg(data.qpos[model.jnt_qposadr[item['jid']]])))
                                              for item in mapper.entries]))
                next_web = now+.1
            if now >= next_report:
                stats = diagnostics.snapshot()
                wire = skeleton.transport_stats()
                print(f'WIRE format={wire["format"]}, bytes={wire["payload_bytes"]}, seq={wire["sequence"]}, '
                      f'callback_seq={wire["callback_seq"]}, sequence_gaps={wire["sequence_gaps"]}, '
                      f'out_of_order={wire["out_of_order"]}, restarts={wire["sender_restarts"]}', flush=True)
                print(f'angles={rx.accepted}, skeleton={skeleton.accepted}, skeleton_rejected={skeleton.rejected}'
                      + (f'; mode={report["mode"]}, fit={report["fit_error_mm"]:.1f} mm, actual_error={error:.1f} mm, solve={solve_ms:.1f} ms' if report else '')
                      + (f'; last_reject={skeleton.last_error}' if skeleton.last_error else ''), flush=True)
                print(f'DIAG ik_p95_1s={stats["ik_p95_ms_1s"]}, ik_max_1s={stats["ik_max_ms_1s"]}, '
                      f'loop_max_1s={stats["loop_max_ms_1s"]}; UNSYNCED entries={stats["unsynced_entries_total"]}, '
                      f'seconds={stats["unsynced_seconds_total"]:.3f}; IK_over_budget={stats["ik_over_budget_total"]}', flush=True)
                if guard is not None:
                    collision = guard.report(data)
                    print(f'COLLISION limited={collision["limited"]}, blocked={collision["blocked_updates"]}, '
                          f'contacts={collision["contacts"]}, penetration_mm={collision["penetration_mm"]:.3f}, '
                          f'guard_ms={collision["guard_ms"]:.2f}; pair={collision["last_pair"]}', flush=True)
                next_report = now+1
            time.sleep(.002)
    finally:
        if recorder is not None:
            recorder.close()
        if diagnostics:
            diagnostics.close()
        if rx:
            rx.close()
        if skeleton:
            skeleton.close()
        if viewer:
            viewer.close()
        if dashboard:
            dashboard.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
