"""Windows entry points: simulation sender or real SG100 right-hand control."""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def absolute(value):
    return str(Path(value).expanduser().resolve())


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='mode', required=True)
    sim = sub.add_parser('sim', help='Send MANUS to WSL; never opens robot serial')
    sim.add_argument('--hands', choices=['left', 'right', 'both'], default='both')
    sim.add_argument('--sdk-root', required=True, type=absolute)
    sim.add_argument('--target-ip')
    sim.add_argument('--wsl-distro')
    sim.add_argument('--left-id', type=int)
    sim.add_argument('--right-id', type=int)
    sim.add_argument('--angle-port', type=int, default=5005)
    sim.add_argument('--skeleton-port', type=int, default=5006)
    sim.add_argument('--seconds', type=float, default=0)
    sim.add_argument('--log', type=absolute)
    sim.add_argument('--check', action='store_true', help='DLL/ABI only, no stream')
    sim.add_argument('--dry-run', action='store_true')
    hw = sub.add_parser('hardware', help='Windows-local real RIGHT hand')
    actions = hw.add_subparsers(dest='action', required=True)
    for action in ['prepare', 'sender', 'control', 'report', 'test']:
        a = actions.add_parser(action)
        a.add_argument('--dry-run', action='store_true')
        if action in ['prepare', 'sender', 'control']:
            a.add_argument('--sdk-root', required=True, type=absolute,
                           help='MANUS SDK for sender; SG100 SDK for prepare/control')
        if action in ['sender', 'control']:
            a.add_argument('--config', type=absolute,
                           default=str(ROOT/'practical_operation/right_hand_constrained.json'))
            a.add_argument('--udp-port', type=int, default=5019)
        if action == 'sender':
            a.add_argument('--check', action='store_true')
        if action == 'control':
            a.add_argument('--port', default='COM3')
            a.add_argument('--seconds', type=float, default=0)
            a.add_argument('--near-neutral', action='store_true')
            a.add_argument('--execute', action='store_true', help='Enable real actuation; default preview')
    return p


def plans(a):
    if a.mode == 'sim':
        cwd = ROOT/'simulation/shared/manus'
        cmd = [sys.executable, '-u', str(cwd/'manus311_hands_sender.py'),
               '--sdk-root', a.sdk_root, '--hands', a.hands,
               '--angle-port', str(a.angle_port), '--port', str(a.skeleton_port),
               '--seconds', str(a.seconds)]
        for key in ['target_ip', 'wsl_distro', 'left_id', 'right_id', 'log']:
            if getattr(a, key) is not None:
                cmd += ['--'+key.replace('_', '-'), str(getattr(a, key))]
        if a.check:
            cmd.append('--check')
        return [(cwd, cmd)]
    cwd = ROOT/'practical_operation'
    if a.action == 'prepare':
        return [(cwd, ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass',
                       '-File', str(cwd/'prepare.ps1'), '-SdkRoot', a.sdk_root])]
    if a.action == 'sender':
        cmd = [sys.executable, '-u', str(cwd/'manus_constrained_sender.py'),
               '--sdk-root', a.sdk_root, '--config', a.config, '--port', str(a.udp_port)]
        if a.check:
            cmd.append('--check')
        return [(cwd, cmd)]
    if a.action == 'control':
        if a.execute and not a.near_neutral:
            raise ValueError('--execute requires --near-neutral')
        if not (a.seconds == 0 or 1 <= a.seconds <= 600):
            raise ValueError('--seconds must be 0 (continuous) or 1..600')
        cmd = [str(cwd/'bin/sg100_right_continuous.exe'), '--sdk-root', a.sdk_root,
               '--config', a.config, '--port', a.port, '--udp-port', str(a.udp_port),
               '--seconds', str(a.seconds)]
        if a.near_neutral:
            cmd.append('--near-neutral')
        if a.execute:
            cmd.append('--execute')
        return [(cwd, cmd)]
    files = ['report_constrained.py'] if a.action == 'report' else ['test_constrained.py', 'test_j2_bound.py', 'test_no_pinch.py', 'test_report.py']
    return [(cwd, [sys.executable, str(cwd/f)]) for f in files]


def main(argv=None):
    p = parser()
    a = p.parse_args(argv)
    try:
        commands = plans(a)
    except ValueError as e:
        p.error(str(e))
    if a.dry_run:
        print(json.dumps([{'cwd': str(cwd), 'argv': cmd} for cwd, cmd in commands], indent=2))
        return 0
    if sys.platform != 'win32' and not (a.mode == 'hardware' and a.action in ['test', 'report']):
        p.error('Run this entry point in Windows PowerShell with Windows Python, not WSL')
    for cwd, cmd in commands:
        result = subprocess.run(cmd, cwd=cwd)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
