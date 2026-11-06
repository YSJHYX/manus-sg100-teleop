"""100 Hz host calls, slew and end summaries using SDK + fake hand; no hardware."""
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from test_integration import run, ROOT


def check(kind):
    result = run(kind)
    folder = ROOT/'test_output'/kind/'logs'
    rate_path = max(folder.glob('*_rate.json'), key=lambda p: p.stat().st_mtime_ns)
    rate = json.loads(rate_path.read_text())
    csv_path = rate_path.with_name(rate_path.name.replace('_rate.json', '.csv'))
    with csv_path.open() as stream:
        rows = list(csv.DictReader(stream))
    assert rate['target_hz'] == 100
    assert rate['successful_calls'] == len(rows)
    if len(rows) > 1:
        stamps = [float(row['control_call_monotonic_s']) for row in rows]
        intervals = [b-a for a,b in zip(stamps, stamps[1:])]
        mean = (len(stamps)-1)/(stamps[-1]-stamps[0])
        peak = 1/min(intervals)
        assert abs(rate['mean_hz']-mean) < .001
        assert abs(rate['peak_hz']-peak) < .05
        assert rate['sample_sufficient']
        assert [int(r['control_call_seq']) for r in rows] == list(range(1,len(rows)+1))
        for a,b in zip(rows, rows[1:]):
            dt = float(b['elapsed_s'])-float(a['elapsed_s'])
            for i in range(1,12):
                assert abs(float(b[f'J{i}_target'])-float(a[f'J{i}_target'])) <= 100*min(dt,.05)+.003
    text = (ROOT/'test_output'/kind/'console.txt').read_text()
    assert text.count('CONTROL_RATE target_hz=100') == 1
    if kind == 'success':
        assert rate['end_reason'] == 'DURATION_COMPLETED'
        assert 85 <= rate['mean_hz'] <= 105, rate
        metadata = json.loads(csv_path.with_suffix('.json').read_text())
        assert metadata['control_target_hz'] == 100 and metadata['j2_baseline_slew_deg_s'] == 100
    elif kind == 'interrupt':
        assert rate['end_reason'] == 'USER_STOP'
    else:
        assert rate['end_reason'].startswith('ABORT:'), rate
    result.update(mean_hz=rate['mean_hz'], peak_hz=rate['peak_hz'],
                  host_calls=rate['successful_calls'], skipped_slots=rate['skipped_slots'])
    return result


if __name__ == '__main__':
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(check,['success','input_lost','current','interrupt']))
    print(json.dumps(results, indent=2))
    (ROOT/'validation/control100_sdk_cases.json').write_text(json.dumps(results,indent=2)+'\n')
