"""Run a local MANUS glove and the existing SG100 MuJoCo simulation on Linux."""
import argparse
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def parser():
    local = HERE / '.local.json'
    settings = json.loads(local.read_text()) if local.is_file() else {}
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--sdk-root', type=lambda value: str(Path(value).expanduser().resolve()),
                   default=os.environ.get('MANUS_SDK_ROOT') or settings.get('sdk_root'))
    p.add_argument('--connection', choices=['integrated', 'local'], default='integrated')
    p.add_argument('--settings-dir', type=lambda value: str(Path(value).expanduser().resolve()))
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='right')
    p.add_argument('--left-id', type=int)
    p.add_argument('--right-id', type=int)
    for side in ('left', 'right'):
        p.add_argument('--' + side + '-calibration',
                       type=lambda value: str(Path(value).expanduser().resolve()),
                       default=settings.get(side + '_calibration'))
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--web-port', type=int, default=8767)
    p.add_argument('--runtime', choices=['responsive', 'original'], default='responsive')
    p.add_argument('--pinch-mode', choices=['original', 'coordinated'], default='coordinated')
    p.add_argument('--control-hz', type=float, default=100)
    p.add_argument('--render-hz', type=float, default=60)
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--diagnostics', action='store_true')
    p.add_argument('--headless', action='store_true')
    p.add_argument('--no-web', action='store_true')
    p.add_argument('--seconds', type=float, default=0)
    p.add_argument('--startup-timeout', type=float, default=20)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument('--check', action='store_true')
    modes.add_argument('--sender-only', action='store_true')
    modes.add_argument('--sim-only', action='store_true')
    modes.add_argument('--dry-run', action='store_true', help='Print commands without starting SDK or simulation')
    return p


def commands(args):
    common = ['--hand', args.hand, '--angle-port', str(args.angle_port),
              '--skeleton-port', str(args.skeleton_port), '--seconds', str(args.seconds)]
    for side in ('left', 'right'):
        if getattr(args, side + '_id') is not None:
            common += ['--' + side + '-id', str(getattr(args, side + '_id'))]
    sender = [sys.executable, '-u', str(HERE / 'manus_sender.py'),
              '--sdk-root', args.sdk_root or '', '--connection', args.connection,
              '--startup-timeout', str(args.startup_timeout), *common]
    for side in ('left', 'right'):
        calibration = getattr(args, side + '_calibration')
        if calibration:
            sender += ['--' + side + '-calibration', calibration]
    if args.settings_dir:
        sender += ['--settings-dir', args.settings_dir]
    runtime = (HERE / 'mujoco_runtime.py' if args.runtime == 'responsive' else
               ROOT / 'simulation/shared/sg100/live_manus_sg100_hands.py')
    sim = [sys.executable, '-u', str(runtime), '--host', args.host,
           '--web-port', str(args.web_port), *common]
    if args.runtime == 'responsive':
        sim += ['--control-hz', str(args.control_hz), '--render-hz', str(args.render_hz),
                '--pinch-mode', args.pinch_mode]
        if args.diagnostics:
            sim.append('--diagnostics')
    for option in ('headless', 'no_web'):
        if getattr(args, option):
            sim += ['--' + option.replace('_', '-')]
    return sender, sim


def check_ports(args):
    ports = [(socket.SOCK_DGRAM, args.angle_port), (socket.SOCK_DGRAM, args.skeleton_port)]
    if not args.no_web:
        ports.append((socket.SOCK_STREAM, args.web_port))
    for kind, port in ports:
        with socket.socket(socket.AF_INET, kind) as sock:
            if kind == socket.SOCK_STREAM:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((args.host, port))
            except OSError as exc:
                raise RuntimeError(f'Port {port} is occupied; stop the old simulation or select different ports.') from exc


def stop_children(children):
    for child in reversed(children):
        if child.poll() is None:
            try:
                os.killpg(child.pid, signal.SIGINT)
            except ProcessLookupError:
                pass
    for child in reversed(children):
        try:
            child.wait(timeout=12)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if sys.platform != 'linux':
        p.error('This additional entry point requires Linux.')
    if not args.sim_only and not args.sdk_root:
        p.error('Set --sdk-root to the external MANUS Linux SDK folder, or set MANUS_SDK_ROOT.')
    if (not math.isfinite(args.control_hz) or not 10 <= args.control_hz <= 200
            or not math.isfinite(args.render_hz) or not 5 <= args.render_hz <= 120
            or not math.isfinite(args.seconds) or args.seconds < 0
            or not math.isfinite(args.startup_timeout) or args.startup_timeout <= 0
            or any(not 1024 <= value <= 65535 for value in (args.angle_port, args.skeleton_port, args.web_port))
            or args.angle_port == args.skeleton_port):
        p.error('Invalid duration, timeout or ports')
    sender, sim = commands(args)
    if args.dry_run:
        print(json.dumps({'sender': sender, 'simulation': sim}, indent=2))
        return 0
    if args.check:
        for command in ([sys.executable, str(ROOT / 'simulation/mujoco/run.py'), 'check'], sender + ['--check']):
            result = subprocess.run(command, cwd=ROOT)
            if result.returncode:
                return result.returncode
        return 0
    if args.sender_only:
        return subprocess.call(sender, cwd=ROOT)
    if args.sim_only:
        return subprocess.call(sim, cwd=ROOT)
    check_ports(args)
    children = []
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    old_term = signal.signal(signal.SIGTERM, interrupted)
    try:
        # The SDK and MuJoCo run in separate processes. Closing either stops both.
        children.append(subprocess.Popen(sim, cwd=ROOT, start_new_session=True))
        children.append(subprocess.Popen(sender, cwd=ROOT, start_new_session=True))
        while True:
            for child in children:
                result = child.poll()
                if result is not None:
                    return result if result >= 0 else 1
            time.sleep(.1)
    except KeyboardInterrupt:
        return 0
    finally:
        stop_children(children)
        signal.signal(signal.SIGTERM, old_term)


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        print('LINUX_SIM_ERROR: ' + str(exc), file=sys.stderr)
        raise SystemExit(1)
