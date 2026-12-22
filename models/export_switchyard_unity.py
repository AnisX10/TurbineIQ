"""Build the 132 kV switchyard, the generator breaker and the outgoing line, and export them for Unity.

The worksite model ends at the step-up transformer. This adds what sits past it, in worksite coordinates, so the
grid model's tags (``plant/grid.py``) have equipment to show on. Power flows west along the line axis (y 15):

* **Generator breaker** (``gen_breaker``): on the isolated phase bus duct between the generator and the transformer.
  ``plant/grid.py`` keeps the transformer energised from the grid while the unit is off line, so its generator
  breaker is on the generator side of the transformer, not in the switchyard.
* **Switchyard** (``switchyard``): landing gantry, surge arresters, transformer bay disconnector, three-phase tubular
  bus, then the line bay: bus disconnector, line breaker (live tank, one pole per phase), current transformers, line
  disconnector with earth switch, voltage transformers, surge arresters and the line gantry. Fence, gate, relay kiosk.
* **Outgoing line** (``outgoing_line``): two lattice towers and their conductors, scenery only.

Generic, publicly-informed single-line layout. Clearances and sizes are class estimates for 132 kV, not a design.

Nodes Unity drives (everything else is static):

* ``*_flag``         position plate, origin on its vertical axis: "I" (closed) faces out, turned 180 degrees shows "O"
* ``*_lamp_closed``  red lamp, shown while closed
* ``*_lamp_open``    green lamp, shown while open

with the prefix ``sy_line_bkr`` (line breaker) and ``gcb`` (generator breaker). Red for closed and green for open is
the usual switchgear convention; the HUD always writes the state in words as well.

    python models/export_switchyard_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/switchyard.glb
"""

from __future__ import annotations

import argparse
import math
import sys
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_worksite as ws  # noqa: E402
import export_worksite_unity as ex  # noqa: E402

HALF_PI = math.pi / 2
AXIS_Y = 15.0  # the transformer's centreline: the bay runs west along it
PHASES = (AXIS_Y - 3.0, AXIS_Y, AXIS_Y + 3.0)  # 3 m between phases
GROUND = 0.12  # top of the gravel

# Stations along the bay (x), east to west.
X_EAST, X_WEST = -45.0, -88.0  # compound fence
X_GANTRY_A = -47.5
X_ARRESTER_T = -50.0
X_DISC_T = -53.5
X_BUS = (-58.0, -60.5, -63.0)  # one tube per phase, running along y
X_DISC_B = -67.5
X_BREAKER = -72.0
X_CT = -75.5
X_DISC_L = -79.0
X_VT = -82.0
X_ARRESTER_L = -83.6
X_GANTRY_B = -85.5
Y_SOUTH, Y_NORTH = 3.0, 27.0

LEVEL = 5.2  # height of the bay's conductors
BUS_Z = 7.4  # height of the bus tubes
GANTRY_Z = 10.5

YARD, STEEL, EQUIP, GCB, LINE = "SY ground", "SY steel", "SY equipment", "GCB body", "SY line"


class Mats(ws.Materials):
    def __init__(self) -> None:
        super().__init__()
        self.porcelain = ws.painted("Porcelain brown", (0.27, 0.12, 0.07), 0.22, 0.25)
        self.polymer = ws.painted("Silicone rubber grey", (0.45, 0.48, 0.52), 0.6, 0.25)
        # Weathered metal as matt paint: the colour bake (diffuse pass) returns black for a fully metallic material.
        self.galvanised = ws.painted("Weathered galvanised steel", (0.52, 0.54, 0.55), 0.55, 0.2)
        self.aluminium = ws.painted("Weathered aluminium", (0.66, 0.67, 0.68), 0.42, 0.15)
        self.cabinet = ws.painted("Cabinet RAL 7035", (0.76, 0.77, 0.75), 0.45, 0.2)
        self.warning = ws.painted("Warning yellow", (0.92, 0.72, 0.05), 0.45, 0.05)


# ---------------------------------------------------------------- mesh helpers


def _mesh(name, verts, faces, col, mat, smooth=True):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    ws._place(obj, col, mat)
    for poly in mesh.polygons:
        poly.use_smooth = smooth
    return obj


def lathe(name, base, top, profile, col, mat, sides=14):
    """A surface of revolution from ``base`` to ``top``; ``profile`` is (fraction along the axis, radius)."""
    a, b = Vector(base), Vector(top)
    turn = (b - a).to_track_quat("Z", "Y")
    length = (b - a).length
    verts, faces = [], []
    for t, r in profile:
        for s in range(sides):
            angle = 2 * math.pi * s / sides
            verts.append(a + turn @ Vector((r * math.cos(angle), r * math.sin(angle), t * length)))
    for k in range(len(profile) - 1):
        for s in range(sides):
            n = (s + 1) % sides
            faces.append((k * sides + s, k * sides + n, (k + 1) * sides + n, (k + 1) * sides + s))
    faces.append(tuple(reversed(range(sides))))
    last = (len(profile) - 1) * sides
    faces.append(tuple(range(last, last + sides)))
    return _mesh(name, verts, faces, col, mat)


