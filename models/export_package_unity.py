"""Build the gas turbine package as an enclosure you can walk into, and export it for Unity.

The worksite model (``build_worksite.turbine_enclosure``) has the package as a closed box. This builds the same
enclosure, on the same footprint, hollow: walls with three access doors, a roof that Unity can hide while the
operator is inside, and the inside of the turbine compartment around the machine (``gas_turbine_internals.glb``):
chequer plate floor, grating walkways down both sides and across the cold end, a handrail between the walkways and
the machine, wall-mounted lights, and the compressor wash local panel on the cold-end platform.

Generic, publicly-informed layout for a heavy-duty package. Not a site or OEM drawing.

The GLB has one node per part Unity drives, all in worksite coordinates:

* ``gt_shell``       outer walls with the door openings, stiffeners, louvres, CO2 rack, lube oil module, roof stair (baked)
* ``gt_roof``        roof, roof fans, roof walkway and its handrail, and the ceiling (baked)
* ``gt_interior``    floor, wall lining, walkways, handrails, light fittings, wash panel (baked)
* ``gt_door_0..2``   door leaves, origin on the hinge line at floor level (baked)
* ``gt_light_*``     empties where Unity puts the compartment lights
* ``gt_wash_panel``  empty in front of the wash local panel, where the operator's hands go for a wash

    python models/export_package_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/gas_turbine_package.glb
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_worksite as ws  # noqa: E402
import export_worksite_unity as ex  # noqa: E402

# Same placement and size as build_worksite.turbine_enclosure.
CX = 5.0
LENGTH, WIDTH, HEIGHT = 21.0, 6.4, 6.6
FLOOR = ws.PAD_Z + 0.06
TOP = FLOOR + HEIGHT
WALL = 0.12
HX, HY = LENGTH / 2, WIDTH / 2
IX, IY = HX - WALL, HY - WALL  # inside faces of the walls
DOOR_W, DOOR_H = 1.2, 2.2
# The four door positions along each long side of the closed model; three of them open: two on the -y side (the
# walkway the cutaway faces, toward the control room) and one at the hot end of the +y side. The others stay shut.
DOOR_XS = (CX - 7.0, CX - 2.0, CX + 3.0, CX + 7.5)
DOORS = ((-1, CX - 7.0), (-1, CX + 7.5), (1, CX + 7.5))
# Machine clearances (gas_turbine_internals.glb): the combustor cans reach 2.19 m either side of the shaft, the
# inlet bellmouth starts at x = -1.73.
RAIL_Y = 2.27
PLATFORM_X = -2.3
LIGHT_XS = (-3.5, 1.5, 6.5, 11.5)
LIGHT_Z = FLOOR + 4.3

SHELL, ROOF, INTERIOR = "GT shell", "GT roof", "GT interior"


def slab(name, x0, x1, y0, y1, z0, z1, col, mat, bevel=0.0):
    """An axis-aligned box from absolute extents."""
    return ws.box(name, (x1 - x0, y1 - y0, z1 - z0), ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), col, mat, bevel)


def openings(side: int) -> list[float]:
    return [x for s, x in DOORS if s == side]


def wall_with_doors(prefix, side, y_out, y_in, z0, z1, col, mat, x_from, x_to, bevel=0.0):
    """A long wall between y_out and y_in with the side's door openings cut out."""
    edges = [x_from]
    for x in openings(side):
        edges += [x - DOOR_W / 2, x + DOOR_W / 2]
    edges.append(x_to)
    y0, y1 = sorted((y_out, y_in))
    for i in range(0, len(edges), 2):
        slab(f"{prefix} {side} {i}", edges[i], edges[i + 1], y0, y1, z0, z1, col, mat, bevel)
    for k, x in enumerate(openings(side)):
        slab(f"{prefix} {side} lintel {k}", x - DOOR_W / 2, x + DOOR_W / 2, y0, y1, z0 + DOOR_H, z1, col, mat)


class Inside:
    def __init__(self) -> None:
        self.lining = ws.painted("Acoustic lining panels", (0.8, 0.81, 0.79), 0.65, 0.05)
        self.floor = ws.painted("Chequer plate floor", (0.36, 0.37, 0.38), 0.45, 0.12)
        self.panel = ws.painted("Local panel RAL 7035", (0.78, 0.79, 0.77), 0.45, 0.04)
        self.lamp = ws.painted("Lamp diffuser", (0.98, 0.97, 0.92), 0.25, 0.0)
        self.green = ws.painted("Indicator green", (0.1, 0.75, 0.3), 0.3, 0.0)
        self.amber = ws.painted("Indicator amber", (0.95, 0.6, 0.1), 0.3, 0.0)
        self.red = ws.painted("Emergency red", (0.78, 0.06, 0.05), 0.35, 0.0)
        self.pipe = ws.painted("Wash water pipe", (0.2, 0.45, 0.7), 0.4, 0.1)


