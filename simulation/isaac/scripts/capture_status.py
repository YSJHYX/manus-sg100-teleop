"""Sample live acceptance telemetry on EVA, including browser-reported draw rates."""
import argparse
import json
from pathlib import Path
import statistics
import time


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run', type=Path)
    p.add_argument('--seconds', type=float, default=60)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    frames = []
    start = time.monotonic()
    with a.output.with_suffix('.jsonl').open('x') as raw:
        while time.monotonic()-start < a.seconds:
            try:
                snapshot = dict(elapsed_s=time.monotonic()-start,
                    worker=json.loads((a.run/'worker_status.json').read_text()),
                    preview=json.loads((a.run/'preview_status.json').read_text()))
                raw.write(json.dumps(snapshot)+'\n');raw.flush();frames.append(snapshot)
            except (ValueError, FileNotFoundError):
                pass
            time.sleep(.2)
    clients = {}
    for frame in frames:
        client = frame['preview']['client']
        if client:
            clients[client['reported_server_monotonic']] = client['display_hz']
    rates = list(clients.values())
    result = dict(duration_s=time.monotonic()-start, samples=len(frames), browser_reports=len(rates),
        browser_draw_hz_median=statistics.median(rates) if rates else None,
        browser_draw_hz_min=min(rates) if rates else None,
        browser_draw_hz_max=max(rates) if rates else None,
        observed_statuses={side: sorted({frame['worker']['hands'][side]['status'] for frame in frames
                                        if side in frame['worker']['hands']})
                           for side in sorted({s for frame in frames for s in frame['worker']['hands']})})
    a.output.write_text(json.dumps(result, indent=2));print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
