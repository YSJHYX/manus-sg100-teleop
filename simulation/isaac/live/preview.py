"""Separate CPU encoder/HTTP process. One pending RGB frame and one latest JPEG."""
import io
import json
import multiprocessing as mp
from pathlib import Path
import queue
import signal
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HTML = '''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>SG100 Isaac 实时画面</title><style>body{background:#111827;color:#e5e7eb;font:16px system-ui;margin:20px}canvas{max-width:100%;background:#000}pre{white-space:pre-wrap}#state{font-size:22px}button{padding:8px}</style>
<h1>SG100 · Isaac 实时画面</h1><p id="state">正在连接…</p><canvas id="view"></canvas><pre id="stats"></pre>
<script src="/client.js"></script></html>'''


def serve(frames, stop, ready, port, quality, output):
    # The parent receives the process-group Ctrl+C and stops us via the event.
    # Exiting the encoder first could leave an RGB queue feeder blocked during cleanup.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    from PIL import Image
    state = dict(seq=0, captured=0., jpeg=None, control='WAITING', metadata={},
                 encode_ms=0., encoded=0, served=0, send_ms=0., client=None)
    lock = threading.Lock()
    changed = threading.Condition(lock)
    output = Path(output)
    first = True

    def encode():
        nonlocal first
        while not stop.is_set():
            try:
                item = frames.get(timeout=.2)
            except queue.Empty:
                continue
            # Newest wins if encoding was briefly slower than acquisition.
            while True:
                try:
                    item = frames.get_nowait()
                except queue.Empty:
                    break
            captured, width, height, raw, metadata = item
            began = time.monotonic()
            im = Image.frombytes('RGB', (width, height), raw)
            buff = io.BytesIO()
            im.save(buff, 'JPEG', quality=quality)
            jpeg = buff.getvalue()
            with changed:
                state.update(seq=state['seq']+1, captured=captured, jpeg=jpeg,
                    metadata=metadata, control=metadata.get('control', 'WAITING'),
                    encode_ms=(time.monotonic()-began)*1000, encoded=state['encoded']+1)
                changed.notify_all()
            if first:
                im.save(output/'first_rgb.png')
                first = False

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def setup(self):
            super().setup()
            self.connection.settimeout(2.)

        def reply(self, code, content, kind, headers=None):
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            for k, v in (headers or {}).items():
                self.send_header(k, str(v))
            self.end_headers()
            began = time.monotonic()
            try:
                self.wfile.write(content)
                self.wfile.flush()
            except (OSError, socket.timeout):
                self.close_connection = True
                return
            with lock:
                state['send_ms'] = (time.monotonic()-began)*1000

        def do_GET(self):
            if self.path == '/stream':
                # Persistent latest-frame stream avoids a WAN round trip for every image.
                # Bound the socket buffer and a blocked write; never queue JPEGs per client.
                self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16384)
                self.connection.settimeout(1.)
                self.send_response(200)
                self.send_header('Content-Type', 'multipart/x-mixed-replace; boundary=sg100')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Connection', 'close')
                self.end_headers()
                self.close_connection = True
                last = -1
                while not stop.is_set():
                    with changed:
                        changed.wait_for(lambda: state['seq'] != last or stop.is_set(), timeout=.5)
                        jpeg, seq, captured = state['jpeg'], state['seq'], state['captured']
                    if jpeg is None or seq == last:
                        continue
                    age = (time.monotonic()-captured)*1000
                    header = (f'--sg100\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n'
                              f'X-Frame-Seq: {seq}\r\nX-Frame-Age-Ms: {age:.2f}\r\n\r\n').encode()
                    began = time.monotonic()
                    try:
                        self.wfile.write(header+jpeg+b'\r\n')
                        self.wfile.flush()
                    except OSError:
                        break
                    with lock:
                        state['send_ms'] = (time.monotonic()-began)*1000
                        state['served'] += 1
                    last = seq
            elif self.path == '/client.js':
                self.reply(200, Path(__file__).with_name('client.js').read_bytes(), 'text/javascript; charset=utf-8')
            elif self.path.startswith('/frame.jpg'):
                query = parse_qs(urlsplit(self.path).query)
                try:
                    after = int(query.get('after', ['-1'])[0])
                except ValueError:
                    after = -1
                with changed:
                    if state['seq'] == after:
                        changed.wait_for(lambda: state['seq'] != after or stop.is_set(), timeout=.5)
                    jpeg, seq, captured = state['jpeg'], state['seq'], state['captured']
                if jpeg is None:
                    self.reply(503, b'Waiting for Isaac RGB', 'text/plain')
                    return
                self.reply(200, jpeg, 'image/jpeg', {'X-Frame-Seq': seq,
                    'X-Frame-Age-Ms': round((time.monotonic()-captured)*1000, 2)})
                with lock:
                    state['served'] += 1
            elif self.path == '/status':
                with lock:
                    value = {k: v for k, v in state.items() if k not in ['jpeg', 'captured']}
                    value['frame_age_ms'] = (time.monotonic()-state['captured'])*1000 if state['captured'] else None
                    if value['frame_age_ms'] is None or value['frame_age_ms'] > 1000:
                        value['control'] = 'STALE: Isaac frame not advancing'
                self.reply(200, json.dumps(value, allow_nan=False).encode(), 'application/json')
            elif self.path == '/':
                self.reply(200, HTML.encode(), 'text/html; charset=utf-8')
            else:
                self.reply(404, b'Not found', 'text/plain')

        def do_POST(self):
            size = int(self.headers.get('Content-Length', '0'))
            if self.path != '/client' or not 0 < size <= 1024:
                self.close_connection = True
                self.reply(400, b'Invalid request', 'text/plain')
                return
            try:
                client = json.loads(self.rfile.read(size))
                rate, seq = float(client['display_hz']), int(client['seq'])
                if not 0 <= rate <= 1000:
                    raise ValueError('Invalid display rate')
                with lock:
                    state['client'] = dict(display_hz=rate, seq=seq, reported_server_monotonic=time.monotonic())
                self.reply(200, b'OK', 'text/plain')
            except (ValueError, KeyError, TypeError):
                self.reply(400, b'Invalid JSON', 'text/plain')

        def log_message(self, *args):
            pass

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        block_on_close = False
    try:
        server = Server(('127.0.0.1', port), Handler)
        server.timeout = .2
        thread = threading.Thread(target=encode, daemon=True)
        thread.start()
        ready.put(dict(port=server.server_port))
        print(f'PREVIEW_READY http://127.0.0.1:{server.server_port}/', flush=True)
        began = report = time.monotonic()
        while not stop.is_set():
            server.handle_request()
            if time.monotonic()-report >= 1:
                with lock:
                    metrics = {k: v for k, v in state.items() if k not in ['jpeg', 'captured']}
                    metrics['elapsed_s'] = time.monotonic()-began
                    metrics['encoded_hz'] = state['encoded']/metrics['elapsed_s']
                (output/'preview_status.json').write_text(json.dumps(metrics))
                report = time.monotonic()
        server.server_close()
        thread.join(.5)
    except BaseException as exc:
        ready.put(dict(error=str(exc)))
        raise


