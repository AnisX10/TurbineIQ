# Training scenarios and the instructor station

The worksite as a decision trainer. An instructor picks a scenario and runs it; a trainee walks the site in the
Unity player, reads the plant and decides when to wash the compressor, change the inlet filters or change load; at
the end the debrief prices every decision against the twin's own advice on the same simulated plant.

Everything runs on the **plant simulator only**, on a training asset of its own (`TIQ-TRAIN-01`). The live twin
(its API on port 8001 and its asset) is not read or written.

## Running a session

From the project root, with the compose stack (MQTT broker, TimescaleDB) up:

```
python -m turbineiq.training.references            # once: reference runs for every scenario (cached)
python -m turbineiq.training.session --asset TIQ-TRAIN-01
TURBINEIQ_LIVE=1 TURBINEIQ_TRAINING=1 TURBINEIQ_ASSET_ID=TIQ-TRAIN-01 uvicorn turbineiq.api.main:app --port 8003
```

* **Instructor:** open `http://127.0.0.1:8003/#/instructor` (the built React app, `frontend/dist`). Enter your name,
  pick a scenario, enter the trainee's name and start. During the session: pause, resume, change the speed, bring a
  scripted event forward, start a grid event of their own (frequency dip, high frequency, voltage sag or line trip,
  up to 72 h), send a notice, end. The page shows what the trainee cannot: the true fouling and filter
  pressure drop, measured against true, faulty instruments, events in force, the shadow advisor's recommendations and
  the cost of waiting, and the trainee's actions as they happen.
* **Trainee:** start the player with `-tiq-api http://127.0.0.1:8003` (or set the API address in its Settings). A
  training panel shows the scenario, the simulated clock, pause state, notices and the debrief at the end. At the
  compressor and the filter house, the operate box shows the cost of waiting. Unit commands work as on the live twin:
  confirmation, the operator's name, simulator only.
* **Debrief:** when the session ends (its duration, or the instructor's End), the runner scores it and writes
  `data/generated/training/sessions/<session id>/debrief.json` and `debrief.md`. The instructor page and the player
  show it. If it cannot be computed, both say so with the reason in the runner's log, and a new session can start.

One session at a time, one trainee per session. The runner refuses any asset id that does not start with
`TIQ-TRAIN-`, and so does the training API.

## What the score means

Every run is scored on **true net margin**: the simulator's true output at the power price, minus fuel, minus the
direct cost of each wash, filter change and trip. Margin counts over the session and then over a common tail
(30 days by default) in which every run follows the same rule: base load, no wash, a filter change when the true
pressure drop reaches the advisor's limit. The tail gives an action credit for what it saves after the session ends,
and charges a run that leaves the unit in a poor state.

The trainee's run is compared with:

| Reference | What it is |
|---|---|
| Twin's advisor | The twin's own estimator and maintenance advisor on the same telemetry, every recommendation approved at once. It reads no notices and knows no prices ahead. |
| Do nothing | No wash and no filter change (the unit still trips on high filter ΔP, as it would). |
| Best possible (hindsight) | The best single time for the scenario's searched action on a grid, found by trying them all on the true plant. No trainee can know this. |

All references follow dispatcher requests. They depend only on the scenario and its events, so they are computed
once and cached under `data/generated/training/references/`. When the instructor brings an event forward or starts one of their own, the
session is non-standard and its references are rerun after it ends (minutes). They are also rerun when the instructor
ends a session early: every run in the table then stops at that hour, so the trainee is not compared with a longer one.

The debrief also lists trips, refused commands, how much of the time asked the dispatcher's load was held (within
2 MW), how long after each notice the trainee's next command came, and a timeline of who did what when.

### Limits

* The plant is simulated with assumed degradation rates, and the economics are the advisor's placeholders unless a
  scenario sets its own. The figures teach the reasoning, not site numbers. Every debrief says so.
* The twin's advisor is good but not optimal (gate 5); beating it is possible and does not by itself mean the
  decision was right. The hindsight run shows what was possible.
* The cost of waiting the trainee sees is the advisor's own estimate, from the same telemetry. It is a teaching aid;
  with a faulty instrument it is wrong in the same way the advisor is.

## The scenarios

| Scenario | Start | What happens | Teaching point |
|---|---|---|---|
| Sandstorm warning | Filters at 26 mbar | Notice of a storm in 30 h, 15× loading for 36 h | Change before the storm, or ride it out and risk the trip |
| Choosing the wash window | Fouled, July | Evening peak at 2× price, nights at 0.5× | An 8 h wash costs least overnight |
| Peak prices next week | Fouled, August | Notice, then 3× prices and +6 K for four days from day 4 | Wash before the peak, not during it |
| Leave it alone | Clean unit, 9 mbar | Nothing | Acting is the costly mistake |
| Drifting ΔP transmitter | Filters at 14 mbar | FILTER_DP drifts up 0.25 mbar/h from hour 6; a workshop notice at 30 h | Cross-check before spending on filters |
| Grid disturbance | Fouled, March | High frequency (+0.3 Hz, 1 h), voltage sag (12 %, 30 min), frequency dip (−0.4 Hz, 1 h), then a 12 h line outage at 24 h | Ride through frequency and voltage events; a line outage longer than a wash is a free wash window |

