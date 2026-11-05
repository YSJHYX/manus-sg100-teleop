"""Launch owned processes and release all of them on normal exit, errors or Ctrl+C."""
import argparse
import json
from datetime import datetime
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def stop(process):
    def remaining_group():
        # A parent can exit before its encoder. The entire session belongs to this launch.
        for sig, seconds in [(signal.SIGTERM, 2), (signal.SIGKILL, .5)]:
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                return
            deadline = time.monotonic()+seconds
            while time.monotonic() < deadline:
                try:
                    os.killpg(process.pid, 0)
                except ProcessLookupError:
                    return
                time.sleep(.05)
    if process.poll() is not None:
        remaining_group()
        return
    for sig, seconds in [(signal.SIGINT, 10), (signal.SIGTERM, 3), (signal.SIGKILL, 2)]:
        try:
            os.killpg(process.pid, sig)
            process.wait(timeout=seconds)
            remaining_group()
            return
        except subprocess.TimeoutExpired:
            pass
        except ProcessLookupError:
            return


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='left')
    p.add_argument('--left-id', type=int)
    p.add_argument('--right-id', type=int)
    p.add_argument('--output', type=Path)
    p.add_argument('--bridge-port', type=int, default=5500)
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--command-port', type=int, default=5010)
    a, remaining = p.parse_known_args()
    output = a.output or ROOT/'outputs'/datetime.now().strftime('run_%Y%m%d_%H%M%S')
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output/'supervisor.pid').write_text(str(os.getpid())+'\n')
    (output/'launch.json').write_text(json.dumps(dict(argv=sys.argv, supervisor_pid=os.getpid(),
        isaac_python=os.environ.get('SG100_ISAAC_PYTHON'), ik_python=os.environ.get('SG100_IK_PYTHON')), indent=2))
    ik = os.environ['SG100_IK_PYTHON']
    isaac = os.environ['SG100_ISAAC_PYTHON']
    processes, logs = [], []
    def launch(command, name):
        log = (output/name).open('x')
        logs.append(log)
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        processes.append(process)
        return process
    try:
        reference = output/'fk_reference.json'
        subprocess.run([ik, 'live/worker.py', '--hand', a.hand, '--reference', str(reference)], cwd=ROOT, check=True)
        worker_args = [ik, '-u', 'live/worker.py', '--hand', a.hand, '--output', str(output)]
        for name in ['bridge_port', 'angle_port', 'skeleton_port', 'command_port', 'left_id', 'right_id']:
            if getattr(a, name) is not None:
                worker_args += ['--'+name.replace('_', '-'), str(getattr(a, name))]
        worker = launch(worker_args, 'worker.log')
        sim = launch([isaac, '-u', 'live/isaac.py', '--hand', a.hand, '--command-port', str(a.command_port),
                      '--reference', str(reference), '--output', str(output)]+remaining, 'isaac.log')
        print(f'运行记录：{output}\n预览地址（默认）：http://127.0.0.1:8080/\nCtrl+C 停止全部本次进程。', flush=True)
        deadline = time.monotonic()+180
        ready = False
        while sim.poll() is None:
            if worker.poll() is not None:
                raise RuntimeError(f'IK worker exited ({worker.returncode}); see {output}/worker.log')
            if not ready:
                log = (output/'isaac.log').read_text(errors='replace')
                if 'ISAAC_READY' in log:
                    print('ISAAC_READY：现在可连接客户端和发送手套数据。', flush=True)
                    ready = True
                elif time.monotonic() > deadline:
                    raise RuntimeError('Isaac startup exceeded 180s; see isaac.log')
            time.sleep(.2)
        if sim.returncode:
            raise RuntimeError(f'Isaac exited ({sim.returncode}); see {output}/isaac.log')
        if not (output/'complete.json').is_file():
            raise RuntimeError(f'Isaac did not complete validation; see {output}/failure.txt and isaac.log')
        return 0
    finally:
        for process in reversed(processes):
            stop(process)
        for log in logs:
            log.close()
        print('本次仿真与 IK 进程已退出。', flush=True)


if __name__ == '__main__':
    def terminate(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, terminate)
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