def insulator(name, base, top, col, mat, core=0.09, shed=0.17, pitch=0.12):
    """A shedded insulator between two points, with a metal fitting at each end."""
    a, b = Vector(base), Vector(top)
    length = (b - a).length
    count = max(3, int((length - 0.16) / pitch))
    profile = [(0.0, core * 1.25), (0.08 / length, core * 1.25)]
    for k in range(count):
        z0 = (0.08 + (length - 0.16) * k / count) / length
        step = (length - 0.16) / count / length
        profile += [(z0 + step * 0.05, core), (z0 + step * 0.45, core), (z0 + step * 0.6, shed), (z0 + step * 0.72, shed)]
    profile += [(1.0 - 0.08 / length, core * 1.25), (1.0, core * 1.25)]
    return lathe(name, a, b, profile, col, mat)


def tube(name, points, radius, col, mat, sides=6):
    """A tube through a polyline (conductors, busbars)."""
    pts = [Vector(p) for p in points]
    verts, faces = [], []
    for k, p in enumerate(pts):
        d = (pts[min(k + 1, len(pts) - 1)] - pts[max(k - 1, 0)]).normalized()
        side = d.cross(Vector((0, 0, 1)))
        side = Vector((1, 0, 0)) if side.length < 1e-3 else side.normalized()
        up = side.cross(d)
        for s in range(sides):
            angle = 2 * math.pi * s / sides
            verts.append(p + side * radius * math.cos(angle) + up * radius * math.sin(angle))
    for k in range(len(pts) - 1):
        for s in range(sides):
            n = (s + 1) % sides
            faces.append((k * sides + s, k * sides + n, (k + 1) * sides + n, (k + 1) * sides + s))
    faces.append(tuple(reversed(range(sides))))
    faces.append(tuple(range((len(pts) - 1) * sides, len(pts) * sides)))
    return _mesh(name, verts, faces, col, mat)


def rail(name, start, end, col, mat, radius=0.025):
    """A straight round bar. Same as ``ws.rail`` but built without an operator call, so a thousand of them are quick."""
    return tube(name, (start, end), radius, col, mat, sides=8)


def wire(name, a, b, col, mat, sag=0.0, radius=0.025, steps=10):
    a, b = Vector(a), Vector(b)
    points = []
    for k in range(steps + 1):
        t = k / steps
        points.append(a.lerp(b, t) - Vector((0, 0, 4 * sag * t * (1 - t))))
    return tube(name, points, radius, col, mat)


def lattice(name, base, top, w0, w1, col, mat, panels=6, leg=0.05, brace=0.028):
    """A four-legged lattice column, ``w0`` wide at the base and ``w1`` at the top, with X bracing."""
    a, b = Vector(base), Vector(top)

    def corner(k, t):
        w = (w0 + (w1 - w0) * t) / 2
        sx, sy = ((-1, -1), (1, -1), (1, 1), (-1, 1))[k % 4]
        return a.lerp(b, t) + Vector((sx * w, sy * w, 0))

    for k in range(4):
        rail(f"{name} leg {k}", corner(k, 0), corner(k, 1), col, mat, leg)
    for p in range(panels):
        t0, t1 = p / panels, (p + 1) / panels
        for k in range(4):
            rail(f"{name} brace {p}.{k}a", corner(k, t0), corner(k + 1, t1), col, mat, brace)
            rail(f"{name} brace {p}.{k}b", corner(k + 1, t0), corner(k, t1), col, mat, brace)


def pedestal(name, x, y, height, m, width=0.35, span_y=0.0):
    """A concrete foundation and a steel support up to ``height`` above the gravel. Returns the top's z."""
    ws.box(f"{name} foundation", (width + 0.5, width + 0.5 + span_y, 0.3), (x, y, GROUND + 0.1), YARD, m.concrete, 0.02)
    ws.box(f"{name} base plate", (width + 0.15, width + 0.15 + span_y, 0.03), (x, y, GROUND + 0.265), STEEL, m.galvanised, 0.0)
    ws.box(f"{name} column", (width * 0.6, width * 0.6, height - 0.3), (x, y, GROUND + 0.28 + (height - 0.3) / 2), STEEL, m.galvanised, 0.0)
    ws.box(f"{name} cap", (width + 0.1, width + 0.1 + span_y, 0.05), (x, y, GROUND + height), STEEL, m.galvanised, 0.0)
    return GROUND + height + 0.025


# ---------------------------------------------------------------- switchyard


