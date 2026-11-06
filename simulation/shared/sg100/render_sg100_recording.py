"""Render a saved SG100 session without MANUS, network, IK or physics stepping."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import sqlite3
import subprocess

import mujoco
import numpy as np


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('session', type=Path)
    p.add_argument('--output', type=Path)
    p.add_argument('--fps', type=int, default=30)
    p.add_argument('--width', type=int, default=960)
    p.add_argument('--height', type=int, default=800)
    p.add_argument('--azimuth', type=float)
    p.add_argument('--elevation', type=float)
    p.add_argument('--distance', type=float)
    p.add_argument('--max-seconds', type=float, default=0)
    args = p.parse_args()
    if not 1 <= args.fps <= 120 or min(args.width, args.height) < 32 or args.width % 2 or args.height % 2:
        p.error('Use fps 1..120 and even dimensions >=32')
    folder = args.session.expanduser().resolve()
    meta = json.loads((folder/'metadata.json').read_text())
    if meta['mujoco_version'] != mujoco.__version__:
        raise SystemExit(f'Use recording MuJoCo version {meta["mujoco_version"]}; current {mujoco.__version__}')
    if hashlib.sha256((folder/'model.mjb').read_bytes()).hexdigest() != meta['model_sha256']:
        raise SystemExit('model.mjb checksum mismatch')
    output = args.output or folder/'replay.mp4'
    output = output.expanduser().resolve()
    if output.exists():
        raise SystemExit(f'Output already exists; choose a new --output: {output}')
    output.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which('ffmpeg')
    if not ffmpeg:
        try:
            import imageio_ffmpeg
            ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            raise SystemExit('Offline video requires ffmpeg: python -m pip install imageio-ffmpeg')
    model = mujoco.MjModel.from_binary_path(str(folder/'model.mjb'))
    model.vis.global_.offwidth = max(args.width, model.vis.global_.offwidth)
    model.vis.global_.offheight = max(args.height, model.vis.global_.offheight)
    data = mujoco.MjData(model)
    db = sqlite3.connect(f'{(folder/"states.sqlite3").as_uri()}?mode=ro', uri=True)
    count, duration = db.execute('SELECT count(*),max(wall_s) FROM frames').fetchone()
    if not count:
        raise SystemExit('No committed states in recording')
    if args.max_seconds > 0:
        duration = min(duration, args.max_seconds)
    camera = mujoco.MjvCamera()
    mujoco.mjv_defaultCamera(camera)
    saved = meta['camera']
    camera.lookat[:] = saved['lookat']
    for name in ('distance','azimuth','elevation'):
        value = getattr(args, name)
        setattr(camera, name, saved[name] if value is None else value)
    option = mujoco.MjvOption()
    mujoco.mjv_defaultOption(option)
    option.geomgroup[3] = 0
    option.sitegroup[5] = 0
    rows = iter(db.execute('SELECT wall_s,state FROM frames ORDER BY idx'))
    current = next(rows)
    following = next(rows, None)
    frames = max(1, math.ceil(duration*args.fps)+1)
    proc = None
    try:
        with mujoco.Renderer(model, height=args.height, width=args.width) as renderer:
            proc = subprocess.Popen([ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-n',
                '-f','rawvideo','-pix_fmt','rgb24','-s',f'{args.width}x{args.height}',
                '-r',str(args.fps),'-i','pipe:0','-an','-c:v','libx264','-crf','18',
                '-pix_fmt','yuv420p',str(output)], stdin=subprocess.PIPE)
            for i in range(frames):
                t = i/args.fps
                while following is not None and following[0] <= t:
                    current = following
                    following = next(rows, None)
                state = np.frombuffer(current[1], dtype='<f8').copy()
                if len(state) != meta['state_size'] or not np.isfinite(state).all():
                    raise ValueError('Invalid saved state')
                mujoco.mj_setState(model, data, state, meta['state_spec'])
                mujoco.mj_forward(model, data)
                renderer.update_scene(data, camera=camera, scene_option=option)
                proc.stdin.write(renderer.render().tobytes())
                if i % args.fps == 0:
                    print(f'RENDER {i+1}/{frames}', flush=True)
            proc.stdin.close()
            if proc.wait():
                raise RuntimeError('ffmpeg encoding failed; output may be incomplete')
        print(f'VIDEO SAVED: {output}', flush=True)
    finally:
        db.close()
        if proc is not None and proc.poll() is None:
            if not proc.stdin.closed:
                proc.stdin.close()
            proc.wait()


if __name__ == '__main__':
    main()
