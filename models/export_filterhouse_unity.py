"""Build the inlet filter house as a building you can walk into, and export it for Unity.

The worksite model (``build_worksite.inlet_system``) has the filter house as a closed box on a 13.5 m deck, reached by
a caged ladder. This builds the same inlet system, on the same footprint, with a stair tower up to a wider deck and
a hollow filter house: two access doors on the east face (the one without weather hoods), a U-shaped maintenance
aisle on the dirty-air side between the hooded walls and the filter banks, an inspection bay where the pre-filters
are out and the final filter cartridges show, the filter differential pressure local panel, and lamps. The weather
hoods start above head height so the deck stays clear. The duct down to the compressor bellmouth is as before.

Generic, publicly-informed layout for a static inlet filter house. Not a site or OEM drawing.

The GLB has one node per part Unity drives, all in worksite coordinates:

* ``fh_shell``         columns, bracing, deck, stair tower, walls with the door openings, hoods, inlet duct (baked)
* ``fh_roof``          roof and ceiling, hidden while the operator is inside (baked)
* ``fh_interior``      floor, lining, inlet screens, filter bank housings, panel, light fittings (baked)
* ``fh_filters``       pre-filter pads and the inspection bay's cartridges, one plain material Unity tints as the
                       filters load (illustrative)
* ``fh_ramps``         one plain slope per stair flight, for walking; Unity hides them and keeps their colliders
* ``fh_door_0..1``     door leaves, origin on the hinge line at floor level (baked)
* ``fh_light_*``       empties where Unity puts the aisle lights
* ``fh_filter_panel``  empty in front of the filter ΔP local panel, where the operator's hands go for a filter change

    python models/export_filterhouse_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/filter_house.glb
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

# Same placement as build_worksite.inlet_system.
X0 = -2.0
Z0 = ws.PAD_Z + 0.06
DECK_H = 13.5
D = Z0 + DECK_H  # deck and filter house floor
HALF = 5.25  # half the filter house's outside width
FH_H = 7.5
TOP = D + FH_H
WALL = 0.12
I = HALF - WALL  # inside faces, from the filter house's centre line
AISLE = 1.7  # dirty-air aisle between the hooded walls and the filter banks
BANK = 0.7  # filter bank depth (pre-filter face to clean-air side)
FACE_S, FACE_N = -I + AISLE, I - AISLE  # south and north filter faces (y)
FACE_W = X0 - I + AISLE  # west filter face (x)
EAST_IN = X0 + I  # inside face of the east wall
DOOR_W, DOOR_H = 1.0, 2.2
DOORS = (-(I - AISLE / 2), I - AISLE / 2)  # y of the two east-face doors, one into each aisle end
PLATFORM = 7.0  # half the deck's width
CELL = 0.6  # filter grid
# Stair tower against the deck's south edge: five flights of 15 risers (0.18 m) and 15 goings (0.26 m), switching
# between an outer and an inner lane, with landings at both ends.
RISE, GOING, STEPS = 0.18, 0.26, 15
FLIGHTS = 5
FX0 = -0.6
FX1 = FX0 + STEPS * GOING  # 3.3
LANDING = 1.2
LANES = {"outer": (-9.3, -8.2), "inner": (-8.15, -7.05)}
TOWER_Y0, TOWER_Y1 = -9.3, -6.95
LIGHTS = [(x, DOORS[0]) for x in (-4.5, -0.8, 2.4)] + [(X0 - I + AISLE / 2, 0.0)] + [(x, DOORS[1]) for x in (-4.5, -0.8, 2.4)]
LIGHT_Z = D + 5.4
PANEL_X = (1.7, 2.3)
BAY_X = (0.0, 1.2)  # inspection bay on the south bank, near the door
BAY_ROWS = (1, 2, 3)

SHELL, ROOF, INTERIOR, FILTERS, RAMPS = "FH shell", "FH roof", "FH interior", "FH filters", "FH ramps"


def slab(name, x0, x1, y0, y1, z0, z1, col, mat, bevel=0.0):
    """An axis-aligned box from absolute extents."""
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    return ws.box(name, (x1 - x0, y1 - y0, z1 - z0), ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2), col, mat, bevel)


def plain(name: str, colour, roughness: float):
    """A constant Principled material, exported as is (not baked) so Unity can tint it."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*colour, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = 0.0
    return mat


