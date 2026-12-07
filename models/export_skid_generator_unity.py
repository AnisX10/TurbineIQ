"""Build the fuel gas skid and the generator in detail, and export each for Unity.

The worksite model (``build_worksite.fuel_gas_skid`` and ``build_worksite.generator``) has both as a few boxes and
cylinders. This builds them on the same footprints, in worksite coordinates, with the parts an operator would
recognise:

Fuel gas skid (``fuel_gas_skid.glb``), gas flowing west to east along the header the twin's flow pulses follow
(y 12.8, z 1.32, x 2.4 to 9.6, then up the riser at x 9.6 and over to the package):

* inlet emergency shut-off valve with its actuator, then two vertical filter separators (duty and standby) with
  quick-opening closures, sight glasses and drain lines
* electric gas heater (horizontal shell, element flange and terminal box)
* ultrasonic meter run (flow conditioner, spool with transducer bosses, meter electronics)
* pressure control valve (globe body, yoke and diaphragm actuator) and the fuel control valve station
* checker-plate deck, kerb and handrail, sunshade canopy on four posts, junction box, pressure and temperature
  gauges, vent stack

Generator (``generator.glb``), shaft along x, driven from the load gear at the east end:

* enclosure with ventilation inlet and outlet housings, louvres, access doors and a terminal box with the isolated
  phase bus duct leaving it
* an open coupling guard between the load gear and the generator, and the brushless exciter at the west (non-drive)
  end behind a bar guard, so the shaft can be seen turning
* ``gen_rotor``: shaft ends, coupling hubs and bolts, exciter fan. Its origin sits on the shaft axis, so Unity
  spins it while the unit runs

Generic, publicly-informed layouts for a fuel gas conditioning skid and an air-cooled generator in a heavy-duty
simple-cycle unit. Not a site or OEM drawing.

Nodes (all in worksite coordinates):

* ``fgs_body``     the whole skid (baked)
* ``gen_shell``    enclosure, exciter housing, guards, terminal box, bus duct start (baked)
* ``gen_rotor``    rotating parts, origin on the shaft axis (baked)

    python models/export_skid_generator_unity.py --out-dir unity/TurbineIQSite/Assets/TurbineIQ/Models
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_worksite as ws  # noqa: E402
import export_worksite_unity as ex  # noqa: E402

HALF_PI = math.pi / 2
ALONG_X = (0.0, HALF_PI, 0.0)  # a cylinder's axis turned onto x
ALONG_Y = (HALF_PI, 0.0, 0.0)

# ---------------------------------------------------------------- fuel gas skid

SKID = "FGS body"
SX, SY, SZ = 6.0, 14.0, 0.12  # skid centre and ground level, as build_worksite.fuel_gas_skid
DECK = SZ + 0.3
HEADER_Y, HEADER_Z = SY - 1.2, SZ + 1.2  # the gas header the flow pulses follow
HEADER_X0, HEADER_X1 = SX - 3.6, SX + 3.6
PIPE_R = 0.12


def flange(name, x, y, z, col, mat, axis=ALONG_X, r=PIPE_R * 1.9, t=0.06):
    ws.cylinder(name, r, t, (x, y, z), col, mat, rotation=axis, vertices=24)


def gauge(name, location, col, m, up=0.35):
    x, y, z = location
    ws.rail(f"{name} stem", (x, y, z), (x, y, z + up), col, m.galvanised, 0.018)
    ws.cylinder(f"{name} dial", 0.09, 0.05, (x, y - 0.03, z + up + 0.09), col, m.galvanised, rotation=ALONG_Y, vertices=20)
    ws.cylinder(f"{name} face", 0.075, 0.01, (x, y - 0.06, z + up + 0.09), col, m.enclosure, rotation=ALONG_Y, vertices=20)


def ball_valve(name, x, col, m, actuated: bool):
    """In-line ball valve on the header: body, flanges, and an actuator (or a lever)."""
    ws.cylinder(f"{name} body", 0.22, 0.45, (x, HEADER_Y, HEADER_Z), col, m.structural, rotation=ALONG_X, vertices=24)
    for dx in (-0.25, 0.25):
        flange(f"{name} flange {dx:+}", x + dx, HEADER_Y, HEADER_Z, col, m.structural)
    if actuated:
        ws.box(f"{name} bonnet", (0.18, 0.18, 0.25), (x, HEADER_Y, HEADER_Z + 0.32), col, m.structural, 0.01)
        ws.cylinder(f"{name} actuator", 0.2, 0.9, (x, HEADER_Y, HEADER_Z + 0.62), col, m.handrail, rotation=ALONG_X, vertices=24)
        ws.box(f"{name} solenoid", (0.16, 0.12, 0.2), (x + 0.25, HEADER_Y - 0.2, HEADER_Z + 0.62), col, m.dark, 0.01)
    else:
        ws.rail(f"{name} lever", (x, HEADER_Y, HEADER_Z + 0.24), (x + 0.45, HEADER_Y, HEADER_Z + 0.28), col, m.handrail, 0.02)


def skid_deck(m) -> None:
    col = SKID
    ws.box("Skid frame", (8.0, 3.6, 0.3), (SX, SY, SZ + 0.15), col, m.structural, 0.01)
    ws.box("Checker plate", (7.8, 3.4, 0.03), (SX, SY, DECK + 0.015), col, m.galvanised, 0.0)
    for k, (dx, dy) in enumerate(((-3.85, -1.65), (3.85, -1.65), (-3.85, 1.65), (3.85, 1.65))):
        ws.box(f"Lifting lug {k}", (0.12, 0.04, 0.22), (SX + dx, SY + dy, SZ + 0.38), col, m.handrail, 0.01)
    # Handrail on the north and the two ends; the south side (header side) is open for access.
    n = SY + 1.7
    ws.guardrail("Skid rail N", [(SX - 3.9, n, DECK), (SX + 3.9, n, DECK)], 1.1, col, m, post_spacing=1.95)
    ws.guardrail("Skid rail W", [(SX - 3.9, SY - 0.6, DECK), (SX - 3.9, n, DECK)], 1.1, col, m)
    ws.guardrail("Skid rail E", [(SX + 3.9, SY - 0.2, DECK), (SX + 3.9, n, DECK)], 1.1, col, m)
    # Sunshade canopy.
    for k, (dx, dy) in enumerate(((-3.7, -1.55), (3.7, -1.55), (-3.7, 1.55), (3.7, 1.55))):
        ws.box(f"Canopy post {k}", (0.12, 0.12, 4.0), (SX + dx, SY + dy, DECK + 2.0), col, m.structural, 0.0)
    for side in (-1, 1):
        ws.box(f"Canopy beam {side}", (7.8, 0.16, 0.2), (SX, SY + side * 1.55, DECK + 4.05), col, m.structural, 0.0)
    for k in range(6):
        ws.box(f"Canopy purlin {k}", (0.08, 3.4, 0.1), (SX - 3.5 + k * 1.4, SY, DECK + 4.2), col, m.structural, 0.0)
    ws.box("Canopy sheet", (8.2, 3.9, 0.04), (SX, SY, DECK + 4.27), col, m.galvanised, 0.0, rotation=(0.05, 0, 0))


def header_pipe(m) -> None:
    col = SKID
    # The header is broken by the equipment; straight runs between them.
    runs = [(HEADER_X0, 3.1), (3.9, 4.75), (6.0, 6.35), (8.65, HEADER_X1)]
    for k, (a, b) in enumerate(runs):
        ws.rail(f"Header run {k}", (a, HEADER_Y, HEADER_Z), (b, HEADER_Y, HEADER_Z), col, m.handrail, PIPE_R)
    # Inlet from the pipeline: up through the deck at the west end.
    ws.rail("Inlet riser", (HEADER_X0, HEADER_Y, -0.2), (HEADER_X0, HEADER_Y, HEADER_Z), col, m.handrail, PIPE_R)
    ws.cylinder("Inlet elbow", PIPE_R * 1.15, PIPE_R * 2.4, (HEADER_X0, HEADER_Y, HEADER_Z), col, m.handrail, vertices=20)
    # Riser and line to the package (same path as the worksite model and the flow pulses).
    ws.rail("Gas line riser", (HEADER_X1, HEADER_Y, HEADER_Z), (HEADER_X1, HEADER_Y, 5.2), col, m.handrail, PIPE_R)
    ws.rail("Gas line to package", (HEADER_X1, HEADER_Y, 5.2), (HEADER_X1, 3.4, 5.2), col, m.handrail, PIPE_R)
    for k, (x, y, z) in enumerate(((HEADER_X1, HEADER_Y, HEADER_Z), (HEADER_X1, HEADER_Y, 5.2))):
        ws.cylinder(f"Line elbow {k}", PIPE_R * 1.15, PIPE_R * 2.4, (x, y, z), col, m.handrail, vertices=20)
    # Pipe supports.
    for k, x in enumerate((2.8, 5.4, 7.6, 9.3)):
        ws.box(f"Pipe support {k}", (0.12, 0.3, HEADER_Z - DECK - PIPE_R), (x, HEADER_Y, (DECK + HEADER_Z - PIPE_R) / 2), col, m.structural, 0.0)
    for k, y in enumerate((10.5, 7.5, 4.6)):
        ws.box(f"Line support {k}", (0.18, 0.18, 5.0), (HEADER_X1 + 0.3, y, 2.5), col, m.structural, 0.0)
        ws.box(f"Line support arm {k}", (0.5, 0.14, 0.12), (HEADER_X1 + 0.15, y, 5.2 - PIPE_R - 0.06), col, m.structural, 0.0)


def filter_separators(m) -> None:
    col = SKID
    for k, (x, h) in enumerate(((3.4, 3.2), (4.45, 3.2))):
        y = SY - 0.05
        base = DECK + 0.25
        for leg in range(4):
            a = leg * HALF_PI + math.pi / 4
            ws.box(f"Separator {k} leg {leg}", (0.08, 0.08, 0.5), (x + 0.42 * math.cos(a), y + 0.42 * math.sin(a), DECK + 0.25), col, m.structural, 0.0)
        ws.cylinder(f"Separator {k} shell", 0.5, h, (x, y, base + h / 2), col, m.enclosure, vertices=40)
        ws.cylinder(f"Separator {k} bottom head", 0.5, 0.25, (x, y, base), col, m.enclosure, vertices=40)
        ws.cylinder(f"Separator {k} closure", 0.58, 0.18, (x, y, base + h + 0.05), col, m.structural, vertices=40)
        ws.cylinder(f"Separator {k} closure hub", 0.18, 0.2, (x, y, base + h + 0.22), col, m.structural, vertices=20)
        ws.rail(f"Separator {k} davit", (x + 0.55, y + 0.3, base + h - 0.6), (x + 0.55, y + 0.3, base + h + 0.7), col, m.structural, 0.04)
        ws.rail(f"Separator {k} davit arm", (x + 0.55, y + 0.3, base + h + 0.7), (x, y, base + h + 0.7), col, m.structural, 0.035)
        # Nozzles to and from the header.
        for j, z in enumerate((HEADER_Z + 0.9, HEADER_Z)):
            ws.rail(f"Separator {k} nozzle {j}", (x, y - 0.5, z), (x, HEADER_Y, z), col, m.handrail, PIPE_R * 0.8)
            flange(f"Separator {k} nozzle flange {j}", x, y - 0.55, z, col, m.structural, axis=ALONG_Y)
        # Level gauge (sight glass) and the drain to the closed drain header.
        ws.box(f"Separator {k} level glass", (0.06, 0.06, 0.8), (x - 0.42, y - 0.32, base + 0.6), col, m.dark, 0.0)
        ws.rail(f"Separator {k} drain", (x, y, base - 0.12), (x, y + 1.2, DECK + 0.1), col, m.galvanised, 0.03)
        gauge(f"Separator {k} DP gauge", (x + 0.35, y - 0.4, base + 1.6), col, m)
    ws.rail("Drain header", (3.0, SY + 1.2, DECK + 0.1), (5.0, SY + 1.2, DECK + 0.1), col, m.galvanised, 0.05)
    # Inlet tie-in: the header bypasses up to the separators (duty, standby) via the nozzles above.
    ws.rail("Separator manifold", (3.1, HEADER_Y, HEADER_Z + 0.9), (4.6, HEADER_Y, HEADER_Z + 0.9), col, m.handrail, PIPE_R * 0.8)
    ws.rail("Separator manifold down", (3.1, HEADER_Y, HEADER_Z), (3.1, HEADER_Y, HEADER_Z + 0.9), col, m.handrail, PIPE_R * 0.8)


def heater(m) -> None:
    col = SKID
    x0, x1 = 4.75, 6.0
    ws.cylinder("Heater shell", 0.42, x1 - x0, ((x0 + x1) / 2, HEADER_Y, HEADER_Z + 0.25), col, m.enclosure, rotation=ALONG_X, vertices=40)
    for k, x in enumerate((x0, x1)):
        ws.cylinder(f"Heater head {k}", 0.46, 0.08, (x, HEADER_Y, HEADER_Z + 0.25), col, m.structural, rotation=ALONG_X, vertices=40)
    ws.cylinder("Heater element flange", 0.3, 0.1, (x0 - 0.08, HEADER_Y + 0.1, HEADER_Z + 0.4), col, m.structural, rotation=ALONG_X, vertices=24)
    ws.box("Heater terminal box", (0.6, 0.6, 0.7), (x0 + 0.5, HEADER_Y + 0.6, HEADER_Z + 0.9), col, m.door, 0.02)
    ws.rail("Heater conduit", (x0 + 0.5, HEADER_Y + 0.6, HEADER_Z + 1.25), (x0 + 0.5, SY + 1.4, DECK + 3.2), col, m.galvanised, 0.03)
    for k, x in enumerate((x0 + 0.3, x1 - 0.3)):
        ws.box(f"Heater saddle {k}", (0.18, 0.7, HEADER_Z + 0.25 - DECK - 0.3), (x, HEADER_Y, (DECK + HEADER_Z - 0.05) / 2), col, m.structural, 0.0)
    gauge("Heater outlet TT", (x1 + 0.2, HEADER_Y, HEADER_Z + PIPE_R), col, m)


def meter_run(m) -> None:
    col = SKID
    x0, x1 = 6.35, 8.15
    ws.rail("Meter run", (x0, HEADER_Y, HEADER_Z), (x1, HEADER_Y, HEADER_Z), col, m.galvanised, PIPE_R * 1.05)
    for k, x in enumerate((x0, x0 + 0.5, x1 - 0.6, x1)):
        flange(f"Meter flange {k}", x, HEADER_Y, HEADER_Z, col, m.structural)
    ws.cylinder("Flow conditioner", PIPE_R * 1.6, 0.08, (x0 + 0.25, HEADER_Y, HEADER_Z), col, m.structural, rotation=ALONG_X, vertices=24)
    ws.cylinder("USM spool", 0.2, 0.55, (x1 - 0.95, HEADER_Y, HEADER_Z), col, m.galvanised, rotation=ALONG_X, vertices=32)
    for k, a in enumerate((0.6, 2.2, 3.6, 5.2)):
        ws.cylinder(f"USM transducer {k}", 0.045, 0.16, (x1 - 0.95, HEADER_Y + 0.22 * math.cos(a), HEADER_Z + 0.22 * math.sin(a)), col, m.structural, rotation=(a + HALF_PI, 0, 0), vertices=12)
    ws.box("Meter electronics", (0.3, 0.22, 0.35), (x1 - 0.95, HEADER_Y, HEADER_Z + 0.45), col, m.door, 0.02)
    gauge("Meter run PT", (x1 - 0.35, HEADER_Y, HEADER_Z + PIPE_R), col, m)
    gauge("Meter run TT", (x0 + 0.8, HEADER_Y, HEADER_Z + PIPE_R), col, m)
    ws.box("Metering cabinet", (1.2, 0.7, 2.0), (x1 - 0.6, SY + 1.0, DECK + 1.0), col, m.door, 0.03)
    ws.box("Metering cabinet sunshield", (1.4, 0.9, 0.05), (x1 - 0.6, SY + 1.0, DECK + 2.1), col, m.galvanised, 0.0)


def control_valves(m) -> None:
    col = SKID
    for k, x in enumerate((8.4, 9.15)):
        name = "PCV" if k == 0 else "FCV"
        ws.box(f"{name} body", (0.36, 0.36, 0.36), (x, HEADER_Y, HEADER_Z), col, m.structural, 0.04)
        for dx in (-0.21, 0.21):
            flange(f"{name} flange {dx:+}", x + dx, HEADER_Y, HEADER_Z, col, m.structural)
        ws.rail(f"{name} yoke a", (x - 0.1, HEADER_Y, HEADER_Z + 0.18), (x - 0.1, HEADER_Y, HEADER_Z + 0.7), col, m.structural, 0.025)
        ws.rail(f"{name} yoke b", (x + 0.1, HEADER_Y, HEADER_Z + 0.18), (x + 0.1, HEADER_Y, HEADER_Z + 0.7), col, m.structural, 0.025)
        ws.rail(f"{name} stem", (x, HEADER_Y, HEADER_Z + 0.18), (x, HEADER_Y, HEADER_Z + 0.7), col, m.galvanised, 0.012)
        ws.cylinder(f"{name} diaphragm case", 0.3, 0.22, (x, HEADER_Y, HEADER_Z + 0.82), col, m.handrail, vertices=32)
        ws.box(f"{name} positioner", (0.16, 0.14, 0.2), (x + 0.12, HEADER_Y - 0.2, HEADER_Z + 0.5), col, m.dark, 0.01)
    ball_valve("ESD valve", 2.75, SKID, m, actuated=True)


def skid_extras(m) -> None:
    col = SKID
    ws.box("Junction box", (0.5, 0.25, 0.6), (SX - 3.2, SY + 1.45, DECK + 1.2), col, m.door, 0.02)
    ws.box("Junction box stand", (0.06, 0.06, 1.0), (SX - 3.2, SY + 1.6, DECK + 0.5), col, m.structural, 0.0)
    ws.rail("Vent stack", (SX + 2.2, SY + 1.4, DECK), (SX + 2.2, SY + 1.4, DECK + 5.4), col, m.galvanised, 0.05)
    ws.cylinder("Vent stack cap", 0.09, 0.15, (SX + 2.2, SY + 1.4, DECK + 5.45), col, m.dark, vertices=16)
    ws.rail("Vent line", (SX + 2.2, SY + 1.4, DECK + 1.6), (SX + 2.2, HEADER_Y + 0.2, DECK + 1.6), col, m.galvanised, 0.03)
    ws.box("Skid nameplate", (0.4, 0.02, 0.25), (SX - 3.0, SY - 1.79, DECK - 0.05), col, m.galvanised, 0.0)


def build_skid(m) -> None:
    skid_deck(m)
    header_pipe(m)
    filter_separators(m)
    heater(m)
    meter_run(m)
    control_valves(m)
    skid_extras(m)


# ---------------------------------------------------------------- generator

SHELL = "GEN shell"
ROTOR = "GEN rotor"
GZ = ws.PAD_Z + 0.06  # enclosure floor, as build_worksite.generator
# The west end stays where the worksite model has it; the enclosure is 2 m shorter, which opens a bay for the
# coupling between the generator and the load gear (the worksite model's gear housing sits against the enclosure).
G_WEST, GW, GL, GH = -21.75, 5.2, 10.5, 5.6  # west end, width (y), length (x), height
GX = G_WEST + GL / 2
G_EAST = G_WEST + GL  # -11.25
GEAR_X, GEAR_L = -7.6, 3.2  # load gear housing, as build_worksite.generator
GEAR_WEST = GEAR_X - GEAR_L / 2
AXIS_Z = GZ + 2.2  # shaft centreline
EXC_X0 = G_WEST - 2.4  # the exciter sits outside the west end


def gen_shell(m) -> None:
    col = SHELL
    # Enclosure walls as panels with standing seams, so the sides don't read as one box.
    ws.box("Enclosure base frame", (GL + 0.3, GW + 0.3, 0.3), (GX, 0, GZ + 0.15), col, m.structural, 0.01)
    ws.box("Enclosure body", (GL, GW, GH - 0.3), (GX, 0, GZ + 0.3 + (GH - 0.3) / 2), col, m.generator, 0.04)
    for k in range(13):
        x = G_WEST + 0.2 + k * (GL - 0.4) / 12
        for side in (-1, 1):
            ws.box(f"Panel seam {side} {k}", (0.06, 0.04, GH - 0.4), (x, side * (GW / 2 + 0.02), GZ + 0.3 + (GH - 0.4) / 2), col, m.enclosure_trim, 0.0)
    ws.box("Enclosure roof", (GL + 0.4, GW + 0.4, 0.22), (GX, 0, GZ + GH + 0.11), col, m.enclosure_trim, 0.03)
    # Ventilation: two inlet filter housings on the roof (west) and an outlet fan housing (east).
    for k, x in enumerate((G_WEST + 2.0, G_WEST + 4.6)):
        ws.box(f"Vent inlet housing {k}", (2.0, 2.6, 1.4), (x, 0, GZ + GH + 0.92), col, m.enclosure, 0.03)
        for j in range(6):
            ws.box(f"Vent inlet louvre {k}.{j}", (2.02, 0.05, 0.12), (x, -1.32, GZ + GH + 0.4 + j * 0.2), col, m.dark, 0.0, rotation=(0.6, 0, 0))
            ws.box(f"Vent inlet louvre b {k}.{j}", (2.02, 0.05, 0.12), (x, 1.32, GZ + GH + 0.4 + j * 0.2), col, m.dark, 0.0, rotation=(-0.6, 0, 0))
        ws.box(f"Vent inlet hood {k}", (2.2, 2.9, 0.1), (x, 0, GZ + GH + 1.68), col, m.enclosure_trim, 0.02)
    for k, x in enumerate((G_EAST - 3.6, G_EAST - 1.6)):
        ws.cylinder(f"Vent fan housing {k}", 0.8, 1.1, (x, 0, GZ + GH + 0.77), col, m.enclosure, vertices=40)
        ws.cylinder(f"Vent fan cowl {k}", 0.95, 0.12, (x, 0, GZ + GH + 1.4), col, m.enclosure_trim, vertices=40)
        for j in range(4):
            a = j * math.pi / 4
            ws.box(f"Vent fan guard {k}.{j}", (1.7, 0.04, 0.04), (x, 0, GZ + GH + 1.48), col, m.dark, 0.0, rotation=(0, 0, a))
    # Side louvres, low on both long walls.
    for side in (-1, 1):
        for k, x in enumerate((G_WEST + 1.5, GX, G_EAST - 1.5)):
            ws.box(f"Side louvre frame {side} {k}", (1.6, 0.06, 1.0), (x, side * (GW / 2 + 0.03), GZ + 1.1), col, m.enclosure_trim, 0.01)
            for j in range(5):
                ws.box(f"Side louvre blade {side} {k}.{j}", (1.5, 0.08, 0.06), (x, side * (GW / 2 + 0.05), GZ + 0.72 + j * 0.19), col, m.dark, 0.0, rotation=(side * 0.6, 0, 0))
    # Access doors on the south wall (the terminal box side has the bus duct) and one at each end.
    for k, x in enumerate((G_WEST + 3.0, G_EAST - 2.95)):
        ws.box(f"Door {k}", (1.1, 0.06, 2.1), (x, -(GW / 2 + 0.04), GZ + 0.3 + 1.05), col, m.door, 0.01)
        ws.box(f"Door handle {k}", (0.04, 0.06, 0.25), (x + 0.42, -(GW / 2 + 0.09), GZ + 1.35), col, m.galvanised, 0.0)
        ws.box(f"Door step {k}", (1.3, 0.5, 0.06), (x, -(GW / 2 + 0.3), GZ + 0.2), col, m.galvanised, 0.0)
    # Terminal box and the isolated phase bus duct start, on the north side towards the transformer.
    tx = G_WEST + 3.6
    ws.box("Line terminal box", (2.4, 1.4, 2.4), (tx, GW / 2 + 0.7, GZ + 3.2), col, m.enclosure_trim, 0.04)
    ws.box("Neutral cubicle", (1.0, 0.9, 1.6), (tx - 2.0, GW / 2 + 0.45, GZ + 1.1), col, m.enclosure_trim, 0.03)
    ws.box("Bus duct elbow", (0.9, 0.9, 1.4), (tx, GW / 2 + 1.1, GZ + 4.4), col, m.enclosure_trim, 0.05)
    for k in range(3):
        ws.cylinder(f"Phase bus {k}", 0.22, 0.6, (tx - 0.7 + k * 0.7, GW / 2 + 1.4, GZ + 5.0), col, m.enclosure_trim, vertices=24)
    ws.box("Bus duct support", (0.2, 0.2, GZ + 4.4), (tx, GW / 2 + 1.8, (GZ + 4.4) / 2), col, m.structural, 0.0)
    ws.box("Nameplate", (0.6, 0.02, 0.4), (GX - 2.0, -(GW / 2 + 0.04), GZ + 3.4), col, m.galvanised, 0.0)
    # Bearing pedestals poke out at both ends, with the shaft openings sealed.
    for k, x in enumerate((G_WEST - 0.35, G_EAST + 0.35)):
        ws.box(f"Bearing pedestal {k}", (0.7, 1.4, AXIS_Z - GZ - 0.2), (x, 0, GZ + (AXIS_Z - GZ - 0.2) / 2), col, m.structural, 0.02)
        ws.cylinder(f"Bearing housing {k}", 0.45, 0.7, (x, 0, AXIS_Z), col, m.enclosure_trim, rotation=ALONG_X, vertices=32)
        ws.rail(f"Lube oil drain {k}", (x, 0.5, AXIS_Z - 0.3), (x, 0.9, GZ + 0.1), col, m.galvanised, 0.035)
        gauge(f"Bearing RTD {k}", (x, -0.45, AXIS_Z + 0.35), col, m, up=0.2)
    # Coupling guard between the load gear and the generator: an open frame, so the coupling shows.
    cx0, cx1 = G_EAST + 0.7, GEAR_WEST
    for side in (-1, 1):
        for z in (AXIS_Z - 0.6, AXIS_Z + 0.6):
            ws.rail(f"Coupling guard rail {side} {z:.1f}", (cx0, side * 0.65, z), (cx1, side * 0.65, z), col, m.handrail, 0.03)
        for x in (cx0, (cx0 + cx1) / 2, cx1):
            ws.rail(f"Coupling guard post {side} {x:.1f}", (x, side * 0.65, GZ), (x, side * 0.65, AXIS_Z + 0.6), col, m.handrail, 0.03)
    for x in (cx0, (cx0 + cx1) / 2, cx1):
        ws.rail(f"Coupling guard top {x:.1f}", (x, -0.65, AXIS_Z + 0.6), (x, 0.65, AXIS_Z + 0.6), col, m.handrail, 0.03)
    # Exciter at the west end: a housing open on top and south behind bars, on its own pedestal.
    ex0, ex1 = EXC_X0, G_WEST - 0.7
    ws.box("Exciter pedestal", (ex1 - ex0, 1.6, AXIS_Z - GZ - 0.75), ((ex0 + ex1) / 2, 0, GZ + (AXIS_Z - GZ - 0.75) / 2), col, m.structural, 0.02)
    ws.box("Exciter back wall", (ex1 - ex0, 0.08, 1.6), ((ex0 + ex1) / 2, 0.8, AXIS_Z), col, m.generator, 0.01)
    ws.box("Exciter end wall", (0.08, 1.6, 1.6), (ex0, 0, AXIS_Z), col, m.generator, 0.01)
    ws.box("Exciter roof", (ex1 - ex0 + 0.1, 1.7, 0.08), ((ex0 + ex1) / 2, 0, AXIS_Z + 0.84), col, m.enclosure_trim, 0.01)
    for k in range(7):
        x = ex0 + 0.2 + k * (ex1 - ex0 - 0.4) / 6
        ws.rail(f"Exciter guard bar {k}", (x, -0.8, AXIS_Z - 0.75), (x, -0.8, AXIS_Z + 0.8), col, m.handrail, 0.02)
    ws.rail("Exciter guard rail top", (ex0, -0.8, AXIS_Z + 0.8), (ex1, -0.8, AXIS_Z + 0.8), col, m.handrail, 0.025)
    ws.rail("Exciter guard rail low", (ex0, -0.8, AXIS_Z - 0.75), (ex1, -0.8, AXIS_Z - 0.75), col, m.handrail, 0.025)
    ws.cylinder("Exciter stator", 0.62, 0.7, (ex0 + 0.7, 0, AXIS_Z), col, m.dark, rotation=ALONG_X, vertices=40)
    ws.box("Exciter terminal box", (0.5, 0.3, 0.4), (ex0 + 0.7, 0.62, AXIS_Z + 0.55), col, m.door, 0.01)


def load_gear(m) -> None:
    col = SHELL
    ws.box("Load gear housing", (GEAR_L, 3.0, 2.6), (GEAR_X, 0, GZ + 0.5 + 1.3), col, m.enclosure_trim, 0.05)
    ws.box("Load gear base", (GEAR_L + 0.4, 3.4, 0.5), (GEAR_X, 0, GZ + 0.25), col, m.structural, 0.02)
    ws.box("Load gear split line", (GEAR_L + 0.06, 3.06, 0.08), (GEAR_X, 0, AXIS_Z), col, m.structural, 0.0)
    ws.box("Load gear inspection cover", (1.2, 0.9, 0.08), (GEAR_X, 0, GZ + 3.14), col, m.structural, 0.01)
    ws.cylinder("Load gear breather", 0.08, 0.35, (GEAR_X + 0.9, 0.9, GZ + 3.3), col, m.dark, vertices=12)
    for k, y in enumerate((-1.2, 1.2)):
        ws.rail(f"Load gear oil line {k}", (GEAR_X - 1.0, y + 0.3 * (1 if y > 0 else -1), GZ + 1.0), (GEAR_X - 1.0, y + 0.3 * (1 if y > 0 else -1), GZ + 0.1), col, m.galvanised, 0.04)
    gauge("Load gear vibration", (GEAR_X - 0.8, -1.5, GZ + 2.4), col, m, up=0.15)


def gen_rotor(m) -> list:
    """Rotating parts. Returned objects are joined into ``gen_rotor`` with its origin on the shaft axis."""
    col = ROTOR
    ws.rail("Shaft NDE", (EXC_X0 + 0.15, 0, AXIS_Z), (G_WEST, 0, AXIS_Z), col, m.galvanised, 0.16)
    ws.rail("Shaft DE", (G_EAST, 0, AXIS_Z), (GEAR_WEST, 0, AXIS_Z), col, m.galvanised, 0.18)
    ws.cylinder("Exciter rotor", 0.5, 0.6, (EXC_X0 + 0.7, 0, AXIS_Z), col, m.galvanised, rotation=ALONG_X, vertices=40)
    # Exciter cooling fan: hub and angled blades (the turning is visible on the blades).
    fx = EXC_X0 + 1.45
    ws.cylinder("Exciter fan hub", 0.2, 0.18, (fx, 0, AXIS_Z), col, m.dark, rotation=ALONG_X, vertices=24)
    for k in range(8):
        a = k * math.pi / 4
        ws.box(f"Exciter fan blade {k}", (0.05, 0.16, 0.5), (fx, 0.38 * math.sin(a), AXIS_Z + 0.38 * math.cos(a)), col, m.handrail, 0.0, rotation=(-a, 0.45, 0))
    ws.cylinder("Rectifier wheel", 0.42, 0.12, (EXC_X0 + 0.25, 0, AXIS_Z), col, m.structural, rotation=ALONG_X, vertices=40)
    for k in range(6):
        a = k * math.pi / 3
        ws.box(f"Diode module {k}", (0.08, 0.1, 0.1), (EXC_X0 + 0.18, 0.3 * math.sin(a), AXIS_Z + 0.3 * math.cos(a)), col, m.dark, 0.0)
    # Coupling: two hubs with a bolted flange and a spacer. Bolt heads and a painted match mark show the turning.
    cx = (G_EAST + 0.7 + GEAR_WEST) / 2
    for k, x in enumerate((cx - 0.35, cx + 0.35)):
        ws.cylinder(f"Coupling hub {k}", 0.3, 0.3, (x, 0, AXIS_Z), col, m.structural, rotation=ALONG_X, vertices=32)
    ws.cylinder("Coupling flange", 0.42, 0.12, (cx, 0, AXIS_Z), col, m.galvanised, rotation=ALONG_X, vertices=40)
    for k in range(8):
        a = k * math.pi / 4
        ws.cylinder(f"Coupling bolt {k}", 0.035, 0.22, (cx, 0.34 * math.sin(a), AXIS_Z + 0.34 * math.cos(a)), col, m.dark, rotation=ALONG_X, vertices=8)
    ws.box("Coupling match mark", (0.5, 0.06, 0.04), (cx, 0, AXIS_Z + 0.31), col, m.handrail, 0.0)
    return list(ws.collection(col).objects)


def build_generator(m) -> None:
    gen_shell(m)
    load_gear(m)
    gen_rotor(m)


# ---------------------------------------------------------------- build and export


def build() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ws.COLLECTIONS.clear()
    m = ws.Materials()
    build_skid(m)
    build_generator(m)


def _bake(obj, size: int, samples: int, tex_dir: Path) -> None:
    ex.unwrap(obj, 0.004)
    base_image, mr_image = ex.bake(obj, size, samples, tex_dir)
    ex.baked_material(obj, base_image, mr_image)
    print(f"baked {obj.name} at {size}px", flush=True)


def _export(path: Path, objects) -> None:
    ex._select_only(objects)
    bpy.ops.export_scene.gltf(
        filepath=str(path),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_yup=True,
        export_image_format="JPEG",
        export_jpeg_quality=88,
        export_cameras=False,
        export_lights=False,
    )
    print(f"wrote {path}", flush=True)


def export(out_dir: Path, samples: int, scale: float) -> None:
    build()
    out_dir.mkdir(parents=True, exist_ok=True)
    tex_dir = out_dir / "baked"
    tex_dir.mkdir(exist_ok=True)
    body = ex.join(list(ws.collection(SKID).objects), "fgs_body")
    shell = ex.join(list(ws.collection(SHELL).objects), "gen_shell")
    rotor = ex.join(list(ws.collection(ROTOR).objects), "gen_rotor")
    # The rotor's origin on the shaft axis at its axial centre, so Unity spins it in place. The join keeps the
    # first part's rotation (a cylinder turned onto x), so bake the transform into the mesh first.
    ex._select_only([rotor])
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    xs = [(rotor.matrix_world @ Vector(c)).x for c in rotor.bound_box]
    pivot = Vector(((min(xs) + max(xs)) / 2, 0.0, AXIS_Z))
    rotor.data.transform(Matrix.Translation(-pivot))
    rotor.location = pivot
    for obj, size in ((body, 2048), (shell, 2048), (rotor, 512)):
        _bake(obj, max(256, int(size * scale)), samples, tex_dir)
    _export(out_dir / "fuel_gas_skid.glb", [body])
    _export(out_dir / "generator.glb", [shell, rotor])


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=16)
    parser.add_argument("--scale", type=float, default=1.0, help="texture size multiplier (0.25 for a quick test)")
    parser.add_argument("--blend", type=Path, help="also save the built scene (before baking) as a .blend")
    args = parser.parse_args(argv)
    if args.blend:
        build()
        bpy.ops.wm.save_as_mainfile(filepath=str(args.blend.resolve()))
    export(args.out_dir.resolve(), args.samples, args.scale)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:])