# ---------------------------------------------------------------- shell


def shell(m: ws.Materials) -> None:
    for side in (-1, 1):
        y_out = side * HY
        wall_with_doors("Wall", side, y_out, side * IY, FLOOR, TOP, SHELL, m.enclosure, CX - HX, CX + HX, 0.02)
        # Stiffeners and base rail, as on the closed model, clear of the door openings.
        y = side * (HY + 0.04)
        for k in range(15):
            x = CX - HX + 0.7 + k * (LENGTH - 1.4) / 14
            if any(abs(x - d) < DOOR_W / 2 + 0.15 for d in openings(side)):
                continue
            slab(f"Stiffener {side} {k}", x - 0.06, x + 0.06, y - 0.04, y + 0.04, FLOOR + 0.2, TOP - 0.2, SHELL, m.enclosure_trim)
        slab(f"Base rail {side}", CX - HX, CX + HX, side * HY + (0 if side > 0 else -0.2), side * HY + (0.2 if side > 0 else 0),
             FLOOR - 0.18, FLOOR + 0.17, SHELL, m.structural, 0.01)
        for k, x in enumerate(DOOR_XS):
            if x in openings(side):
                # Frame, sign and lamp round a working door; the leaf is its own node.
                for s in (-1, 1):
                    fx = x + s * (DOOR_W / 2 + 0.04)
                    slab(f"Door frame {side} {k} {s}", fx - 0.05, fx + 0.05, *sorted((y_out - side * 0.02, y_out + side * 0.05)),
                         FLOOR, FLOOR + DOOR_H + 0.06, SHELL, m.enclosure_trim)
                slab(f"Door frame {side} {k} top", x - DOOR_W / 2 - 0.09, x + DOOR_W / 2 + 0.09, *sorted((y_out - side * 0.02, y_out + side * 0.05)),
                     FLOOR + DOOR_H, FLOOR + DOOR_H + 0.1, SHELL, m.enclosure_trim)
                ws.box(f"Door lamp {side} {k}", (0.25, 0.12, 0.12), (x, y_out + side * 0.08, FLOOR + DOOR_H + 0.35), SHELL, m.dark, 0.01)
                slab(f"Door threshold {side} {k}", x - DOOR_W / 2, x + DOOR_W / 2, *sorted((y_out + side * 0.3, side * IY)),
                     FLOOR - 0.06, FLOOR + 0.02, SHELL, m.galvanised)
            else:
                # Shut doors stay as on the closed model.
                slab(f"Door {side} {k}", x - 0.6, x + 0.6, *sorted((y_out, y_out + side * 0.06)), FLOOR, FLOOR + DOOR_H, SHELL, m.door, 0.01)
                slab(f"Door window {side} {k}", x - 0.15, x + 0.15, *sorted((y_out, y_out + side * 0.07)), FLOOR + 1.65, FLOOR + 1.95, SHELL, m.dark)
        for k in range(6):
            ws.box(f"Louvre {side} {k}", (2.6, 0.12, 0.08), (CX + 4.0, y + side * 0.05, FLOOR + 4.2 + k * 0.28), SHELL, m.dark, 0.0,
                   (math.radians(25 * side), 0, 0))
    # End walls, solid.
    for s in (-1, 1):
        x0, x1 = sorted((CX + s * HX, CX + s * IX))
        slab(f"End wall {s}", x0, x1, -HY, HY, FLOOR, TOP, SHELL, m.enclosure, 0.02)
    # Outside fittings, as on the closed model; the CO2 rack moves 2 m toward the cold end, clear of the door.
    for k in range(5):
        ws.cylinder(f"CO2 cylinder {k}", 0.13, 1.6, (CX - 10 + k * 0.35, -5.2, FLOOR + 0.8), SHELL, m.handrail, vertices=16)
    ws.box("Lube oil module", (5.0, 3.0, 3.0), (CX - 5, 5.6, FLOOR + 1.5), SHELL, m.enclosure_trim, 0.04)
    ws.stair("Roof stair", (CX + 12.5, -5.2, FLOOR), (CX + 9.0, -3.6, TOP + 0.3), 0.9, SHELL, m)


