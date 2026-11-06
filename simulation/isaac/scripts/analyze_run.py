"""Summarize observed rates and target/feedback errors, without inferred network latency."""
import argparse
import csv
import json
import math
from pathlib import Path
import statistics

NAMES = ('thumb_j1', 'thumb_j2', 'thumb_j3', 'index_j1', 'index_j2', 'index_j3',
         'middle_j1', 'middle_j2', 'little_j1', 'little_j2', 'little_j3')


def summary(values):
    values = sorted(values)
    if not values:
        return None
    return dict(n=len(values), median=statistics.median(values),
                p95=values[min(len(values)-1, math.ceil(.95*len(values))-1)], maximum=max(values))


def metrics(path):
    values = []
    for line in path.read_text(errors='replace').splitlines() if path.exists() else []:
        if line.startswith('{'):
            try:
                values.append(json.loads(line))
            except ValueError:
                pass
    return values


def analyze(path):
    sim = metrics(path/'isaac.log')
    worker = metrics(path/'worker.log')
    rows = list(csv.DictReader((path/'joints.csv').open()))
    result = dict(source=str(path), observed_duration_s=max([float(r['elapsed_s']) for r in rows] or [0]),
        simulation={k: summary([m[k] for m in sim if k in m]) for k in [
            'physics_hz', 'render_hz', 'capture_hz', 'real_time_factor', 'render_p95_ms',
            'capture_p95_ms', 'physics_p95_ms', 'preview_dropped', 'clipped_s']}, hands={})
    for side in sorted({r['side'] for r in rows}):
        data = [r for r in rows if r['side'] == side]
        live = [r for r in data if r['status'] == 'LIVE']
        w = [m['hands'][side] for m in worker if side in m.get('hands', {})]
        wl = [m for m in w if m['status'] == 'LIVE']
        errors = [abs(float(r[n+'_actual_rad'])-float(r[n+'_target_rad']))*180/math.pi
                  for r in (live or data) for n in NAMES]
        hand = dict(statuses=sorted({r['status'] for r in data}), tracking_error_deg=summary(errors),
                    local_command_age_ms=summary([float(r['command_age_ms']) for r in data if r['command_age_ms']]))
        for key in ['angle_hz', 'skeleton_hz', 'control_hz', 'ik_p95_ms', 'guard_ms']:
            hand[key] = summary([m[key] for m in wl if m.get(key) is not None])
        stale = [r for r in data if r['status'] == 'STALE']
        hand['stale_samples'] = len(stale)
        result['hands'][side] = hand
    if (path/'worker.csv').exists():
        work = list(csv.DictReader((path/'worker.csv').open()))
        for side in result['hands']:
            values = [r for r in work if r['side'] == side]
            result['hands'][side]['ik_ms'] = summary([float(r['ik_ms']) for r in values])
            result['hands'][side]['guard_ms'] = summary([float(r['guard_ms']) for r in values])
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('--output', type=Path)
    a = p.parse_args()
    result = analyze(a.run)
    text = json.dumps(result, indent=2)
    (a.output or a.run/'analysis.json').write_text(text)
    print(text)