def compound(m) -> None:
    cx, cy = (X_EAST + X_WEST) / 2, (Y_SOUTH + Y_NORTH) / 2
    lx, ly = X_EAST - X_WEST, Y_NORTH - Y_SOUTH
    # Thick enough to sit in the terrain, which is all but flat this close to the pad.
    ws.box("Switchyard gravel", (lx + 2, ly + 2, 0.6), (cx, cy, GROUND - 0.3), YARD, m.gravel, 0)
    # A path from the main yard's west fence to the gate, and on to the relay kiosk.
    ws.box("Switchyard access", (6.0, 4.0, 0.5), (-43.4, 6.5, GROUND - 0.22), YARD, m.concrete, 0)
    ws.box("Kiosk path", (14.0, 1.6, 0.06), (-52.0, 6.5, GROUND + 0.02), YARD, m.concrete, 0)
    # Fence with a gate opening on the plant side, y 5 to 8.
    runs = [
        ((X_EAST, 8.0), (X_EAST, Y_NORTH)),
        ((X_EAST, Y_NORTH), (X_WEST, Y_NORTH)),
        ((X_WEST, Y_NORTH), (X_WEST, Y_SOUTH)),
        ((X_WEST, Y_SOUTH), (X_EAST, Y_SOUTH)),
        ((X_EAST, Y_SOUTH), (X_EAST, 5.0)),
    ]
    for i, (a, b) in enumerate(runs):
        a, b = Vector((*a, GROUND)), Vector((*b, GROUND))
        count = max(1, round((b - a).length / 3))
        for k in range(count + 1):
            p = a.lerp(b, k / count)
            rail(f"SY fence post {i}.{k}", p, p + Vector((0, 0, 2.6)), STEEL, m.galvanised, 0.04)
        for h in (0.15, 1.3, 2.6):
            rail(f"SY fence rail {i} {h}", a + Vector((0, 0, h)), b + Vector((0, 0, h)), STEEL, m.galvanised, 0.022)
        # Vertical wires, wide apart: reads as mesh at a distance and stops the walking operator up close.
        length = (b - a).length
        bars = int(length / 0.5)
        for k in range(1, bars):
            p = a.lerp(b, k / bars)
            tube(f"SY fence bar {i}.{k}", (p, p + Vector((0, 0, 2.6))), 0.008, STEEL, m.galvanised, sides=3)
    # The gate stands open, swung into the compound.
    for z in (0.2, 1.2, 2.2):
        rail(f"Gate rail {z}", (X_EAST, 8.0, GROUND + z), (X_EAST - 2.8, 8.3, GROUND + z), STEEL, m.galvanised, 0.03)
    rail("Gate stile", (X_EAST - 2.8, 8.3, GROUND + 0.2), (X_EAST - 2.8, 8.3, GROUND + 2.2), STEEL, m.galvanised, 0.03)
    for k, y in enumerate((4.2, 12.0, 20.0)):
        ws.box(f"Warning sign {k}", (0.03, 0.5, 0.35), (X_EAST + 0.06, y, GROUND + 1.7), STEEL, m.warning, 0.0)
    # Relay kiosk: protection and control for the bay.
    ws.box("Relay kiosk base", (5.0, 3.0, 0.4), (-60.5, 6.0, GROUND + 0.1), YARD, m.concrete, 0.02)
    ws.box("Relay kiosk", (4.6, 2.6, 2.8), (-60.5, 6.0, GROUND + 1.7), STEEL, m.cabinet, 0.04)
    ws.box("Relay kiosk roof", (5.0, 3.0, 0.14), (-60.5, 6.0, GROUND + 3.17), STEEL, m.enclosure_trim, 0.02)
    ws.box("Relay kiosk door", (0.95, 0.06, 2.1), (-59.4, 7.32, GROUND + 1.4), STEEL, m.door, 0.01)
    ws.box("Relay kiosk cooler", (0.9, 0.4, 0.7), (-61.8, 7.5, GROUND + 2.2), STEEL, m.enclosure_trim, 0.02)
    # Cable trench covers from the kiosk along the bay.
    ws.box("Cable trench", (34.0, 0.9, 0.1), (-67.0, 9.6, GROUND + 0.02), YARD, m.concrete, 0.01)
    for k, (x, y) in enumerate(((-56.0, 25.0), (-78.0, 25.0))):
        ws.cylinder(f"SY light mast {k}", 0.09, 9.0, (x, y, GROUND + 4.5), STEEL, m.galvanised, vertices=10)
        ws.box(f"SY floodlight {k}", (0.6, 0.4, 0.25), (x, y - 0.2, GROUND + 9.0), STEEL, m.dark, 0.0)