def roof(m: ws.Materials) -> None:
    ws.box("Roof", (LENGTH + 0.4, WIDTH + 0.4, 0.3), (CX, 0, TOP + 0.15), ROOF, m.enclosure_trim, 0.03)
    slab("Ceiling", CX - IX, CX + IX, -IY, IY, TOP - 0.03, TOP, ROOF, m.enclosure)
    for i, x in enumerate((CX - 4, CX + 1, CX + 6)):
        ws.cylinder(f"Roof fan housing {i}", 0.9, 1.3, (x, 1.5, TOP + 0.95), ROOF, m.enclosure_trim)
        ws.cylinder(f"Roof fan guard {i}", 0.95, 0.06, (x, 1.5, TOP + 1.63), ROOF, m.dark)
    top = TOP + 0.3
    ws.grating("Roof walkway", (LENGTH - 2, 1.2, 0), (CX, -2.4, top + 0.03), ROOF, m)
    ws.guardrail("Roof", [(CX - HX + 1, -3.05, top), (CX + HX - 1, -3.05, top)], 1.1, ROOF, m)
    # Fire detectors on the ceiling.
    for k, x in enumerate(LIGHT_XS):
        ws.cylinder(f"Heat detector {k}", 0.07, 0.06, (x + 1.2, 0.0, TOP - 0.06), ROOF, m.handrail, vertices=16)


# ---------------------------------------------------------------- inside


def lining(n: Inside) -> None:
    slab("Floor", CX - IX, CX + IX, -IY, IY, FLOOR, FLOOR + 0.02, INTERIOR, n.floor)
    for side in (-1, 1):
        inner = side * (IY - 0.03)
        wall_with_doors("Lining", side, side * IY, inner, FLOOR, TOP - 0.03, INTERIOR, n.lining, CX - IX, CX + IX)
    for s in (-1, 1):
        x0, x1 = sorted((CX + s * IX, CX + s * (IX - 0.03)))
        slab(f"Lining end {s}", x0, x1, -IY + 0.03, IY - 0.03, FLOOR, TOP - 0.03, INTERIOR, n.lining)


def walkways(m: ws.Materials, n: Inside) -> None:
    z = FLOOR + 0.045
    walk_x0, walk_x1 = CX - IX + 0.05, CX + IX - 0.05
    for side in (-1, 1):
        y0, y1 = sorted((side * (RAIL_Y + 0.05), side * (IY - 0.05)))
        ws.grating(f"Side walkway {side}", (walk_x1 - walk_x0, y1 - y0, 0), ((walk_x0 + walk_x1) / 2, (y0 + y1) / 2, z), INTERIOR, m)
    ws.grating("Cold end platform", (PLATFORM_X - 0.05 - walk_x0, 2 * RAIL_Y + 0.1, 0),
               ((walk_x0 + PLATFORM_X - 0.05) / 2, 0.0, z), INTERIOR, m)
    # Handrail between the walkways and the machine: down the -y side, across the cold end, back up the +y side.
    rail_end = CX + IX - 0.8
    ws.guardrail("Machine", [(rail_end, -RAIL_Y, FLOOR + 0.07), (PLATFORM_X, -RAIL_Y, FLOOR + 0.07),
                             (PLATFORM_X, RAIL_Y, FLOOR + 0.07), (rail_end, RAIL_Y, FLOOR + 0.07)], 1.1, INTERIOR, m, 1.5)
    for side in (-1, 1):
        slab(f"Toe board {side}", PLATFORM_X, rail_end, *sorted((side * (RAIL_Y - 0.01), side * (RAIL_Y + 0.01))),
             FLOOR + 0.07, FLOOR + 0.22, INTERIOR, m.handrail)
    slab("Toe board end", PLATFORM_X - 0.01, PLATFORM_X + 0.01, -RAIL_Y, RAIL_Y, FLOOR + 0.07, FLOOR + 0.22, INTERIOR, m.handrail)
    # Walkway edge markings.
    for side in (-1, 1):
        y = side * (IY - 0.12)
        slab(f"Walkway line {side}", walk_x0, walk_x1, y - 0.03, y + 0.03, z + 0.025, z + 0.03, INTERIOR, m.handrail)


