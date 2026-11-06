"""Consume/decode live frames and test a slow peer; this is not Windows display acceptance."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import socket
import statistics
import time
from urllib.request import ProxyHandler, build_opener


def main():
    from PIL import Image
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port', type=int, default=8080)
    p.add_argument('--seconds', type=float, default=10)
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    opener = build_opener(ProxyHandler({}))
    base = f'http://127.0.0.1:{a.port}'
    deadline = time.monotonic()+120
    while True:
        try:
            with opener.open(base+'/status', timeout=1) as response:
                status = json.load(response)
                if status['seq']:
                    break
        except OSError:
            pass
        if time.monotonic() > deadline:
            raise RuntimeError('Preview not ready in 120s')
        time.sleep(.2)
    slow = socket.create_connection(('127.0.0.1', a.port))
    slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
    slow.sendall((b'GET /frame.jpg HTTP/1.1\r\nHost: localhost\r\n\r\n')*200)
    start = time.monotonic()
    seq = -1
    hashes, ages, requests = set(), [], []
    frames = 0
    last = None
    try:
        while time.monotonic()-start < a.seconds:
            began = time.monotonic()
            with opener.open(base+f'/frame.jpg?after={seq}', timeout=3) as response:
                data = response.read()
                newseq = int(response.headers['X-Frame-Seq'])
                ages.append(float(response.headers['X-Frame-Age-Ms']))
            if newseq > seq:
                image = Image.open(io.BytesIO(data))
                image.load()
                if image.size[0] < 64:
                    raise ValueError('Invalid live image')
                frames += 1
                hashes.add(hashlib.sha256(data).hexdigest())
                last = data
                seq = newseq
            requests.append((time.monotonic()-began)*1000)
        elapsed = time.monotonic()-start
        with opener.open(base+'/status', timeout=2) as response:
            final = json.load(response)
        result = dict(label='SERVER_LOCAL_DECODED_LIVE_FRAMES_NOT_WINDOWS', duration_s=elapsed,
            decoded_frames=frames, decoded_hz=frames/elapsed, unique_images=len(hashes), last_seq=seq,
            frame_age_median_ms=statistics.median(ages), frame_age_max_ms=max(ages),
            request_median_ms=statistics.median(requests), request_max_ms=max(requests),
            slow_peer_simultaneous=True, status=final)
        a.output.write_text(json.dumps(result, indent=2))
        if last:
            a.output.with_suffix('.jpg').write_bytes(last)
        print(json.dumps(result, indent=2))
        if frames < 3 or len(hashes) < 2:
            raise RuntimeError('No advancing live scene')
    finally:
        slow.close()


if __name__ == '__main__':
    main()
