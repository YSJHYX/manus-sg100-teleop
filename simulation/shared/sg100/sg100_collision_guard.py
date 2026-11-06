"""Conservative sampled joint-path guard; never writes the simulated qpos.

Uses the collision-enabled scene, including its documented bearing exclusions.
This is discrete checking, not a continuous collision detection guarantee.
"""
import time

import mujoco
import numpy as np
from sg100_thumb_palm_guard import ThumbPalmGuard


class CollisionGuard:
    def __init__(self, model, clearance_m=0.001, max_speed_deg_s=180, assets_root=None):
        if model.opt.disableflags & int(mujoco.mjtDisableBit.mjDSBL_CONTACT):
            raise ValueError('CollisionGuard requires contact solving enabled')
        self.model = model
        self.work = mujoco.MjData(model)
        self.qadr = model.jnt_qposadr[model.actuator_trnid[:, 0]]
        self.lo, self.hi = model.actuator_ctrlrange.T.copy()
        self.clearance = clearance_m
        self.max_speed = np.deg2rad(max_speed_deg_s)
        self.previous = np.clip(np.zeros(model.nu), self.lo, self.hi)
        self.blocked = 0
        self.checks = 0
        self.last_pair = ''
        self.last_ms = 0.0
        self.last_limited = False
        self.palm = ThumbPalmGuard(model, assets_root=assets_root)
        self.retreat = []
        self.retreat_goal = None
        if not self.clear(self.previous):
            raise ValueError('Initial pose has collision: '+self.last_pair)

    def clear(self, q):
        self.checks += 1
        self.work.qpos[self.qadr] = q
        # The palm lookup depends only on qpos: reject unsafe targets first.
        if not self.palm.clear(self.work):
            self.last_pair = self.palm.last_pair
            return False
        mujoco.mj_fwdPosition(self.model, self.work)
        for c in self.work.contact:
            if c.dist < self.clearance:
                names = [mujoco.mj_id2name(self.model, mujoco.mjtObj.mjOBJ_GEOM, int(g))
                         for g in (c.geom1, c.geom2)]
                self.last_pair = ' / '.join(names)
                return False
        return True

    def advance(self, start, end):
        # At most 0.5 degrees per path sample, then bisect the first blocked step.
        count = max(1, int(np.ceil(np.max(np.abs(end-start))/np.deg2rad(.5))))
        safe = start.copy()
        for i in range(1, count+1):
            candidate = start+(end-start)*(i/count)
            if self.clear(candidate):
                safe = candidate
                continue
            low, high = safe.copy(), candidate.copy()
            for _ in range(6):
                mid = (low+high)/2
                if self.clear(mid):
                    low = mid
                else:
                    high = mid
            return low
        return end.copy()

    def filter(self, desired, dt):
        began = time.perf_counter()
        desired = np.asarray(desired, dtype=float)
        if desired.shape != self.previous.shape or not np.isfinite(desired).all():
            raise ValueError('Invalid collision-guard target')
        desired = np.clip(desired, self.lo, self.hi)
        step = self.max_speed*min(max(float(dt), 0), .05)
        end = self.previous+np.clip(desired-self.previous, -step, step)
        result = self.advance(self.previous, end)
        self.last_limited = not np.allclose(result, end, rtol=0, atol=1e-6)
        if self.last_limited:
            self.blocked += 1
            # Let independent fingers continue moving or retreating after a block.
            # Every fallback path is also sampled; no unswept endpoint shortcut.
            for i in range(self.model.nu):
                candidate = result.copy()
                candidate[i] = end[i]
                result = self.advance(result, candidate)
        aids = self.palm.aids
        if self.retreat_goal is not None and np.max(np.abs(desired[aids]-self.retreat_goal)) > np.deg2rad(8):
            self.retreat = []
        if not self.retreat and np.max(np.abs(result[aids]-self.previous[aids])) < np.deg2rad(.02) and np.max(np.abs(desired[aids]-self.previous[aids])) > np.deg2rad(1):
            self.retreat = self.palm.route(self.previous[aids], desired[aids])
            self.retreat_goal = desired[aids].copy()
        if self.retreat:
            candidate = result.copy()
            candidate[aids] = self.previous[aids]+np.clip(self.retreat[0]-self.previous[aids],-step,step)
            result = self.advance(self.previous,candidate)
            if np.max(np.abs(result[aids]-self.retreat[0])) < 1e-5:
                self.retreat.pop(0)
        self.previous = result.copy()
        self.last_ms = (time.perf_counter()-began)*1000
        return result

    def report(self, data):
        minimum = min((float(c.dist) for c in data.contact), default=0.0)
        return dict(limited=self.last_limited, blocked_updates=self.blocked,
                    last_pair=self.last_pair, guard_ms=self.last_ms,
                    contacts=int(data.ncon), penetration_mm=max(0.0, -minimum*1000),
                    thumb_palm_sampled_clear=self.palm.clear(data), thumb_palm_map=True)
