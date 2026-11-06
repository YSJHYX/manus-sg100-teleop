"""SG100 named-joint PhysX control, RTX capture, optional WebRTC and TCP preview."""
import argparse
import csv
import json
import math
import signal
from pathlib import Path
import time
import traceback

import model as assets
from commands import Commands


def main():
    cfg = json.loads((assets.ROOT/'config/control.json').read_text())
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--gpu', type=int, default=0)
    p.add_argument('--hand', choices=['left', 'right', 'both'], default='left')
    p.add_argument('--stream', choices=['preview', 'webrtc', 'none'], default='preview')
    p.add_argument('--endpoint', default='10.1.12.25')
    p.add_argument('--preview-port', type=int, default=8080)
    p.add_argument('--command-port', type=int, default=5010)
    p.add_argument('--demo', action='store_true')
    p.add_argument('--joint-sweep', action='store_true', help='11 single-joint driven test segments')
    p.add_argument('--seconds', type=float, default=0)
    p.add_argument('--width', type=int, default=cfg['width'])
    p.add_argument('--height', type=int, default=cfg['height'])
    p.add_argument('--fps', type=float, default=cfg['render_hz'])
    p.add_argument('--quality', type=int, default=cfg['jpeg_quality'])
    p.add_argument('--reference', type=Path, default=assets.ROOT/'generated/current_fk.json')
    p.add_argument('--output', type=Path, required=True)
    a = p.parse_args()
    if not 1 <= a.fps <= 60 or not 64 <= a.width <= 1920 or not 64 <= a.height <= 1080 or not 1 <= a.quality <= 95:
        p.error('Invalid preview size/FPS/quality')
    a.output.mkdir(parents=True, exist_ok=True)
    urdfs = {s: assets.prepare(s, assets.ROOT/'generated') for s in assets.sides(a.hand)}
    from isaacsim import SimulationApp
    import isaacsim
    extra = [f'--/app/tokens/logs={a.output.resolve() / "kit-logs"}',
             f'--/app/tokens/data={assets.ROOT / "kit-runtime/data"}',
             f'--/app/tokens/cache={assets.ROOT / "cache/kit"}',
             '--/app/extensions/fsWatcherEnabled=false', '--/app/exts/registryEnabled=false',
             '--/app/livestream/publicEndpointAddress='+a.endpoint, '--/app/livestream/port=49100',
             '--/app/asyncRendering=false', '--/rtx/ecoMode/enabled=false']
    options = dict(headless=True, active_gpu=a.gpu, physics_gpu=a.gpu, multi_gpu=False,
        width=a.width, height=a.height, renderer='RaytracedLighting', extra_args=extra)
    experience = ''
    if a.stream == 'webrtc':
        experience = str(Path(isaacsim.__file__).resolve().parent/'apps/isaacsim.exp.full.streaming.kit')
    app = SimulationApp(options, experience=experience)
    # Kit can replace Python's SIGINT handler. Restore it so our finally block runs.
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    receiver = output = preview = product = rgb_annotator = None
    metrics = {}
    try:
        import numpy as np
        import omni.kit.commands
        import omni.usd
        import omni.replicator.core as rep
        from pxr import Gf, Usd, UsdGeom, UsdLux, UsdPhysics, UsdShade, Sdf, PhysxSchema
        from isaacsim.core.api import World
        from isaacsim.core.prims import SingleArticulation, SingleRigidPrim
        from isaacsim.core.utils.extensions import enable_extension
        from isaacsim.core.utils.types import ArticulationAction
        from isaacsim.core.utils.viewports import set_camera_view
        enable_extension('isaacsim.asset.importer.urdf')
        app.update()
        dt = 1/cfg['physics_hz']
        world = World(stage_units_in_meters=1., physics_dt=dt, rendering_dt=1/a.fps,
                      backend='numpy', device='cpu')
        world.get_physics_context().set_gravity(0.)
        stage = omni.usd.get_context().get_stage()
        UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
        UsdGeom.SetStageMetersPerUnit(stage, 1.)
        robots = {}
        def material(path, color, metallic=0.):
            mat = UsdShade.Material.Define(stage, path)
            shader = UsdShade.Shader.Define(stage, path+'/Surface')
            shader.CreateIdAttr('UsdPreviewSurface')
            shader.CreateInput('diffuseColor', Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*color))
            shader.CreateInput('metallic', Sdf.ValueTypeNames.Float).Set(metallic)
            shader.CreateInput('roughness', Sdf.ValueTypeNames.Float).Set(.38)
            mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(), 'surface')
            return mat
        silver = material('/World/Materials/Silver', (.36, .42, .50), .65)
        dark = material('/World/Materials/Backdrop', (.014, .022, .037))
        backdrop = UsdGeom.Cube.Define(stage, '/World/Backdrop')
        backdrop.AddTranslateOp().Set(Gf.Vec3d(0., .15, .15))
        backdrop.AddScaleOp().Set(Gf.Vec3f(1., .005, .7))
        UsdShade.MaterialBindingAPI.Apply(backdrop.GetPrim()).Bind(dark)
        for side, path in urdfs.items():
            offset = np.array([-.14 if side == 'left' else .14, 0., 0.]) if a.hand == 'both' else np.zeros(3)
            stage.SetDefaultPrim(UsdGeom.Xform.Define(stage, '/World').GetPrim())
            from isaacsim.asset.importer.urdf import _urdf
            ic = _urdf.ImportConfig()
            ic.set_fix_base(True)
            ic.set_merge_fixed_joints(False)
            ic.set_import_inertia_tensor(True)
            ic.set_self_collision(False)
            ic.set_distance_scale(1.)
            ic.set_up_vector(0., 0., 1.)
            ic.set_create_physics_scene(False)
            ic.set_make_default_prim(True)
            ic.set_default_drive_type(_urdf.UrdfJointTargetType.JOINT_DRIVE_POSITION)
            asset_file = a.output/'assets'/side/f'sg100_{side}.usd'
            asset_file.parent.mkdir(parents=True, exist_ok=True)
            ok, base = omni.kit.commands.execute('URDFParseAndImportFile', urdf_path=str(path),
                import_config=ic, dest_path=str(asset_file.resolve()))
            if not ok or not base:
                raise RuntimeError('URDF import failed: '+side)
            imported = stage.DefinePrim('/World/sg100_'+side, 'Xform')
            imported.GetReferences().AddReference(str(asset_file.resolve()))
            UsdShade.MaterialBindingAPI.Apply(imported).Bind(silver, bindingStrength=UsdShade.Tokens.strongerThanDescendants)
            print('IMPORTED', side, base, flush=True)
            # This importer returns a top-level robot even when a default mount exists.
            # Move its authored transform and the fixed joint's world-space anchor together.
            UsdGeom.Xformable(imported).MakeMatrixXform().Set(Gf.Matrix4d().SetTranslate(Gf.Vec3d(*offset)))
            prims = list(Usd.PrimRange(imported))
            visual_meshes = [prim for prim in Usd.PrimRange(imported, Usd.TraverseInstanceProxies())
                             if prim.IsA(UsdGeom.Mesh) and '/visuals/' in str(prim.GetPath())]
            if len(visual_meshes) != 12:
                raise RuntimeError(f'{side}: expected 12 link visual meshes, got {len(visual_meshes)}')
            for link in ['base_link', 'thumb_link1', 'thumb_link2', 'thumb_link3',
                         'index_link1', 'index_link2', 'index_link3', 'middle_link1',
                         'middle_link2', 'little_link1', 'little_link2', 'little_link3']:
                matches = [prim for prim in visual_meshes if f'/{link}/visuals/' in str(prim.GetPath())]
                if len(matches) != 1:
                    raise RuntimeError(f'{side}/{link}: duplicate or missing visual mesh')
            print('VISUAL_CHECK', side, '12 links, one mesh each', flush=True)
            for prim in prims:
                if prim.IsA(UsdPhysics.FixedJoint):
                    fixed = UsdPhysics.FixedJoint(prim)
                    if not fixed.GetBody0Rel().GetTargets():
                        fixed.CreateLocalPos0Attr(Gf.Vec3f(*offset))
            roots = [prim for prim in prims if prim.HasAPI(UsdPhysics.ArticulationRootAPI)]
            joints = {prim.GetName(): prim for prim in prims if prim.IsA(UsdPhysics.RevoluteJoint)}
            if len(roots) != 1 or set(joints) != set(assets.NAMES):
                raise RuntimeError('Unexpected articulation/joint names: '+side)
            for name, (lo, hi) in zip(assets.NAMES, assets.limits(side)):
                joint = UsdPhysics.RevoluteJoint(joints[name])
                joint.CreateLowerLimitAttr(math.degrees(lo))
                joint.CreateUpperLimitAttr(math.degrees(hi))
                drive = UsdPhysics.DriveAPI.Apply(joints[name], 'angular')
                drive.CreateTypeAttr('force')
                drive.CreateMaxForceAttr(cfg['max_force_nm'])
                PhysxSchema.PhysxJointAPI.Apply(joints[name]).CreateArmatureAttr(cfg['armature'])
            for prim in prims:
                if prim.HasAPI(UsdPhysics.CollisionAPI):
                    UsdPhysics.CollisionAPI(prim).CreateCollisionEnabledAttr(False)
                if prim.HasAPI(UsdPhysics.RigidBodyAPI):
                    PhysxSchema.PhysxRigidBodyAPI.Apply(prim).CreateDisableGravityAttr(True)
            robot = world.scene.add(SingleArticulation(prim_path=str(roots[0].GetPath()), name='sg100_'+side))
            robots[side] = dict(robot=robot, prims=prims, offset=offset, command=np.zeros(11))
        light = UsdLux.DomeLight.Define(stage, '/World/Sky')
        light.CreateIntensityAttr(1000.)
        distance = .7 if a.hand == 'both' else .4
        set_camera_view(eye=np.array([0., -distance, .18]), target=np.array([0., -.025, .11]))
        stage.GetRootLayer().Export(str(a.output/'imported.usda'))
        world.reset()
        for side, spec in robots.items():
            robot = spec['robot']
            if set(robot.dof_names) != set(assets.NAMES):
                raise RuntimeError('Unexpected DOF set')
            spec['indices'] = np.array([robot.get_dof_index(n) for n in assets.NAMES], dtype=np.int32)
            robot.get_articulation_controller().set_gains(kps=np.full(11, cfg['position_kp']),
                                                          kds=np.full(11, cfg['position_kd']))
            print('JOINT_MAP', side, dict(zip(assets.NAMES, spec['indices'].tolist())), flush=True)

        def pose(spec, q):
            # Only startup kinematics validation writes state. Live/demo always uses drives.
            spec['robot'].set_joint_positions(np.asarray(q), joint_indices=spec['indices'])
            spec['robot'].set_joint_velocities(np.zeros(11), joint_indices=spec['indices'])
            spec['robot'].apply_action(ArticulationAction(joint_positions=np.asarray(q), joint_indices=spec['indices']))
            world.step(render=True)

        ref = json.loads(a.reference.read_text())
        if ref['joint_names'] != list(assets.NAMES):
            raise ValueError('Wrong FK reference names')
        for side, spec in robots.items():
            tips = assets.config(side)['tip_points']
            views = {}
            for finger, tip in tips.items():
                matches = [prim for prim in spec['prims'] if prim.GetName() == tip['body'] and prim.HasAPI(UsdPhysics.RigidBodyAPI)]
                if len(matches) != 1:
                    raise ValueError('Ambiguous fingertip body')
                view = SingleRigidPrim(str(matches[0].GetPath()), name=side+'_'+finger+'_fk')
                view.initialize()
                views[finger] = view
            maximum = 0.
            for sample in ref['hands'][side]:
                pose(spec, sample['positions_rad'])
                for finger, view in views.items():
                    position, orientation = view.get_world_pose()
                    w, x, y, z = orientation
                    rotation = np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])
                    actual = position+rotation@np.array(tips[finger]['local_m'])
                    maximum = max(maximum, float(np.linalg.norm(actual-np.asarray(sample['tips_m'][finger])-spec['offset']))*1000)
            print(f'KINEMATICS_CHECK side={side} samples={len(ref["hands"][side])} max_tip_error_mm={maximum:.6f}', flush=True)
            if maximum > .2:
                raise RuntimeError('FK mismatch >0.2 mm')
            pose(spec, np.zeros(11))
        stage.GetRootLayer().Export(str(a.output/'scene.usda'))
        product = rep.create.render_product('/OmniverseKit_Persp', (a.width, a.height))
        rgb_annotator = rep.AnnotatorRegistry.get_annotator('rgb')
        rgb_annotator.attach([product])
        for _ in range(5):
            world.render()
        if a.stream == 'preview':
            from preview import Preview
            preview = Preview(a.preview_port, a.quality, a.output)
        if not a.demo and not a.joint_sweep:
            receiver = Commands(a.command_port, a.hand)
        output = (a.output/'joints.csv').open('x', newline='')
        writer = csv.writer(output)
        writer.writerow(['elapsed_s', 'side', 'status', 'command_age_ms']+
                        [n+'_target_rad' for n in assets.NAMES]+[n+'_actual_rad' for n in assets.NAMES])
        start = previous = report = last_log = time.monotonic()
        next_render = start
        accumulator = 0.
        steps = renders = captures = 0
        clipped_s = 0.
        step_ms, render_ms, capture_ms = [], [], []
        tracking = []
        old = (0, 0, 0)
        first = True
        print(f'ISAAC_READY hand={a.hand} stream={a.stream} gpu={a.gpu} output={a.output}', flush=True)
        while app.is_running():
            now = time.monotonic()
            elapsed = now-start
            if a.seconds and elapsed >= a.seconds:
                break
            wall = now-previous
            previous = now
            clipped_s += max(0., wall-.1)
            accumulator += min(wall, .1)
            packet = receiver.poll() if receiver else None
            age = (time.monotonic_ns()-packet['created_monotonic_ns'])/1e9 if packet else None
            statuses = {}
            for side, spec in robots.items():
                if a.demo:
                    wave = .5-.5*math.cos(elapsed*1.2)
                    spec['command'] = np.array([1., -.7, .65, 0., 1.3, .8, 1.2, .8, 0., 1.3, .8])*wave
                    statuses[side] = 'SYNTHETIC_DEMO'
                elif a.joint_sweep:
                    index = min(10, int(elapsed/2))
                    sign = 1 if assets.limits(side)[index][1] > .1 else -1
                    spec['command'] = np.eye(11)[index]*sign*.12*math.sin(math.pi*(elapsed%2)/2)**2
                    statuses[side] = 'JOINT_SWEEP_'+assets.NAMES[index]
                elif packet is None:
                    statuses[side] = 'WAITING'
                elif age is None or not 0 <= age < .5:
                    statuses[side] = 'STALE'
                else:
                    state = packet['hands'][side]
                    statuses[side] = state['status']
                    if state['status'] == 'LIVE':
                        spec['command'] = np.asarray(state['positions_rad'])
                spec['robot'].apply_action(ArticulationAction(joint_positions=spec['command'], joint_indices=spec['indices']))
            while accumulator >= dt:
                began = time.monotonic()
                world.step(render=False)
                step_ms.append((time.monotonic()-began)*1000)
                accumulator -= dt
                steps += 1
            errors = []
            for side, spec in robots.items():
                actual = spec['robot'].get_joint_positions(joint_indices=spec['indices'])
                if actual is None or not np.isfinite(actual).all():
                    raise RuntimeError('Invalid PhysX state')
                errors.append(float(np.max(np.abs(actual-spec['command'])))*180/np.pi)
                if now-last_log >= .02:
                    writer.writerow([elapsed, side, statuses[side], None if age is None else age*1000]+
                                    spec['command'].tolist()+actual.tolist())
            if now-last_log >= .02:
                last_log = now
            tracking.extend(errors)
            if now >= next_render:
                began = time.monotonic()
                world.render()
                render_ms.append((time.monotonic()-began)*1000)
                renders += 1
                began = time.monotonic()
                rgba = np.asarray(rgb_annotator.get_data())
                if rgba.ndim == 3 and rgba.shape[:2] == (a.height, a.width):
                    rgb = np.ascontiguousarray(rgba[:, :, :3], dtype=np.uint8)
                    if first:
                        from PIL import Image
                        Image.fromarray(rgb).save(a.output/'first_rgb.png')
                        print('RGB_CHECK', dict(shape=list(rgb.shape), std=float(rgb.std()), maximum=int(rgb.max())), flush=True)
                        if float(rgb.std()) < 2 or int(rgb.max()) < 10:
                            raise RuntimeError('Black/uniform RGB')
                        first = False
                    if preview:
                        preview.submit(rgb, dict(control=' '.join(s+':'+v for s, v in statuses.items()), metrics=metrics))
                    captures += 1
                capture_ms.append((time.monotonic()-began)*1000)
                next_render = max(next_render+1/a.fps, time.monotonic())
            if now-report >= 1:
                window = now-report
                metrics = dict(elapsed_s=elapsed, hands=statuses, command_age_ms=None if age is None else age*1000,
                    physics_hz=(steps-old[0])/window, sim_s=steps*dt, real_time_factor=steps*dt/max(elapsed, 1e-9),
                    render_hz=(renders-old[1])/window, capture_hz=(captures-old[2])/window,
                    render_p95_ms=float(np.percentile(render_ms, 95)) if render_ms else 0,
                    capture_p95_ms=float(np.percentile(capture_ms, 95)) if capture_ms else 0,
                    physics_p95_ms=float(np.percentile(step_ms, 95)) if step_ms else 0,
                    tracking_max_deg=max(tracking or [0]), clipped_s=clipped_s,
                    preview_dropped=0 if preview is None else preview.dropped)
                print(json.dumps(metrics, allow_nan=False), flush=True)
                (a.output/'isaac_status.json').write_text(json.dumps(metrics))
                old = (steps, renders, captures)
                report = now
                render_ms.clear(); capture_ms.clear(); step_ms.clear(); tracking.clear()
                output.flush()
            time.sleep(.001)
        if first:
            raise RuntimeError('No valid RGB captured')
        (a.output/'complete.json').write_text(json.dumps(dict(result='PASS', metrics=metrics)))
        print('ISAAC_COMPLETE', flush=True)
    except KeyboardInterrupt:
        (a.output/'complete.json').write_text(json.dumps(dict(result='STOPPED', metrics=metrics)))
        print('ISAAC_COMPLETE stopped by operator', flush=True)
    except BaseException:
        error = traceback.format_exc()
        print(error, flush=True)
        (a.output/'failure.txt').write_text(error)
        raise
    finally:
        if receiver:
            receiver.close()
        if preview:
            preview.close()
        if output:
            output.close()
        if rgb_annotator:
            rgb_annotator.detach()
        if product:
            product.destroy()
        app.close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