`TURBINEIQ_SLOW=1 pytest tests/test_training.py -k good_decisions` checks that, in every scenario, a good set of
decisions beats a poor one on this scoring.

## Writing a scenario

One TOML file per scenario under `scenarios/`, named after its `id`. Anything not listed here is refused when the
file is loaded, with the file and field named.

```toml
id = "sandstorm-warning"          # lower case, digits and hyphens; must match the file name
title = "Sandstorm warning"
teaching_point = "..."            # shown in the debrief and to the instructor
briefing = "..."                  # what the trainee is told at the start
start = 2026-04-14T06:00:00Z      # with a time zone; sets the ambient (season, time of day)
seed = 11                         # the plant, its noise and the references are deterministic for a seed
step_minutes = 30                 # 5 to 240
duration_h = 72                   # up to 31 days
speed = 240                       # simulated seconds per wall-clock second (the instructor can change it)
advisor = "hidden"                # or "shown": the trainee sees the twin's recommendations

[initial]                         # where the unit starts (DegradationState fields)
filter_dp_mbar = 26.0             # between clean and the trip level
fouling_flow = -0.008             # -0.10 to 0, also fouling_efficiency, compressor_wear, turbine_wear
fired_hours = 12000
hours_since_wash = 300            # the advisor's history before the start
hours_since_filter_change = 2700

[rates]                           # optional DegradationRates overrides (not the dust season)
[economics]                       # optional Economics overrides; otherwise placeholders, and the debrief says so

[debrief]
search = "filter_change"          # or "offline_wash": the action the hindsight run searches (optional)
grid_h = 3                        # its time grid
tail_days = 30                    # the common tail (0 to 120)

[[events]]
id = "forecast"
kind = "notice"
at_h = 1
text = "Weather service: a sandstorm is forecast ..."
```

Event kinds (a closed list):

| Kind | Fields | Effect |
|---|---|---|
| `notice` | `text` | Shown to the trainee at `at_h`. |
| `dust_storm` | `duration_h`, `multiplier` (above 1, at most 50) | Multiplies fouling and filter loading. |
| `heat_wave` | `duration_h`, `offset_k` (-15 to 15) | Offsets the ambient temperature. |
| `price_window` | `duration_h`, `multiplier` (0 to 10), optional `every_h` | Multiplies the power price (economics only). Repeats every `every_h`. |
| `dispatch` | `duration_h`, `mw` (turndown to 60) | The load the unit should hold; shown as a dispatcher notice. |
| `sensor_fault` | `tag`, `mode` (`drift` or `stuck`), `rate_per_h` for a drift, optional `duration_h` | The instrument reads wrong; the true plant is unchanged. |
| `frequency_dip` | `duration_h`, `offset_hz` (−1.5 to below 0) | Grid frequency falls; the governor raises output by droop where there is headroom (none at base load). |
| `high_frequency` | `duration_h`, `offset_hz` (above 0 to 1.5) | Grid frequency rises; the governor lowers output by droop. |
| `voltage_sag` | `duration_h`, `depth_pu` (above 0 to 0.5) | HV bus voltage drops; the generator raises its reactive output. The unit stays on line. |
| `line_trip` | `duration_h` (how long the line is out) | Both breakers open; the unit is off line until the line is back plus a 2 h restart. A wash or filter change is allowed during the outage. |

Grid events and the unit's response are synthetic and quasi-steady: see
[the grid model](../physics/GRID_MODEL.md) for what that leaves out.

Any event may carry `text`, shown to the trainee when it starts. Events without text are silent: a sensor fault is
for the trainee to find.

An instructor's own grid event follows the same rules and limits as one in a file and starts at once. One still in
force at the end stops with the session, as a scripted one does. It is refused if
it would overlap another event of the same kind, or another frequency event, that is already in the session. Without a
text of its own the trainee gets a one-line notice.

## Bus topics

| Topic | Direction | Content |
|---|---|---|
| `turbineiq/<asset>/telemetry`, `.../commands`, `.../commands/ack` | as the plant simulator | |
| `turbineiq/<asset>/health` | runner to viewers | the shadow estimator's estimates |
| `turbineiq/<asset>/training` | runner to viewers | the trainee's view (retained), then the debrief |
| `turbineiq/<asset>/training/instructor` | runner to the instructor | hidden truth, shadow advisor, replies to controls |
| `turbineiq/<asset>/instructor` | instructor to runner | start, pause, resume, speed, inject, grid_event, notice, end |