def gantry(name, x, m) -> None:
    for side in (-1, 1):
        y = AXIS_Y + side * 6.2
        ws.box(f"{name} foundation {side}", (1.5, 1.5, 0.35), (x, y, GROUND + 0.1), YARD, m.concrete, 0.02)
        lattice(f"{name} column {side}", (x, y, GROUND + 0.27), (x, y, GANTRY_Z + 0.5), 0.9, 0.5, STEEL, m.galvanised, panels=9)
        rail(f"{name} spike {side}", (x, y, GANTRY_Z + 0.5), (x, y, GANTRY_Z + 3.0), STEEL, m.galvanised, 0.03)
    # The beam: a box truss.
    y0, y1 = AXIS_Y - 6.2, AXIS_Y + 6.2
    chords = [(x + sx * 0.25, GANTRY_Z + sz * 0.25) for sx, sz in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    for k, (cx, cz) in enumerate(chords):
        rail(f"{name} chord {k}", (cx, y0, cz), (cx, y1, cz), STEEL, m.galvanised, 0.045)
    bays = 14
    for b in range(bays):
        ya, yb = y0 + (y1 - y0) * b / bays, y0 + (y1 - y0) * (b + 1) / bays
        for k in range(4):
            (ax, az), (bx, bz) = chords[k], chords[(k + 1) % 4]
            if b % 2:
                (ax, az), (bx, bz) = (bx, bz), (ax, az)
            rail(f"{name} web {b}.{k}", (ax, ya, az), (bx, yb, bz), STEEL, m.galvanised, 0.022)


def arrester(name, x, y, m) -> Vector:
    z = pedestal(name, x, y, 2.6, m)
    insulator(f"{name} column", (x, y, z), (x, y, z + 1.7), EQUIP, m.polymer, 0.1, 0.18)
    top = Vector((x, y, z + 1.75))
    bpy.ops.mesh.primitive_torus_add(location=(x, y, z + 1.55), major_radius=0.32, minor_radius=0.025, major_segments=24, minor_segments=6)
    ws._place(bpy.context.active_object, EQUIP, m.aluminium).name = f"{name} grading ring"
    ws.cylinder(f"{name} cap", 0.08, 0.12, top, EQUIP, m.aluminium, vertices=12)
    ws.box(f"{name} counter", (0.18, 0.14, 0.22), (x + 0.2, y, GROUND + 1.6), STEEL, m.cabinet, 0.0)
    return top


def post(name, x, y, base, top, m) -> None:
    insulator(name, (x, y, base), (x, y, top), EQUIP, m.porcelain)


def disconnector(name, x, m, earth=False) -> None:
    """Centre-break disconnector, three poles on one frame, drawn closed (it has no position tag)."""
    half = 0.95
    z = GROUND + 3.2
    for side in (-1, 1):
        for y in (AXIS_Y - 2.6, AXIS_Y + 2.6):
            pedestal(f"{name} leg {side} {y:.0f}", x + side * half, y, 3.0, m, 0.3)
        ws.box(f"{name} beam {side}", (0.2, 8.2, 0.2), (x + side * half, AXIS_Y, z), STEEL, m.galvanised, 0.0)
    for k, y in enumerate(PHASES):
        ws.box(f"{name} pole base {k}", (2.5, 0.22, 0.14), (x, y, z + 0.17), STEEL, m.galvanised, 0.0)
        for side in (-1, 1):
            ws.cylinder(f"{name} bearing {k} {side}", 0.16, 0.12, (x + side * half, y, z + 0.3), STEEL, m.galvanised, vertices=16)
            post(f"{name} post {k} {side}", x + side * half, y, z + 0.36, LEVEL - 0.12, m)
            ws.box(f"{name} arm {k} {side}", (half + 0.04, 0.09, 0.07), (x + side * half / 2, y, LEVEL), EQUIP, m.aluminium, 0.0)
            ws.box(f"{name} terminal {k} {side}", (0.4, 0.14, 0.1), (x + side * (half + 0.12), y, LEVEL - 0.04), EQUIP, m.aluminium, 0.0)
        ws.box(f"{name} contact {k}", (0.26, 0.15, 0.14), (x, y, LEVEL), EQUIP, m.aluminium, 0.01)
        if earth:
            # Earth switch blade, parked down along the base (open).
            rail(f"{name} earth blade {k}", (x - half - 0.3, y + 0.25, z + 0.3), (x + 0.9, y + 0.25, z + 0.3), EQUIP, m.aluminium, 0.03)
    # Drive rod along the poles, down to a motor drive cabinet.
    rail(f"{name} drive rod", (x + half, PHASES[0] - 0.5, z + 0.32), (x + half, PHASES[2], z + 0.32), STEEL, m.galvanised, 0.025)
    rail(f"{name} down rod", (x + half, PHASES[0] - 0.5, z + 0.32), (x + half, PHASES[0] - 0.5, GROUND + 1.6), STEEL, m.galvanised, 0.025)
    ws.box(f"{name} drive cabinet", (0.5, 0.4, 0.75), (x + half, PHASES[0] - 0.5, GROUND + 1.25), STEEL, m.cabinet, 0.02)
    ws.box(f"{name} drive stand", (0.12, 0.12, 0.9), (x + half, PHASES[0] - 0.5, GROUND + 0.45), STEEL, m.galvanised, 0.0)


def bus(m) -> None:
    for k, x in enumerate(X_BUS):
        for y in (AXIS_Y - 6.0, AXIS_Y, AXIS_Y + 6.0):
            z = pedestal(f"Bus {k} support {y:.0f}", x, y, 5.6, m)
            post(f"Bus {k} post {y:.0f}", x, y, z, BUS_Z - 0.1, m)
        tube(f"Bus tube {k}", ((x, AXIS_Y - 8.0, BUS_Z), (x, AXIS_Y + 8.0, BUS_Z)), 0.075, EQUIP, m.aluminium, sides=16)
        for side in (-1, 1):
            ws.cylinder(f"Bus end cap {k} {side}", 0.1, 0.12, (x, AXIS_Y + side * 8.0, BUS_Z), EQUIP, m.aluminium, rotation=(HALF_PI, 0, 0), vertices=16)


def breaker(m) -> None:
    """The line breaker: three live-tank poles on one frame, with the operating mechanism cabinet on the south side."""
    x = X_BREAKER
    z = GROUND + 2.5
    for y in (AXIS_Y - 2.4, AXIS_Y + 2.4):
        pedestal(f"Line breaker leg {y:.0f}", x, y, 2.4, m, 0.45)
    ws.box("Line breaker frame", (0.5, 7.2, 0.3), (x, AXIS_Y, z + 0.1), STEEL, m.galvanised, 0.01)
    for k, y in enumerate(PHASES):
        ws.cylinder(f"Line breaker crank {k}", 0.24, 0.3, (x, y, z + 0.4), EQUIP, m.cabinet, vertices=20)
        insulator(f"Line breaker support {k}", (x, y, z + 0.55), (x, y, LEVEL - 0.55), EQUIP, m.porcelain, 0.13, 0.22)
        ws.cylinder(f"Line breaker lower terminal {k}", 0.2, 0.22, (x, y, LEVEL - 0.44), EQUIP, m.aluminium, vertices=20)
        ws.box(f"Line breaker lower pad {k}", (0.5, 0.14, 0.05), (x + 0.36, y, LEVEL - 0.44), EQUIP, m.aluminium, 0.0)
        insulator(f"Line breaker interrupter {k}", (x, y, LEVEL - 0.33), (x, y, LEVEL + 1.35), EQUIP, m.porcelain, 0.17, 0.27)
        ws.cylinder(f"Line breaker upper terminal {k}", 0.2, 0.2, (x, y, LEVEL + 1.45), EQUIP, m.aluminium, vertices=20)
        ws.box(f"Line breaker upper pad {k}", (0.5, 0.14, 0.05), (x - 0.36, y, LEVEL + 1.45), EQUIP, m.aluminium, 0.0)
    rail("Line breaker rod", (x, PHASES[0] - 1.0, z + 0.4), (x, PHASES[2], z + 0.4), STEEL, m.galvanised, 0.03)
    cy = PHASES[0] - 1.6
    ws.box("Line breaker plinth", (1.3, 1.1, 0.3), (x, cy, GROUND + 0.1), YARD, m.concrete, 0.02)
    ws.box("Line breaker mechanism", (1.0, 0.8, 1.9), (x, cy, GROUND + 1.2), STEEL, m.cabinet, 0.03)
    ws.box("Line breaker mechanism roof", (1.15, 0.95, 0.06), (x, cy, GROUND + 2.18), STEEL, m.enclosure_trim, 0.01)
    ws.box("Line breaker mechanism door", (0.8, 0.03, 1.5), (x, cy - 0.41, GROUND + 1.15), STEEL, m.door, 0.01)
    ws.box("Line breaker mechanism duct", (0.25, 0.5, 0.25), (x, cy + 0.6, z + 0.35), STEEL, m.galvanised, 0.0)
    indicator("sy_line_bkr", Vector((x, cy, GROUND + 2.21)), 0.0, m, STEEL)


def current_transformer(name, x, y, m) -> None:
    z = pedestal(name, x, y, 2.4, m)
    ws.box(f"{name} tank", (0.5, 0.5, 0.4), (x, y, z + 0.2), EQUIP, m.cabinet, 0.03)
    insulator(f"{name} column", (x, y, z + 0.4), (x, y, LEVEL - 0.35), EQUIP, m.porcelain, 0.14, 0.23)
    ws.cylinder(f"{name} head", 0.33, 0.55, (x, y, LEVEL), EQUIP, m.aluminium, rotation=(0, HALF_PI, 0), vertices=24)
    for side in (-1, 1):
        ws.box(f"{name} terminal {side}", (0.35, 0.12, 0.06), (x + side * 0.42, y, LEVEL), EQUIP, m.aluminium, 0.0)


def voltage_transformer(name, x, y, m) -> None:
    z = pedestal(name, x, y, 2.4, m)
    ws.box(f"{name} tank", (0.6, 0.6, 0.55), (x, y, z + 0.27), EQUIP, m.cabinet, 0.03)
    insulator(f"{name} column", (x, y, z + 0.55), (x, y, LEVEL - 0.2), EQUIP, m.porcelain, 0.13, 0.22)
    ws.cylinder(f"{name} head", 0.18, 0.2, (x, y, LEVEL - 0.1), EQUIP, m.aluminium, vertices=20)


def string(name, a, b, m, col=EQUIP) -> Vector:
    """A tension insulator string from a gantry or tower toward the span. Returns the conductor end."""
    a, b = Vector(a), Vector(b)
    end = a + (b - a).normalized() * 1.7
    insulator(name, a, end, col, m.porcelain, 0.05, 0.14, 0.15)
    return end


def conductors(m) -> None:
    xt, zt = -25.1, 6.25  # transformer HV bushing tops (build_worksite.transformer)
    for k, y in enumerate(PHASES):
        # Transformer bushing up to the landing gantry, over the main yard's fence.
        bushing = Vector((xt, AXIS_Y - 0.9 + k * 0.9, zt))
        anchor = Vector((X_GANTRY_A + 0.25, y, GANTRY_Z - 0.25))
        end = string(f"Landing string {k}", anchor, bushing + Vector((0, 0, 3.0)), m)
        # In the scenery node, so the switchyard's bounds (ring, label, framing) stay inside its fence.
        wire(f"HV span {k}", bushing, end, LINE, m.aluminium, 0.7, steps=16)
        # Down past the gantry to the arrester, then into the transformer bay.
        top = arrester(f"T arrester {k}", X_ARRESTER_T, y, m)
        wire(f"Down lead {k}", end, top, EQUIP, m.aluminium, 0.25)
        wire(f"T bay lead {k}", top, (X_DISC_T + 1.25, y, LEVEL), EQUIP, m.aluminium, 0.1)
        # Transformer disconnector up to this phase's bus tube.
        wire(f"T bus riser {k}", (X_DISC_T - 1.25, y, LEVEL), (X_BUS[k], y, BUS_Z - 0.08), EQUIP, m.aluminium, -0.15)
        # Bus down to the line bay.
        wire(f"L bus dropper {k}", (X_BUS[k], y, BUS_Z - 0.08), (X_DISC_B + 1.25, y, LEVEL), EQUIP, m.aluminium, 0.2)
        wire(f"L lead a {k}", (X_DISC_B - 1.25, y, LEVEL), (X_BREAKER + 0.6, y, LEVEL - 0.42), EQUIP, m.aluminium, 0.1)
        wire(f"L lead b {k}", (X_BREAKER - 0.6, y, LEVEL + 1.47), (X_CT + 0.6, y, LEVEL), EQUIP, m.aluminium, 0.1)
        current_transformer(f"CT {k}", X_CT, y, m)
        wire(f"L lead c {k}", (X_CT - 0.6, y, LEVEL), (X_DISC_L + 1.25, y, LEVEL), EQUIP, m.aluminium, 0.08)
        voltage_transformer(f"VT {k}", X_VT, y, m)
        top = arrester(f"L arrester {k}", X_ARRESTER_L, y, m)
        wire(f"L lead d {k}", (X_DISC_L - 1.25, y, LEVEL), (X_VT, y, LEVEL), EQUIP, m.aluminium, 0.08)
        wire(f"L lead e {k}", (X_VT, y, LEVEL), top, EQUIP, m.aluminium, 0.1)
        anchor = Vector((X_GANTRY_B - 0.25, y, GANTRY_Z - 0.25))
        end = string(f"Line string {k}", anchor, anchor + Vector((-10, 0, 0.6)), m)
        # The jumper goes under the beam, from the outgoing string to the arrester inside the fence.
        tube(f"L up lead {k}", (top, (X_GANTRY_B + 0.7, y, 6.6), (X_GANTRY_B - 0.4, y, 8.1), (X_GANTRY_B - 1.4, y, 9.2), end), 0.025, EQUIP, m.aluminium)
        LINE_ENDS.append(end)


LINE_ENDS: list[Vector] = []


def outgoing_line(m) -> None:
    """Two terminal-type lattice towers going west over the dunes. The legs run well below the sand on purpose."""
    towers = (-135.0, -235.0)
    attach = {}
    for t, x in enumerate(towers):
        lattice(f"Tower {t} body", (x, AXIS_Y, -7.0), (x, AXIS_Y, 22.0), 5.4, 1.3, LINE, m.galvanised, panels=9, leg=0.09, brace=0.045)
        lattice(f"Tower {t} head", (x, AXIS_Y, 22.0), (x, AXIS_Y, 27.0), 1.3, 0.3, LINE, m.galvanised, panels=2, leg=0.07, brace=0.04)
        # One crossarm: the three phases level, as in the bay.
        for side in (-1, 1):
            tip = Vector((x, AXIS_Y + side * 5.0, 20.0))
            for dx in (-0.65, 0.65):
                rail(f"Tower {t} arm low {side} {dx}", (x + dx, AXIS_Y + side * 0.7, 20.0), tip, LINE, m.galvanised, 0.06)
                rail(f"Tower {t} arm high {side} {dx}", (x + dx, AXIS_Y + side * 0.7, 21.6), tip, LINE, m.galvanised, 0.05)
        attach[t] = [Vector((x, AXIS_Y - 5.0, 20.0)), Vector((x, AXIS_Y, 20.0)), Vector((x, AXIS_Y + 5.0, 20.0))]
    for k in range(3):
        a = attach[0][k]
        east = string(f"Tower 0 string {k}", a, LINE_ENDS[k], m, LINE)
        west = string(f"Tower 0 string w {k}", a, attach[1][k], m, LINE)
        far = string(f"Tower 1 string {k}", attach[1][k], a, m, LINE)
        wire(f"Span 0 {k}", LINE_ENDS[k], east, LINE, m.aluminium, 1.2, 0.03, 18)
        tube(f"Tower 0 jumper {k}", (east, a - Vector((-0.8, 0, 1.5)), a - Vector((0.8, 0, 1.5)), west), 0.025, LINE, m.aluminium)
        wire(f"Span 1 {k}", west, far, LINE, m.aluminium, 3.0, 0.03, 24)
        # On past the last tower until the haze takes it.
        wire(f"Span 2 {k}", attach[1][k], attach[1][k] + Vector((-190, 0, 3.0)), LINE, m.aluminium, 6.0, 0.03, 24)


# ---------------------------------------------------------------- generator breaker


def generator_breaker(m) -> None:
    """A metal-enclosed generator circuit breaker in the isolated phase bus duct, on its own support."""
    a, b = Vector((-18.0, 2.6, 4.0)), Vector((-23.8, 13.5, 4.0))  # the duct (build_worksite.transformer)
    centre = a.lerp(b, 0.5)
    along = (b - a).normalized()
    across = Vector((-along.y, along.x, 0))
    yaw = math.atan2(along.y, along.x)

    def at(u, v, z):
        p = centre + along * u + across * v
        return (p.x, p.y, z)

    def block(name, size, u, v, z, mat, bevel=0.02):
        ws.box(name, size, at(u, v, z), GCB, mat, bevel, (0, 0, yaw))

    block("GCB enclosure", (2.8, 2.2, 1.5), 0, 0, 4.0, m.cabinet, 0.04)
    block("GCB roof", (3.0, 2.4, 0.08), 0, 0, 4.79, m.enclosure_trim)
    for k in range(3):
        u = -0.9 + k * 0.9
        for side in (-1, 1):
            block(f"GCB pole cover {k} {side}", (0.75, 0.05, 1.1), u, side * 1.11, 4.0, m.door, 0.01)
            block(f"GCB window {k} {side}", (0.22, 0.03, 0.16), u, side * 1.145, 4.3, m.dark, 0.0)
    for side in (-1, 1):
        block(f"GCB duct flange {side}", (0.12, 1.15, 1.15), side * 1.46, 0, 4.0, m.enclosure_trim, 0.01)
    # Support frame with bracing.
    for u in (-1.2, 1.2):
        for v in (-0.9, 0.9):
            block(f"GCB foundation {u} {v}", (0.6, 0.6, 0.25), u, v, GROUND + 0.08, m.concrete)
            block(f"GCB leg {u} {v}", (0.18, 0.18, 3.0), u, v, GROUND + 1.6, m.structural, 0.0)
        block(f"GCB cross beam {u}", (0.18, 2.2, 0.2), u, 0, 3.15, m.structural, 0.0)
        rail(f"GCB brace {u}", at(u, -0.9, 0.6), at(u, 0.9, 3.0), GCB, m.structural, 0.035)
    # Control cabinet at the foot, on the walkway side (west, away from the turbine hall).
    v = 1.75
    block("GCB cabinet plinth", (1.2, 0.8, 0.2), 0, v, GROUND + 0.08, m.concrete)
    block("GCB cabinet", (1.0, 0.6, 1.75), 0, v, GROUND + 1.05, m.cabinet, 0.02)
    block("GCB cabinet door", (0.85, 0.03, 1.5), 0, v + 0.31, GROUND + 1.05, m.door, 0.01)
    rail("GCB conduit", at(0.3, v - 0.2, GROUND + 1.9), at(0.3, 1.0, 3.3), GCB, m.galvanised, 0.05)
    # The plate faces out from the cabinet: its front is -y turned by yaw + 180.
    indicator("gcb", Vector(at(0, v, GROUND + 1.93)), yaw + math.pi, m, GCB)


# ---------------------------------------------------------------- position indicator


def plain(name, colour, emission=0.0):
    """A flat material that exports as is (no bake): plates and lamps."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*colour, 1)
    bsdf.inputs["Roughness"].default_value = 0.45
    if emission > 0:
        bsdf.inputs["Emission Color"].default_value = (*colour, 1)
        bsdf.inputs["Emission Strength"].default_value = emission
    return mat


RED, GREEN, WHITE = (0.75, 0.03, 0.02), (0.02, 0.42, 0.10), (0.92, 0.92, 0.9)
DRIVEN: dict[str, bpy.types.Object] = {}


def indicator(prefix: str, base: Vector, yaw: float, m, col: str) -> None:
    """Position plate and lamps on top of a cabinet. At ``yaw`` 0 the plate's front looks -y."""
    turn = Matrix.Rotation(yaw, 4, "Z")

    def p(x, y, z):
        return base + turn @ Vector((x, y, z))

    rail(f"{prefix} mast", p(0, 0, 0), p(0, 0, 0.32), col, m.galvanised, 0.03)
    ws.box(f"{prefix} lamp box", (0.9, 0.16, 0.2), p(0, 0, 0.1), col, m.dark, 0.01, (0, 0, yaw))
    red, green, white = (bpy.data.materials.get(n) or plain(n, c) for n, c in (("Plate red", RED), ("Plate green", GREEN), ("Plate white", WHITE)))
    parts = f"{prefix} parts"
    centre = 0.66
    ws.box(f"{prefix} plate front", (0.62, 0.02, 0.62), (0, -0.012, centre), parts, red, 0.0)
    ws.box(f"{prefix} plate back", (0.62, 0.02, 0.62), (0, 0.012, centre), parts, green, 0.0)
    ws.box(f"{prefix} I", (0.09, 0.01, 0.4), (0, -0.026, centre), parts, white, 0.0)
    bpy.ops.mesh.primitive_torus_add(location=(0, 0.024, centre), rotation=(HALF_PI, 0, 0), major_radius=0.17, minor_radius=0.04, major_segments=32, minor_segments=6)
    ring = ws._place(bpy.context.active_object, parts, white)
    ring.scale = (1, 1, 0.3)
    ring.name = f"{prefix} O"
    flag = ex.join(list(ws.collection(parts).objects), f"{prefix}_flag")
    _origin(flag, Vector((0, 0, 0)))
    flag.matrix_world = Matrix.Translation(base) @ turn
    DRIVEN[flag.name] = flag
    for state, x, colour in (("closed", -0.25, RED), ("open", 0.25, GREEN)):
        mat = bpy.data.materials.get(f"Lamp {state}") or plain(f"Lamp {state}", colour, 6.0)
        name = f"{prefix}_lamp_{state}"
        # A dome through the box's faces, so it shows from both sides and from above.
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.1, location=p(x, 0, 0.2), segments=16, ring_count=8)
        lamp = ws._place(bpy.context.active_object, "SY lamps", mat)
        lamp.name = lamp.data.name = name
        DRIVEN[name] = lamp


