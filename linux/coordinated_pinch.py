"""Optional middle/ring pinch coordination; original free/index IK is retained.

The original guard remains the final authority. The thumb/palm envelope below
is derived conservatively from that same collision map, without relaxing it.
"""
import time
import mujoco
import numpy as np
from scipy.optimize import least_squares


class PalmEnvelope:
    def __init__(self, palm, low, high):
        self.centers = (palm.q1[:-1] + palm.q1[1:]) / 2
        upper = []
        for row in palm.free:
            blocked = np.flatnonzero(~row)
            end = int(blocked[0]) if len(blocked) else len(row)
            if end == 0:
                raise ValueError('Palm map has no continuous safe lower interval')
            upper.append(palm.q2[end])
        upper = np.asarray(upper)
        # Erode in q1 and keep a one-degree margin below the existing guard.
        self.upper = np.array([min(upper[max(0, i-2):i+3]) for i in range(len(upper))])
        self.upper = np.minimum(self.upper - np.deg2rad(1), high)
        self.low = low
        if np.any(self.upper <= low):
            raise ValueError('Empty safe palm interval')

    def at(self, q1):
        if q1 <= self.centers[0]:
            return float(self.upper[0]), 0.0
        if q1 >= self.centers[-1]:
            return float(self.upper[-1]), 0.0
        i = int(np.searchsorted(self.centers, q1) - 1)
        slope = (self.upper[i+1] - self.upper[i]) / (self.centers[i+1] - self.centers[i])
        return float(self.upper[i] + slope * (q1 - self.centers[i])), float(slope)

    def physical(self, z):
        top, slope = self.at(z[0])
        q = z.copy()
        q[1] = self.low + z[1] * (top - self.low)
        transform = np.eye(len(z))
        transform[1, 0] = z[1] * slope
        transform[1, 1] = top - self.low
        return q, transform

    def normalized(self, q):
        top, _ = self.at(q[0])
        z = q.copy()
        z[1] = np.clip((q[1] - self.low) / (top - self.low), 0, 1)
        return z