def fittings(m: ws.Materials, n: Inside) -> None:
    # Bulkhead lights on both long walls.
    for side in (-1, 1):
        y = side * (IY - 0.03)
        for k, x in enumerate(LIGHT_XS):
            slab(f"Light body {side} {k}", x - 0.35, x + 0.35, *sorted((y, y - side * 0.12)), LIGHT_Z - 0.09, LIGHT_Z + 0.09, INTERIOR, m.dark, 0.01)
            slab(f"Light lens {side} {k}", x - 0.3, x + 0.3, *sorted((y - side * 0.12, y - side * 0.14)), LIGHT_Z - 0.06, LIGHT_Z + 0.06, INTERIOR, n.lamp)
        # Gas and flame detectors, high on the walls.
        for k, x in enumerate((CX - 6.0, CX + 2.0, CX + 8.5)):
            slab(f"Gas detector {side} {k}", x - 0.1, x + 0.1, *sorted((y, y - side * 0.1)), FLOOR + 5.4, FLOOR + 5.7, INTERIOR, m.handrail)
        # Cable tray along the wall under the lights.
        slab(f"Cable tray {side}", CX - IX + 0.2, CX + IX - 0.2, *sorted((y, y - side * 0.3)), FLOOR + 3.4, FLOOR + 3.46, INTERIOR, m.galvanised)
    # Emergency stop buttons by the doors.
    for side, x in DOORS:
        y = side * (IY - 0.03)
        slab(f"E-stop box {side} {x}", x + DOOR_W / 2 + 0.3, x + DOOR_W / 2 + 0.5, *sorted((y, y - side * 0.08)), FLOOR + 1.3, FLOOR + 1.5, INTERIOR, n.amber)
        ws.cylinder(f"E-stop {side} {x}", 0.04, 0.04, (x + DOOR_W / 2 + 0.4, y - side * 0.1, FLOOR + 1.4), INTERIOR, n.red,
                    rotation=(math.pi / 2, 0, 0), vertices=16)


def wash_panel(m: ws.Materials, n: Inside) -> None:
    """Compressor wash local panel on the cold-end platform, against the end wall, with its supply line to the inlet."""
    x_wall = CX - IX + 0.03
    y0, y1 = -2.2, -1.2
    slab("Wash panel", x_wall, x_wall + 0.4, y0, y1, FLOOR + 0.05, FLOOR + 1.85, INTERIOR, n.panel, 0.01)
    slab("Wash panel plinth", x_wall, x_wall + 0.42, y0 - 0.02, y1 + 0.02, FLOOR + 0.02, FLOOR + 0.12, INTERIOR, m.dark)
    slab("Wash panel window", x_wall + 0.4, x_wall + 0.41, y0 + 0.15, y1 - 0.15, FLOOR + 1.3, FLOOR + 1.65, INTERIOR, m.dark)
    for k, mat in enumerate((n.green, n.amber, n.red)):
        ws.cylinder(f"Wash lamp {k}", 0.025, 0.03, (x_wall + 0.415, y0 + 0.3 + k * 0.2, FLOOR + 1.15), INTERIOR, mat,
                    rotation=(0, math.pi / 2, 0), vertices=16)
    slab("Wash panel label", x_wall + 0.4, x_wall + 0.405, y0 + 0.2, y1 - 0.2, FLOOR + 1.72, FLOOR + 1.8, INTERIOR, m.handrail)
    # Supply line: up from the panel, along the ceiling, down to a ring manifold round the bellmouth.
    top = FLOOR + 5.6
    px, py = x_wall + 0.2, (y0 + y1) / 2
    ws.rail("Wash line riser", (px, py, FLOOR + 1.85), (px, py, top), INTERIOR, n.pipe, 0.035)
    ws.rail("Wash line run", (px, py, top), (-1.9, py, top), INTERIOR, n.pipe, 0.035)
    # The ring sits just ahead of the bellmouth (x = -1.73), round the shaft line (z = 3.36), radius 1.35 m.
    ring_x, ring_z, ring_r = -1.9, 3.36, 1.35
    joint_y, joint_z = -0.95, ring_z + math.sqrt(ring_r**2 - 0.95**2)
    ws.rail("Wash line drop", (ring_x, py, top), (ring_x, py, joint_z), INTERIOR, n.pipe, 0.035)
    ws.rail("Wash line to ring", (ring_x, py, joint_z), (ring_x, joint_y, joint_z), INTERIOR, n.pipe, 0.035)
    bpy.ops.mesh.primitive_torus_add(major_radius=ring_r, minor_radius=0.03, major_segments=48, minor_segments=8,
                                     location=(ring_x, 0.0, ring_z), rotation=(0, math.pi / 2, 0))
    ring = bpy.context.active_object
    ring.name = "Wash ring manifold"
    ws._place(ring, INTERIOR, n.pipe)
    for k in range(8):
        angle = k * math.pi / 4
        ws.cylinder(f"Wash nozzle {k}", 0.025, 0.12, (ring_x + 0.07, ring_r * math.cos(angle), ring_z + ring_r * math.sin(angle)),
                    INTERIOR, m.galvanised, rotation=(0, math.pi / 2, 0), vertices=8)


