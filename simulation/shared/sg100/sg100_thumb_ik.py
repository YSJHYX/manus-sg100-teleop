"""Experimental thumb position IK, with anatomical palm coordinates and pinch targets."""
import json
import socket
import time

from manus_skeleton_wire import decode as decode_skeleton

import mujoco
import numpy as np
from scipy.optimize import least_squares


def unit(vector):
    length = np.linalg.norm(vector)
    if not np.isfinite(length) or length < 1e-7:
        raise ValueError('Degenerate palm geometry')
    return vector / length


def human_geometry(packet, glove_id):
    if (not isinstance(packet, dict) or packet.get('type') != 'manus_raw_skeleton_v1'
            or packet.get('id') != glove_id):
        raise ValueError('Unexpected skeleton schema or glove ID')
    coord = packet.get('coordinate_system', {})
    if coord.get('world') is not True or coord.get('unit') != 'meter':
        raise ValueError('Expected common world positions in meters')
    nodes = packet['nodes']
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 256:
        raise ValueError('Invalid skeleton count')
    features, ids = {}, set()
    for node in nodes:
        position = np.asarray(node['position_m'], dtype=float)
        if position.shape != (3,) or not np.isfinite(position).all() or node['id'] in ids:
            raise ValueError('Invalid position or duplicate node ID')
        if node.get('side') != 1:
            raise ValueError('This SG100 model expects a left-hand skeleton')
        ids.add(node['id'])
        key = (node['chain_type'], node['finger_joint_type'])
        if key in features:
            raise ValueError(f'Ambiguous anatomical node {key}')
        features[key] = position
    wrist = features[(13, 0)]
    origin = features[(7, 2)]  # Middle MCP / proximal-bone origin.
    forward = unit(origin - wrist)
    across = features[(8, 2)] - features[(6, 2)]
    across = unit(across - forward * np.dot(across, forward))
    dorsal = unit(np.cross(forward, across))
    # Columns are lateral, dorsal, distal. Rigid hand motion cancels out.
    basis = np.column_stack((across, dorsal, forward))
    thumb_nodes = [features[(5, joint)] for joint in (1, 2, 4, 5)]
    thumb_length = sum(np.linalg.norm(b-a) for a, b in zip(thumb_nodes, thumb_nodes[1:]))
    if not .03 < thumb_length < .25:
        raise ValueError(f'Implausible thumb bone length {thumb_length} meters')
    return dict(origin=origin, basis=basis, thumb_length=thumb_length,
                tips={name: features[(chain, 5)] for name, chain in
                      [('thumb', 5), ('index', 6), ('middle', 7), ('ring', 8)]})


class SkeletonReceiver:
    def __init__(self, host, port, glove_id):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind((host, port))
            self.sock.setblocking(False)
        except Exception:
            self.sock.close()
            raise
        self.glove_id = glove_id
        self.latest = None
        self.last_receive = 0
        self.accepted = self.rejected = 0
        self.last_error = ''
        self.last_stamp = None
        self.session = None
        self.retired_sessions = set()
        self.sequence = self.callback_seq = None
        self.sequence_gaps = self.out_of_order = self.sender_restarts = 0
        self.transport_format = 'waiting'
        self.payload_bytes = 0

    def poll(self):
        fresh = False
        for _ in range(512):
            try:
                raw, _ = self.sock.recvfrom(65535)
            except BlockingIOError:
                break
            try:
                packet = decode_skeleton(raw)
                geometry = human_geometry(packet, self.glove_id)
                stamp = int(packet['timestamp_ns'])
                transport = packet.get('transport')
                new_session = bool(transport and transport['session'] != self.session)
                if transport:
                    if transport['session'] in self.retired_sessions:
                        self.out_of_order += 1
                        raise ValueError('Retired sender session')
                    if not new_session and self.sequence is not None and transport['sequence'] <= self.sequence:
                        self.out_of_order += 1
                        raise ValueError('Duplicate/out-of-order skeleton sequence')
                if not new_session and self.last_stamp is not None and stamp <= self.last_stamp:
                    raise ValueError('Out-of-order skeleton timestamp')
            except (ValueError, TypeError, KeyError, OverflowError) as exc:
                self.rejected += 1
                self.last_error = str(exc)
                continue
            if transport:
                if new_session:
                    if self.session is not None:
                        self.sender_restarts += 1
                        self.retired_sessions.add(self.session)
                    self.session = transport['session']
                    self.sequence = None
                if self.sequence is not None:
                    self.sequence_gaps += transport['sequence']-self.sequence-1
                self.sequence = transport['sequence']
                self.callback_seq = transport['callback_seq']
                self.transport_format = 'MSP1'
            else:
                self.transport_format = 'legacy JSON'
            self.payload_bytes = len(raw)
            self.latest = (packet, geometry)
            self.last_stamp = stamp
            self.last_receive = time.monotonic()
            self.accepted += 1
            fresh = True
        return fresh

    def transport_stats(self):
        return dict(format=self.transport_format, session=self.session, sequence=self.sequence,
                    callback_seq=self.callback_seq, payload_bytes=self.payload_bytes,
                    sequence_gaps=self.sequence_gaps, out_of_order=self.out_of_order,
                    sender_restarts=self.sender_restarts)

    def close(self):
        self.sock.close()


