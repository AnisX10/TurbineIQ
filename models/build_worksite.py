"""Build the onshore worksite around a GE 6B.03-class unit in Blender.

Generic, publicly-informed proportions for a simple-cycle heavy-duty package:
inlet filter house over the cold end, turbine and generator enclosures on
a concrete pad, exhaust plenum and stack at the hot end. No OEM drawings or
CAD are used; dimensions are class estimates, not a site survey.

Run with Blender (or the ``bpy`` module):
    blender --background --python models/build_worksite.py -- --render preview.png
    python models/build_worksite.py --render preview.png      # with bpy installed
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

PROJECT = Path(__file__).resolve().parents[1]
BLEND_PATH = PROJECT / "models" / "worksite.blend"

# ---------------------------------------------------------------- materials


def _principled(name: str) -> tuple[bpy.types.Material, bpy.types.Node, bpy.types.NodeTree]:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    tree = mat.node_tree
    bsdf = tree.nodes["Principled BSDF"]
    return mat, bsdf, tree


def _noise(tree, scale: float, detail: float = 6.0, roughness: float = 0.55):
    tex = tree.nodes.new("ShaderNodeTexNoise")
    tex.inputs["Scale"].default_value = scale
    tex.inputs["Detail"].default_value = detail
    tex.inputs["Roughness"].default_value = roughness
    coords = tree.nodes.new("ShaderNodeTexCoord")
    tree.links.new(coords.outputs["Object"], tex.inputs["Vector"])
    return tex


def _ramp(tree, source, stops: list[tuple[float, tuple[float, float, float, float]]]):
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    elements = ramp.color_ramp.elements
    elements[0].position, elements[0].color = stops[0]
    elements[1].position, elements[1].color = stops[-1]
    for position, colour in stops[1:-1]:
        element = elements.new(position)
        element.color = colour
    tree.links.new(source, ramp.inputs["Fac"])
    return ramp


def _dusty(tree, bsdf, base_colour_socket, dust=(0.74, 0.6, 0.42, 1.0), amount=0.55):
    """Settle desert dust on upward faces, broken up by noise."""
    geometry = tree.nodes.new("ShaderNodeNewGeometry")
    separate = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(geometry.outputs["Normal"], separate.inputs["Vector"])
    up = tree.nodes.new("ShaderNodeMapRange")
    up.inputs["From Min"].default_value = 0.55
    up.inputs["From Max"].default_value = 1.0
    tree.links.new(separate.outputs["Z"], up.inputs["Value"])
    breakup = _noise(tree, 9.0, 8.0, 0.65)
    mask = tree.nodes.new("ShaderNodeMath")
    mask.operation = "MULTIPLY"
    tree.links.new(up.outputs["Result"], mask.inputs[0])
    tree.links.new(breakup.outputs["Fac"], mask.inputs[1])
    scaled = tree.nodes.new("ShaderNodeMath")
    scaled.operation = "MULTIPLY"
    scaled.use_clamp = True
    scaled.inputs[1].default_value = amount * 1.6
    tree.links.new(mask.outputs["Value"], scaled.inputs[0])
    mix = tree.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["B"].default_value = dust
    tree.links.new(scaled.outputs["Value"], mix.inputs["Factor"])
    tree.links.new(base_colour_socket, mix.inputs["A"])
    tree.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])
    rough = tree.nodes.new("ShaderNodeMapRange")
    rough.inputs["To Min"].default_value = bsdf.inputs["Roughness"].default_value
    rough.inputs["To Max"].default_value = 0.95
    tree.links.new(scaled.outputs["Value"], rough.inputs["Value"])
    tree.links.new(rough.outputs["Result"], bsdf.inputs["Roughness"])


def painted(
    name: str, colour: tuple[float, float, float], roughness: float = 0.5, dust: float = 0.5
):
    mat, bsdf, tree = _principled(name)
    bsdf.inputs["Roughness"].default_value = roughness
    grime = _noise(tree, 3.0, 10.0, 0.6)
    r, g, b = colour
    ramp = _ramp(
        tree, grime.outputs["Fac"], [(0.3, (r * 0.86, g * 0.86, b * 0.84, 1)), (0.7, (r, g, b, 1))]
    )
    _dusty(tree, bsdf, ramp.outputs["Color"], amount=dust)
    return mat


def metal(name: str, colour: tuple[float, float, float], roughness: float = 0.4, dust: float = 0.3):
    mat, bsdf, tree = _principled(name)
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = roughness
    streaks = _noise(tree, 14.0, 4.0, 0.5)
    r, g, b = colour
    ramp = _ramp(
        tree, streaks.outputs["Fac"], [(0.35, (r * 0.8, g * 0.8, b * 0.8, 1)), (0.65, (r, g, b, 1))]
    )
    _dusty(tree, bsdf, ramp.outputs["Color"], amount=dust)
    return mat


def heat_stained_stack(name: str):
    mat, bsdf, tree = _principled(name)
    bsdf.inputs["Metallic"].default_value = 0.6
    bsdf.inputs["Roughness"].default_value = 0.55
    coords = tree.nodes.new("ShaderNodeTexCoord")
    separate = tree.nodes.new("ShaderNodeSeparateXYZ")
    tree.links.new(coords.outputs["Generated"], separate.inputs["Vector"])
    height = tree.nodes.new("ShaderNodeMapRange")
    height.inputs["From Min"].default_value = 0.55
    height.inputs["From Max"].default_value = 1.15
    tree.links.new(separate.outputs["Z"], height.inputs["Value"])
    noise = _noise(tree, 6.0, 8.0, 0.6)
    add = tree.nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    tree.links.new(height.outputs["Result"], add.inputs[0])
    scaled = tree.nodes.new("ShaderNodeMath")
    scaled.operation = "MULTIPLY"
    scaled.inputs[1].default_value = 0.25
    tree.links.new(noise.outputs["Fac"], scaled.inputs[0])
    tree.links.new(scaled.outputs["Value"], add.inputs[1])
    ramp = _ramp(
        tree,
        add.outputs["Value"],
        [
            (0.0, (0.42, 0.42, 0.41, 1)),
            (0.55, (0.36, 0.3, 0.26, 1)),
            (0.85, (0.12, 0.1, 0.09, 1)),
            (1.0, (0.05, 0.05, 0.05, 1)),
        ],
    )
    tree.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def concrete(name: str):
    mat, bsdf, tree = _principled(name)
    bsdf.inputs["Roughness"].default_value = 0.9
    noise = _noise(tree, 2.0, 12.0, 0.7)
    ramp = _ramp(
        tree,
        noise.outputs["Fac"],
        [(0.3, (0.52, 0.5, 0.46, 1)), (0.5, (0.62, 0.6, 0.55, 1)), (0.75, (0.58, 0.54, 0.47, 1))],
    )
    tree.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bump = tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.15
    fine = _noise(tree, 60.0, 4.0, 0.6)
    tree.links.new(fine.outputs["Fac"], bump.inputs["Height"])
    tree.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def sand(name: str):
    mat, bsdf, tree = _principled(name)
    bsdf.inputs["Roughness"].default_value = 0.95
    large = _noise(tree, 0.08, 6.0, 0.6)
    ramp = _ramp(
        tree,
        large.outputs["Fac"],
        [(0.3, (0.7, 0.53, 0.33, 1)), (0.55, (0.79, 0.62, 0.41, 1)), (0.8, (0.74, 0.57, 0.36, 1))],
    )
    tree.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    ripples = tree.nodes.new("ShaderNodeTexWave")
    ripples.inputs["Scale"].default_value = 0.5
    coords = tree.nodes.new("ShaderNodeTexCoord")
    tree.links.new(coords.outputs["Object"], ripples.inputs["Vector"])
    ripples.inputs["Distortion"].default_value = 6.0
    ripples.inputs["Detail"].default_value = 3.0
    bump = tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.25
    tree.links.new(ripples.outputs["Fac"], bump.inputs["Height"])
    tree.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def gravel(name: str):
    mat, bsdf, tree = _principled(name)
    bsdf.inputs["Roughness"].default_value = 0.95
    voronoi = tree.nodes.new("ShaderNodeTexVoronoi")
    voronoi.inputs["Scale"].default_value = 9.0
    coords = tree.nodes.new("ShaderNodeTexCoord")
    tree.links.new(coords.outputs["Object"], voronoi.inputs["Vector"])
    ramp = _ramp(
        tree, voronoi.outputs["Distance"], [(0.0, (0.35, 0.33, 0.3, 1)), (0.6, (0.6, 0.56, 0.5, 1))]
    )
    tree.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bump = tree.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    tree.links.new(voronoi.outputs["Distance"], bump.inputs["Height"])
    tree.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


class Materials:
    def __init__(self) -> None:
        self.enclosure = painted("Enclosure paint (light grey)", (0.72, 0.73, 0.71), 0.45)
        self.enclosure_trim = painted("Enclosure trim", (0.55, 0.57, 0.56), 0.5)
        self.filter_house = painted("Filter house paint", (0.66, 0.68, 0.67), 0.5, 0.65)
        self.hood = painted("Weather hoods", (0.6, 0.62, 0.61), 0.45, 0.8)
        self.duct = painted("Inlet duct", (0.63, 0.65, 0.64), 0.5)
        self.exhaust = painted("Exhaust plenum", (0.45, 0.45, 0.44), 0.6, 0.35)
        self.stack = heat_stained_stack("Exhaust stack")
        self.generator = painted("Generator enclosure", (0.62, 0.66, 0.68), 0.45)
        self.galvanised = metal("Galvanised steel", (0.62, 0.63, 0.63), 0.42)
        self.handrail = painted("Safety yellow", (0.85, 0.62, 0.05), 0.4, 0.35)
        self.structural = painted("Structural steel", (0.32, 0.34, 0.35), 0.55)
        self.concrete = concrete("Concrete pad")
        self.sand = sand("Desert sand")
        self.gravel = gravel("Site gravel")
        self.dark = painted("Fan and louvre dark", (0.12, 0.12, 0.12), 0.6, 0.2)
        self.door = painted("Doors", (0.58, 0.6, 0.59), 0.4, 0.2)


# ---------------------------------------------------------------- geometry helpers

COLLECTIONS: dict[str, bpy.types.Collection] = {}


def collection(name: str) -> bpy.types.Collection:
    if name not in COLLECTIONS:
        col = bpy.data.collections.new(name)
        bpy.context.scene.collection.children.link(col)
        COLLECTIONS[name] = col
    return COLLECTIONS[name]


def _place(obj, col: str, mat, bevel: float = 0.0):
    for existing in obj.users_collection:
        existing.objects.unlink(obj)
    collection(col).objects.link(obj)
    if mat is not None:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
    if bevel > 0:
        mod = obj.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = 2
        mod.limit_method = "ANGLE"
    for poly in obj.data.polygons:
        poly.use_smooth = False
    return obj


def box(name, size, location, col, mat, bevel=0.03, rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location, rotation=rotation)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    bpy.ops.object.transform_apply(scale=True)
    return _place(obj, col, mat, bevel)


def cylinder(name, radius, depth, location, col, mat, rotation=(0, 0, 0), vertices=48, bevel=0.0):
    bpy.ops.mesh.primitive_cylinder_add(
        radius=radius, depth=depth, location=location, rotation=rotation, vertices=vertices
    )
    obj = bpy.context.active_object
    obj.name = name
    obj = _place(obj, col, mat, bevel)
    for poly in obj.data.polygons:
        poly.use_smooth = True
    return obj


def cone(name, r1, r2, depth, location, col, mat, rotation=(0, 0, 0), vertices=48):
    bpy.ops.mesh.primitive_cone_add(
        radius1=r1, radius2=r2, depth=depth, location=location, rotation=rotation, vertices=vertices
    )
    obj = bpy.context.active_object
    obj.name = name
    obj = _place(obj, col, mat)
    for poly in obj.data.polygons:
        poly.use_smooth = True
    return obj


def rail(name, start, end, col, mat, radius=0.025):
    a, b = Vector(start), Vector(end)
    direction = b - a
    mid = (a + b) / 2
    obj = cylinder(name, radius, direction.length, mid, col, mat, vertices=8)
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = direction.to_track_quat("Z", "Y")
    return obj


def guardrail(prefix, points, height, col, mats, post_spacing=1.8):
    """Two-rail handrail with posts and toe board along a polyline."""
    for i in range(len(points) - 1):
        a, b = Vector(points[i]), Vector(points[i + 1])
        for h in (height, height * 0.5):
            rail(
                f"{prefix} rail {i} {h:.2f}",
                a + Vector((0, 0, h)),
                b + Vector((0, 0, h)),
                col,
                mats.handrail,
            )
        count = max(1, int((b - a).length / post_spacing))
        for k in range(count + 1):
            p = a.lerp(b, k / count)
            rail(f"{prefix} post {i}.{k}", p, p + Vector((0, 0, height)), col, mats.handrail, 0.03)


def grating(name, size, location, col, mats):
    plate = box(name, (size[0], size[1], 0.05), location, col, mats.galvanised, bevel=0.0)
    return plate


def stair(prefix, base, top, width, col, mats):
    """A straight stair from base to top (x/y run, z rise) with stringers and treads."""
    a, b = Vector(base), Vector(top)
    run = b - a
    steps = max(4, int(abs(run.z) / 0.2))
    side = Vector((-run.y, run.x, 0)).normalized() * (width / 2)
    for s in (-1, 1):
        rail(f"{prefix} stringer {s}", a + side * s, b + side * s, col, mats.structural, 0.06)
        rail(
            f"{prefix} handrail {s}",
            a + side * s + Vector((0, 0, 1.0)),
            b + side * s + Vector((0, 0, 1.0)),
            col,
            mats.handrail,
        )
    horizontal = Vector((run.x, run.y, 0))
    angle = math.atan2(horizontal.y, horizontal.x)
    for k in range(1, steps):
        p = a.lerp(b, k / steps)
        box(f"{prefix} tread {k}", (0.28, width, 0.04), p, col, mats.galvanised, 0.0, (0, 0, angle))


# ---------------------------------------------------------------- equipment

# Axis: x runs from the cold end (generator, x<0) to the hot end (stack, x>0).
PAD_Z = 0.3
EXPOSURE = -3.2


def ground(mats):
    col = "Ground"
    bpy.ops.mesh.primitive_plane_add(size=5000, location=(0, 0, 0))
    terrain = bpy.context.active_object
    terrain.name = "Desert"
    _place(terrain, col, mats.sand)
    sub = terrain.modifiers.new("Subdivide", "SUBSURF")
    sub.subdivision_type = "SIMPLE"
    sub.levels = sub.render_levels = 7
    tex = bpy.data.textures.new("Dunes", "CLOUDS")
    tex.noise_scale = 160.0
    tex.noise_depth = 2
    disp = terrain.modifiers.new("Dunes", "DISPLACE")
    disp.texture = tex
    disp.strength = 22.0
    disp.mid_level = 0.62
    # Flatten the site area: weight the displacement by distance from the pad.
    terrain.vertex_groups.new(name="far")
    disp.vertex_group = "far"
    bpy.context.view_layer.update()
    # Assign weights on the base mesh grid after subdividing the base plane.
    terrain.modifiers.remove(sub)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=220)
    bpy.ops.object.mode_set(mode="OBJECT")
    group = terrain.vertex_groups["far"]
    for v in terrain.data.vertices:
        d = Vector((v.co.x, v.co.y * 1.3)).length
        weight = max(0.0, min(1.0, (d - 80.0) / 260.0)) ** 1.5
        group.add([v.index], weight, "REPLACE")
    terrain.modifiers.move(terrain.modifiers.find("Dunes"), 0)
    smooth = terrain.modifiers.new("Smooth", "SUBSURF")
    smooth.levels = smooth.render_levels = 1

    box("Gravel yard", (92, 62, 0.12), (4, 0, 0.06), col, mats.gravel, 0)
    box("Turbine foundation", (54, 13, PAD_Z), (3, 0, PAD_Z / 2 + 0.06), col, mats.concrete, 0.05)
    box("Transformer bund", (10, 9, 0.6), (-26, 15, 0.3), col, mats.concrete, 0.05)
    box("Access road", (110, 7, 0.1), (4, -36, 0.05), col, mats.concrete, 0)


def generator(mats):
    col = "Generator"
    z0 = PAD_Z + 0.06
    box("Generator enclosure", (12.5, 5.2, 5.6), (-15.5, 0, z0 + 2.8), col, mats.generator, 0.05)
    box("Generator roof", (12.9, 5.6, 0.25), (-15.5, 0, z0 + 5.72), col, mats.enclosure_trim, 0.03)
    for i, x in enumerate((-19, -15.5, -12)):
        cylinder(f"Generator vent {i}", 0.75, 1.2, (x, 0, z0 + 6.4), col, mats.enclosure_trim)
        cylinder(f"Generator vent cap {i}", 0.95, 0.12, (x, 0, z0 + 7.05), col, mats.dark)
    box(
        "Generator terminal box",
        (2.2, 1.4, 2.6),
        (-18, -3.3, z0 + 1.6),
        col,
        mats.enclosure_trim,
        0.04,
    )
    box("Load gear housing", (3.2, 3.6, 3.4), (-7.6, 0, z0 + 1.7), col, mats.enclosure_trim, 0.05)
    for i, x in enumerate(range(-21, -9, 3)):
        box(f"Generator door {i}", (1.1, 0.06, 2.1), (x, -2.63, z0 + 1.05), col, mats.door, 0.01)


def turbine_enclosure(mats):
    col = "Gas turbine package"
    z0 = PAD_Z + 0.06
    length, width, height = 21.0, 6.4, 6.6
    cx = 5.0
    box(
        "Turbine compartment",
        (length, width, height),
        (cx, 0, z0 + height / 2),
        col,
        mats.enclosure,
        0.06,
    )
    box(
        "Turbine roof",
        (length + 0.4, width + 0.4, 0.3),
        (cx, 0, z0 + height + 0.15),
        col,
        mats.enclosure_trim,
        0.03,
    )
    # Panel seams and stiffeners on both long sides.
    for side in (-1, 1):
        y = side * (width / 2 + 0.04)
        for k in range(15):
            x = cx - length / 2 + 0.7 + k * (length - 1.4) / 14
            box(
                f"Stiffener {side} {k}",
                (0.12, 0.08, height - 0.4),
                (x, y, z0 + height / 2),
                col,
                mats.enclosure_trim,
                0.0,
            )
        box(
            f"Base rail {side}",
            (length, 0.2, 0.35),
            (cx, side * (width / 2 + 0.1), z0 + 0.18),
            col,
            mats.structural,
            0.01,
        )
        # Ventilation louvres and access doors.
        for k, x in enumerate((cx - 7, cx - 2, cx + 3, cx + 7.5)):
            box(
                f"Door {side} {k}",
                (1.2, 0.06, 2.2),
                (x, y + side * 0.03, z0 + 1.1),
                col,
                mats.door,
                0.01,
            )
            box(
                f"Door window {side} {k}",
                (0.3, 0.07, 0.3),
                (x, y + side * 0.04, z0 + 1.8),
                col,
                mats.dark,
                0.0,
            )
        for k in range(6):
            box(
                f"Louvre {side} {k}",
                (2.6, 0.12, 0.08),
                (cx + 4.0, y + side * 0.05, z0 + 4.2 + k * 0.28),
                col,
                mats.dark,
                0.0,
                (math.radians(25 * side), 0, 0),
            )
    # Roof ventilation fans.
    for i, x in enumerate((cx - 4, cx + 1, cx + 6)):
        cylinder(
            f"Roof fan housing {i}",
            0.9,
            1.3,
            (x, 1.5, z0 + height + 0.95),
            col,
            mats.enclosure_trim,
        )
        cylinder(f"Roof fan guard {i}", 0.95, 0.06, (x, 1.5, z0 + height + 1.63), col, mats.dark)
    # Roof walkway with handrail and stair.
    roof = z0 + height + 0.3
    grating("Roof walkway", (length - 2, 1.2, 0), (cx, -2.4, roof + 0.03), col, mats)
    guardrail(
        "Roof",
        [(cx - length / 2 + 1, -3.05, roof), (cx + length / 2 - 1, -3.05, roof)],
        1.1,
        col,
        mats,
    )
    stair("Roof stair", (cx + 12.5, -5.2, z0), (cx + 9.0, -3.6, roof), 0.9, col, mats)
    # Fire protection cylinders rack beside the package.
    for k in range(5):
        cylinder(
            f"CO2 cylinder {k}",
            0.13,
            1.6,
            (cx - 8 + k * 0.35, -5.2, z0 + 0.8),
            col,
            mats.handrail,
            vertices=16,
        )
    box("Lube oil module", (5.0, 3.0, 3.0), (cx - 5, 5.6, z0 + 1.5), col, mats.enclosure_trim, 0.04)


def inlet_system(mats):
    col = "Inlet filter house"
    z0 = PAD_Z + 0.06
    x0 = -2.0
    deck = 13.5
    # Support structure.
    for i, x in enumerate((x0 - 4.5, x0 + 4.5)):
        for j, y in enumerate((-4.6, 4.6)):
            box(
                f"Filter house column {i}{j}",
                (0.45, 0.45, deck),
                (x, y, z0 + deck / 2),
                col,
                mats.structural,
                0.01,
            )
    for x in (x0 - 4.5, x0 + 4.5):
        rail(
            f"Bracing a {x}", (x, -4.6, z0 + 1), (x, 4.6, z0 + deck - 1), col, mats.structural, 0.09
        )
        rail(
            f"Bracing b {x}", (x, 4.6, z0 + 1), (x, -4.6, z0 + deck - 1), col, mats.structural, 0.09
        )
    # Filter house body.
    fh_h = 7.5
    box(
        "Filter house",
        (10.5, 10.5, fh_h),
        (x0, 0, z0 + deck + fh_h / 2),
        col,
        mats.filter_house,
        0.05,
    )
    box(
        "Filter house roof",
        (10.9, 10.9, 0.3),
        (x0, 0, z0 + deck + fh_h + 0.15),
        col,
        mats.enclosure_trim,
        0.02,
    )
    # Weather hoods on three faces (rows of sloped hoods over the filter inlets).
    for row in range(5):
        z = z0 + deck + 0.9 + row * 1.35
        for face, (dx, dy, rot) in {
            "west": (-5.25 - 0.45, 0, 0),
            "north": (0, 5.25 + 0.45, 90),
            "south": (0, -5.25 - 0.45, -90),
        }.items():
            for k in range(4):
                offset = -3.9 + k * 2.6
                x = x0 + dx + (offset if face != "west" else 0)
                y = dy + (offset if face == "west" else 0)
                hood = box(
                    f"Hood {face} {row}.{k}",
                    (0.9, 2.4, 0.08),
                    (x, y, z),
                    col,
                    mats.hood,
                    0.0,
                    (0, math.radians(-35), math.radians(rot)),
                )
                hood.name = f"Hood {face} {row}.{k}"
                box(
                    f"Hood cheek {face} {row}.{k}",
                    (0.9, 0.05, 0.6),
                    (x, y + 1.2 if face == "west" else y, z - 0.25),
                    col,
                    mats.hood,
                    0.0,
                    (0, 0, math.radians(rot)),
                )
    # Access platform around the filter house.
    pz = z0 + deck
    grating("Filter platform", (13.0, 13.0, 0), (x0, 0, pz - 0.05), col, mats)
    half = 6.5
    guardrail(
        "Filter platform",
        [
            (x0 - half, -half, pz),
            (x0 + half, -half, pz),
            (x0 + half, half, pz),
            (x0 - half, half, pz),
            (x0 - half, -half, pz),
        ],
        1.1,
        col,
        mats,
    )
    # Caged ladder.
    lx, ly = x0 + half - 0.4, -half - 0.6
    for s in (-0.25, 0.25):
        rail(
            f"Ladder stile {s}", (lx + s, ly, z0), (lx + s, ly, pz + 1.1), col, mats.handrail, 0.03
        )
    for k in range(int(deck / 0.3)):
        rail(
            f"Ladder rung {k}",
            (lx - 0.25, ly, z0 + 0.3 * k),
            (lx + 0.25, ly, z0 + 0.3 * k),
            col,
            mats.handrail,
            0.015,
        )
    for k in range(int((deck - 2.5) / 1.2)):
        z = z0 + 2.5 + k * 1.2
        bpy.ops.mesh.primitive_torus_add(
            major_radius=0.45, minor_radius=0.02, location=(lx, ly - 0.35, z)
        )
        _place(bpy.context.active_object, col, mats.handrail)
    # Inlet duct: transition, silencer and elbow down into the compressor plenum.
    duct_top = z0 + deck
    box("Inlet transition", (4.2, 4.2, 2.6), (x0, 0, duct_top - 1.3), col, mats.duct, 0.04)
    box(
        "Inlet silencer duct",
        (3.6, 3.6, deck - 7.2),
        (x0, 0, z0 + 7.2 + (deck - 7.2) / 2 - 2.6 + 1.3),
        col,
        mats.duct,
        0.04,
    )
    for k in range(3):
        box(
            f"Duct flange {k}",
            (3.9, 3.9, 0.18),
            (x0, 0, z0 + 7.6 + k * 1.6),
            col,
            mats.enclosure_trim,
            0.01,
        )
    box("Inlet plenum", (4.4, 6.6, 2.4), (x0 + 1.0, 0, z0 + 6.6 + 1.0), col, mats.duct, 0.04)


def exhaust_system(mats):
    col = "Exhaust stack"
    z0 = PAD_Z + 0.06
    box("Exhaust diffuser housing", (5.0, 6.0, 5.6), (18.0, 0, z0 + 2.8), col, mats.exhaust, 0.05)
    box("Exhaust plenum", (5.5, 7.6, 7.2), (23.0, 0, z0 + 3.6), col, mats.exhaust, 0.05)
    for k in range(6):
        box(
            f"Plenum stiffener {k}",
            (0.15, 7.7, 7.0),
            (20.6 + k * 0.95, 0, z0 + 3.6),
            col,
            mats.structural,
            0.0,
        )
    silencer_h = 10.0
    box(
        "Exhaust silencer",
        (5.0, 5.0, silencer_h),
        (23.0, 0, z0 + 7.2 + silencer_h / 2),
        col,
        mats.exhaust,
        0.05,
    )
    stack_base = z0 + 7.2 + silencer_h
    cone("Stack transition", 2.9, 2.35, 1.6, (23.0, 0, stack_base + 0.8), col, mats.stack)
    stack_h = 14.0
    cylinder(
        "Exhaust stack", 2.35, stack_h, (23.0, 0, stack_base + 1.6 + stack_h / 2), col, mats.stack
    )
    for k in range(4):
        bpy.ops.mesh.primitive_torus_add(
            major_radius=2.38, minor_radius=0.08, location=(23.0, 0, stack_base + 3 + k * 3.4)
        )
        _place(bpy.context.active_object, col, mats.structural)
    cylinder(
        "Stack lip", 2.45, 0.3, (23.0, 0, stack_base + 1.6 + stack_h + 0.15), col, mats.structural
    )
    # Emissions sampling platform with handrail and ladder.
    pz = stack_base + 8.0
    bpy.ops.mesh.primitive_cylinder_add(radius=3.6, depth=0.08, location=(23.0, 0, pz), vertices=48)
    _place(bpy.context.active_object, col, mats.galvanised)
    points = [
        (23.0 + 3.6 * math.cos(t), 3.6 * math.sin(t), pz)
        for t in [i * math.pi / 12 for i in range(25)]
    ]
    guardrail("Stack platform", points, 1.1, col, mats, post_spacing=2.4)
    for s in (-0.25, 0.25):
        rail(
            f"Stack ladder stile {s}",
            (23.0 + 2.45, s, z0 + 7.2),
            (23.0 + 2.45, s, pz + 1.1),
            col,
            mats.handrail,
            0.03,
        )


def site_frame(mats):
    col = "Site"
    # Chain-link fence around the yard.
    corners = [(-42, -31), (50, -31), (50, 31), (-42, 31), (-42, -31)]
    for i in range(len(corners) - 1):
        a, b = Vector((*corners[i], 0)), Vector((*corners[i + 1], 0))
        count = int((b - a).length / 3)
        for k in range(count + 1):
            p = a.lerp(b, k / count)
            rail(f"Fence post {i}.{k}", p, p + Vector((0, 0, 2.4)), col, mats.galvanised, 0.04)
        rail(
            f"Fence top {i}",
            a + Vector((0, 0, 2.4)),
            b + Vector((0, 0, 2.4)),
            col,
            mats.galvanised,
            0.025,
        )
        mid = (a + b) / 2 + Vector((0, 0, 1.2))
        length = (b - a).length
        bpy.ops.mesh.primitive_plane_add(size=1, location=mid)
        panel = bpy.context.active_object
        panel.name = f"Fence mesh {i}"
        panel.scale = (length, 2.4, 1)
        panel.rotation_euler = (math.pi / 2, 0, math.atan2(b.y - a.y, b.x - a.x))
        mat = bpy.data.materials.get("Chain link") or _chain_link()
        _place(panel, col, mat)
    # Lighting masts.
    for i, (x, y) in enumerate(((-30, -22), (36, -22), (36, 22), (-30, 22))):
        cylinder(f"Light mast {i}", 0.12, 14, (x, y, 7), col, mats.galvanised, vertices=12)
        box(f"Floodlight {i}", (0.8, 0.5, 0.35), (x, y, 14.2), col, mats.dark, 0.02)


def _chain_link():
    mat, bsdf, tree = _principled("Chain link")
    mat.blend_method = "HASHED" if hasattr(mat, "blend_method") else None
    wave = tree.nodes.new("ShaderNodeTexBrick")
    wave.inputs["Scale"].default_value = 60
    wave.inputs["Mortar Size"].default_value = 0.08
    coords = tree.nodes.new("ShaderNodeTexCoord")
    tree.links.new(coords.outputs["UV"], wave.inputs["Vector"])
    invert = tree.nodes.new("ShaderNodeMath")
    invert.operation = "SUBTRACT"
    invert.inputs[0].default_value = 1.0
    tree.links.new(wave.outputs["Fac"], invert.inputs[1])
    bsdf.inputs["Base Color"].default_value = (0.55, 0.56, 0.56, 1)
    bsdf.inputs["Metallic"].default_value = 1.0
    bsdf.inputs["Roughness"].default_value = 0.5
    tree.links.new(wave.outputs["Fac"], bsdf.inputs["Alpha"])
    return mat


def transformer(mats):
    col = "Step-up transformer"
    x, y, z0 = -26.0, 15.0, 0.6
    box("Transformer tank", (4.2, 3.0, 3.6), (x, y, z0 + 1.8), col, mats.generator, 0.06)
    box("Transformer cover", (4.4, 3.2, 0.2), (x, y, z0 + 3.7), col, mats.enclosure_trim, 0.02)
    for side in (-1, 1):
        for k in range(9):
            box(
                f"Radiator fin {side} {k}",
                (0.06, 1.1, 2.6),
                (x - 1.8 + k * 0.45, y + side * 2.15, z0 + 1.7),
                col,
                mats.galvanised,
                0.0,
            )
        box(
            f"Radiator header {side}",
            (4.0, 0.15, 0.15),
            (x, y + side * 2.15, z0 + 3.05),
            col,
            mats.galvanised,
            0.0,
        )
    cylinder(
        "Conservator",
        0.45,
        2.6,
        (x - 0.6, y + 1.2, z0 + 4.6),
        col,
        mats.generator,
        rotation=(0, math.pi / 2, 0),
    )
    for k in range(3):
        cylinder(
            f"HV bushing {k}",
            0.14,
            1.8,
            (x + 0.9, y - 0.9 + k * 0.9, z0 + 4.7),
            col,
            mats.dark,
            vertices=16,
        )
        for r in range(6):
            cylinder(
                f"Bushing shed {k}.{r}",
                0.22,
                0.05,
                (x + 0.9, y - 0.9 + k * 0.9, z0 + 4.0 + r * 0.25),
                col,
                mats.dark,
                vertices=16,
            )
    box("Fire wall", (0.4, 9.0, 5.5), (x + 4.6, y, z0 + 2.75), col, mats.concrete, 0.03)
    # Isolated phase bus duct from the generator.
    rail("Bus duct", (-18.0, 2.6, 4.0), (x + 2.2, y - 1.5, 4.0), col, mats.enclosure_trim, 0.4)


def fuel_gas_skid(mats):
    col = "Fuel gas skid"
    x, y, z0 = 6.0, 14.0, 0.12
    box("Skid base", (8.0, 3.6, 0.3), (x, y, z0 + 0.15), col, mats.structural, 0.01)
    for k, (dx, h) in enumerate(((-2.6, 3.6), (-0.8, 3.0))):
        cylinder(
            f"Filter separator {k}",
            0.55,
            h,
            (x + dx, y, z0 + 0.3 + h / 2),
            col,
            mats.handrail,
            vertices=32,
        )
        cylinder(
            f"Separator head {k}",
            0.62,
            0.15,
            (x + dx, y, z0 + 0.3 + h),
            col,
            mats.structural,
            vertices=32,
        )
    box("Heater", (2.4, 1.6, 1.8), (x + 1.6, y, z0 + 1.2), col, mats.enclosure_trim, 0.04)
    box("Metering cabinet", (1.2, 1.0, 2.0), (x + 3.4, y + 1.0, z0 + 1.3), col, mats.door, 0.03)
    rail(
        "Gas header",
        (x - 3.6, y - 1.2, z0 + 1.2),
        (x + 3.6, y - 1.2, z0 + 1.2),
        col,
        mats.handrail,
        0.12,
    )
    # Pipe up and over to the combustion section on the pipe rack.
    rail(
        "Gas line riser",
        (x + 3.6, y - 1.2, z0 + 1.2),
        (x + 3.6, y - 1.2, 5.2),
        col,
        mats.handrail,
        0.12,
    )
    rail(
        "Gas line to package",
        (x + 3.6, y - 1.2, 5.2),
        (x + 3.6, 3.4, 5.2),
        col,
        mats.handrail,
        0.12,
    )
    for k in range(3):
        cylinder(
            f"Valve wheel {k}",
            0.25,
            0.04,
            (x - 2 + k * 2, y - 1.2, z0 + 1.65),
            col,
            mats.handrail,
            vertices=16,
        )


def pipe_rack(mats):
    col = "Pipe rack"
    y0, y1, z = 9.0, 11.0, 5.0
    for k in range(7):
        x = -14 + k * 5.5
        for y in (y0, y1):
            box(
                f"Rack column {k} {y}",
                (0.3, 0.3, z),
                (x, y, z / 2 + 0.12),
                col,
                mats.structural,
                0.0,
            )
        box(
            f"Rack beam {k}",
            (0.3, y1 - y0 + 0.6, 0.35),
            (x, (y0 + y1) / 2, z + 0.12),
            col,
            mats.structural,
            0.0,
        )
    for i, (y, r, mat) in enumerate(
        (
            (9.4, 0.16, mats.handrail),
            (9.9, 0.12, mats.galvanised),
            (10.4, 0.2, mats.structural),
            (10.8, 0.1, mats.galvanised),
        )
    ):
        rail(f"Rack pipe {i}", (-15, y, z + 0.5 + r), (19, y, z + 0.5 + r), col, mat, r)
    box("Cable tray", (34, 0.6, 0.12), (2, (y0 + y1) / 2, z + 1.4), col, mats.galvanised, 0.0)


def control_module(mats):
    col = "Control room and twin"
    x, y, z0 = -22.0, -16.0, 0.12
    box("PEECC module", (14.0, 4.8, 3.9), (x, y, z0 + 2.15), col, mats.door, 0.05)
    box("PEECC skid", (14.4, 5.2, 0.3), (x, y, z0 + 0.15), col, mats.structural, 0.01)
    box("PEECC roof", (14.4, 5.2, 0.15), (x, y, z0 + 4.2), col, mats.enclosure_trim, 0.02)
    for k in range(3):
        box(
            f"HVAC unit {k}",
            (1.6, 1.0, 1.4),
            (x - 4.5 + k * 4.5, y + 2.9, z0 + 2.4),
            col,
            mats.enclosure_trim,
            0.04,
        )
        cylinder(
            f"HVAC fan {k}",
            0.4,
            0.05,
            (x - 4.5 + k * 4.5, y + 3.42, z0 + 2.5),
            col,
            mats.dark,
            rotation=(math.pi / 2, 0, 0),
            vertices=24,
        )
    for k in range(2):
        box(
            f"PEECC door {k}",
            (1.0, 0.06, 2.2),
            (x - 5 + k * 10, y - 2.43, z0 + 1.4),
            col,
            mats.handrail,
            0.01,
        )
        stair(
            f"PEECC step {k}",
            (x - 5 + k * 10, y - 3.6, z0),
            (x - 5 + k * 10, y - 2.6, z0 + 0.4),
            1.0,
            col,
            mats,
        )
    cylinder("Antenna mast", 0.05, 3.0, (x + 6.0, y, z0 + 5.6), col, mats.galvanised, vertices=8)


def lube_oil_coolers(mats):
    col = "Lube oil coolers"
    for k in range(2):
        x = 2.0 + k * 5.2
        y = -12.0
        for dx in (-2.2, 2.2):
            for dy in (-1.4, 1.4):
                box(
                    f"Cooler leg {k} {dx} {dy}",
                    (0.15, 0.15, 2.6),
                    (x + dx, y + dy, 1.4),
                    col,
                    mats.structural,
                    0.0,
                )
        box(f"Cooler bundle {k}", (4.8, 3.2, 0.9), (x, y, 3.1), col, mats.galvanised, 0.02)
        for f in (-1.1, 1.1):
            cylinder(
                f"Cooler fan ring {k} {f}",
                1.25,
                0.5,
                (x + f, y, 3.8),
                col,
                mats.enclosure_trim,
                vertices=40,
            )
            cylinder(
                f"Cooler fan guard {k} {f}",
                1.2,
                0.03,
                (x + f, y, 4.06),
                col,
                mats.dark,
                vertices=40,
            )


def weather_mast(mats):
    col = "Weather mast"
    x, y = 40.0, -24.0
    box("Mast base", (1.2, 1.2, 0.4), (x, y, 0.2), col, mats.concrete, 0.02)
    cylinder("Mast", 0.09, 10.0, (x, y, 5.2), col, mats.galvanised, vertices=12)
    rail("Mast boom", (x - 1.0, y, 9.6), (x + 1.0, y, 9.6), col, mats.galvanised, 0.03)
    cylinder("Anemometer", 0.18, 0.35, (x + 1.0, y, 9.85), col, mats.door, vertices=16)
    box("Radiation shield", (0.3, 0.3, 0.45), (x - 0.9, y, 9.25), col, mats.door, 0.02)
    box("Logger box", (0.5, 0.25, 0.6), (x, y - 0.2, 1.6), col, mats.door, 0.02)


# ---------------------------------------------------------------- world, camera, render


def world_and_sun(hour: float = 16.5):
    scene = bpy.context.scene
    world = bpy.data.worlds.new("Desert sky")
    scene.world = world
    world.use_nodes = True
    tree = world.node_tree
    background = tree.nodes["Background"]
    sky = tree.nodes.new("ShaderNodeTexSky")
    # Sun elevation and azimuth for an inland North African site, late afternoon.
    elevation = math.radians(max(3.0, 60.0 * math.sin(math.pi * (hour - 6.0) / 12.0)))
    azimuth = math.radians(180.0 + (hour - 12.0) * 15.0)
    for attribute, value in (
        ("sun_elevation", elevation),
        ("sun_rotation", azimuth),
        ("altitude", 450.0),
        ("air_density", 1.2),
        ("dust_density", 3.0),
    ):
        if hasattr(sky, attribute):
            setattr(sky, attribute, value)
    tree.links.new(sky.outputs["Color"], background.inputs["Color"])
    background.inputs["Strength"].default_value = 0.35
    bpy.ops.object.light_add(type="SUN", location=(0, 0, 50))
    sun = bpy.context.active_object
    sun.name = "Sun"
    sun.data.energy = 4.2
    sun.data.angle = math.radians(0.6)
    sun.data.color = (1.0, 0.93, 0.82)
    sun.rotation_euler = (math.pi / 2 - elevation, 0, azimuth + math.pi / 2)
    return sun


def camera(location, target, lens=32.0):
    bpy.ops.object.camera_add(location=location)
    cam = bpy.context.active_object
    direction = Vector(target) - Vector(location)
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    cam.data.lens = lens
    cam.data.clip_end = 2000
    bpy.context.scene.camera = cam
    return cam


def build(hour: float) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mats = Materials()
    ground(mats)
    generator(mats)
    turbine_enclosure(mats)
    inlet_system(mats)
    exhaust_system(mats)
    transformer(mats)
    fuel_gas_skid(mats)
    pipe_rack(mats)
    control_module(mats)
    lube_oil_coolers(mats)
    weather_mast(mats)
    site_frame(mats)
    world_and_sun(hour)
    camera((-46.0, -58.0, 26.0), (4.0, 0.0, 8.0), 30.0)


def render(path: Path, samples: int, width: int, height: int) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = EXPOSURE
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render", type=Path, help="write a Cycles still here")
    parser.add_argument("--samples", type=int, default=64)
    parser.add_argument("--size", default="1600x900")
    parser.add_argument("--hour", type=float, default=16.5, help="solar time of day for the sun")
    parser.add_argument("--save", action="store_true", help="save models/worksite.blend")
    args = parser.parse_args(argv)
    build(args.hour)
    if args.save:
        bpy.ops.wm.save_as_mainfile(filepath=str(BLEND_PATH))
    if args.render:
        width, height = (int(v) for v in args.size.split("x"))
        render(args.render.resolve(), args.samples, width, height)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:])
