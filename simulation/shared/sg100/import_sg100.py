"""Rebuild the SG100 import from the unchanged URDF and original STL files.

Run with MuJoCo 3.3.0 or later. Controller gains are inspection defaults,
not measured hardware parameters. All original joint coordinates are retained.
"""

from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

import mujoco

ROOT = Path(__file__).resolve().parent
URDF = ROOT / "source" / "SG100V3.0_L_URDF_3D.urdf"


def save_xml(root, path):
    ET.indent(root, space="  ")
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def main():
    source = ET.parse(URDF).getroot()
    # Resolve ROS package:// references without requiring ROS. The source file
    # stays unchanged; import only a temporary, path-adjusted copy.
    for mesh in source.findall(".//mesh"):
        mesh.set("filename", Path(mesh.get("filename")).name)
    for link in source.findall("link"):
        for tag in ("visual", "collision"):
            for i, geom in enumerate(link.findall(tag)):
                geom.set("name", f"{link.get('name')}_{tag}_{i}")
    extension = ET.SubElement(source, "mujoco")
    ET.SubElement(extension, "compiler", meshdir=str(ROOT / "meshes"),
                  discardvisual="false", fusestatic="false", strippath="true")
    with tempfile.TemporaryDirectory(prefix="sg100_import_") as tmp:
        ready = Path(tmp) / "import.urdf"
        native = Path(tmp) / "native.xml"
        save_xml(source, ready)
        model = mujoco.MjModel.from_xml_path(str(ready))
        mujoco.mj_saveLastXML(str(native), model)
        hand = ET.parse(native).getroot()

    hand.set("model", "SG100_left_inspection")
    hand.find("compiler").set("meshdir", "meshes")
    # All frames, axes, ranges, mesh scale, masses and inertias originate in
    # the URDF. Only these joint dynamics and servo defaults are added.
    for joint in hand.findall(".//joint"):
        joint.set("limited", "true")
        joint.set("damping", "0.02")
        joint.set("armature", "0.001")
    for body in hand.findall(".//body"):
        name = body.get("name")
        for geom in body.findall("geom"):
            if geom.get("contype") == "0":
                geom.set("group", "1")
            else:
                # Keep the URDF collision meshes, hidden in the normal view.
                geom.set("group", "3")
                geom.set("rgba", "0.9 0.3 0.2 0.25")
    actuators = ET.SubElement(hand, "actuator")
    for joint in hand.findall(".//joint"):
        name = joint.get("name")
        ET.SubElement(actuators, "position", name=name + "_act", joint=name,
                      kp="1", kv="0.06", ctrllimited="true",
                      ctrlrange=joint.get("range"))
    save_xml(hand, ROOT / "sg100_left.xml")

    # This scene is specifically for joint inspection. Contact geometry is
    # retained above, while contact solving and gravity are disabled here.
    scene = ET.Element("mujoco", model="SG100_joint_inspection")
    ET.SubElement(scene, "include", file="sg100_left.xml")
    option = ET.SubElement(scene, "option", timestep="0.002",
                           integrator="implicitfast", gravity="0 0 0")
    ET.SubElement(option, "flag", contact="disable")
    visual = ET.SubElement(scene, "visual")
    ET.SubElement(visual, "global", offwidth="960", offheight="800",
                  azimuth="-90", elevation="-8")
    ET.SubElement(visual, "headlight", diffuse="0.7 0.7 0.7",
                  ambient="0.35 0.35 0.35", specular="0.15 0.15 0.15")
    ET.SubElement(scene, "statistic", center="-0.005 -0.025 0.105", extent="0.28")
    assets = ET.SubElement(scene, "asset")
    ET.SubElement(assets, "texture", name="floor_texture", type="2d",
                  builtin="checker", rgb1="0.15 0.18 0.22",
                  rgb2="0.2 0.23 0.27", width="256", height="256")
    ET.SubElement(assets, "material", name="floor_material",
                  texture="floor_texture", texrepeat="4 4", reflectance="0.1")
    world = ET.SubElement(scene, "worldbody")
    ET.SubElement(world, "light", pos="0 -0.4 0.7", dir="0 0 -1",
                  directional="true", diffuse="0.6 0.6 0.6")
    ET.SubElement(world, "geom", name="floor", type="plane", pos="0 0 -0.012",
                  size="0.4 0.4 0.01", material="floor_material", group="0",
                  contype="0", conaffinity="0")
    ET.SubElement(world, "site", name="base_x", type="capsule",
                  fromto="0 0 0 0.045 0 0", size="0.0012", rgba="1 0.2 0.2 1")
    ET.SubElement(world, "site", name="base_y", type="capsule",
                  fromto="0 0 0 0 0.045 0", size="0.0012", rgba="0.2 1 0.2 1")
    ET.SubElement(world, "site", name="base_z", type="capsule",
                  fromto="0 0 0 0 0 0.045", size="0.0012", rgba="0.2 0.4 1 1")
    save_xml(scene, ROOT / "scene.xml")
    compiled = mujoco.MjModel.from_xml_path(str(ROOT / "scene.xml"))
    print(f"Built scene.xml: {compiled.njnt} joints, {compiled.nu} actuators, "
          f"{compiled.nmesh} meshes; MuJoCo {mujoco.__version__}")


if __name__ == "__main__":
    main()
