"""Start local MANUS Integrated SDK -> Linux retargeter -> Isaac Sim window."""
import argparse
from datetime import datetime
import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def parser():
    config = HERE / '.local.json'
    settings = json.loads(config.read_text()) if config.is_file() else {}
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('--isaac-python', default=os.environ.get('SG100_ISAAC_PYTHON') or settings.get('isaac_python'))
    p.add_argument('--ik-python', default=os.environ.get('SG100_IK_PYTHON') or str(HERE / '.venv/bin/python'))
    p.add_argument('--sdk-root', default=os.environ.get('MANUS_SDK_ROOT') or settings.get('sdk_root'))
    p.add_argument('--connection', choices=['integrated', 'local'], default='integrated')
    p.add_argument('--settings-dir', type=Path)
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='right')
    for side in ('left', 'right'):
        p.add_argument('--' + side + '-id', type=int)
        p.add_argument('--' + side + '-calibration', type=Path, default=settings.get(side + '_calibration'))
    p.add_argument('--pinch-mode', choices=['original', 'coordinated'], default='coordinated')
    p.add_argument('--control-hz', type=float, default=100.)
    p.add_argument('--render-hz', type=float, default=60.)
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--command-port', type=int, default=5010)
    p.add_argument('--gpu', type=int, default=0)
    p.add_argument('--width', type=int, default=960)
    p.add_argument('--height', type=int, default=720)
    p.add_argument('--headless', action='store_true')
    p.add_argument('--seconds', type=float, default=0)
    p.add_argument('--startup-timeout', type=float, default=300., help='Isaac initialization deadline')
    p.add_argument('--glove-timeout', type=float, default=20., help='Paired glove input deadline after Isaac is ready')
    p.add_argument('--output', type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--demo', action='store_true', help='Synthetic joint motion; no SDK/USB/IK worker')
    mode.add_argument('--sim-only', action='store_true', help='Run worker and Isaac; provide native40/MSP1 externally')
    mode.add_argument('--check', action='store_true', help='CPU dependencies, model/FK and SDK ABI; no GPU/USB')
    p.add_argument('--dry-run', action='store_true')
    return p


def python_path(value):
    # Do not resolve symlinks: venv/bin/python must retain its pyvenv.cfg context.
    path = Path(value).expanduser().absolute()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError('Python executable missing: ' + str(path))
    return str(path)


def discover_isaac():
    candidates = []
    if os.environ.get('CONDA_PREFIX'):
        candidates.append(Path(os.environ['CONDA_PREFIX']) / 'bin/python')
    for name in ('isaaclab-heyman', 'isaaclab'):
        candidates.append(Path.home() / 'miniconda3/envs' / name / 'bin/python')
    for path in candidates:
        prefix = path.parent.parent
        if path.is_file() and list(prefix.glob('lib/python*/site-packages/isaacsim-*.dist-info')):
            return str(path)
    raise ValueError('Specify --isaac-python /path/to/Isaac/python or SG100_ISAAC_PYTHON')


def commands(a, output):
    shared = ['--hand', a.hand]
    for side in ('left', 'right'):
        value = getattr(a, side + '_id')
        if value is not None:
            shared += ['--' + side + '-id', str(value)]
    worker = [a.ik_python, '-u', str(HERE / 'isaac_worker.py'), *shared,
              '--pinch-mode', a.pinch_mode, '--control-hz', str(a.control_hz),
              '--angle-port', str(a.angle_port), '--skeleton-port', str(a.skeleton_port),
              '--command-port', str(a.command_port), '--output', str(output)]
    reference = output / 'fk_reference.json'
    reference_command = worker + ['--reference', str(reference)]
    sim = [a.isaac_python, '-u', str(HERE / 'isaac_runtime.py'), '--hand', a.hand,
           '--gpu', str(a.gpu), '--width', str(a.width), '--height', str(a.height),
           '--fps', str(a.render_hz), '--seconds', str(a.seconds),
           '--command-port', str(a.command_port), '--reference', str(reference), '--output', str(output)]
    if a.headless:
        sim.append('--headless')
    if a.demo:
        sim.append('--demo')
    sender = [a.ik_python, '-u', str(HERE / 'manus_sender.py'), '--sdk-root', str(a.sdk_root or ''),
              '--connection', a.connection, '--startup-timeout', str(a.glove_timeout), *shared,
              '--angle-port', str(a.angle_port), '--skeleton-port', str(a.skeleton_port)]
    if a.settings_dir:
        sender += ['--settings-dir', str(a.settings_dir.expanduser().resolve())]
    for side in ('left', 'right'):
        calibration = getattr(a, side + '_calibration')
        if calibration:
            sender += ['--' + side + '-calibration', str(Path(calibration).expanduser().resolve())]
    # SDK and worker remain alive until the simulator ends, including finite runs.
    return dict(reference=reference_command, worker=worker, simulation=sim, sender=sender)


def preflight_ports(a):
    ports = [] if a.demo else [a.angle_port, a.skeleton_port, a.command_port]
    for port in ports:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            try:
                sock.bind(('127.0.0.1', port))
            except OSError as exc:
                raise RuntimeError(f'UDP {port} occupied; close the previous local simulation or choose another port') from exc


def wait_ready(process, log_path, marker, timeout, processes):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        for name, child in processes:
            if child.poll() is not None:
                raise RuntimeError(f'{name} exited ({child.returncode}); see {log_path.parent}/{name}.log')
        if marker in log_path.read_text(errors='replace'):
            return
        time.sleep(.2)
    raise RuntimeError(f'Timed out waiting for {marker}; see {log_path}')


def report_status(output):
    try:
        state = json.loads((output / 'worker_status.json').read_text())
    except (OSError, ValueError):
        return  # Writer may be between truncate and flush.
    for side, hand in state['hands'].items():
        print(f"{side.upper()} {hand['status']} glove={hand['id']} "
              f"control={hand['control_hz']:.1f}Hz input={hand['angle_hz']:.1f}Hz", flush=True)


def stop_process(process):
    # Reuse the existing Isaac supervisor's owned process-group cleanup.
    spec = importlib.util.spec_from_file_location('sg100_isaac_supervisor', ROOT / 'simulation/isaac/scripts/run.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.stop(process)


def main(argv=None):
    p = parser()
    a = p.parse_args(argv)
    if sys.platform != 'linux':
        p.error('This entry point requires Linux')
    if (not math.isfinite(a.control_hz) or not 10 <= a.control_hz <= 200
            or not math.isfinite(a.render_hz) or not 5 <= a.render_hz <= 120
            or not math.isfinite(a.seconds) or a.seconds < 0
            or any(not math.isfinite(v) or v <= 0 for v in (a.startup_timeout, a.glove_timeout))
            or any(not 1024 <= n <= 65535 for n in (a.angle_port, a.skeleton_port, a.command_port))
            or len({a.angle_port, a.skeleton_port, a.command_port}) != 3
            or a.gpu < 0 or not 64 <= a.width <= 3840 or not 64 <= a.height <= 2160
            or any(v is not None and not 0 < v <= 0xffffffff for v in (a.left_id, a.right_id))):
        p.error('Invalid frequency, duration, timeout, port, ID or window size')
    if not (a.demo or a.sim_only) and not a.sdk_root:
        p.error('Set --sdk-root, MANUS_SDK_ROOT or linux/.local.json sdk_root')
    a.ik_python = python_path(a.ik_python)
    a.isaac_python = python_path(a.isaac_python or discover_isaac())
    output = (a.output or HERE / 'isaac_outputs' / datetime.now().strftime('run_%Y%m%d_%H%M%S_%f')).expanduser().resolve()
    plan = commands(a, output)
    if a.dry_run:
        order = ['reference'] + ([] if a.demo else ['worker']) + ['simulation']
        if not (a.demo or a.sim_only):
            order.append('sender')
        print(json.dumps(dict(output=str(output), start_order=order,
                              demo=a.demo, sim_only=a.sim_only, commands=plan), indent=2))
        return 0
    # Avoid importing Kit in the supervisor or mixing its Python ABI with MANUS.
    probe = "import importlib.metadata as m, importlib.util as u; print('ISAAC_PACKAGE', m.version('isaacsim')); assert u.find_spec('isaacsim'), 'isaacsim missing'"
    subprocess.run([a.isaac_python, '-B', '-c', probe], check=True, timeout=30)
    if a.check:
        with tempfile.TemporaryDirectory(prefix='sg100-isaac-check-') as folder:
            checked = commands(a, Path(folder))
            subprocess.run(checked['reference'], cwd=ROOT, check=True, timeout=60)
            subprocess.run(checked['sender'] + ['--check'], cwd=ROOT, check=True, timeout=30)
        print('LOCAL_ISAAC_CHECK_PASS: model/FK + installed Isaac package + MANUS ABI; no GPU/USB initialized')
        return 0
    if not a.headless and not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        raise RuntimeError('No desktop display. Run in a desktop terminal, or use --headless --seconds 15')
    preflight_ports(a)
    output.mkdir(parents=True, exist_ok=False)
    (output / 'launch.json').write_text(json.dumps(plan, indent=2))
    processes, logs = [], []
    def launch(name):
        log = (output / (name + '.log')).open('x')
        logs.append(log)
        child = subprocess.Popen(plan[name], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        processes.append((name, child))
        return child
    print('Run output: ' + str(output), flush=True)
    try:
        subprocess.run(plan['reference'], cwd=ROOT, check=True, timeout=60)
        if not a.demo:
            worker = launch('worker')
            wait_ready(worker, output / 'worker.log', 'WORKER_READY', 30, processes)
        sim = launch('simulation')
        wait_ready(sim, output / 'simulation.log', 'ISAAC_READY', a.startup_timeout, processes)
        print('ISAAC_READY: local PhysX window/model/FK ready.', flush=True)
        if not (a.demo or a.sim_only):
            launch('sender')
            print('MANUS started; check sender.log and worker_status.json for calibration and LIVE.', flush=True)
        next_report = time.monotonic()
        while sim.poll() is None:
            for name, child in processes:
                if child is not sim and child.poll() is not None:
                    raise RuntimeError(f'{name} exited ({child.returncode}); see {output}/{name}.log')
            if not a.demo and time.monotonic() >= next_report:
                report_status(output)
                next_report = time.monotonic() + 1
            time.sleep(.2)
        if sim.returncode or not (output / 'complete.json').is_file():
            raise RuntimeError(f'Isaac exited ({sim.returncode}); see {output}/simulation.log')
        return 0
    finally:
        for _, process in reversed(processes):
            stop_process(process)
        for log in logs:
            log.close()
        print('Local Isaac/MANUS processes stopped.', flush=True)


if __name__ == '__main__':
    def interrupted(*unused):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print('LINUX_ISAAC_ERROR: ' + str(exc), file=sys.stderr)
        raise SystemExit(1)
