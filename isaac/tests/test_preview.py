"""Exercise persistent frame streaming, slow peers and reconnect without a GPU."""
import io
import json
import os
from pathlib import Path
import socket
import signal
import sys
import tempfile
import threading
import time
import unittest
from urllib.request import ProxyHandler, build_opener

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'live'))
from preview import Preview


class PreviewTests(unittest.TestCase):
    def test_stream_slow_peer_and_reconnect(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'outputs') as temp:
            preview = Preview(0, 80, Path(temp))
            stop = threading.Event()
            opener = build_opener(ProxyHandler({}))
            base = f'http://127.0.0.1:{preview.port}'
            def produce():
                rng = np.random.default_rng(4)
                while not stop.is_set():
                    preview.submit(rng.integers(0, 255, (480, 640, 3), dtype=np.uint8), {'control': 'TEST'})
                    stop.wait(.04)
            producer = threading.Thread(target=produce)
            producer.start()
            slow = socket.create_connection(('127.0.0.1', preview.port))
            slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
            slow.sendall(b'GET /stream HTTP/1.1\r\nHost: localhost\r\n\r\n')
            try:
                with opener.open(base+'/', timeout=2) as response:
                    self.assertIn(b'/client.js', response.read())
                with opener.open(base+'/client.js', timeout=2) as response:
                    self.assertIn(b"fetch('/stream'", response.read())
                sequences = []
                for _ in range(2):
                    with opener.open(base+'/stream', timeout=2) as response:
                        for _ in range(8):
                            self.assertEqual(response.readline().strip(), b'--sg100')
                            headers = {}
                            while True:
                                line = response.readline().strip()
                                if not line:
                                    break
                                key, value = line.decode().split(':', 1)
                                headers[key] = value.strip()
                            raw = response.read(int(headers['Content-Length']))
                            self.assertEqual(response.read(2), b'\r\n')
                            image = Image.open(io.BytesIO(raw));image.load()
                            self.assertEqual(image.size, (640, 480))
                            seq = int(headers['X-Frame-Seq'])
                            if sequences:
                                self.assertGreater(seq, sequences[-1])
                            sequences.append(seq)
                    time.sleep(.1)
                with opener.open(base+'/status', timeout=2) as response:
                    status = json.load(response)
                self.assertGreaterEqual(status['encoded'], 16)
                os.kill(preview.process.pid, signal.SIGINT)
                time.sleep(.05)
                self.assertTrue(preview.process.is_alive(), 'Encoder must wait for parent cleanup on Ctrl+C')
                print('STREAM_CHECK frames=', len(sequences), 'last_seq=', sequences[-1], 'slow_peer=True reconnect=True')
            finally:
                slow.close()
                stop.set(); producer.join(2)
                preview.close()


if __name__ == '__main__':
    (ROOT/'outputs').mkdir(exist_ok=True)
    (ROOT/'generated').mkdir(exist_ok=True)
    unittest.main(verbosity=2)