def _origin(obj, point: Vector) -> None:
    ex._select_only([obj])
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    obj.data.transform(Matrix.Translation(-point))
    obj.location = point


# ---------------------------------------------------------------- build and export


def build() -> Mats:
    DRIVEN.clear()
    LINE_ENDS.clear()
    m = Mats()
    compound(m)
    gantry("Landing gantry", X_GANTRY_A, m)
    gantry("Line gantry", X_GANTRY_B, m)
    disconnector("Transformer disconnector", X_DISC_T, m)
    bus(m)
    disconnector("Bus disconnector", X_DISC_B, m)
    breaker(m)
    disconnector("Line disconnector", X_DISC_L, m, earth=True)
    conductors(m)
    outgoing_line(m)
    generator_breaker(m)
    return m


BAKED = {
    YARD: ("sy_ground", 2048, "switchyard"),
    STEEL: ("sy_steel", 2048, "switchyard"),
    EQUIP: ("sy_equipment", 2048, "switchyard"),
    GCB: ("gcb_body", 1024, "gen_breaker"),
    LINE: ("line_body", 512, "outgoing_line"),
}


def fill_gaps(image) -> None:
    """Fill the black between UV islands with the nearest baked colours.

    Lattice bars and tubes unwrap to islands about a pixel wide, so without this their mip levels fade to black.
    """
    size = image.size[0]
    pixels = np.empty(size * size * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    pixels = pixels.reshape(size, size, 4)
    weight = (pixels[..., :3].max(axis=2, keepdims=True) > 0.004).astype(np.float32)
    levels = [(pixels[..., :3] * weight, weight)]
    while levels[-1][0].shape[0] > 1:
        half = levels[-1][0].shape[0] // 2
        levels.append(tuple(a.reshape(half, 2, half, 2, -1).sum(axis=(1, 3)) for a in levels[-1]))
    colour = levels[-1][0] / np.maximum(levels[-1][1], 1e-6)
    for total, count in reversed(levels[:-1]):
        colour = colour.repeat(2, axis=0).repeat(2, axis=1)
        colour = np.where(count > 0, total / np.maximum(count, 1e-6), colour)
    pixels[..., :3] = colour
    image.pixels.foreach_set(pixels.ravel())
    image.save()


def export(out: Path, samples: int, scale: float) -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ws.COLLECTIONS.clear()
    build()
    out.parent.mkdir(parents=True, exist_ok=True)
    tex_dir = Path(tempfile.mkdtemp(prefix="switchyard-textures-"))
    roots = {name: bpy.data.objects.new(name, None) for name in ("switchyard", "gen_breaker", "outgoing_line")}
    for root in roots.values():
        bpy.context.scene.collection.objects.link(root)
    keep = list(roots.values())
    for col, (name, size, root) in BAKED.items():
        obj = ex.join(list(ws.collection(col).objects), name)
        _origin(obj, Vector((0, 0, 0)))
        size = max(256, int(size * scale))
        ex.unwrap(obj, 0.002)
        base_image, mr_image = ex.bake(obj, size, samples, tex_dir)
        fill_gaps(base_image)
        fill_gaps(mr_image)
        ex.baked_material(obj, base_image, mr_image)
        obj.parent = roots[root]
        keep.append(obj)
        print(f"baked {name} at {size}px, {len(obj.data.vertices)} vertices", flush=True)
    for name, obj in DRIVEN.items():
        obj.parent = roots["gen_breaker" if name.startswith("gcb") else "switchyard"]
        keep.append(obj)
    bpy.context.view_layer.update()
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


def preview(path: Path, samples: int, width: int, height: int, view: str) -> None:
    """A Cycles still of the switchyard with the rest of the worksite, before baking."""
    ws.COLLECTIONS.clear()
    ws.build(16.5)
    build()
    for name, obj in DRIVEN.items():
        obj.hide_render = name.endswith("_lamp_open")
    location, target, lens = VIEWS[view]
    ws.camera(location, target, lens)
    ws.render(path, samples, width, height)


VIEWS = {
    "yard": ((-70.0, -22.0, 17.0), (-66.0, 15.0, 3.5), 26.0),
    "breaker": ((-74.6, 4.2, 2.3), (-71.5, 13.5, 3.6), 24.0),
    "gcb": ((-31.0, 5.0, 3.2), (-21.0, 8.2, 2.8), 30.0),
    "site": ((-95.0, -85.0, 42.0), (-22.0, 2.0, 5.0), 30.0),
}


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="write the baked GLB here")
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--scale", type=float, default=1.0, help="texture size multiplier (0.25 for a quick test)")
    parser.add_argument("--preview", type=Path, help="write a Cycles still here instead of (or before) exporting")
    parser.add_argument("--view", choices=sorted(VIEWS), default="yard")
    parser.add_argument("--size", default="1600x900")
    args = parser.parse_args(argv)
    if not args.out and not args.preview:
        parser.error("give --out, --preview or both")
    if args.preview:
        width, height = (int(v) for v in args.size.split("x"))
        preview(args.preview.resolve(), args.samples, width, height, args.view)
    if args.out:
        export(args.out.resolve(), args.samples, args.scale)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:])
