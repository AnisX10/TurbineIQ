"""Export the turbine internals for the Unity worksite: the reference machine fitted inside the package.

Takes the conceptual 6B.03-class reference model (models/ge_6b03_reference.blend, a visual proxy, not OEM
geometry), drops its generator (the worksite has its own), turns the cutaway towards the walkway side, scales it
to sit inside the gas turbine enclosure of build_worksite.py, and joins it into one mesh per part of each section:

    gas_turbine_internals
      gt_inlet       gt_inlet_casing, gt_inlet_igv
      gt_compressor  gt_compressor_casing, gt_compressor_stator, gt_compressor_rotor
      gt_combustor   gt_combustor_casing, gt_combustor_liners
      gt_turbine     gt_turbine_casing, gt_turbine_nozzles, gt_turbine_rotor, gt_turbine_exhaust
      gt_rotor       (the shaft line)
      gt_supports
      gt_frame       gt_frame_x, gt_frame_y, gt_frame_z

Section and part origins sit on the shaft axis at their axial centre, so Unity can spin the rotating parts
(gt_*_rotor, gt_rotor) about their own origin and slide sections apart for the exploded view. gt_frame and its
children are empties at reference-model points (0,0,0), (1,0,0), (0,1,0) and (0,0,1), before the cutaway turn:
Unity maps reference coordinates (the gas path) through them without assuming the importer's axis conversion.

The GLB is in the same coordinates as worksite.glb, so Unity places both at the origin. Materials stay simple
metallic-roughness; nothing is baked.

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

# Part of each section, by the name of the part in the reference model (first match wins; the last entry has no
# patterns and takes the rest). Rotating parts end in _rotor.
PARTS = {
    "gt_inlet": [("gt_inlet_igv", ("Inlet guide vanes",)), ("gt_inlet_casing", ())],
    "gt_compressor": [
        ("gt_compressor_rotor", ("Compressor rotor",)),
        ("gt_compressor_stator", ("Compressor stator",)),
        ("gt_compressor_casing", ()),
    ],
    "gt_combustor": [("gt_combustor_liners", ("Combustion liner", "Transition piece")), ("gt_combustor_casing", ())],
    "gt_turbine": [
        ("gt_turbine_rotor", ("rotating buckets", "rotor wheel", "rotor drum")),
        ("gt_turbine_nozzles", ("nozzle guide vanes",)),
        ("gt_turbine_exhaust", ("Exhaust outlet",)),
        ("gt_turbine_casing", ()),
    ],
}


def part_name(obj) -> str:
    """Name of the reference part an object belongs to: the child of its component root."""
    node = obj
    while node.parent is not None and node.parent.parent is not None and node.parent.parent.parent is not None:
        node = node.parent
    return node.name


def part_of(section: str, obj) -> str:
    rules = PARTS.get(section)
    if not rules:
        return section
    name = part_name(obj)
    for part, patterns in rules:
        if not patterns or any(p in name for p in patterns):
            return part
    return section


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
    exported = [root]

    def empty(name: str, location: Vector, parent):
        obj = bpy.data.objects.new(name, None)
        bpy.context.scene.collection.objects.link(obj)
        obj.empty_display_size = 0.3
        obj.parent = parent
        bpy.context.view_layer.update()
        obj.matrix_world = Matrix.Translation(location)
        exported.append(obj)
        return obj

    def on_axis(objects) -> Vector:
        xs = [(o.matrix_world @ v.co).x for o in objects for v in o.data.vertices]
        return Vector(((min(xs) + max(xs)) / 2, 0.0, AXIS_Z))

    def finish(joined, parent, pivot: Vector):
        """Origin at the pivot (on the shaft axis), parented without moving the geometry."""
        joined.data.transform(Matrix.Translation(-pivot))
        joined.data.update()
        joined.parent = parent
        bpy.context.view_layer.update()
        joined.matrix_world = Matrix.Translation(pivot)
        for poly in joined.data.polygons:
            poly.use_smooth = True
        exported.append(joined)
        lo = [min(v.co[i] for v in joined.data.vertices) + pivot[i] for i in range(3)]
        hi = [max(v.co[i] for v in joined.data.vertices) + pivot[i] for i in range(3)]
        print(f"  {joined.name}: {len(joined.data.vertices)} verts, x {lo[0]:.2f}..{hi[0]:.2f}, "
              f"y {lo[1]:.2f}..{hi[1]:.2f}, z {lo[2]:.2f}..{hi[2]:.2f}")

    for name, objects in groups.items():
        if not objects:
            print(f"warning: no meshes for {name}")
            continue
        if name not in PARTS:
            print(name)
            pivot = on_axis(objects)
            finish(join(objects, name), root, pivot)
            continue
        section = empty(name, on_axis(objects), root)
        print(f"{name} (section)")
        parts: dict[str, list] = {}
        for obj in objects:
            parts.setdefault(part_of(name, obj), []).append(obj)
        for part, _ in PARTS[name]:
            members = parts.get(part)
            if not members:
                print(f"warning: no meshes for {part}")
                continue
            pivot = on_axis(members)
            finish(join(members, part), section, pivot)

    # Reference frame for the gas path: reference-model points before the cutaway turn.
    frame = empty("gt_frame", place @ Vector((0, 0, 0)), root)
    for axis, point in (("x", (1, 0, 0)), ("y", (0, 1, 0)), ("z", (0, 0, 1))):
        empty(f"gt_frame_{axis}", place @ Vector(point), frame)

    bpy.ops.object.select_all(action="DESELECT")
    for obj in exported:
        obj.select_set(True)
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