class Inside:
    def __init__(self) -> None:
        self.lining = ws.painted("Filter house lining", (0.74, 0.76, 0.75), 0.55, 0.2)
        self.floor = ws.painted("Chequer plate floor", (0.36, 0.37, 0.38), 0.45, 0.12)
        self.panel = ws.painted("Local panel RAL 7035", (0.78, 0.79, 0.77), 0.45, 0.04)
        self.lamp = ws.painted("Lamp diffuser", (0.98, 0.97, 0.92), 0.25, 0.0)
        self.screen = ws.painted("Inlet screen", (0.16, 0.17, 0.17), 0.7, 0.3)
        self.housing = ws.painted("Filter frames", (0.55, 0.57, 0.56), 0.5, 0.1)
        self.gauge = ws.painted("Gauge face", (0.95, 0.95, 0.93), 0.3, 0.0)
        self.green = ws.painted("Indicator green", (0.1, 0.75, 0.3), 0.3, 0.0)
        self.amber = ws.painted("Indicator amber", (0.95, 0.6, 0.1), 0.3, 0.0)
        self.media = plain("Filter media", (0.93, 0.92, 0.87), 0.92)
        self.ramp = plain("Walk ramp", (0.5, 0.5, 0.5), 1.0)


# ---------------------------------------------------------------- structure, deck and stair tower


def structure(m: ws.Materials) -> None:
    for i, x in enumerate((X0 - 4.5, X0 + 4.5)):
        for j, y in enumerate((-4.6, 4.6)):
            ws.box(f"Filter house column {i}{j}", (0.45, 0.45, DECK_H), (x, y, Z0 + DECK_H / 2), SHELL, m.structural, 0.01)
    for x in (X0 - 4.5, X0 + 4.5):
        ws.rail(f"Bracing a {x}", (x, -4.6, Z0 + 1), (x, 4.6, D - 1), SHELL, m.structural, 0.09)
        ws.rail(f"Bracing b {x}", (x, 4.6, Z0 + 1), (x, -4.6, D - 1), SHELL, m.structural, 0.09)
    # Deck round the filter house, with a gap in the handrail where the stair tower arrives.
    slab("Deck", X0 - PLATFORM, X0 + PLATFORM, -PLATFORM, PLATFORM, D - 0.05, D, SHELL, m.galvanised)
    for k, x in enumerate((X0 - PLATFORM + 0.3, X0, X0 + PLATFORM - 0.3)):
        slab(f"Deck beam {k}", x - 0.12, x + 0.12, -PLATFORM, PLATFORM, D - 0.45, D - 0.05, SHELL, m.structural)
    gap0, gap1 = FX1, FX1 + LANDING
    edge = X0 + PLATFORM
    ws.guardrail("Deck south a", [(X0 - PLATFORM, -PLATFORM, D), (gap0, -PLATFORM, D)], 1.1, SHELL, m)
    ws.guardrail("Deck", [(gap1, -PLATFORM, D), (edge, -PLATFORM, D), (edge, PLATFORM, D),
                          (X0 - PLATFORM, PLATFORM, D), (X0 - PLATFORM, -PLATFORM, D)], 1.1, SHELL, m)
    slab("Deck toe board", X0 - PLATFORM, edge, PLATFORM - 0.02, PLATFORM, D, D + 0.15, SHELL, m.handrail)


def flight(k: int) -> tuple[str, float, float, float, float]:
    """Lane, start x, end x, start z, end z of flight k (0 = from the ground)."""
    zs = Z0 + k * STEPS * RISE
    if k % 2 == 0:
        return "outer", FX0, FX1, zs, zs + STEPS * RISE
    return "inner", FX1, FX0, zs, zs + STEPS * RISE