# ---------------------------------------------------------------- doors and markers


def doors(m: ws.Materials) -> None:
    for k, (side, x) in enumerate(DOORS):
        y_out = side * HY
        col = f"GT door {k}"
        face = sorted((y_out + side * 0.01, y_out + side * 0.06))
        slab(f"Door leaf {k}", x - DOOR_W / 2 + 0.03, x + DOOR_W / 2 - 0.03, *face, FLOOR + 0.03, FLOOR + DOOR_H - 0.03, col, m.door, 0.008)
        slab(f"Door window {k}", x - 0.15, x + 0.15, *sorted((y_out + side * 0.005, y_out + side * 0.065)), FLOOR + 1.65, FLOOR + 1.95, col, m.dark)
        slab(f"Door handle {k}", x + DOOR_W / 2 - 0.22, x + DOOR_W / 2 - 0.13, *sorted((y_out + side * 0.06, y_out + side * 0.11)),
             FLOOR + 1.0, FLOOR + 1.04, col, m.galvanised)
        slab(f"Door sign {k}", x - 0.22, x + 0.22, *sorted((y_out + side * 0.06, y_out + side * 0.065)), FLOOR + 1.25, FLOOR + 1.5, col, m.handrail)
        leaf = ex.join(list(ws.collection(col).objects), f"gt_door_{k}")
        bpy.context.scene.cursor.location = (x - DOOR_W / 2 + 0.03, y_out + side * 0.035, FLOOR)
        ex._select_only([leaf])
        bpy.ops.object.origin_set(type="ORIGIN_CURSOR")


def empty(name: str, location):
    obj = bpy.data.objects.new(name, None)
    obj.location = location
    ws.collection("GT markers").objects.link(obj)
    return obj


def markers() -> None:
    k = 0
    for side in (-1, 1):
        for x in LIGHT_XS:
            empty(f"gt_light_{k}", (x, side * (IY - 0.5), LIGHT_Z - 0.2))
            k += 1
    empty("gt_wash_panel", (CX - IX + 0.45, -1.7, FLOOR + 1.2))


# ---------------------------------------------------------------- build and export


def build() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ws.COLLECTIONS.clear()
    m = ws.Materials()
    n = Inside()
    shell(m)
    roof(m)
    lining(n)
    walkways(m, n)
    fittings(m, n)
    wash_panel(m, n)
    doors(m)
    markers()


BAKED = {SHELL: ("gt_shell", 2048), ROOF: ("gt_roof", 1024), INTERIOR: ("gt_interior", 2048)}


def export(out: Path, samples: int, scale: float) -> None:
    build()
    out.parent.mkdir(parents=True, exist_ok=True)
    tex_dir = out.parent / "baked"
    tex_dir.mkdir(exist_ok=True)
    baked = [(ex.join(list(ws.collection(col).objects), name), max(256, int(size * scale))) for col, (name, size) in BAKED.items()]
    baked += [(bpy.data.objects[f"gt_door_{k}"], max(256, int(512 * scale))) for k in range(len(DOORS))]
    for obj, size in baked:
        ex.unwrap(obj, 0.004)
        base_image, mr_image = ex.bake(obj, size, samples, tex_dir)
        ex.baked_material(obj, base_image, mr_image)
        print(f"baked {obj.name} at {size}px", flush=True)
    keep = [obj for obj, _ in baked] + list(ws.collection("GT markers").objects)
    ex._select_only(keep)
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
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--scale", type=float, default=1.0, help="texture size multiplier (0.25 for a quick test)")
    parser.add_argument("--blend", type=Path, help="also save the built scene (before baking) as a .blend")
    args = parser.parse_args(argv)
    if args.blend:
        build()
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))
    export(args.out.resolve(), args.samples, args.scale)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:])
