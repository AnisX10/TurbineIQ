"""Export the turbine internals for the Unity worksite: the reference machine fitted inside the package.

Takes the conceptual 6B.03-class reference model (models/ge_6b03_reference.blend, a visual proxy, not OEM
geometry), drops its generator (the worksite has its own), turns the cutaway towards the walkway side, scales it
to sit inside the gas turbine enclosure of build_worksite.py, and joins it into one mesh per section:

    gt_inlet, gt_compressor, gt_combustor, gt_turbine, gt_rotor, gt_supports

under an empty "gas_turbine_internals". The GLB is in the same coordinates as worksite.glb, so Unity places both
at the origin. Materials stay simple metallic-roughness; nothing is baked.

    python models/export_turbine_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/gas_turbine_internals.glb
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
REFERENCE = HERE / "ge_6b03_reference.blend"

# Gas turbine enclosure in build_worksite.turbine_enclosure: centre x 5.0, 21 x 6.4 x 6.6 m on the pad.
PAD_Z = 0.3
FLOOR_Z = PAD_Z + 0.06
ENCLOSURE_CX = 5.0

SCALE = 1.4                  # reference units -> metres; keeps the combustor inside the 6.4 m wide enclosure
AXIS_Z = FLOOR_Z + 3.0       # shaft centreline above the enclosure floor
CENTRE_X = ENCLOSURE_CX - 0.5
CUT_TURN = math.radians(45)  # turns the open sector from facing up to facing the -Y walkway side

SECTIONS = {
    "inlet": "gt_inlet",
    "compressor": "gt_compressor",
    "combustor": "gt_combustor",
    "turbine": "gt_turbine",
    "shaft": "gt_rotor",
    "Support skid": "gt_supports",
}
# Parts that are not round about the shaft keep their orientation when the cutaway turns.
KEEP_UPRIGHT = ("Exhaust outlet",)


def component_of(obj) -> str | None:
    node = obj
    while node.parent is not None and node.parent.parent is not None:
        node = node.parent
    if node.parent is None:
        return None
    return node.name.split(" |")[0]


def bake_world(obj) -> None:
    """Move the object's world transform into its mesh data and unparent it."""
    world = obj.matrix_world.copy()
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    obj.parent = None
    obj.data.transform(world)
    obj.matrix_world = Matrix.Identity(4)


def join(objects, name: str):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]
    if len(objects) > 1:
        bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = name
    joined.data.name = name
    return joined


def pedestal_material():
    mat = bpy.data.materials.new("Pedestal | painted steel")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.32, 0.34, 0.35, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.6
    bsdf.inputs["Roughness"].default_value = 0.55
    return mat


def add_pedestals(skid_bottom: float, x_min: float, x_max: float):
    """Short steel pedestals from the enclosure floor up to the skid rails (the skid would float otherwise)."""
    mat = pedestal_material()
    made = []
    height = skid_bottom - FLOOR_Z
    if height <= 0.02:
        return made
    for x in (x_min + 0.6, (x_min + x_max) / 2, x_max - 0.6):
        for y in (-0.52 * SCALE, 0.52 * SCALE):
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(x, y, FLOOR_Z + height / 2))
            cube = bpy.context.active_object
            cube.scale = (0.45, 0.35, height)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            cube.data.materials.append(mat)
            made.append(cube)
    return made


def build(out: Path) -> None:
    bpy.ops.wm.open_mainfile(filepath=str(REFERENCE))

    groups: dict[str, list] = {name: [] for name in SECTIONS.values()}
    for obj in list(bpy.data.objects):
        component = component_of(obj) if obj.type == "MESH" else None
        if component not in SECTIONS:
            bpy.data.objects.remove(obj, do_unlink=True) if obj.type != "EMPTY" else None
            continue
        groups[SECTIONS[component]].append(obj)

    centre_ref = -0.855  # middle of inlet start (-5.3) and turbine end (3.59) in reference units
    turn = Matrix.Rotation(CUT_TURN, 4, "X")
    place = Matrix.Translation((CENTRE_X, 0.0, AXIS_Z)) @ Matrix.Scale(SCALE, 4) @ Matrix.Translation((-centre_ref, 0, 0))

    for name, objects in groups.items():
        for obj in objects:
            bake_world(obj)
            upright = name == "gt_supports" or obj.name.startswith(KEEP_UPRIGHT)
            obj.data.transform(place if upright else place @ turn)
            obj.data.update()

    for obj in list(bpy.data.objects):
        if obj.type == "EMPTY" or (obj.type != "MESH"):
            bpy.data.objects.remove(obj, do_unlink=True)

    supports = groups["gt_supports"]
    if supports:
        zs = [v.co.z for o in supports for v in o.data.vertices]
        xs = [v.co.x for o in supports for v in o.data.vertices]
        supports += add_pedestals(min(zs), min(xs), max(xs))

    root = bpy.data.objects.new("gas_turbine_internals", None)
    bpy.context.scene.collection.objects.link(root)
    for name, objects in groups.items():
        if not objects:
            print(f"warning: no meshes for {name}")
            continue
        joined = join(objects, name)
        joined.parent = root
        for poly in joined.data.polygons:
            poly.use_smooth = True
        lo = Vector((min(v.co.x for v in joined.data.vertices), min(v.co.y for v in joined.data.vertices), min(v.co.z for v in joined.data.vertices)))
        hi = Vector((max(v.co.x for v in joined.data.vertices), max(v.co.y for v in joined.data.vertices), max(v.co.z for v in joined.data.vertices)))
        print(f"{name}: {len(joined.data.vertices)} verts, x {lo.x:.2f}..{hi.x:.2f}, y {lo.y:.2f}..{hi.y:.2f}, z {lo.z:.2f}..{hi.z:.2f}")

    bpy.ops.object.select_all(action="DESELECT")
    root.select_set(True)
    for child in root.children:
        child.select_set(True)
    out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(out),
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=True,
        export_materials="EXPORT",
        export_extras=False,
        export_cameras=False,
        export_lights=False,
        export_draco_mesh_compression_enable=False,
    )
    print(f"wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    build(parser.parse_args(argv).out.resolve())


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:])