def stair_tower(m: ws.Materials, n: Inside) -> None:
    slab("Stair tower foundation", FX0 - LANDING - 0.3, FX1 + LANDING + 0.3, TOWER_Y0 - 0.3, -6.5, 0.0, Z0, SHELL, m.concrete, 0.02)
    for x in (FX0 - LANDING - 0.06, (FX0 + FX1) / 2, FX1 + LANDING + 0.06):
        for y in (TOWER_Y0 - 0.06, TOWER_Y1 + 0.01):
            if y > -7.0 and abs(x - (FX0 + FX1) / 2) < 0.1:
                continue
            ws.box(f"Stair column {x:.2f} {y:.2f}", (0.16, 0.16, D + 1.1 - Z0), (x, y, (Z0 + D + 1.1) / 2), SHELL, m.structural, 0.0)
    for k in range(FLIGHTS):
        lane, xs, xe, zs, ze = flight(k)
        y0, y1 = LANES[lane]
        step = 1 if xe > xs else -1
        for s in range(1, STEPS + 1):
            x_a = xs + step * (s - 1) * GOING
            x_b = xs + step * s * GOING
            z = zs + s * RISE
            slab(f"Tread {k}.{s}", x_a, x_b, y0, y1, z - 0.04, z, SHELL, m.galvanised)
            slab(f"Tread nosing {k}.{s}", x_a, x_a + step * 0.04, y0, y1, z - 0.04, z + 0.005, SHELL, m.handrail)
        for y in (y0, y1):
            ws.rail(f"Stringer {k} {y}", (xs, y, zs - 0.15), (xe, y, ze - 0.15), SHELL, m.structural, 0.05)
            ws.rail(f"Stair handrail {k} {y}", (xs, y, zs + 1.0), (xe, y, ze + 1.0), SHELL, m.handrail)
            ws.rail(f"Stair knee rail {k} {y}", (xs, y, zs + 0.5), (xe, y, ze + 0.5), SHELL, m.handrail)
            for p in range(3):
                t = (p + 0.5) / 3
                x, z = xs + (xe - xs) * t, zs + (ze - zs) * t
                ws.rail(f"Stair post {k} {y} {p}", (x, y, z), (x, y, z + 1.0), SHELL, m.handrail, 0.03)
        # The walkable slope Unity keeps as a collider: through the middle of the treads' rise.
        length = math.hypot(xe - xs, ze - zs)
        angle = math.atan2(ze - zs, abs(xe - xs))
        ramp = ws.box(f"Ramp {k}", (length, y1 - y0, 0.04), ((xs + xe) / 2, (y0 + y1) / 2, (zs + ze) / 2 + 0.07), RAMPS, n.ramp, 0.0,
                      (0, -angle * step, 0))
        ramp.name = f"Ramp {k}"
        # Landing at the top of the flight, across both lanes.
        lx0, lx1 = (FX1, FX1 + LANDING) if step > 0 else (FX0 - LANDING, FX0)
        top = k == FLIGHTS - 1
        slab(f"Landing {k}", lx0, lx1, TOWER_Y0, -PLATFORM + 0.05 if top else TOWER_Y1, ze - 0.05, ze, SHELL, m.galvanised)
        x_end = lx1 if step > 0 else lx0
        ws.guardrail(f"Landing {k} end", [(x_end, TOWER_Y0, ze), (x_end, TOWER_Y1, ze)], 1.1, SHELL, m)
        ws.guardrail(f"Landing {k} outer", [(lx0, TOWER_Y0, ze), (lx1, TOWER_Y0, ze)], 1.1, SHELL, m)
        if not top:
            ws.guardrail(f"Landing {k} inner", [(lx0, TOWER_Y1, ze), (lx1, TOWER_Y1, ze)], 1.1, SHELL, m)
    ws.box("Stair sign", (0.6, 0.03, 0.4), (FX0 - 0.4, TOWER_Y0 - 0.12, Z0 + 1.6), SHELL, m.handrail, 0.0)


# ---------------------------------------------------------------- filter house shell


