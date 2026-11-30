"""Export the Blender worksite for Unity: one baked, named mesh per asset.

Each equipment collection is joined into one mesh named by its twin asset id,
UV-unwrapped, and its procedural materials (including the settled desert dust
and ambient occlusion) are baked to a base colour and a metallic-roughness
texture. The result is a single GLB that Unity imports with glTFast and binds
to live twin values by object name.

    python models/export_worksite_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/worksite.glb
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_worksite as ws  # noqa: E402

# Blender collection -> twin asset id (the names Unity binds to).
ASSETS: dict[str, tuple[str, int]] = {
    "Inlet filter house": ("filter_house", 2048),
    "Gas turbine package": ("gas_turbine", 2048),
    "Generator": ("generator", 1024),
    "Exhaust stack": ("exhaust_stack", 2048),
    "Step-up transformer": ("transformer", 1024),
    "Fuel gas skid": ("fuel_gas_skid", 1024),
    "Control room and twin": ("control_room", 1024),
    "Weather mast": ("met_mast", 512),
    "Lube oil coolers": ("lube_oil_coolers", 1024),
    "Pipe rack": ("pipe_rack", 1024),
    "Site": ("site_fence_lighting", 1024),
}
GROUND = {"Desert": ("terrain", 4096)}  # the rest of "Ground" becomes the yard
YARD = ("yard", 4096)
SKIP_PREFIXES = ("Fence mesh",)


def _select_only(objects):
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = objects[0]


def join(objects, name: str):
    """Apply modifiers and join into one mesh, keeping world placement."""
    meshes = [obj for obj in objects if obj.type == "MESH" and not obj.name.startswith(SKIP_PREFIXES)]
    _select_only(meshes)
    bpy.ops.object.convert(target="MESH")
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    obj.name = name
    obj.data.name = name
    return obj


def unwrap(obj, margin: float = 0.004):
    _select_only([obj])
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=1.15, island_margin=margin, area_weight=0.0)
    bpy.ops.object.mode_set(mode="OBJECT")


def _image(name: str, size: int, non_color: bool = False):
    image = bpy.data.images.new(name, size, size, alpha=False, float_buffer=False)
    if non_color:
        image.colorspace_settings.name = "Non-Color"
    return image


def _target(obj, image):
    """Make the image the active bake target in every material of the object."""
    nodes = []
    for slot in obj.material_slots:
        tree = slot.material.node_tree
        node = tree.nodes.new("ShaderNodeTexImage")
        node.image = image
        tree.nodes.active = node
        nodes.append((tree, node))
    return nodes


def _clear(nodes):
    for tree, node in nodes:
        tree.nodes.remove(node)


def _pixels(image) -> np.ndarray:
    data = np.empty(image.size[0] * image.size[1] * 4, dtype=np.float32)
    image.pixels.foreach_get(data)
    return data.reshape(image.size[1], image.size[0], 4)


def _metal_as_emission(obj):
    """Temporarily route each material's metallic value to emission for baking."""
    saved = []
    for slot in obj.material_slots:
        tree = slot.material.node_tree
        bsdf = tree.nodes.get("Principled BSDF")
        metallic = bsdf.inputs["Metallic"].default_value
        emission = tree.nodes.new("ShaderNodeEmission")
        emission.inputs["Color"].default_value = (metallic, metallic, metallic, 1)
        output = tree.nodes["Material Output"]
        old = output.inputs["Surface"].links[0].from_socket
        tree.links.new(emission.outputs["Emission"], output.inputs["Surface"])
        saved.append((tree, emission, old, output))
    return saved


def _restore(saved):
    for tree, emission, old, output in saved:
        tree.links.new(old, output.inputs["Surface"])
        tree.nodes.remove(emission)


