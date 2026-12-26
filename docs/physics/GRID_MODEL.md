# Phase 8a: switchyard and grid model (synthetic)

`src/turbineiq/plant/grid.py` gives the plant simulator a grid side: the generator breaker, the step-up transformer,
the HV bus and one outgoing line. It adds readings for that part of the plant and a simple response to four kinds of
grid event. Like the fuel gas skid and generator readings (`plant/auxiliary.py`), it is **illustrative**. The
relations are stated below and the numbers are plausible for a unit of this class. None of them comes from a
datasheet or from any grid operator's code. Every tag's description says "(synthetic)", and no part of the twin's
estimate or advice reads these tags.

## Tags

| Tag | Unit | What it is | Noise (1σ) |
|---|---|---|---|
| `GRID_FREQ` | Hz | 50 Hz plus a small wander plus any event offset. Not published on a dead bus | 0.002 Hz |
| `HV_BUS_KV` | kV | 132 kV nominal, a small wander (±0.4 %), less any sag depth. 0 on a dead bus | 0.1 kV |
| `EXPORT_MW` | MW | Generator net output less transformer losses. A small import (no-load loss) while the unit is off and the line is in | 0.2 % |
| `EXPORT_MVAR` | MVAr | Generator reactive output less the transformer's reactive losses | 0.1 MVAr |
| `XFMR_OIL_T` | °C | Transformer top oil: ambient plus a rise with the losses, through a 3 h lag | 0.3 K |
| `GEN_BKR`, `LINE_BKR` | 1 / 0 | Breakers closed or open. Read exactly, with no noise | none |

## Relations and assumed values

| Part | Relation | Values (assumed) |
|---|---|---|
| Frequency wander | Mean-reverting walk, clipped | σ 0.008 Hz, τ 0.5 h, clipped at ±0.02 Hz (inside the deadband) |
| Governor | Proportional droop on the deviation beyond the deadband: ΔP = −(Δf beyond deadband / 50) / droop × rated | 4 % droop, ±0.05 Hz deadband, 45 MW rated, about 22.5 MW/Hz |
| Headroom | At base load the unit can only reduce. At a set point the target moves by the droop, between the 22 MW turndown floor and base load | |
| Transformer losses | No-load + load loss × (S / S_rated)²; reactive: magnetising + x × S² / S_rated | 60 MVA, 0.04 MW no-load, 0.30 MW load loss at rated, x = 0.12 pu |
| Top oil | Steady rise = 50 K × ((1 + R K²) / (1 + R))^0.8 with R = load / no-load loss, K = loading | Form as in the usual top-oil thermal models; time constant 3 h |
| Voltage support | Generator MVAr = base (power factor 0.9) + 2 × sag depth × 52 MVA, capped by the 52 MVA rating. `GEN_PF` and `GEN_AMPS` follow | |
| Line trip | Line breaker opens, the generator breaker follows (no other path). Off line until the line is back plus a restart | 2 h restart |

## Events (training scenarios)

| Kind | Fields | What the unit does |
|---|---|---|
| `frequency_dip` | `duration_h`, `offset_hz` < 0 | Raises output by droop where there is headroom. At base load nothing changes |
| `high_frequency` | `duration_h`, `offset_hz` > 0 | Lowers output by droop. +0.3 Hz takes about 5.6 MW off |
| `voltage_sag` | `duration_h`, `depth_pu` | Raises reactive output (the 12 % sag in the scenario takes the power factor from 0.90 to about 0.78). Stays on line |
| `line_trip` | `duration_h` | Status `grid_trip`, both breakers open, no fuel, no output. A wash or filter change is allowed during the outage. The unit returns at the later of the work's end and the line's return plus restart |

The "Grid disturbance" scenario (`scenarios/grid-disturbance.toml`) uses all four. Over its 48 h and the common
30-day tail, washing during the 12 h line outage scores about 563,000 USD, against about 558,000 for washing on a
healthy grid at hour 2 and 549,000 for no wash (placeholder economics, seed 31).

## Status API and web panel (Phase 8b)

`GET /api/live/grid`, the `grid` key of the live snapshot and the `grid` message on `/api/live/stream` carry the same
object: breaker states, frequency, HV bus voltage, export, transformer oil temperature and `events` (in force and the
last few that ended). `api/grid.py` reads all of it from the measured tags. In a training session it therefore shows
what the instruments show, never what the scenario has planned.

| Event | Shown when |
|---|---|
| `line_trip` | The line breaker is open. A planned line outage looks the same. The bus is dead, so frequency and voltage are not judged |
| `frequency_dip`, `high_frequency` | The frequency is more than 0.05 Hz (the governor deadband) from 50 Hz. A smaller offset is not shown, and the unit does not respond to it either |
| `voltage_sag` | The bus is energised and more than 2 % below 132 kV. A shallower sag is not shown |

The live simulator has no grid events of its own, so outside training the panel normally shows a quiet grid. An
instructor can start one in a training session: see [the training guide](../worksite/TRAINING.md).

## Results stay the same without grid events

The grid model and the grid tags draw from random streams of their own (`[seed, 2]` for the wander,
`[seed, 3]` for the sensor noise). The wander is clipped inside the deadband, so without events the governor never
acts and every base-load or set-point solve is the one the simulator made before.

Checked before and after the change on: gate 5 (21 days, twin and 30-day calendar policies, dust-season and
daily-cycle environments), every existing training scenario run to the end with its 30-day tail, and a 150-step
simulator run with a set point and a wash. Gate 5 results and training ledgers are identical. The raw simulator
values differ in the last one or two digits (about 1e-15 relative). That is the TESPy solver's own run-to-run noise:
main without this change gives the same spread between two runs of the same seed. `tests/test_grid.py` keeps the
parts of the check that are fast enough for CI.

## How crude this is

Read this before using any grid result in the thesis.

* **Quasi-steady, one value per step.** The simulator steps every 15 to 30 minutes and solves a steady state each
  time. Real frequency events last seconds to minutes and are dominated by inertia, governor and fuel valve dynamics.
  Here an event's offset is held for whole steps and the unit jumps to its new steady output. There is no rate of
  change of frequency, no nadir, no governor time constant, and no load-rejection overspeed on a line trip.
* **No dynamic core on main.** An earlier dynamic engine model is not on this branch. Without it, droop is a change of
  the output target in the steady-state solve, not a simulated transient. A better model needs that dynamic core
  (shaft inertia, governor and fuel valve lags) at a time step of a second or less, run only around events.
* **Shaft speed effects are ignored.** On a single-shaft unit the compressor speed follows the grid, so a low
  frequency also cuts air flow and output. The off-design model has no speed input, so this is not modelled.
* **One line and one bus.** There are no other units, no protection settings, no fault ride-through curves and no
  reclosing. A voltage sag never trips the unit, however deep.
* **The numbers are assumptions.** Droop, deadband and transformer data are typical orders of magnitude, not a
  specific grid code or transformer.

What this is good for: training scenarios where grid events change what the operator should do (ride-through versus
action, opportunistic maintenance during an outage), and later, planning that takes grid events into account. It is
not a basis for any claim about frequency response performance.

## Grid calendar (Phase 10)

For planning studies the simulator can also take a synthetic grid calendar: planned line outages, days when the grid
operator refuses an outage of the unit, and unplanned line trips. It drives `line_open` from the calendar and refuses
maintenance on tight days. See [WASH_PLANNER.md](WASH_PLANNER.md). Without a calendar nothing changes.