def walls(m: ws.Materials) -> None:
    x_w, x_e = X0 - HALF, X0 + HALF
    # West, north and south walls are solid behind the hoods.
    slab("Wall west", x_w, x_w + WALL, -HALF, HALF, D, TOP, SHELL, m.filter_house, 0.02)
    for side in (-1, 1):
        slab(f"Wall {side}", x_w + WALL, x_e - WALL, side * HALF, side * I, D, TOP, SHELL, m.filter_house, 0.02)
    # East wall with the two doors.
    edges = [-HALF]
    for y in DOORS:
        edges += [y - DOOR_W / 2, y + DOOR_W / 2]
    edges.append(HALF)
    for i in range(0, len(edges), 2):
        slab(f"Wall east {i}", x_e - WALL, x_e, edges[i], edges[i + 1], D, TOP, SHELL, m.filter_house, 0.02)
    for k, y in enumerate(DOORS):
        slab(f"Wall east lintel {k}", x_e - WALL, x_e, y - DOOR_W / 2, y + DOOR_W / 2, D + DOOR_H, TOP, SHELL, m.filter_house)
        for s in (-1, 1):
            fy = y + s * (DOOR_W / 2 + 0.04)
            slab(f"Door frame {k} {s}", x_e - 0.02, x_e + 0.05, fy - 0.05, fy + 0.05, D, D + DOOR_H + 0.06, SHELL, m.enclosure_trim)
        slab(f"Door frame {k} top", x_e - 0.02, x_e + 0.05, y - DOOR_W / 2 - 0.09, y + DOOR_W / 2 + 0.09, D + DOOR_H, D + DOOR_H + 0.1,
             SHELL, m.enclosure_trim)
        ws.box(f"Door lamp {k}", (0.12, 0.25, 0.12), (x_e + 0.08, y, D + DOOR_H + 0.35), SHELL, m.dark, 0.01)
        slab(f"Door threshold {k}", x_e - WALL, x_e + 0.3, y - DOOR_W / 2, y + DOOR_W / 2, D, D + 0.02, SHELL, m.galvanised)
    # Weather hoods on the three inlet faces, from above head height on the deck.
    for row in range(4):
        z = D + 2.7 + row * 1.2
        for face, (dx, dy, rot) in {"west": (-HALF - 0.45, 0, 0), "north": (0, HALF + 0.45, 90), "south": (0, -HALF - 0.45, -90)}.items():
            for k in range(4):
                offset = -3.9 + k * 2.6
                x = X0 + dx + (offset if face != "west" else 0)
                y = dy + (offset if face == "west" else 0)
                ws.box(f"Hood {face} {row}.{k}", (0.9, 2.4, 0.08), (x, y, z), SHELL, m.hood, 0.0, (0, math.radians(-35), math.radians(rot)))
                ws.box(f"Hood cheek {face} {row}.{k}", (0.9, 0.05, 0.6), (x, y + 1.2 if face == "west" else y, z - 0.25), SHELL, m.hood, 0.0,
                       (0, 0, math.radians(rot)))
    # Drain trough under the hoods.
    for face, (x0, x1, y0, y1) in {"west": (x_w - 0.9, x_w, -HALF, HALF), "north": (x_w, x_e, HALF, HALF + 0.9),
                                   "south": (x_w, x_e, -HALF - 0.9, -HALF)}.items():
        slab(f"Hood drain {face}", x0, x1, y0, y1, D + 2.15, D + 2.25, SHELL, m.enclosure_trim)


def roof(m: ws.Materials) -> None:
    ws.box("Filter house roof", (2 * HALF + 0.4, 2 * HALF + 0.4, 0.3), (X0, 0, TOP + 0.15), ROOF, m.enclosure_trim, 0.02)
    slab("Ceiling", X0 - I, X0 + I, -I, I, TOP - 0.03, TOP, ROOF, m.filter_house)


def inlet_duct(m: ws.Materials) -> None:
    """Transition, silencer and elbow down into the compressor plenum, as on the worksite model."""
    ws.box("Inlet transition", (4.2, 4.2, 2.6), (X0, 0, D - 1.3), SHELL, m.duct, 0.04)
    ws.box("Inlet silencer duct", (3.6, 3.6, DECK_H - 7.2), (X0, 0, Z0 + 7.2 + (DECK_H - 7.2) / 2 - 2.6 + 1.3), SHELL, m.duct, 0.04)
    for k in range(3):
        ws.box(f"Duct flange {k}", (3.9, 3.9, 0.18), (X0, 0, Z0 + 7.6 + k * 1.6), SHELL, m.enclosure_trim, 0.01)
    ws.box("Inlet plenum", (4.4, 6.6, 2.4), (X0 + 1.0, 0, Z0 + 6.6 + 1.0), SHELL, m.duct, 0.04)


# ---------------------------------------------------------------- inside


