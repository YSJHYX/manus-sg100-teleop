"""MuJoCo left/right/both simulation, installation check and offline replay."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]/'shared/sg100'


def absolute(value):
    return str(Path(value).expanduser().resolve())


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    sim = sub.add_parser('sim')
    sim.add_argument('--hand', choices=['left', 'right', 'both'], default='left')
    sim.add_argument('--visual', choices=['original', 'lite'], default='original',
                     help='Optional reduced left visual meshes; right/physics unchanged')
    sim.add_argument('--headless', action='store_true')
    sim.add_argument('--no-web', action='store_true')
    sim.add_argument('--host', default='0.0.0.0')
    sim.add_argument('--angle-port', type=int, default=5005)
    sim.add_argument('--skeleton-port', type=int, default=5006)
    sim.add_argument('--web-port', type=int, default=8767)
    sim.add_argument('--left-id', type=int)
    sim.add_argument('--right-id', type=int)
    sim.add_argument('--record', type=absolute)
    sim.add_argument('--record-hz', type=float, default=60)
    sim.add_argument('--seconds', type=float, default=0)
    replay = sub.add_parser('replay')
    replay.add_argument('session', type=absolute)
    replay.add_argument('--output', type=absolute)
    for key, default, kind in [('fps', 30, int), ('width', 960, int), ('height', 800, int),
                              ('azimuth', 90, float), ('elevation', -8, float),
                              ('distance', None, float), ('max-seconds', 0, float)]:
        replay.add_argument('--'+key, default=default, type=kind)
    check = sub.add_parser('check')
    check.add_argument('--compile', action='store_true', help='Compile all three scenes; more RAM/time')
    check.add_argument('--regression', action='store_true', help='Also run hand/stream/collision checks')
    for a in [sim, replay, check]:
        a.add_argument('--dry-run', action='store_true')
    return p


def plans(a):
    if a.action == 'sim':
        if a.seconds < 0 or a.record_hz <= 0:
            raise ValueError('Use seconds >= 0 and record-hz > 0')
        cmd = [sys.executable, '-u', str(ROOT/'live_manus_sg100_hands.py')]
        keys = ['hand', 'visual', 'host', 'angle_port', 'skeleton_port', 'web_port', 'left_id',
                'right_id', 'record', 'record_hz', 'seconds']
        for key in keys:
            if getattr(a, key) is not None:
                cmd += ['--'+key.replace('_', '-'), str(getattr(a, key))]
        for key in ['headless', 'no_web']:
            if getattr(a, key):
                cmd.append('--'+key.replace('_', '-'))
        return [(ROOT, cmd)]
    if a.action == 'replay':
        cmd = [sys.executable, '-u', str(ROOT/'render_sg100_recording.py'), a.session]
        for key in ['output', 'fps', 'width', 'height', 'azimuth', 'elevation', 'distance', 'max_seconds']:
            if getattr(a, key) is not None:
                cmd += ['--'+key.replace('_', '-'), str(getattr(a, key))]
        return [(ROOT, cmd)]
    cmd = [sys.executable, str(ROOT/'check_install.py')]
    if a.compile:
        cmd.append('--compile')
    commands = [(ROOT, cmd)]
    if a.regression:
        commands.append((ROOT, [sys.executable, str(ROOT/'check_sg100_hands.py')]))
    return commands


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
    for cwd, cmd in commands:
        result = subprocess.run(cmd, cwd=cwd)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
