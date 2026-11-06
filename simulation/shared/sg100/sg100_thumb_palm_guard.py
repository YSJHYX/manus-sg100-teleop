"""Offline triangle-mesh collision map for fixed palm versus thumb links 1/2.

Only the first two thumb joints affect these two rigid links. The rest of the
hand remains covered by the existing MuJoCo contact/path guard.
"""
import hashlib
import json
import heapq
from pathlib import Path

import mujoco
import numpy as np


class ThumbPalmGuard:
    def __init__(self, model, assets_root=None):
        root = Path(assets_root).resolve() if assets_root is not None else Path(__file__).resolve().parent
        with np.load(root/'sg100_thumb_palm_collision.npz', allow_pickle=False) as table:
            self.q1, self.q2 = table['q1'], table['q2']
            self.hit1, self.hit2 = table['hit1'], table['hit2']
            self.metadata = json.loads(str(table['metadata']))
        for name, expected in self.metadata['source_sha256'].items():
            actual = hashlib.sha256((root/'meshes'/f'{name}.STL').read_bytes()).hexdigest()
            if actual != expected:
                raise ValueError('Thumb/palm map does not match mesh: '+name)
        ids = [mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)
               for n in ['thumb_j1', 'thumb_j2']]
        if min(ids) < 0:
            raise ValueError('Missing thumb joints for palm map')
        self.address = model.jnt_qposadr[ids]
        self.aids = np.array([mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, n+'_act')
                              for n in ['thumb_j1', 'thumb_j2']])
        if not np.allclose(model.jnt_axis[ids], [self.metadata['q1_axis'], self.metadata['q2_axis']]):
            raise ValueError('Thumb/palm map does not match joint axes')
        for name, frame in self.metadata['body_frames'].items():
            bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
            if bid < 0 or not np.allclose(model.body_pos[bid], frame['pos'], atol=1e-8, rtol=0) or not np.allclose(model.body_quat[bid], frame['quat'], atol=1e-8, rtol=0):
                raise ValueError('Thumb/palm map does not match body frame: '+name)
        self.last_pair = ''
        self.free = np.ones((len(self.q1)-1, len(self.q2)-1), bool)
        for i in range(self.free.shape[0]):
            for j in range(self.free.shape[1]):
                self.free[i, j] = not (self.hit1[max(0,i-1):i+3].any() or
                                      self.hit2[max(0,i-1):i+3, max(0,j-1):j+3].any())

    def route(self, start, goal):
        """Find a joint-space retreat route when a direct release is blocked."""
        def cell(q):
            return (int(np.clip(np.searchsorted(self.q1,q[0])-1,0,len(self.q1)-2)),
                    int(np.clip(np.searchsorted(self.q2,q[1])-1,0,len(self.q2)-2)))
        source, target = cell(start), cell(goal)
        if not self.free[source] or not self.free[target]:
            return []
        queue = [(0.,source)]
        cost, parent = {source:0.}, {}
        while queue:
            _, here = heapq.heappop(queue)
            if here == target:
                break
            for di,dj in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)):
                nxt=(here[0]+di,here[1]+dj)
                if not (0<=nxt[0]<self.free.shape[0] and 0<=nxt[1]<self.free.shape[1]):
                    continue
                if not self.free[nxt] or not self.free[here[0],nxt[1]] or not self.free[nxt[0],here[1]]:
                    continue
                value=cost[here]+(1.41421356237 if di and dj else 1.)
                if value>=cost.get(nxt,float('inf')):
                    continue
                cost[nxt],parent[nxt]=value,here
                heuristic=np.hypot(nxt[0]-target[0],nxt[1]-target[1])
                heapq.heappush(queue,(value+heuristic,nxt))
        if target not in cost:
            return []
        cells=[target]
        while cells[-1]!=source:
            cells.append(parent[cells[-1]])
        cells.reverse()
        # Keep corners, combine straight grid runs into longer waypoints.
        selected=[cells[0]]
        for i in range(1,len(cells)-1):
            if np.subtract(cells[i],cells[i-1]).tolist()!=np.subtract(cells[i+1],cells[i]).tolist():
                selected.append(cells[i])
        selected.append(cells[-1])
        result=[np.array([(self.q1[i]+self.q1[i+1])/2,(self.q2[j]+self.q2[j+1])/2]) for i,j in selected]
        return result+[np.asarray(goal).copy()]

    def clear(self, data):
        x, y = data.qpos[self.address]
        tolerance = self.metadata.get('soft_limit_tolerance_rad', 1e-8)
        if not self.q1[0]-tolerance <= x <= self.q1[-1]+tolerance or not self.q2[0]-tolerance <= y <= self.q2[-1]+tolerance:
            self.last_pair = 'thumb/palm: outside precomputed range'
            return False
        i = int(np.clip(np.searchsorted(self.q1, x)-1, 0, len(self.q1)-2))
        j = int(np.clip(np.searchsorted(self.q2, y)-1, 0, len(self.q2)-2))
        # Adjacent-cell halo: reject a cell if sampled collision occurs in or
        # within one grid step of it. This is conservative sampling, not CCD.
        a, b = max(0, i-1), min(len(self.q1), i+3)
        c, d = max(0, j-1), min(len(self.q2), j+3)
        if self.hit1[a:b].any():
            self.last_pair = 'thumb_link1 / palm triangle-mesh map'
            return False
        if self.hit2[a:b, c:d].any():
            self.last_pair = 'thumb_link2 / palm triangle-mesh map'
            return False
        return True