class Preview:
    def __init__(self, port, quality, output):
        ctx = mp.get_context('spawn')
        self.frames = ctx.Queue(maxsize=1)
        self.stop = ctx.Event()
        ready = ctx.Queue(maxsize=2)
        self.process = ctx.Process(target=serve, args=(self.frames, self.stop, ready, port, quality, str(output)))
        self.process.start()
        try:
            result = ready.get(timeout=10)
            if 'error' in result:
                raise RuntimeError(result['error'])
            self.port = result['port']
        except BaseException:
            self.close()
            raise
        finally:
            ready.close()
        self.dropped = 0

    def submit(self, rgb, metadata):
        if not self.process.is_alive():
            raise RuntimeError('Preview process exited')
        item = (time.monotonic(), rgb.shape[1], rgb.shape[0], rgb.tobytes(), metadata)
        try:
            self.frames.put_nowait(item)
        except queue.Full:
            self.dropped += 1
            # Remove an old pending frame. Never wait for a slow encoder/client.
            try:
                self.frames.get_nowait()
            except queue.Empty:
                return
            try:
                self.frames.put_nowait(item)
            except queue.Full:
                pass

    def close(self):
        # Finish at most one queued frame while the independent encoder still drains it.
        self.frames.close()
        self.frames.join_thread()
        self.stop.set()
        self.process.join(3)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(2)
        self.process.close()
        self.frames = self.stop = self.process = None