class ThumbIK:
    def __init__(self, model, config):
        self.model, self.config = model, config
        self.work = mujoco.MjData(model)
        self.tips = {}
        for finger, spec in config['tip_points'].items():
            bid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, spec['body'])
            point = np.asarray(spec['local_m'], dtype=float)
            if bid < 0 or point.shape != (3,) or not np.isfinite(point).all():
                raise ValueError(f'Invalid robot fingertip {finger}')
            self.tips[finger] = (bid, point)
        self.jids = np.array([mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, f'thumb_j{i}') for i in (1, 2, 3)])
        self.aids = np.array([mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, f'thumb_j{i}_act') for i in (1, 2, 3)])
        if np.any(self.jids < 0) or np.any(self.aids < 0):
            raise ValueError('Missing thumb joints/actuators')
        self.qadr = model.jnt_qposadr[self.jids]
        self.dofs = model.jnt_dofadr[self.jids]
        self.lo = np.maximum(model.jnt_range[self.jids, 0], model.actuator_ctrlrange[self.aids, 0])
        self.hi = np.minimum(model.jnt_range[self.jids, 1], model.actuator_ctrlrange[self.aids, 1])
        self.all_qadr = model.jnt_qposadr[model.actuator_trnid[:, 0]]
        mujoco.mj_forward(model, self.work)
        self.origin = self.work.xpos[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, 'middle_link1')].copy()
        roots = [self.work.xpos[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, f'thumb_link{i}')].copy() for i in (1, 2, 3)]
        roots.append(self.tip(self.work, 'thumb'))
        self.robot_thumb_length = sum(np.linalg.norm(b-a) for a, b in zip(roots, roots[1:]))
        self.previous = None
        self.jacp, self.jacr = np.zeros((3, model.nv)), np.zeros((3, model.nv))
        self.last_report = None
        if not (0 <= config['pinch_near_mm'] < config['pinch_far_mm']
                and config['length_scale_multiplier'] > 0 and config['continuity_weight_mm_per_rad'] >= 0):
            raise ValueError('Invalid IK mapping parameters')

    def tip(self, data, name):
        bid, local = self.tips[name]
        return data.xpos[bid] + data.xmat[bid].reshape(3, 3) @ local

    def make_target(self, geometry, angle_command):
        self.work.qpos[self.all_qadr] = angle_command
        # SG100_TIMING_FIX_V1: IK needs positions, not contact dynamics.
        mujoco.mj_kinematics(self.model, self.work)
        mujoco.mj_comPos(self.model, self.work)
        scale = self.robot_thumb_length / geometry['thumb_length'] * self.config['length_scale_multiplier']
        transform = geometry['basis'].T
        tips = geometry['tips']
        free = self.origin + scale * (transform @ (tips['thumb'] - geometry['origin']))
        distances = {k: float(np.linalg.norm(tips['thumb']-tips[k])) for k in ('index', 'middle', 'ring')}
        finger = min(distances, key=distances.get)
        distance = distances[finger]
        near, far = self.config['pinch_near_mm']/1000, self.config['pinch_far_mm']/1000
        u = np.clip((far-distance)/(far-near), 0, 1)
        weight = float(u*u*(3-2*u))
        direction = transform @ (tips['thumb']-tips[finger])
        # At near-zero separation, measured direction is ill-conditioned.
        # Fade that vector continuously to zero rather than normalizing noise.
        gap = self.config['pinch_tip_gap_mm']/1000
        length = gap + scale*max(distance-near, 0)
        relative = direction * (length/max(distance, .002))
        pinch = self.tip(self.work, finger) + relative
        target = (1-weight)*free + weight*pinch
        return target, dict(mode='pinch '+finger if weight > .01 else 'free',
                            pinch_finger=finger, pinch_weight=weight, scale=float(scale),
                            source_distances_mm={k:v*1000 for k,v in distances.items()},
                            free_target_m=free.tolist(), target_m=target.tolist())

    def solve(self, geometry, angle_command):
        target, report = self.make_target(geometry, angle_command)
        prior = self.previous if self.previous is not None else angle_command[self.aids]
        prior = np.clip(prior, self.lo, self.hi)
        reg = float(self.config['continuity_weight_mm_per_rad'])

        def place(q):
            self.work.qpos[self.qadr] = q
            mujoco.mj_kinematics(self.model, self.work)
            mujoco.mj_comPos(self.model, self.work)
            return self.tip(self.work, 'thumb')

        def residual(q):
            return np.concatenate(((place(q)-target)*1000, reg*(q-prior)))

        def jacobian(q):
            point = place(q)
            mujoco.mj_jac(self.model, self.work, self.jacp, self.jacr, point, self.tips['thumb'][0])
            return np.vstack((self.jacp[:, self.dofs]*1000, reg*np.eye(3)))

        seeds = [prior, np.array([1.6, -.7, .5]), (self.lo+self.hi)/2]
        best = None
        attempts = nfev = 0
        for seed in seeds:
            result = least_squares(residual, np.clip(seed, self.lo+1e-8, self.hi-1e-8),
                                   jac=jacobian, bounds=(self.lo, self.hi), max_nfev=32,
                                   ftol=1e-5, xtol=1e-5, gtol=1e-5)
            attempts += 1
            nfev += result.nfev
            cost = float(np.dot(result.fun, result.fun))
            if best is None or cost < best[0]:
                best = (cost, result.x.copy())
            if np.linalg.norm(result.fun[:3]) < 2:
                break
        q = best[1]
        report['fit_error_mm'] = float(np.linalg.norm(place(q)-target)*1000)
        report['solution_deg'] = np.rad2deg(q).tolist()
        report['solver_attempts'] = attempts
        report['solver_nfev'] = nfev
        self.previous = q.copy()
        self.last_report = report
        return q, report
