"""Windows UDP latest samples -> framed TCP over SSH. Python standard library only."""
import argparse
import base64
import json
import math
import select
import socket
import struct
import threading
import time
import uuid

MAX_MESSAGE = 262144


def send_message(sock, message):
    raw = json.dumps(message, allow_nan=False, separators=(',', ':')).encode()
    if len(raw) > MAX_MESSAGE:
        raise ValueError('Message too large')
    sock.sendall(struct.pack('!I', len(raw))+raw)


def receive_message(sock):
    def exact(count):
        value = bytearray()
        while len(value) < count:
            chunk = sock.recv(count-len(value))
            if not chunk:
                raise EOFError('Connection closed')
            value.extend(chunk)
        return value
    size, = struct.unpack('!I', exact(4))
    if not 1 <= size <= MAX_MESSAGE:
        raise ValueError('Invalid frame length')
    value = json.loads(exact(size))
    if not isinstance(value, dict):
        raise ValueError('Expected object')
    return value


class BridgeServer:
    def __init__(self, port):
        self.sock = socket.socket()
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(('127.0.0.1', port))
        self.sock.listen(1)
        self.sock.settimeout(.2)
        self.port = self.sock.getsockname()[1]
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.pending = {}  # bounded by 16 glove IDs and two channels
        self.session = None
        self.accepted = self.rejected = self.connections = 0
        self.error = ''
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self.connections += 1
            try:
                with conn:
                    conn.settimeout(.3)
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    connection_session = uuid.uuid4().hex
                    sequence = -1
                    while not self.stop.is_set():
                        # This server-clock lease bounds TCP transit age without clock sync.
                        token = uuid.uuid4().hex
                        issued = time.monotonic()
                        send_message(conn, dict(token=token, connection=connection_session))
                        packet = receive_message(conn)
                        lease_age = time.monotonic()-issued
                        if packet.get('token') != token or lease_age > .3:
                            raise ValueError('Expired network lease')
                        seq = packet['seq']
                        if type(seq) is not int or seq <= sequence:
                            raise ValueError('Out-of-order envelope')
                        sequence = seq
                        frames = packet['frames']
                        if not isinstance(frames, list) or len(frames) > 32:
                            raise ValueError('Invalid sample count')
                        updates = {}
                        for frame in frames:
                            age = frame['age_s']
                            gid, channel = frame['id'], frame['channel']
                            if (type(age) not in (int, float) or not math.isfinite(age) or age < 0
                                    or type(gid) is not int or not 0 <= gid <= 0xffffffff
                                    or channel not in ['angle', 'skeleton']):
                                raise ValueError('Invalid sample metadata')
                            if age+lease_age > .5:
                                continue
                            raw = base64.b64decode(frame['raw'], validate=True)
                            if len(raw) > 65507:
                                raise ValueError('Datagram too large')
                            updates[(channel, gid)] = raw
                        with self.lock:
                            if self.session != connection_session:
                                self.pending.clear()
                                self.session = connection_session
                            if len(set(self.pending) | set(updates)) > 32:
                                raise ValueError('Too many input IDs')
                            # Record expiration on the receiving host, never a foreign monotonic clock.
                            expires = time.monotonic()+max(0., .5-lease_age-max(
                                [f['age_s'] for f in frames] or [0.]))
                            self.pending.update({k: (raw, expires) for k, raw in updates.items()})
                        self.accepted += len(updates)
            except (OSError, EOFError, ValueError, KeyError, TypeError, OverflowError) as exc:
                self.rejected += 1
                self.error = str(exc)

    def drain(self):
        with self.lock:
            now = time.monotonic()
            frames = [(key, raw) for key, (raw, expires) in self.pending.items() if now < expires]
            self.pending.clear()
            return self.session, frames

    def close(self):
        self.stop.set()
        self.sock.close()
        self.thread.join(1)


def client(args):
    from pathlib import Path
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'windows/simulation'))
    from manus_skeleton_wire import decode
    sockets = []
    stop = threading.Event()
    lock = threading.Lock()
    latest = {}
    counts = {'angle': 0, 'skeleton': 0, 'bad': 0}
    # Compact skeleton ID lives in a fixed validated MSP1 header; raw bytes are retained.
    def capture():
        while not stop.is_set():
            ready, _, _ = select.select(sockets, [], [], .1)
            for sock in ready:
                channel = 'angle' if sock is sockets[0] else 'skeleton'
                for _ in range(512):
                    try:
                        raw = sock.recv(65535)
                    except BlockingIOError:
                        break
                    try:
                        if channel == 'angle' or not raw.startswith(b'MSP1'):
                            gid = int(json.loads(raw)['id'])
                        else:
                            gid = int(decode(raw)['id'])
                        with lock:
                            if len(latest) >= 32 and (channel, gid) not in latest:
                                raise ValueError('Too many glove IDs')
                            latest[(channel, gid)] = (raw, time.monotonic())
                            counts[channel] += 1
                    except (ValueError, KeyError, TypeError, IndexError, struct.error):
                        counts['bad'] += 1
    try:
        for port in [args.angle_port, args.skeleton_port]:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind(('127.0.0.1', port))
            sock.setblocking(False)
            sockets.append(sock)
        thread = threading.Thread(target=capture, daemon=True)
        thread.start()
        began = report = time.monotonic()
        seq = 0
        while not args.seconds or time.monotonic()-began < args.seconds:
            try:
                with socket.create_connection((args.server, args.port), timeout=2) as conn:
                    conn.settimeout(.4)
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    print('BRIDGE_CONNECTED', args.server, args.port, flush=True)
                    while not args.seconds or time.monotonic()-began < args.seconds:
                        lease = receive_message(conn)
                        now = time.monotonic()
                        with lock:
                            frames = [dict(channel=k[0], id=k[1], raw=base64.b64encode(raw).decode(),
                                           age_s=now-received) for k, (raw, received) in latest.items()
                                      if now-received < .3]
                            latest.clear()
                        send_message(conn, dict(token=lease['token'], seq=seq, frames=frames))
                        seq += 1
                        if now-report >= 1:
                            print('BRIDGE_RX', counts, flush=True)
                            report = now
                        time.sleep(.005)
            except (OSError, EOFError, ValueError, KeyError) as exc:
                print('BRIDGE_RECONNECT', str(exc), flush=True)
                stop.wait(.25)
    finally:
        stop.set()
        if 'thread' in locals():
            thread.join(.3)
        for sock in sockets:
            sock.close()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--server', default='127.0.0.1')
    p.add_argument('--port', type=int, default=5500)
    p.add_argument('--angle-port', type=int, default=5005)
    p.add_argument('--skeleton-port', type=int, default=5006)
    p.add_argument('--seconds', type=float, default=0)
    try:
        client(p.parse_args())
    except KeyboardInterrupt:
        pass
