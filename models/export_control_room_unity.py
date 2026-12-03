"""Build the control room (PEECC module) as a building you can walk into, and export it for Unity.

The worksite model (``build_worksite.control_module``) has the module as a closed box. This builds the same
module, on the same footprint, hollow: walls with two door openings and an end window, a roof that Unity can hide
while the operator is inside, and the inside of a small packaged control building. One end is the control room
(operator desk facing a three-screen video wall, a hard-wired unit control console), the other an electrical room
(unit control cabinets, motor control centre, battery rack) behind a partition.

Generic, publicly-informed layout for a packaged electrical and electronic control compartment. Not a site or
OEM drawing.

The GLB has one node per part Unity drives, all in worksite coordinates:

* ``cr_shell``     outer walls with openings, skid, steps, HVAC units, antenna (baked)
* ``cr_roof``      roof slab and the suspended ceiling with its light panels (baked)
* ``cr_interior``  floor, wall lining, furniture, cabinets (baked)
* ``cr_desk``      the operator desk and chairs, where the operator stands to control the unit (baked)
* ``cr_door_0/1``  door leaves, origin on the hinge line at floor level (baked)
* ``cr_glass``     window glass (plain material; Unity makes it see-through)
* ``cr_screen_*``  blank screen faces, UV 0..1 upright, origin at the centre (Unity draws live pages on them)
* ``cr_light_*``   empties where Unity puts the ceiling lights
* ``cr_stand``     empty where the operator stands at the desk, facing the screens

    python models/export_control_room_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/control_room.glb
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

# Same placement as build_worksite.control_module.
X0, Y0, Z0 = -22.0, -16.0, 0.12
LENGTH, WIDTH = 14.0, 4.8  # outside
WALL = 0.12
FLOOR = Z0 + 0.3  # top of the skid
TOP = Z0 + 4.1  # top of the walls
CEILING = FLOOR + 3.05
DOOR_W, DOOR_H = 1.1, 2.3  # opening
DOORS = (-5.0, 5.0)  # door centres along x, relative, in the -y wall (away from the plant)
PARTITION = -2.0  # x of the wall between the electrical room (west) and the control room (east)

SHELL, ROOF, INTERIOR, DESK, GLASS = "CR shell", "CR roof", "CR interior", "CR desk", "CR glass"


def at(x: float, y: float, z: float) -> tuple[float, float, float]:
    return (X0 + x, Y0 + y, z)


def slab(name, x0, x1, y0, y1, z0, z1, col, mat, bevel=0.0):
    """An axis-aligned box from relative extents."""
    return ws.box(name, (x1 - x0, y1 - y0, z1 - z0), at((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), col, mat, bevel)


class Inside:
    def __init__(self) -> None:
        self.wall = ws.painted("Interior wall panels", (0.84, 0.85, 0.82), 0.6, 0.04)
        self.floor = ws.painted("Raised access floor", (0.42, 0.44, 0.46), 0.5, 0.06)
        self.ceiling = ws.painted("Ceiling tiles", (0.9, 0.9, 0.88), 0.8, 0.0)
        self.light = ws.painted("Light panel diffuser", (0.98, 0.98, 0.96), 0.3, 0.0)
        self.desk = ws.painted("Desk laminate", (0.24, 0.25, 0.27), 0.45, 0.02)
        self.desk_edge = ws.painted("Desk edge", (0.55, 0.57, 0.6), 0.4, 0.0)
        self.chair = ws.painted("Chair fabric", (0.09, 0.11, 0.14), 0.85, 0.0)
        self.cabinet = ws.painted("Cabinet RAL 7035", (0.78, 0.79, 0.77), 0.45, 0.04)
        self.bezel = ws.painted("Monitor bezel", (0.05, 0.05, 0.06), 0.35, 0.0)
        self.screen = ws.painted("Screen blank", (0.02, 0.03, 0.04), 0.2, 0.0)
        self.green = ws.painted("Indicator green", (0.1, 0.75, 0.3), 0.3, 0.0)
        self.amber = ws.painted("Indicator amber", (0.95, 0.6, 0.1), 0.3, 0.0)
        self.red = ws.painted("Emergency red", (0.78, 0.06, 0.05), 0.35, 0.0)
        self.battery = ws.painted("Battery cases", (0.12, 0.13, 0.15), 0.5, 0.02)
        self.glass = ws.painted("Window glass", (0.55, 0.65, 0.7), 0.05, 0.0)


# ---------------------------------------------------------------- shell


def shell(m: ws.Materials) -> None:
    hx, hy = LENGTH / 2, WIDTH / 2
    paint = m.door
    slab("Skid", -hx - 0.2, hx + 0.2, -hy - 0.2, hy + 0.2, Z0, FLOOR, SHELL, m.structural, 0.01)

    # +y wall (plant side, HVAC units outside) and the west end: solid.
    slab("Wall north", -hx, hx, hy - WALL, hy, FLOOR, TOP, SHELL, paint, 0.02)
    slab("Wall west", -hx, -hx + WALL, -hy, hy, FLOOR, TOP, SHELL, paint, 0.02)

    # East end: a window looking toward the plant.
    wy0, wy1, sill, head = -1.5, 1.5, FLOOR + 1.0, FLOOR + 2.2
    slab("Wall east a", hx - WALL, hx, -hy, wy0, FLOOR, TOP, SHELL, paint, 0.02)
    slab("Wall east b", hx - WALL, hx, wy1, hy, FLOOR, TOP, SHELL, paint, 0.02)
    slab("Wall east sill", hx - WALL, hx, wy0, wy1, FLOOR, sill, SHELL, paint, 0.02)
    slab("Wall east head", hx - WALL, hx, wy0, wy1, head, TOP, SHELL, paint, 0.02)
    slab("Window frame sill", hx - 0.16, hx + 0.04, wy0, wy1, sill - 0.04, sill, SHELL, m.enclosure_trim)
    slab("Window frame head", hx - 0.16, hx + 0.04, wy0, wy1, head, head + 0.04, SHELL, m.enclosure_trim)
    slab("Window mullion", hx - 0.14, hx + 0.02, -0.03, 0.03, sill, head, SHELL, m.enclosure_trim)
    slab("Window glass", hx - 0.07, hx - 0.05, wy0, wy1, sill, head, GLASS, None)

    # -y wall with two door openings.
    edges = [-hx]
    for c in DOORS:
        edges += [c - DOOR_W / 2, c + DOOR_W / 2]
    edges.append(hx)
    for i in range(0, len(edges), 2):
        slab(f"Wall south {i}", edges[i], edges[i + 1], -hy, -hy + WALL, FLOOR, TOP, SHELL, paint, 0.02)
    for k, c in enumerate(DOORS):
        slab(f"Door lintel {k}", c - DOOR_W / 2, c + DOOR_W / 2, -hy, -hy + WALL, FLOOR + DOOR_H, TOP, SHELL, paint)
        for s in (-1, 1):
            x = c + s * (DOOR_W / 2 + 0.03)
            slab(f"Door frame {k} {s}", x - 0.04, x + 0.04, -hy - 0.03, -hy + WALL + 0.01, FLOOR, FLOOR + DOOR_H + 0.05, SHELL, m.enclosure_trim)
        slab(f"Door frame {k} top", c - DOOR_W / 2 - 0.07, c + DOOR_W / 2 + 0.07, -hy - 0.03, -hy + WALL + 0.01, FLOOR + DOOR_H, FLOOR + DOOR_H + 0.08, SHELL, m.enclosure_trim)
        slab(f"Door canopy {k}", c - 0.9, c + 0.9, -hy - 0.9, -hy, FLOOR + DOOR_H + 0.35, FLOOR + DOOR_H + 0.42, SHELL, m.enclosure_trim, 0.01)
        # Two solid steps up to a landing at floor level (0.1 m risers, easy for the walking operator).
        for j, (front, top) in enumerate(((-hy - 0.95, Z0 + 0.1), (-hy - 0.6, Z0 + 0.2))):
            slab(f"Door step {k}.{j}", c - 0.65, c + 0.65, front, -hy - 0.25, Z0, top, SHELL, m.galvanised, 0.005)
        slab(f"Door landing {k}", c - 0.65, c + 0.65, -hy - 0.25, -hy, Z0, FLOOR, SHELL, m.galvanised, 0.005)
        ws.box(f"Door lamp {k}", (0.25, 0.12, 0.12), at(c, -hy - 0.08, FLOOR + DOOR_H + 0.25), SHELL, m.dark, 0.01)

    # Outside fittings, as on the closed model.
    for k in range(3):
        ws.box(f"HVAC unit {k}", (1.6, 1.0, 1.4), at(-4.5 + k * 4.5, 2.9, Z0 + 2.4), SHELL, m.enclosure_trim, 0.04)
        ws.cylinder(f"HVAC fan {k}", 0.4, 0.05, at(-4.5 + k * 4.5, 3.42, Z0 + 2.5), SHELL, m.dark, rotation=(math.pi / 2, 0, 0), vertices=24)
    ws.cylinder("Antenna mast", 0.05, 3.0, at(6.0, 0.0, Z0 + 5.6), SHELL, m.galvanised, vertices=8)
    slab("Cable entry", -6.4, -5.4, hy, hy + 0.35, FLOOR, FLOOR + 0.6, SHELL, m.galvanised)


def roof(m: ws.Materials, n: Inside) -> None:
    hx, hy = LENGTH / 2, WIDTH / 2
    slab("Roof", -hx - 0.2, hx + 0.2, -hy - 0.2, hy + 0.2, TOP, TOP + 0.15, ROOF, m.enclosure_trim, 0.02)
    slab("Roof parapet n", -hx - 0.2, hx + 0.2, hy + 0.1, hy + 0.2, TOP + 0.15, TOP + 0.35, ROOF, m.enclosure_trim)
    slab("Roof parapet s", -hx - 0.2, hx + 0.2, -hy - 0.2, -hy - 0.1, TOP + 0.15, TOP + 0.35, ROOF, m.enclosure_trim)
    slab("Ceiling", -hx + WALL, hx - WALL, -hy + WALL, hy - WALL, CEILING, CEILING + 0.04, ROOF, n.ceiling)
    for k, (x, y) in enumerate(LIGHTS):
        slab(f"Light panel {k}", x - 0.6, x + 0.6, y - 0.3, y + 0.3, CEILING - 0.03, CEILING, ROOF, n.light)


LIGHTS = [(-4.6, 0.0), (0.8, 0.6), (3.6, 0.6), (5.6, -1.2)]


# ---------------------------------------------------------------- inside


def lining(n: Inside) -> None:
    hx, hy = LENGTH / 2, WIDTH / 2
    ix, iy = hx - WALL, hy - WALL
    slab("Floor", -ix, ix, -iy, iy, FLOOR, FLOOR + 0.02, INTERIOR, n.floor)
    # Thin panels on the inside faces, with the same openings as the shell.
    slab("Lining north", -ix, ix, iy - 0.02, iy, FLOOR, CEILING, INTERIOR, n.wall)
    slab("Lining west", -ix, -ix + 0.02, -iy, iy, FLOOR, CEILING, INTERIOR, n.wall)
    wy0, wy1, sill, head = -1.5, 1.5, FLOOR + 1.0, FLOOR + 2.2
    slab("Lining east a", ix - 0.02, ix, -iy, wy0, FLOOR, CEILING, INTERIOR, n.wall)
    slab("Lining east b", ix - 0.02, ix, wy1, iy, FLOOR, CEILING, INTERIOR, n.wall)
    slab("Lining east sill", ix - 0.02, ix, wy0, wy1, FLOOR, sill, INTERIOR, n.wall)
    slab("Lining east head", ix - 0.02, ix, wy0, wy1, head, CEILING, INTERIOR, n.wall)
    slab("Window board", ix - 0.2, ix, wy0, wy1, sill - 0.03, sill, INTERIOR, n.desk_edge)
    edges = [-ix]
    for c in DOORS:
        edges += [c - DOOR_W / 2, c + DOOR_W / 2]
    edges.append(ix)
    for i in range(0, len(edges), 2):
        slab(f"Lining south {i}", edges[i], edges[i + 1], -iy, -iy + 0.02, FLOOR, CEILING, INTERIOR, n.wall)
    for k, c in enumerate(DOORS):
        slab(f"Lining lintel {k}", c - DOOR_W / 2, c + DOOR_W / 2, -iy, -iy + 0.02, FLOOR + DOOR_H, CEILING, INTERIOR, n.wall)
    slab("Skirting", -ix, ix, iy - 0.04, iy - 0.02, FLOOR, FLOOR + 0.1, INTERIOR, n.desk)

    # Partition between the electrical room and the control room, with a doorway near the -y wall.
    gap0, gap1 = -iy + 0.5, -iy + 1.5
    slab("Partition a", PARTITION - 0.06, PARTITION + 0.06, gap1, iy, FLOOR, CEILING, INTERIOR, n.wall)
    slab("Partition b", PARTITION - 0.06, PARTITION + 0.06, -iy, gap0, FLOOR, CEILING, INTERIOR, n.wall)
    slab("Partition head", PARTITION - 0.06, PARTITION + 0.06, gap0, gap1, FLOOR + DOOR_H, CEILING, INTERIOR, n.wall)


def electrical_room(m: ws.Materials, n: Inside) -> None:
    hx, hy = LENGTH / 2, WIDTH / 2
    ix, iy = hx - WALL, hy - WALL
    # Unit control cabinets along the north wall, with indicator lights and door handles.
    x = -ix + 0.15
    for k in range(5):
        slab(f"Control cabinet {k}", x, x + 0.8, iy - 0.62, iy - 0.02, FLOOR, FLOOR + 2.2, INTERIOR, n.cabinet, 0.005)
        slab(f"Cabinet plinth {k}", x, x + 0.8, iy - 0.6, iy - 0.04, FLOOR, FLOOR + 0.1, INTERIOR, n.desk)
        slab(f"Cabinet seam {k}", x + 0.395, x + 0.405, iy - 0.63, iy - 0.6, FLOOR + 0.12, FLOOR + 2.15, INTERIOR, n.desk)
        for j, mat in enumerate((n.green, n.green, n.amber)):
            slab(f"Cabinet lamp {k}.{j}", x + 0.12 + j * 0.08, x + 0.17 + j * 0.08, iy - 0.635, iy - 0.62, FLOOR + 1.9, FLOOR + 1.95, INTERIOR, mat)
        slab(f"Cabinet handle {k}", x + 0.66, x + 0.69, iy - 0.66, iy - 0.62, FLOOR + 1.0, FLOOR + 1.25, INTERIOR, n.desk_edge)
        x += 0.82
    # Motor control centre along the south wall, between the door and the partition.
    x = DOORS[0] + DOOR_W / 2 + 0.25
    while x + 0.6 <= PARTITION - 0.15:
        slab(f"MCC section {x:.2f}", x, x + 0.6, -iy + 0.02, -iy + 0.52, FLOOR, FLOOR + 2.1, INTERIOR, n.cabinet, 0.005)
        for j in range(4):
            z = FLOOR + 0.35 + j * 0.42
            slab(f"MCC bucket {x:.2f}.{j}", x + 0.05, x + 0.55, -iy + 0.52, -iy + 0.53, z, z + 0.36, INTERIOR, n.desk_edge)
            slab(f"MCC lamp {x:.2f}.{j}", x + 0.44, x + 0.48, -iy + 0.53, -iy + 0.54, z + 0.28, z + 0.32, INTERIOR, n.green)
        x += 0.62
    # Battery rack on the west wall.
    slab("Battery rack frame", -ix + 0.05, -ix + 0.55, -iy + 0.5, -iy + 2.1, FLOOR, FLOOR + 1.3, INTERIOR, m.structural)
    for row in range(2):
        for k in range(6):
            y = -iy + 0.58 + k * 0.25
            z = FLOOR + 0.12 + row * 0.6
            slab(f"Battery {row}.{k}", -ix + 0.1, -ix + 0.5, y, y + 0.2, z, z + 0.4, INTERIOR, n.battery)
    # Cable tray under the ceiling.
    slab("Cable tray", -ix + 0.1, PARTITION - 0.1, iy - 0.9, iy - 0.7, CEILING - 0.35, CEILING - 0.3, INTERIOR, m.galvanised)


def control_room(m: ws.Materials, n: Inside) -> None:
    hx, hy = LENGTH / 2, WIDTH / 2
    ix, iy = hx - WALL, hy - WALL
    # Video wall on the north wall: three screens in one frame.
    wall_z = FLOOR + 2.05
    slab("Video wall frame", 0.0, 5.0, iy - 0.08, iy - 0.02, wall_z - 0.52, wall_z + 0.52, INTERIOR, n.bezel)
    for k in range(3):
        screen(f"cr_screen_wall_{k}", 0.85 + k * 1.65, iy - 0.085, wall_z, 1.55, 0.88)

    # Operator desk facing the video wall, two monitors and two chairs. Its own node: the operator stands here.
    top = FLOOR + 0.74
    slab("Desk top", 0.6, 4.4, 0.2, 1.1, top - 0.04, top, DESK, n.desk, 0.01)
    slab("Desk edge", 0.6, 4.4, 0.18, 0.22, top - 0.06, top, DESK, n.desk_edge)
    slab("Desk modesty panel", 0.7, 4.3, 1.0, 1.05, FLOOR + 0.1, top - 0.04, DESK, n.desk)
    for x in (0.65, 2.45, 4.3):
        slab(f"Desk leg {x}", x - 0.04, x + 0.04, 0.25, 1.05, FLOOR, top - 0.04, DESK, n.desk_edge)
    for k, x in enumerate((1.6, 3.4)):
        slab(f"Monitor stand {k}", x - 0.04, x + 0.04, 0.85, 0.92, top, top + 0.2, DESK, n.bezel)
        slab(f"Monitor foot {k}", x - 0.15, x + 0.15, 0.75, 0.97, top, top + 0.015, DESK, n.bezel)
        slab(f"Monitor body {k}", x - 0.34, x + 0.34, 0.8, 0.84, top + 0.14, top + 0.56, DESK, n.bezel, 0.005)
        screen(f"cr_screen_desk_{k}", x, 0.795, top + 0.35, 0.64, 0.38)
    slab("Keyboard a", 1.4, 1.85, 0.4, 0.55, top, top + 0.02, DESK, n.bezel)
    slab("Keyboard b", 3.2, 3.65, 0.4, 0.55, top, top + 0.02, DESK, n.bezel)
    slab("Radio base", 2.3, 2.6, 0.75, 0.95, top, top + 0.1, DESK, n.bezel)
    for k, x in enumerate((1.6, 3.4)):
        chair(f"Chair {k}", x, -0.35, n)

    # Hard-wired unit control console on the east side: sloped face, push buttons, emergency stop.
    # The operator stands on its +y side, facing -y; the face slopes up 30 degrees away from them.
    cx0, cx1 = ix - 1.3, ix - 0.25
    fy, fz = -iy + 0.82, FLOOR + 1.0  # centre of the sloped face slab
    slope = math.radians(30)
    up_slope = (-math.cos(slope), math.sin(slope))  # (dy, dz) along the face, away from the operator
    normal = (math.sin(slope), math.cos(slope))  # (dy, dz) out of the face

    def on_face(d: float, out: float) -> tuple[float, float]:
        return fy + d * up_slope[0] + out * normal[0], fz + d * up_slope[1] + out * normal[1]

    slab("Console body", cx0, cx1, -iy + 0.25, -iy + 1.05, FLOOR, FLOOR + 0.9, INTERIOR, n.cabinet, 0.01)
    ws.box("Console face", (cx1 - cx0, 0.55, 0.04), at((cx0 + cx1) / 2, fy, fz), INTERIOR, n.desk, 0.005, rotation=(-slope, 0, 0))
    tilt = (-slope, 0, 0)
    for k, mat in enumerate((n.green, n.red, n.amber, n.amber)):
        y, z = on_face(-0.13, 0.03)
        ws.cylinder(f"Console button {k}", 0.03, 0.03, at(cx0 + 0.2 + k * 0.15, y, z), INTERIOR, mat, rotation=tilt, vertices=16)
    y, z = on_face(-0.13, 0.04)
    ws.cylinder("Emergency stop", 0.045, 0.05, at(cx1 - 0.15, y, z), INTERIOR, n.red, rotation=tilt, vertices=24)
    y, z = on_face(0.12, 0.022)
    screen("cr_screen_console", (cx0 + cx1) / 2, y, z, 0.62, 0.22, facing_plus_y=True, tilt=60)

    # Odds and ends a real room has.
    ws.cylinder("Fire extinguisher", 0.08, 0.5, at(PARTITION + 0.3, -iy + 0.15, FLOOR + 0.3), INTERIOR, n.red, vertices=16)
    slab("Notice board", PARTITION + 0.3, PARTITION + 1.4, iy - 0.04, iy - 0.02, FLOOR + 1.3, FLOOR + 2.0, INTERIOR, n.cabinet)
    ws.cylinder("Wall clock", 0.16, 0.03, at(ix - 0.02, -1.95, FLOOR + 2.55), INTERIOR, n.bezel, rotation=(0, math.pi / 2, 0), vertices=24)
    slab("Filing cabinet", PARTITION + 0.15, PARTITION + 0.6, 1.0, 1.5, FLOOR, FLOOR + 1.3, INTERIOR, n.cabinet, 0.005)


def chair(name: str, x: float, y: float, n: Inside) -> None:
    seat = FLOOR + 0.47
    slab(f"{name} seat", x - 0.25, x + 0.25, y - 0.25, y + 0.22, seat - 0.07, seat, DESK, n.chair, 0.02)
    slab(f"{name} back", x - 0.23, x + 0.23, y - 0.3, y - 0.24, seat + 0.05, seat + 0.6, DESK, n.chair, 0.02)
    ws.cylinder(f"{name} post", 0.03, seat - 0.15 - FLOOR, at(x, y, (seat - 0.07 + FLOOR + 0.08) / 2), DESK, n.desk_edge, vertices=12)
    for k in range(5):
        a = k * 2 * math.pi / 5
        ws.rail(f"{name} spoke {k}", at(x, y, FLOOR + 0.07), at(x + 0.28 * math.cos(a), y + 0.28 * math.sin(a), FLOOR + 0.04), DESK, n.desk_edge, 0.018)


def screen(name: str, x: float, y: float, z: float, width: float, height: float, facing_plus_y: bool = False, tilt: float = 0.0) -> None:
    """A blank screen face, UV 0..1 upright and unmirrored for someone looking at it.

    By default it looks -y (into the room from the north wall). With facing_plus_y it looks +y, laid back by
    ``tilt`` degrees from vertical toward the sky, as on a sloped console.
    """
    if facing_plus_y:
        rotation = (math.radians(90 - tilt), 0, math.pi)
    else:
        rotation = (math.radians(90), 0, 0)
    bpy.ops.mesh.primitive_plane_add(size=1, location=at(x, y, z), rotation=rotation)
    obj = bpy.context.active_object
    obj.name = name
    obj.data.name = name
    obj.scale = (width, height, 1)
    bpy.ops.object.transform_apply(scale=True)
    ws._place(obj, "CR screens", INSIDE.screen)


# ---------------------------------------------------------------- doors and markers


def doors(m: ws.Materials) -> None:
    hy = WIDTH / 2
    for k, c in enumerate(DOORS):
        hinge = at(c - DOOR_W / 2 + 0.05, -hy - 0.035, FLOOR)
        col = f"CR door {k}"
        slab(f"Door leaf {k}", c - DOOR_W / 2 + 0.05, c + DOOR_W / 2 - 0.05, -hy - 0.06, -hy - 0.01, FLOOR + 0.02, FLOOR + DOOR_H - 0.04, col, m.door, 0.008)
        slab(f"Door kick {k}", c - DOOR_W / 2 + 0.07, c + DOOR_W / 2 - 0.07, -hy - 0.065, -hy - 0.06, FLOOR + 0.04, FLOOR + 0.3, col, m.galvanised)
        slab(f"Door handle {k}", c + DOOR_W / 2 - 0.2, c + DOOR_W / 2 - 0.12, -hy - 0.11, -hy - 0.06, FLOOR + 1.0, FLOOR + 1.04, col, m.galvanised)
        slab(f"Door sign {k}", c - 0.2, c + 0.2, -hy - 0.065, -hy - 0.06, FLOOR + 1.55, FLOOR + 1.85, col, m.handrail)
        leaf = ex.join(list(ws.collection(col).objects), f"cr_door_{k}")
        bpy.context.scene.cursor.location = hinge
        ex._select_only([leaf])
        bpy.ops.object.origin_set(type="ORIGIN_CURSOR")


def empty(name: str, location, rotation=(0, 0, 0)):
    obj = bpy.data.objects.new(name, None)
    obj.location = location
    obj.rotation_euler = rotation
    ws.collection("CR markers").objects.link(obj)
    return obj


def markers() -> None:
    for k, (x, y) in enumerate(LIGHTS):
        empty(f"cr_light_{k}", at(x, y, CEILING - 0.1))
    # At the desk, facing the video wall (+y).
    empty("cr_stand", at(2.5, -0.05, FLOOR))


# ---------------------------------------------------------------- build and export

INSIDE: Inside


def build() -> None:
    global INSIDE
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ws.COLLECTIONS.clear()
    m = ws.Materials()
    INSIDE = Inside()
    shell(m)
    roof(m, INSIDE)
    lining(INSIDE)
    electrical_room(m, INSIDE)
    control_room(m, INSIDE)
    doors(m)
    markers()


BAKED = {SHELL: ("cr_shell", 1024), ROOF: ("cr_roof", 512), INTERIOR: ("cr_interior", 2048), DESK: ("cr_desk", 1024)}


def export(out: Path, samples: int, scale: float) -> None:
    build()
    out.parent.mkdir(parents=True, exist_ok=True)
    tex_dir = out.parent / "baked"
    tex_dir.mkdir(exist_ok=True)
    baked = [(ex.join(list(ws.collection(col).objects), name), max(256, int(size * scale))) for col, (name, size) in BAKED.items()]
    baked += [(bpy.data.objects[f"cr_door_{k}"], max(256, int(512 * scale))) for k in range(len(DOORS))]
    for obj, size in baked:
        ex.unwrap(obj, 0.004)
        base_image, mr_image = ex.bake(obj, size, samples, tex_dir)
        ex.baked_material(obj, base_image, mr_image)
        print(f"baked {obj.name} at {size}px", flush=True)
    glass = ex.join(list(ws.collection(GLASS).objects), "cr_glass")
    keep = [obj for obj, _ in baked] + [glass]
    keep += list(ws.collection("CR screens").objects) + list(ws.collection("CR markers").objects)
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
