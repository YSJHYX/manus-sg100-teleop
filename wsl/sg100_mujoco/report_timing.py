"""Summarize a diagnostic CSV; all rates use elapsed wall time."""
import argparse
import csv
from pathlib import Path
import numpy as np


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('csv',nargs='?',type=Path)
    args=p.parse_args();root=Path(__file__).resolve().parent
    path=args.csv or max((root/'logs').glob('ik_diag_*.csv'),key=lambda f:f.stat().st_mtime)
    rows=list(csv.DictReader(path.open(encoding='utf-8-sig')))
    if len(rows)<2:raise SystemExit('Not enough diagnostic rows')
    print('CSV:',path)
    active=[r for r in rows if r['status']=='LIVE']
    if len(active)<2:raise SystemExit('Not enough LIVE diagnostic rows')
    t=lambda r:float(r['elapsed_s'])
    for label,key in [('Angle received','angle_packets'),('Skeleton received','skeleton_packets')]:
        changed=[r for i,r in enumerate(rows) if i and int(r[key])>int(rows[i-1][key])]
        if len(changed)>1:
            hz=(int(changed[-1][key])-int(changed[0][key]))/(t(changed[-1])-t(changed[0]))
            print(f'{label}: {hz:.2f} packets/s over active reception span')
    solves=[r for r in active if r['ik_ms']]
    if len(solves)>1:print(f'Control updates: {(len(solves)-1)/(t(solves[-1])-t(solves[0])):.2f} Hz over LIVE span')
    if 'physics_steps_total' in rows[0]:
        hz=(int(rows[-1]['physics_steps_total'])-int(rows[0]['physics_steps_total']))/(t(rows[-1])-t(rows[0]))
        print(f'Physics steps: {hz:.2f}/wall-second (not simulation-second)')
    for key in ['ik_ms','guard_filter_ms','record_ms','sim_ms','viewer_ms','loop_work_ms','ik_interval_ms']:
        v=[float(r[key]) for r in active if r.get(key) not in ('',None)]
        if key=='ik_interval_ms' and v:v=v[1:] # First interval includes initialization.
        if v:print(f'{key}: median={np.median(v):.3f}, P95={np.percentile(v,95):.3f}, max={max(v):.3f} ms')
    for key in ['skeleton_sequence_gaps','skeleton_rejected','unsynced_entries_total','sim_time_clipped_ms_total']:
        print(key+':',rows[-1].get(key,'missing'))
    print('CSV is sampled; period statistics are not a complete list of every main-loop iteration.')

if __name__=='__main__':main()
