"""Loopback joint targets; same-machine monotonic timestamp, per-hand name mapping."""
from collections import deque
import json
import math
import socket
import time

from model import NAMES, limits, sides


def validate(raw, mode):
    p = json.loads(raw)
    if p['type'] != 'sg100_targets_v2' or p['joint_names'] != list(NAMES):
        raise ValueError('Invalid schema/joints')
    if not isinstance(p['session'], str) or len(p['session']) != 32 or type(p['seq']) is not int or p['seq'] < 0:
        raise ValueError('Invalid session/sequence')
    age = (time.monotonic_ns()-p['created_monotonic_ns'])/1e9
    if not 0 <= age <= .5 or set(p['hands']) != set(sides(mode)):
        raise ValueError('Stale packet or wrong hands')
    for side, hand in p['hands'].items():
        q = hand['positions_rad']
        if len(q) != 11 or not isinstance(hand['status'], str):
            raise ValueError('Invalid hand')
        if any(type(v) not in (int, float) or not math.isfinite(v) or not lo-1e-6 <= v <= hi+1e-6
               for v, (lo, hi) in zip(q, limits(side))):
            raise ValueError('Invalid joint target')
    return p


class Commands:
    def __init__(self, port, mode):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(('127.0.0.1', port))
            self.sock.setblocking(False)
        except BaseException:
            self.sock.close()
            raise
        self.mode = mode
        self.latest = None
        self.retired = deque(maxlen=256)
        self.bad = 0

    def poll(self):
        for _ in range(512):
            try:
                raw = self.sock.recv(65535)
            except BlockingIOError:
                break
            try:
                p = validate(raw, self.mode)
                if p['session'] in self.retired:
                    raise ValueError('Retired session')
                if self.latest:
                    if p['session'] == self.latest['session'] and p['seq'] <= self.latest['seq']:
                        raise ValueError('Out of order')
                    if p['session'] != self.latest['session']:
                        self.retired.append(self.latest['session'])
                self.latest = p
            except (ValueError, KeyError, TypeError, OverflowError, IndexError):
                self.bad += 1
        return self.latest

    def close(self):
        self.sock.close()