class CoordinatedPinch:
    FINGERS = {'middle': ('middle_j1', 'middle_j2'),
               'ring': ('little_j2', 'little_j3')}

    def __init__(self, base, guard):
        self.base, self.guard = base, guard
        self.envelope = PalmEnvelope(guard.palm, base.lo[1], base.hi[1])
        self.previous_full = None
        self.last_finger = None
        self.last_solution = None

    def __getattr__(self, name):
        return getattr(self.base, name)

    @property
    def previous(self):
        return self.base.previous

    @previous.setter
    def previous(self, value):
        self.base.previous = value

    def solve(self, geometry, angle_command):
        target, original_report = self.base.make_target(geometry, angle_command)
        finger = original_report['pinch_finger']
        weight = original_report['pinch_weight']
        if finger not in self.FINGERS or weight < .25:
            self.last_finger = None
            self.last_solution = None
            return self.base.solve(geometry, angle_command)
        began = time.perf_counter()
        model, work = self.base.model, self.base.work
        finger_jids = np.array([mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, n)
                                for n in self.FINGERS[finger]])
        finger_aids = np.array([mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, n+'_act')
                                for n in self.FINGERS[finger]])
        jids = np.r_[self.base.jids, finger_jids]
        aids = np.r_[self.base.aids, finger_aids]
        qadr, dofs = model.jnt_qposadr[jids], model.jnt_dofadr[jids]
        original_command = angle_command.copy()
        mapped = angle_command[aids].copy()
        prior = (self.previous_full[aids].copy() if self.previous_full is not None
                 else mapped.copy())
        if self.base.previous is not None:
            prior[:3] = self.base.previous
        free = np.asarray(original_report['free_target_m'])
        finger_start = self.base.tip(work, finger).copy()
        relative = (target - (1-weight)*free) / weight - finger_start
        lo = np.maximum(model.jnt_range[jids, 0], model.actuator_ctrlrange[aids, 0])
        hi = np.minimum(model.jnt_range[jids, 1], model.actuator_ctrlrange[aids, 1])
        assistance = np.deg2rad(55) * weight
        lo[3:] = np.maximum(lo[3:], mapped[3:] - assistance)
        hi[3:] = np.minimum(hi[3:], mapped[3:] + assistance)
        zlo, zhi = lo.copy(), hi.copy()
        zlo[1], zhi[1] = 0, 1
        regularization = np.array([1., 1., 1., 4., 4.])
        anchor = prior.copy()
        anchor[3:] = mapped[3:]
        jac_thumb, jac_finger = np.zeros((3, model.nv)), np.zeros((3, model.nv))
        jac_rot = np.zeros((3, model.nv))
        thumb_geoms = np.flatnonzero((model.geom_bodyid == self.base.tips['thumb'][0]) & (model.geom_contype != 0))
        finger_geoms = np.flatnonzero((model.geom_bodyid == self.base.tips[finger][0]) & (model.geom_contype != 0))
        surface_j1, surface_j2 = np.zeros((3, model.nv)), np.zeros((3, model.nv))
        surface_margin = self.guard.clearance + .0005

        def surface():
            closest = (.05, None, None, None)
            for ga in thumb_geoms:
                for gb in finger_geoms:
                    points = np.zeros(6)
                    distance = mujoco.mj_geomDistance(model, work, int(ga), int(gb), .05, points)
                    if distance < closest[0]:
                        closest = (float(distance), int(ga), int(gb), points.copy())
            return closest

        def place(z):
            q, transform = self.envelope.physical(z)
            work.qpos[self.base.all_qadr] = original_command
            work.qpos[qadr] = q
            mujoco.mj_kinematics(model, work)
            mujoco.mj_comPos(model, work)
            thumb = self.base.tip(work, 'thumb')
            other = self.base.tip(work, finger)
            goal = (1-weight)*free + weight*(other + relative)
            return q, transform, thumb, other, goal

        def residual(z):
            q, _, thumb, _, goal = place(z)
            distance, _, _, _ = surface()
            return np.r_[(thumb-goal)*1000, regularization*(q-anchor),
                          10 * max(0., surface_margin-distance)*1000]

        def jacobian(z):
            _, transform, thumb, other, _ = place(z)
            mujoco.mj_jac(model, work, jac_thumb, jac_rot, thumb, self.base.tips['thumb'][0])
            mujoco.mj_jac(model, work, jac_finger, jac_rot, other, self.base.tips[finger][0])
            distance, ga, gb, points = surface()
            contact_jac = np.zeros(len(z))
            if ga is not None and distance < surface_margin and abs(distance) > 1e-9:
                mujoco.mj_jac(model, work, surface_j1, jac_rot, points[:3], model.geom_bodyid[ga])
                mujoco.mj_jac(model, work, surface_j2, jac_rot, points[3:], model.geom_bodyid[gb])
                normal = (points[:3]-points[3:]) / distance
                contact_jac = -10000 * (normal @ (surface_j1-surface_j2)[:, dofs]) @ transform
            return np.vstack([((jac_thumb-weight*jac_finger)[:, dofs]*1000) @ transform,
                              np.diag(regularization) @ transform, contact_jac])

        seeds = [prior]
        if self.last_finger == finger and self.last_solution is not None:
            seeds.insert(0, self.last_solution)
        else:
            seed = mapped.copy()
            seed[:3] = [1.8, -.8, .5]
            seed[3:] += np.deg2rad(25)*weight
            seeds.append(seed)
        candidates = []
        nfev = 0
        for seed in seeds[:2]:
            z = self.envelope.normalized(np.clip(seed, lo, hi))
            result = least_squares(residual, np.clip(z, zlo+1e-8, zhi-1e-8),
                                   jac=jacobian, bounds=(zlo, zhi), max_nfev=28,
                                   ftol=1e-4, xtol=1e-4, gtol=1e-4)
            nfev += result.nfev
            q, _, thumb, other, goal = place(result.x)
            full = original_command.copy()
            full[aids] = q
            safe = self.guard.clear(full)
            error = float(np.linalg.norm(thumb-goal)*1000)
            cost = float(np.dot(result.fun, result.fun))
            candidates.append((not safe, cost, error, q.copy(), goal.copy(), float(np.linalg.norm(thumb-other)*1000)))
            if safe and (error < 2 or self.last_finger == finger and error < 12):
                break
        best = min(candidates, key=lambda row: (row[0], row[1]))
        if best[0]:
            q, report = self.base.solve(geometry, original_command)
            report['coordination'] = dict(applied=False, reason='no collision-free coordinated endpoint')
            return q, report
        _, _, error, q, goal, distance = best
        angle_command[finger_aids] = q[3:]
        self.last_finger, self.last_solution = finger, q.copy()
        self.base.previous = q[:3].copy()
        report = dict(original_report, target_m=goal.tolist(), fit_error_mm=error,
                      solution_deg=np.rad2deg(q[:3]).tolist(), solver_attempts=len(candidates),
                      solver_nfev=nfev)
        report['coordination'] = dict(applied=True, finger=finger,
            finger_original_deg=np.rad2deg(mapped[3:]).tolist(),
            finger_goal_deg=np.rad2deg(q[3:]).tolist(),
            finger_correction_deg=np.rad2deg(q[3:]-mapped[3:]).tolist(),
            endpoint_clear=True, predicted_tip_distance_mm=distance,
            surface_clearance_target_mm=surface_margin*1000,
            solve_ms=(time.perf_counter()-began)*1000)
        self.base.last_report = report
        return q[:3], report
