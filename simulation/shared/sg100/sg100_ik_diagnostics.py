"""Timing/status observations only; never changes a control target."""
from collections import deque
import csv
from pathlib import Path
import time

FIELDS = [
    'skeleton_wire_format', 'skeleton_payload_bytes', 'skeleton_session',
    'skeleton_sequence', 'skeleton_callback_seq', 'skeleton_sequence_gaps',
    'skeleton_out_of_order', 'skeleton_sender_restarts',
    'wall_time_ns', 'elapsed_s', 'status', 'event', 'ik_ms', 'ik_attempts', 'ik_nfev',
    'loop_period_ms', 'loop_work_ms', 'angle_poll_ms', 'skeleton_poll_ms', 'sim_ms', 'viewer_ms',
    'pair_difference_ms', 'angle_receive_age_ms', 'skeleton_receive_age_ms',
    'angle_packets', 'skeleton_packets', 'angle_rejected', 'skeleton_rejected',
    'ik_interval_ms', 'speed_limited', 'fit_error_mm', 'actual_error_mm',
    'unsynced_entries_total', 'unsynced_seconds_total', 'sim_time_clipped_ms_total',
    'guard_filter_ms', 'record_ms', 'control_updates_total', 'physics_steps_total', 'sim_time_s',
]


def percentile(values, fraction):
    if not values:
        return None
    v = sorted(values)
    at = (len(v)-1)*fraction
    low = int(at)
    return v[low] + (v[min(low+1, len(v)-1)]-v[low])*(at-low)


class IKDiagnostics:
    def __init__(self, path, start, ik_budget_ms):
        self.start, self.budget = start, ik_budget_ms
        self.window = deque()
        self.events = deque(maxlen=30)
        self.last_status = None
        self.last_observed = start
        self.unsynced_entries = 0
        self.unsynced_seconds = 0.0
        self.sim_clipped_ms = 0.0
        self.ik_max = self.loop_max = 0.0
        self.ik_over_budget = 0
        self.next_row = self.next_flush = start
        self.file = self.writer = None
        self.path = None
        if path is not None:
            self.path = Path(path).resolve()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.file = self.path.open('x', newline='', encoding='utf-8-sig')
            self.writer = csv.DictWriter(self.file, fieldnames=FIELDS)
            self.writer.writeheader()
            self.file.flush()

    def observe(self, now, status, metrics):
        code = status.split(' ', 1)[0]
        if self.last_status == 'UNSYNCED':
            self.unsynced_seconds += max(0, now-self.last_observed)
        changed = code != self.last_status
        if changed and code == 'UNSYNCED':
            self.unsynced_entries += 1
        if changed:
            self.events.append(dict(t=now-self.start, text=code))
        self.last_status, self.last_observed = code, now
        self.sim_clipped_ms += max(0, metrics.get('loop_period_ms', 0)-50)
        loop = metrics.get('loop_period_ms', 0)
        self.loop_max = max(self.loop_max, loop)
        ik = metrics.get('ik_ms')
        event = ['STATUS_CHANGE'] if changed else []
        if metrics.get('user_mark'):
            event.append('USER_MARK')
            self.events.append(dict(t=now-self.start, text='USER_MARK · 用户标记卡顿'))
        if ik is not None:
            self.ik_max = max(self.ik_max, ik)
            if ik > self.budget:
                self.ik_over_budget += 1
                event.append('IK_OVER_BUDGET')
                self.events.append(dict(t=now-self.start, text=f'IK {ik:.1f} ms'))
        if loop > 50:
            event.append('LOOP_GAP_OVER_50MS')
        row = dict(metrics, elapsed_s=now-self.start, status=code)
        self.window.append((now, row))
        while self.window and self.window[0][0] < now-1:
            self.window.popleft()
        # Keep every IK solve and every status change/spike; otherwise sample
        # at 50 Hz. No per-frame fsync/flush on the simulation thread.
        if self.writer and (ik is not None or event or now >= self.next_row):
            self.writer.writerow({k:v for k,v in dict(row, wall_time_ns=time.time_ns(),
                event='|'.join(event), unsynced_entries_total=self.unsynced_entries,
                unsynced_seconds_total=self.unsynced_seconds,
                sim_time_clipped_ms_total=self.sim_clipped_ms).items() if k in FIELDS})
            self.next_row = now+.02
        if self.file and now >= self.next_flush:
            self.file.flush()
            self.next_flush = now+1

    def snapshot(self):
        rows = [row for _,row in self.window]
        solves = [r['ik_ms'] for r in rows if r.get('ik_ms') is not None]
        periods = [r['loop_period_ms'] for r in rows]
        speed = [bool(r['speed_limited']) for r in rows if r.get('ik_ms') is not None]
        unsynced = any(r['status']=='UNSYNCED' for r in rows)
        return dict(
            ik_budget_ms=self.budget, ik_count_1s=len(solves),
            ik_p95_ms_1s=percentile(solves,.95), ik_max_ms_1s=max(solves) if solves else None,
            loop_max_ms_1s=max(periods) if periods else None,
            ik_max_ms_total=self.ik_max, loop_max_ms_total=self.loop_max,
            ik_over_budget_total=self.ik_over_budget,
            unsynced_entries_total=self.unsynced_entries,
            unsynced_seconds_total=self.unsynced_seconds, unsynced_seen_1s=unsynced,
            sim_time_clipped_ms_total=self.sim_clipped_ms,
            speed_limited_fraction_1s=sum(speed)/len(speed) if speed else None,
            phase_max_ms_1s={key:max((r.get(key,0) for r in rows),default=0)
                             for key in ('angle_poll_ms','skeleton_poll_ms','sim_ms','viewer_ms')},
            events=list(self.events), csv_path=str(self.path) if self.path else None,
            latest=rows[-1] if rows else {},
        )

    def close(self):
        if self.file:
            self.file.close()