def lining(n: Inside, m: ws.Materials) -> None:
    slab("Floor", X0 - I, X0 + I, -I, I, D, D + 0.02, INTERIOR, n.floor)
    slab("Lining west", X0 - I, X0 - I + 0.03, -I, I, D, TOP - 0.03, INTERIOR, n.lining)
    for side in (-1, 1):
        slab(f"Lining {side}", X0 - I + 0.03, EAST_IN, side * I, side * (I - 0.03), D, TOP - 0.03, INTERIOR, n.lining)
    # The inlet openings behind the hoods, seen from inside as dark screens.
    for row in range(4):
        z = D + 2.45 + row * 1.2
        for k in range(4):
            offset = -3.9 + k * 2.6
            slab(f"Inlet screen west {row}.{k}", X0 - I + 0.03, X0 - I + 0.05, offset - 1.1, offset + 1.1, z, z + 0.75, INTERIOR, n.screen)
            for side in (-1, 1):
                slab(f"Inlet screen {side} {row}.{k}", X0 + offset - 1.1, X0 + offset + 1.1, side * (I - 0.03), side * (I - 0.05), z, z + 0.75,
                     INTERIOR, n.screen)
    # Walkway line along the aisle.
    for side in (-1, 1):
        y = side * (I - AISLE / 2)
        slab(f"Aisle line {side}", FACE_W, EAST_IN - 0.1, y - 0.02, y + 0.02, D + 0.02, D + 0.025, INTERIOR, m.handrail)


