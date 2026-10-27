"""Pose-calibration-free retargeting ported from the uploaded MuJoCo sources.

No device I/O. Uses native URDF kinematics; model choice and physical limits
remain explicit. Optional pinch assistance uses mapped finger goals.
"""
import hashlib
import json
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares


def fingerprint(data):
    value = 14695981039346656037
    for byte in data:
        value = ((value ^ byte) * 1099511628211) & ((1 << 64) - 1)
    return f'{value:016x}'


def unit(vector):
    vector = np.asarray(vector, float)
    length = np.linalg.norm(vector)
    if vector.shape != (3,) or not np.isfinite(length) or length < 1e-7:
        raise ValueError('Degenerate vector')
    return vector/length


def rotation(axis, angle):
    x, y, z = axis
    k = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
    return np.eye(3)+np.sin(angle)*k+(1-np.cos(angle))*(k@k)


def geometry(packet, gid):
    if packet.get('type') != 'manus_raw_skeleton_v1' or packet.get('id') != gid:
        raise ValueError('Wrong skeleton identity')
    c = packet.get('coordinate_system', {})
    if c.get('world') is not True or c.get('unit') != 'meter' or c.get('view') != 'XFromViewer' or c.get('up') != 'PositiveZ' or c.get('handedness') != 'right':
        raise ValueError('Unexpected skeleton frame')
    nodes = packet.get('nodes', [])
    if not 1 <= len(nodes) <= 256:
        raise ValueError('Invalid skeleton node count')
    features, ids = {}, set()
    for n in nodes:
        p = np.asarray(n['position_m'], float)
        key = (n['chain_type'], n['finger_joint_type'])
        if n.get('side') != 2 or p.shape != (3,) or not np.isfinite(p).all() or n['id'] in ids or key in features:
            raise ValueError('Invalid/mixed/duplicate skeleton node')
        ids.add(n['id']); features[key] = p
    origin = features[(7, 2)]
    forward = unit(origin-features[(13, 0)])
    across = features[(8, 2)]-features[(6, 2)]
    across = unit(across-forward*np.dot(across, forward))
    dorsal = unit(np.cross(forward, across))
    # Both reflections in geometry(right) + HandIK.make_target(right).
    basis = np.column_stack((-across, -dorsal, forward))
    chain = [features[(5, j)] for j in (1, 2, 4, 5)]
    length = sum(np.linalg.norm(b-a) for a, b in zip(chain, chain[1:]))
    tips = {name: features[(ch, 5)] for name, ch in [('thumb', 5), ('index', 6), ('middle', 7), ('ring', 8)]}
    if not .03 < length < .25 or any(np.linalg.norm(p-origin) > .35 for p in tips.values()):
        raise ValueError('Implausible hand geometry')
    return dict(origin=origin, basis=basis, thumb_length=float(length), tips=tips)


class HandModel:
    def __init__(self, model):
        self.model = model
        if model['schema'] != 'SG100_RIGHT_HAND_KINEMATICS_V3' or len(model['joints']) != 11:
            raise ValueError('Unexpected model')
        self.joints = []
        known = {'base_link'}
        for j in model['joints']:
            p = np.asarray(j['pos'], float); R = np.asarray(j['rotation'], float)
            if p.shape != (3,) or R.shape != (3, 3) or not np.isfinite(p).all() or not np.isfinite(R).all() or not np.allclose(R.T@R, np.eye(3), atol=1e-9) or np.linalg.det(R) < .999:
                raise ValueError('Invalid rigid model transform')
            if j['parent'] not in known or j['body'] in known:
                raise ValueError('Invalid model hierarchy')
            known.add(j['body'])
            self.joints.append((j['parent'], j['body'], p, R, unit(j['axis'])))
        self.tip_points = {}
        for name in ('thumb', 'index', 'middle', 'ring'):
            spec = model['tip_points'][name]; local = np.asarray(spec['local_m'], float)
            if spec['body'] not in known or local.shape != (3,) or not np.isfinite(local).all():
                raise ValueError('Invalid fingertip')
            self.tip_points[name] = (spec['body'], local)
        _, frames = self.tips(np.zeros(11))
        self.origin = frames[model['palm_anchor_body']][0].copy()
        roots = [frames[f'thumb_link{i}'][0] for i in (1, 2, 3)]
        roots.append(self.thumb(np.zeros(3))[0])
        self.thumb_length = sum(np.linalg.norm(b-a) for a, b in zip(roots, roots[1:]))

    def tips(self, q):
        frames = {'base_link': (np.zeros(3), np.eye(3))}
        for angle, (parent, body, pos, orient, axis) in zip(q, self.joints):
            p, R = frames[parent]; p = p+R@pos; R = R@orient
            frames[body] = (p, R@rotation(axis, angle))
        tips = {name: frames[body][0]+frames[body][1]@local for name, (body, local) in self.tip_points.items()}
        return tips, frames

    def thumb(self, q):
        p = np.zeros(3); R = np.eye(3); roots = []; axes = []
        for angle, (_, _, pos, orient, axis) in zip(q, self.joints[:3]):
            p = p+R@pos; R = R@orient
            roots.append(p.copy()); axes.append(R@axis)
            R = R@rotation(axis, angle)
        tip = p+R@self.tip_points['thumb'][1]
        jac = np.column_stack([np.cross(a, tip-r) for a, r in zip(axes, roots)])
        return tip, jac


