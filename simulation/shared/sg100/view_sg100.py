"""View SG100 and inspect its independent position actuators (no MANUS input)."""

import argparse
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

ROOT = Path(__file__).resolve().parent


def load_and_check():
    model = mujoco.MjModel.from_xml_path(str(ROOT / "scene.xml"))
    data = mujoco.MjData(model)
    source = ET.parse(ROOT / "source" / "SG100V3.0_L_URDF_3D.urdf").getroot()
    joints = source.findall("joint")
    assert model.njnt == model.nq == model.nv == model.nu == len(joints) == 11
    assert model.nmesh == 12
    assert model.nbody == 13  # world + 12 original links; fixed base, no freejoint
    assert int(model.opt.disableflags) & int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
    np.testing.assert_array_equal(model.opt.gravity, [0, 0, 0])
    print(f"MuJoCo {mujoco.__version__} | SG100 left | "
          f"joints={model.njnt}, actuators={model.nu}, meshes={model.nmesh}")
    print("Fixed base; gravity=0; contact solving OFF (inspection scene).")
    print("Joint          range_deg            actuator")
    for joint in joints:
        name = joint.get("name")
        jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
        aid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR, name + "_act")
        assert jid >= 0 and aid >= 0
        expected = [float(joint.find("limit").get(k)) for k in ("lower", "upper")]
        np.testing.assert_allclose(model.jnt_range[jid], expected, atol=1e-8)
        np.testing.assert_allclose(model.jnt_axis[jid],
                                   [float(v) for v in joint.find("axis").get("xyz").split()])
        np.testing.assert_allclose(model.actuator_ctrlrange[aid], expected, atol=1e-8)
        assert model.jnt_limited[jid] and model.actuator_ctrllimited[aid]
        assert model.actuator_trnid[aid, 0] == jid
        assert model.jnt_type[jid] == mujoco.mjtJoint.mjJNT_HINGE
        lo, hi = np.rad2deg(expected)
        print(f"{name:14s} {lo:8.2f} .. {hi:7.2f}   {name}_act")
    mujoco.mj_forward(model, data)
    return model, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check import without a GUI")
    args = parser.parse_args()
    model, data = load_and_check()
    if args.check:
        print("PASS: original axes/ranges and 11 actuator transmissions verified.")
        return

    import mujoco.viewer

    print("Open the right-side Control panel and move one actuator slider at a time.")
    print("Control values are radians. 0 rad is the original URDF pose, not a glove calibration.")
    print("Shift+Tab toggles the right panel. Close the window to exit.")
    print("The terminal reports joints that moved more than 0.5 degrees each second.")
    previous = data.qpos.copy()
    next_report = time.monotonic() + 1
    with mujoco.viewer.launch_passive(model, data, show_left_ui=True,
                                      show_right_ui=True) as viewer:
        with viewer.lock():
            viewer.cam.lookat[:] = [-0.005, -0.025, 0.105]
            viewer.cam.distance = 0.45
            viewer.cam.azimuth = -90
            viewer.cam.elevation = -8
            viewer.opt.geomgroup[3] = 0
        while viewer.is_running():
            start = time.monotonic()
            with viewer.lock():
                mujoco.mj_step(model, data)
                if start >= next_report:
                    for jid in range(model.njnt):
                        address = model.jnt_qposadr[jid]
                        if abs(data.qpos[address] - previous[address]) > np.deg2rad(0.5):
                            name = mujoco.mj_id2name(model, mujoco.mjtObj.mjOBJ_JOINT, jid)
                            aid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_ACTUATOR,
                                                  name + "_act")
                            print(f"{name}: target={np.rad2deg(data.ctrl[aid]):+.1f} deg, "
                                  f"actual={np.rad2deg(data.qpos[address]):+.1f} deg", flush=True)
                    previous[:] = data.qpos
                    next_report = start + 1
            viewer.sync()
            remaining = model.opt.timestep - (time.monotonic() - start)
            if remaining > 0:
                time.sleep(remaining)


if __name__ == "__main__":
    main()