def bank_cells(length: float) -> list[float]:
    """Centres of the filter cells along a bank, measured from its start."""
    count = int(length // CELL)
    pad = (length - count * CELL) / 2
    return [pad + (k + 0.5) * CELL for k in range(count)]


ROWS = int((FH_H - 0.6) // CELL)


def in_bay(x: float, row: int) -> bool:
    return BAY_X[0] <= x <= BAY_X[1] and row in BAY_ROWS


def filter_banks(n: Inside, m: ws.Materials) -> None:
    z_base = D + 0.35
    # Housings: the clean-air side behind each face, floor to ceiling.
    for side, face in ((-1, FACE_S), (1, FACE_N)):
        slab(f"Bank housing {side}", FACE_W, EAST_IN, face, face - side * BANK, D, TOP - 0.03, INTERIOR, n.housing)
    slab("Bank housing west", FACE_W, FACE_W + BANK, FACE_S, FACE_N, D, TOP - 0.03, INTERIOR, n.housing)
    slab("Bank plinth west", FACE_W - 0.15, FACE_W, FACE_S, FACE_N, D, z_base, INTERIOR, m.structural)
    for side, face in ((-1, FACE_S), (1, FACE_N)):
        slab(f"Bank plinth {side}", FACE_W - 0.15, EAST_IN, face, face + side * 0.15, D, z_base, INTERIOR, m.structural)
    # Pre-filter pads on the dirty side, one per cell, standing proud of the frame.
    proud = 0.1
    length = EAST_IN - FACE_W
    for row in range(ROWS):
        z = z_base + row * CELL
        for c, offset in enumerate(bank_cells(length)):
            x = FACE_W + offset
            for side, face in ((-1, FACE_S), (1, FACE_N)):
                if side < 0 and in_bay(x, row):
                    continue
                slab(f"Pre-filter {side} {row}.{c}", x - CELL / 2 + 0.03, x + CELL / 2 - 0.03, face, face + side * proud, z + 0.03, z + CELL - 0.03,
                     FILTERS, n.media)
        for c, offset in enumerate(bank_cells(FACE_N - FACE_S)):
            y = FACE_S + offset
            slab(f"Pre-filter west {row}.{c}", FACE_W - proud, FACE_W, y - CELL / 2 + 0.03, y + CELL / 2 - 0.03, z + 0.03, z + CELL - 0.03,
                 FILTERS, n.media)
    # Frame grid over the faces.
    for side, face in ((-1, FACE_S), (1, FACE_N)):
        y = face + side * (proud + 0.01)
        for row in range(ROWS + 1):
            z = z_base + row * CELL
            slab(f"Frame rail {side} {row}", FACE_W, EAST_IN, y - 0.015, y + 0.015, z - 0.02, z + 0.02, INTERIOR, n.housing)
    for row in range(ROWS + 1):
        z = z_base + row * CELL
        slab(f"Frame rail west {row}", FACE_W - proud - 0.025, FACE_W - proud + 0.005, FACE_S, FACE_N, z - 0.02, z + 0.02, INTERIOR, n.housing)
    # Inspection bay: pre-filters out, the final filter cartridges behind them showing, framed in yellow.
    for row in BAY_ROWS:
        z = z_base + row * CELL
        for offset in bank_cells(length):
            x = FACE_W + offset
            if not in_bay(x, row):
                continue
            slab(f"Bay tube sheet {row} {x:.2f}", x - CELL / 2, x + CELL / 2, FACE_S + 0.25, FACE_S + 0.28, z, z + CELL, INTERIOR, m.galvanised)
            for dx in (-0.14, 0.14):
                for dz in (0.16, 0.44):
                    ws.cylinder(f"Cartridge {row} {x:.2f} {dx} {dz}", 0.12, 0.25, (x + dx, FACE_S + 0.125, z + dz), FILTERS, n.media,
                                rotation=(math.pi / 2, 0, 0), vertices=16)
    bay_x0 = min(FACE_W + o - CELL / 2 for o in bank_cells(length) if BAY_X[0] <= FACE_W + o <= BAY_X[1])
    bay_x1 = max(FACE_W + o + CELL / 2 for o in bank_cells(length) if BAY_X[0] <= FACE_W + o <= BAY_X[1])
    bz0, bz1 = z_base + BAY_ROWS[0] * CELL, z_base + (BAY_ROWS[-1] + 1) * CELL
    y = FACE_S - proud - 0.02
    for name, (a, b, c, d) in {"bottom": (bay_x0, bay_x1, bz0 - 0.04, bz0), "top": (bay_x0, bay_x1, bz1, bz1 + 0.04),
                               "left": (bay_x0 - 0.04, bay_x0, bz0, bz1), "right": (bay_x1, bay_x1 + 0.04, bz0, bz1)}.items():
        slab(f"Bay frame {name}", a, b, y - 0.02, y + 0.02, c, d, INTERIOR, m.handrail)


def fittings(n: Inside, m: ws.Materials) -> None:
    # Bulkhead lights high on the outer walls of the aisles, and on the west wall.
    for k, (x, y) in enumerate(LIGHTS):
        if abs(y) > 1:
            wall = math.copysign(I - 0.03, y)
            slab(f"Light body {k}", x - 0.35, x + 0.35, wall, wall - math.copysign(0.12, y), LIGHT_Z - 0.09, LIGHT_Z + 0.09, INTERIOR, m.dark, 0.01)
            slab(f"Light lens {k}", x - 0.3, x + 0.3, wall - math.copysign(0.12, y), wall - math.copysign(0.14, y), LIGHT_Z - 0.06, LIGHT_Z + 0.06,
                 INTERIOR, n.lamp)
        else:
            wall = X0 - I + 0.03
            slab(f"Light body {k}", wall, wall + 0.12, y - 0.35, y + 0.35, LIGHT_Z - 0.09, LIGHT_Z + 0.09, INTERIOR, m.dark, 0.01)
            slab(f"Light lens {k}", wall + 0.12, wall + 0.14, y - 0.3, y + 0.3, LIGHT_Z - 0.06, LIGHT_Z + 0.06, INTERIOR, n.lamp)
    # Cable tray along the outer walls under the lights.
    for side in (-1, 1):
        wall = side * (I - 0.03)
        slab(f"Cable tray {side}", FACE_W, EAST_IN - 0.2, wall, wall - side * 0.25, LIGHT_Z - 0.6, LIGHT_Z - 0.55, INTERIOR, m.galvanised)
    # Filter differential pressure local panel on the south wall near the door, with its impulse lines into the banks.
    wall = -(I - 0.03)
    x0, x1 = PANEL_X
    slab("Filter dP panel", x0, x1, wall, wall + 0.22, D + 0.8, D + 1.9, INTERIOR, n.panel, 0.01)
    slab("Filter dP panel plinth", x0 - 0.02, x1 + 0.02, wall, wall + 0.24, D + 0.02, D + 0.8, INTERIOR, m.structural)
    ws.cylinder("Filter dP gauge", 0.13, 0.04, ((x0 + x1) / 2, wall + 0.24, D + 1.5), INTERIOR, n.gauge, rotation=(math.pi / 2, 0, 0), vertices=32)
    ws.cylinder("Filter dP gauge bezel", 0.145, 0.03, ((x0 + x1) / 2, wall + 0.23, D + 1.5), INTERIOR, m.dark, rotation=(math.pi / 2, 0, 0),
                vertices=32)
    for k, mat in enumerate((n.green, n.amber)):
        ws.cylinder(f"Filter dP lamp {k}", 0.025, 0.03, (x0 + 0.17 + k * 0.26, wall + 0.235, D + 1.15), INTERIOR, mat,
                    rotation=(math.pi / 2, 0, 0), vertices=16)
    slab("Filter dP label", x0 + 0.1, x1 - 0.1, wall + 0.22, wall + 0.225, D + 1.75, D + 1.83, INTERIOR, m.handrail)
    for k, x in enumerate((x0 + 0.12, x1 - 0.12)):
        ws.rail(f"Impulse line riser {k}", (x, wall + 0.11, D + 1.9), (x, wall + 0.11, D + 2.3), INTERIOR, m.galvanised, 0.012)
        ws.rail(f"Impulse line run {k}", (x, wall + 0.11, D + 2.3), (x, FACE_S - 0.1 - k * 0.12, D + 2.3), INTERIOR, m.galvanised, 0.012)


# ---------------------------------------------------------------- doors and markers


def doors(m: ws.Materials) -> None:
    x_out = X0 + HALF
    for k, y in enumerate(DOORS):
        col = f"FH door {k}"
        face = (x_out + 0.01, x_out + 0.06)
        slab(f"Door leaf {k}", *face, y - DOOR_W / 2 + 0.03, y + DOOR_W / 2 - 0.03, D + 0.03, D + DOOR_H - 0.03, col, m.door, 0.008)
        slab(f"Door window {k}", x_out + 0.005, x_out + 0.065, y - 0.15, y + 0.15, D + 1.65, D + 1.95, col, m.dark)
        slab(f"Door handle {k}", x_out + 0.06, x_out + 0.11, y + DOOR_W / 2 - 0.22, y + DOOR_W / 2 - 0.13, D + 1.0, D + 1.04, col, m.galvanised)
        slab(f"Door sign {k}", x_out + 0.06, x_out + 0.065, y - 0.22, y + 0.22, D + 1.25, D + 1.5, col, m.handrail)
        leaf = ex.join(list(ws.collection(col).objects), f"fh_door_{k}")
        bpy.context.scene.cursor.location = (x_out + 0.035, y - DOOR_W / 2 + 0.03, D)
        ex._select_only([leaf])
        bpy.ops.object.origin_set(type="ORIGIN_CURSOR")


def empty(name: str, location):
    obj = bpy.data.objects.new(name, None)
    obj.location = location
    ws.collection("FH markers").objects.link(obj)
    return obj


def markers() -> None:
    for k, (x, y) in enumerate(LIGHTS):
        empty(f"fh_light_{k}", (x, y, LIGHT_Z - 0.3))
    empty("fh_filter_panel", ((PANEL_X[0] + PANEL_X[1]) / 2, -(I - 0.6), D + 1.3))


# ---------------------------------------------------------------- build and export


def build() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ws.COLLECTIONS.clear()
    m = ws.Materials()
    n = Inside()
    structure(m)
    stair_tower(m, n)
    walls(m)
    roof(m)
    inlet_duct(m)
    lining(n, m)
    filter_banks(n, m)
    fittings(n, m)
    doors(m)
    markers()


BAKED = {SHELL: ("fh_shell", 2048), ROOF: ("fh_roof", 512), INTERIOR: ("fh_interior", 2048)}


def export(out: Path, samples: int, scale: float) -> None:
    build()
    out.parent.mkdir(parents=True, exist_ok=True)
    tex_dir = out.parent / "baked"
    tex_dir.mkdir(exist_ok=True)
    baked = [(ex.join(list(ws.collection(col).objects), name), max(256, int(size * scale))) for col, (name, size) in BAKED.items()]
    baked += [(bpy.data.objects[f"fh_door_{k}"], max(256, int(512 * scale))) for k in range(len(DOORS))]
    for obj, size in baked:
        ex.unwrap(obj, 0.004)
        base_image, mr_image = ex.bake(obj, size, samples, tex_dir)
        ex.baked_material(obj, base_image, mr_image)
        print(f"baked {obj.name} at {size}px", flush=True)
    plain_nodes = [ex.join(list(ws.collection(FILTERS).objects), "fh_filters"), ex.join(list(ws.collection(RAMPS).objects), "fh_ramps")]
    keep = [obj for obj, _ in baked] + plain_nodes + list(ws.collection("FH markers").objects)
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