class Retarget:
    def __init__(self, path):
        self.path = Path(path); raw = self.path.read_bytes()
        self.config = json.loads(raw.decode('utf-8-sig'))
        self.fingerprint = fingerprint(raw); self.config_sha256 = hashlib.sha256(raw).hexdigest()
        if self.config['schema'] != 'SG100_RIGHT_CONSTRAINED_V4':
            raise ValueError('Need constrained V4 config')
        cfg = self.config['thumb_ik']
        if cfg['method'] != 'anatomical_palm_absolute_pinch':
            raise ValueError('Unsupported target method')
        # Missing flag retains the historical target policy for old configs.
        self.pinch_enabled = cfg.get('pinch_enabled', True)
        if type(self.pinch_enabled) is not bool:
            raise ValueError('pinch_enabled must be a JSON boolean')
        self.j2_gain = cfg.get('j2_gain', 1.0)
        if type(self.j2_gain) not in (int, float) or not np.isfinite(self.j2_gain) or not 1 <= self.j2_gain <= 2:
            raise ValueError('j2_gain must be a number in [1,2]')
        self.j2_offset_deg = cfg.get('j2_offset_deg', 0.0)
        if type(self.j2_offset_deg) not in (int, float) or not np.isfinite(self.j2_offset_deg) or not -150 <= self.j2_offset_deg <= 0:
            raise ValueError('j2_offset_deg must be a number in [-150,0]')
        if self.j2_gain != 1 or self.j2_offset_deg != 0:
            raise ValueError('Post-IK J2 mapping disabled: require j2_gain=1 and j2_offset_deg=0')
        if cfg.get('j2_preference_weight_mm_per_rad', 0) != 0:
            raise ValueError('Soft J2 preference removed: use weight 0 or remove the key')
        model_bytes = (self.path.parent/cfg['model_file']).read_bytes()
        self.model_sha256 = hashlib.sha256(model_bytes).hexdigest()
        self.model = HandModel(json.loads(model_bytes))
        self.lo = np.deg2rad([j['min_deg'] for j in self.config['joints']])
        self.hi = np.deg2rad([j['max_deg'] for j in self.config['joints']])
        sdk_lo = np.deg2rad([0,-150,-60,-90,0,-60,0,-60,0,0,-60])
        sdk_hi = np.deg2rad([125,0,90,0,125,90,125,90,180,125,90])
        if self.lo.shape != (11,) or not np.isfinite([self.lo,self.hi]).all() or np.any(self.lo >= self.hi) or np.any(self.lo < sdk_lo) or np.any(self.hi > sdk_hi):
            raise ValueError('Invalid joint bounds')
        self.mult = float(cfg['length_scale_multiplier']); self.reg = float(cfg['continuity_weight_mm_per_rad'])
        self.near = float(cfg['pinch_near_mm'])/1000; self.far = float(cfg['pinch_far_mm'])/1000; self.gap = float(cfg['pinch_tip_gap_mm'])/1000
        if not np.isfinite([self.mult,self.reg,self.near,self.far,self.gap]).all() or not .25 <= self.mult <= 2 or not 0 <= self.reg <= 10 or not 0 <= self.near < self.far <= .1 or not 0 <= self.gap <= .02:
            raise ValueError('Invalid retarget settings')
        for i, j in enumerate(self.config['joints']):
            channels = j['channels']; w = np.asarray(j['weights'], float)
            if j['id'] != i+1 or not channels or len(channels) != len(w) or any(type(k) is not int or k < 20 or k >= 36 for k in channels) or not np.isfinite(w).all() or np.any(w<0) or abs(sum(w)-1)>1e-9 or not np.isfinite([j['gain'],j['boost_threshold_deg'],j['boost_factor']]).all() or not 0<abs(j['gain'])<=4 or not 1<=j['boost_factor']<=2:
                raise ValueError('Invalid fixed angle mapping')
        if self.config['joints'][1]['min_deg'] != -150 or self.config['joints'][1]['max_deg'] not in (-65, -40):
            raise ValueError('V4 requires J2 low=-150, high=-65 (or -40 for rollback)')
        self.previous = None

    def direct(self, values):
        values = np.asarray(values, float)
        if values.shape != (20,) or not np.isfinite(values).all() or np.any(np.abs(values)>180):
            raise ValueError('Need finite native40[20:40]')
        out = []
        for j in self.config['joints']:
            raw = float(values[np.asarray(j['channels'])-20]@np.asarray(j['weights']))
            factor = j['boost_factor'] if raw > j['boost_threshold_deg'] else 1
            out.append(raw*j['gain']*factor)
        return np.clip(np.deg2rad(out), self.lo, self.hi)

    def make_target(self, geo, command):
        scale = self.model.thumb_length/geo['thumb_length']*self.mult
        transform = geo['basis'].T; tips = geo['tips']
        free = self.model.origin+scale*(transform@(tips['thumb']-geo['origin']))
        if not self.pinch_enabled:
            # No nearest-finger selection, blend, or full-hand FK in this path.
            return free, dict(mode='free', pinch_enabled=False, pinch_finger=None,
                              pinch_weight=0.0, scale=float(scale),
                              source_distances_mm={}, free_target_m=free.tolist(),
                              target_m=free.tolist())
        distances = {k:float(np.linalg.norm(tips['thumb']-tips[k])) for k in ('index','middle','ring')}
        finger = min(distances,key=distances.get); distance = distances[finger]
        u = np.clip((self.far-distance)/(self.far-self.near),0,1); weight = float(u*u*(3-2*u))
        direction = transform@(tips['thumb']-tips[finger])
        length = self.gap+scale*max(distance-self.near,0)
        robot_tips, _ = self.model.tips(command)
        pinch = robot_tips[finger]+direction*(length/max(distance,.002))
        target = (1-weight)*free+weight*pinch
        return target, dict(mode='pinch '+finger if weight>.01 else 'free',pinch_enabled=True,pinch_finger=finger,pinch_weight=weight,scale=float(scale),source_distances_mm={k:v*1000 for k,v in distances.items()},free_target_m=free.tolist(),target_m=target.tolist())

    def solve(self, geo, values):
        command = self.direct(values); target, report = self.make_target(geo, command)
        prior = np.clip(self.previous if self.previous is not None else command[:3],self.lo[:3],self.hi[:3])
        def residual(q): return np.r_[(self.model.thumb(q)[0]-target)*1000,self.reg*(q-prior)]
        def jac(q): return np.vstack([self.model.thumb(q)[1]*1000,self.reg*np.eye(3)])
        best = None; attempts = nfev = 0
        for seed in [prior,np.array([1.6,-.7,.5]),(self.lo[:3]+self.hi[:3])/2]:
            r = least_squares(residual,np.clip(seed,self.lo[:3]+1e-8,self.hi[:3]-1e-8),jac=jac,bounds=(self.lo[:3],self.hi[:3]),max_nfev=32,ftol=1e-5,xtol=1e-5,gtol=1e-5)
            cost = float(r.fun@r.fun); attempts+=1; nfev+=r.nfev
            if best is None or cost<best[0]:best=(cost,r.x.copy())
            if np.linalg.norm(r.fun[:3])<2:break
        ik_q = best[1].copy()
        q = ik_q.copy()
        fit = float(np.linalg.norm(self.model.thumb(q)[0]-target)*1000)
        if not np.isfinite(q).all() or not np.isfinite(fit):raise ValueError('Nonfinite IK')
        report.update(solution_deg=np.rad2deg(q).tolist(),ik_solution_deg=np.rad2deg(ik_q).tolist(),j2_gain=self.j2_gain,j2_offset_deg=self.j2_offset_deg,ik_fit_before_gain_mm=float(np.linalg.norm(self.model.thumb(ik_q)[0]-target)*1000),prior_deg=np.rad2deg(prior).tolist(),direct_goals_deg=np.rad2deg(command).tolist(),fit_error_mm=fit,solver_attempts=attempts,solver_nfev=nfev,at_limit=(np.minimum(q-self.lo[:3],self.hi[:3]-q)<np.deg2rad(.5)).tolist())
        report.update(j2_policy='hard_bound', j2_upper_deg=float(np.rad2deg(self.hi[1])))
        self.previous=ik_q.copy(); command[:3]=q
        return np.rad2deg(command),report