def bake(obj, size: int, samples: int, out_dir: Path):
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.render.bake.margin = 6
    _select_only([obj])

    colour = _image(f"{obj.name}_colour", size)
    nodes = _target(obj, colour)
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"})
    _clear(nodes)

    ao = _image(f"{obj.name}_ao", size, non_color=True)
    nodes = _target(obj, ao)
    scene.cycles.samples = max(16, samples)
    bpy.ops.object.bake(type="AO")
    _clear(nodes)

    rough = _image(f"{obj.name}_rough", size, non_color=True)
    nodes = _target(obj, rough)
    bpy.ops.object.bake(type="ROUGHNESS")
    _clear(nodes)

    metal = _image(f"{obj.name}_metal", size, non_color=True)
    saved = _metal_as_emission(obj)
    nodes = _target(obj, metal)
    bpy.ops.object.bake(type="EMIT")
    _clear(nodes)
    _restore(saved)

    # Base colour with ambient occlusion folded in (soft, so real-time SSAO still adds contact shadows).
    c, a = _pixels(colour), _pixels(ao)
    base = c.copy()
    base[..., :3] = c[..., :3] * (0.35 + 0.65 * a[..., :1])
    base_image = _image(f"{obj.name}_baseColor", size)
    base_image.pixels.foreach_set(base.ravel())
    # glTF metallic-roughness: G = roughness, B = metallic.
    r, m = _pixels(rough), _pixels(metal)
    mr = np.zeros_like(r)
    mr[..., 1] = r[..., 0]
    mr[..., 2] = m[..., 0]
    mr[..., 3] = 1.0
    mr_image = _image(f"{obj.name}_metallicRoughness", size, non_color=True)
    mr_image.pixels.foreach_set(mr.ravel())
    for image, ext in ((base_image, "JPEG"), (mr_image, "JPEG")):
        image.file_format = ext
        image.filepath_raw = str(out_dir / f"{image.name}.jpg")
        image.save()
    return base_image, mr_image


def baked_material(obj, base_image, mr_image):
    mat = bpy.data.materials.new(f"{obj.name}")
    mat.use_nodes = True
    tree = mat.node_tree
    bsdf = tree.nodes["Principled BSDF"]
    base = tree.nodes.new("ShaderNodeTexImage")
    base.image = base_image
    tree.links.new(base.outputs["Color"], bsdf.inputs["Base Color"])
    mr = tree.nodes.new("ShaderNodeTexImage")
    mr.image = mr_image
    split = tree.nodes.new("ShaderNodeSeparateColor")
    tree.links.new(mr.outputs["Color"], split.inputs["Color"])
    tree.links.new(split.outputs["Green"], bsdf.inputs["Roughness"])
    tree.links.new(split.outputs["Blue"], bsdf.inputs["Metallic"])
    obj.data.materials.clear()
    obj.data.materials.append(mat)


def export(out: Path, samples: int, scale: float) -> None:
    ws.build(16.5)
    out.parent.mkdir(parents=True, exist_ok=True)
    tex_dir = out.parent / "baked"
    tex_dir.mkdir(exist_ok=True)
    baked = []
    for col_name, (asset_id, size) in ASSETS.items():
        col = bpy.data.collections.get(col_name)
        if col is None or not col.objects:
            continue
        baked.append((join(list(col.objects), asset_id), max(256, int(size * scale))))
    ground = bpy.data.collections["Ground"]
    terrain = bpy.data.objects["Desert"]
    yard_parts = [obj for obj in ground.objects if obj is not terrain]
    baked.append((join([terrain], GROUND["Desert"][0]), max(512, int(GROUND["Desert"][1] * scale))))
    baked.append((join(yard_parts, YARD[0]), max(512, int(YARD[1] * scale))))
    for obj, size in baked:
        unwrap(obj, 0.002 if size >= 2048 else 0.004)
        base_image, mr_image = bake(obj, size, samples, tex_dir)
        baked_material(obj, base_image, mr_image)
        print(f"baked {obj.name} at {size}px", flush=True)
    # Drop leftover helpers (lights, camera, fence mesh panels) from the export.
    keep = {obj.name for obj, _ in baked}
    _select_only([bpy.data.objects[name] for name in keep])
    bpy.ops.export_scene.gltf(
        filepath=str(out),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_yup=True,
        export_image_format="JPEG",
        export_jpeg_quality=88,
        export_cameras=False,
        export_lights=False,
    )
    print(f"wrote {out}", flush=True)


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--scale", type=float, default=1.0, help="texture size multiplier (0.25 for a quick test)")
    args = parser.parse_args(argv)
    export(args.out.resolve(), args.samples, args.scale)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:])
