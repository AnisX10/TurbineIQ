# Worksite twin roadmap

What is built, and the next phases for bringing the rest of the onshore site to life in the Unity worksite. Each
phase is one branch and one pull request, verified the same way: review screenshots from the built player
(`-tiq-shots`), and any command tested end to end against the local plant simulator, then put back as it was.

Ground rules for every phase:

- Commands reach the **plant simulator only**, through an allowlisted API route. Every command carries the
  operator's name and waits for a confirmation step. Nothing connects to a real control system.
- Live numbers come from the twin stream. A signal the simulator does not publish is either added to the simulator
  as a clearly synthetic tag (with tests and docs), or shown as not measured. It is never invented in the viewer.
- Models are procedural and baked in Blender (`models/*_unity.py`), generic and simplified: class estimates, not
  OEM drawings. The Mixamo operator stays local and gitignored.

## Done

| Phase | What | Where |
|---|---|---|
| Worksite | 3D site from `worksite.glb`, HUD, live or recorded twin stream | #22 |
| Walk mode | Field operator, inspect and operate equipment | #24 |
| Turbine internals | Cutaway package, per-section parts, exploded view, live gas path | `f1896b8` |
| Web build | Replay-only WebGL player, published privately | `0763b81`, `94d266e` |
| 1. Control room | Enterable building, doors, six live screens, unit control (base load, 22 to 60 MW set point) | `152ee63` |
| 2. Gas turbine package | Walk-in enclosure, three doors, walkways and lamps, live readings by section, offline wash from the compressor | `bb1841a` |
| 3. Inlet filter house | Stair tower, walk-in filter house, filters that darken with ΔP, filter change from the filter house | `c08f39e` |
| 4a. Scenario engine and debrief | Five scenarios, session runner on its own asset, shadow advisor, cached references, debrief (JSON and Markdown) | `aa3e7f7` |
| 4b. Training API and instructor page | `/api/training/*`, Instructor page in the React app, checked end to end | `8c42147` |
| 4c. Unity training mode | Training panel, notices, cost of waiting, debrief panel (code; PC build and review shots pending) | `c3d55d6` |
| 5 and 6 (data and viewer) | Synthetic fuel gas and generator tags, fuel flow along the skid, inspector readings (3D models not rebuilt yet) | `93fa951`, `e90f6b1` |
| 8a. Grid model | Synthetic switchyard and grid tags, droop response, line trips, four grid event kinds, "Grid disturbance" scenario | this branch |

## Phase 2: gas turbine package, full access (done)

Built as planned: `gas_turbine_package.glb` (`models/export_package_unity.py`) with three access doors that open on
approach, side walkways and a cold-end platform with handrails, lamps, and the compressor wash local panel. Inside the
enclosure, the section the operator walks up to is selected and shows its live readings. **Offline wash** goes from
the compressor section through `POST /api/live/unit/offline-wash`, with the same confirmation and name as the control
room, enabled only while the unit runs; the ack and any refusal show in the HUD and on the control room screens.

Verified against a throwaway simulator under its own asset id and an API on port 8002, then put back as it was: the
wash was accepted, the unit stayed offline 8 h and came back with compressor fouling cut to about 15 %, and a second
wash during the outage was refused ("unit already offline").

- **Open:** the health estimate's recovery after a wash was not watched in the HUD, because the health service writes
  to the database and did not run for the test asset. Check it on the live twin after the next real wash.
- **Open:** the review shot at the compressor sits close to the wall; the view from the walkway is fine in play.

## Phase 3: inlet filter house (done)

Built as planned, with one change of layout: the filter house sits on a 13.5 m deck, so a five-flight stair tower
replaces the caged ladder, and the weather hoods start above head height to keep the deck clear
(`filter_house.glb`, `models/export_filterhouse_unity.py`). Inside, a U-shaped aisle runs between the hooded walls
and the filter banks, with an inspection bay showing the final filter cartridges and the filter ΔP local panel by the
door. Walking in selects the filter house; the pre-filters darken as FILTER_DP rises (illustrative). **Change filters**
goes through `POST /api/live/unit/filter-change` on the operator's own call, with the same confirmation and name, and
only while the unit runs.

Verified against a throwaway simulator and an API on port 8002, then put back as it was: the operator climbs the stair
tower to the deck and walks in; the change was accepted, the unit stayed offline 4 h, and the true pressure drop went
back to clean (5.81 to 5.00 mbar); a second change during the outage was refused ("unit already offline").

- **Open:** the test filters were barely loaded (11 simulated days), so the fall in the *measured* FILTER_DP was within
  the sensor noise. On the live twin, after weeks of loading, the drop and the filters going back to white are clear.

## Phase 4: training scenarios and instructor station

**Status (6 Dec):** 4a and 4b done: 41 tests, plus a slow check (`TURBINEIQ_SLOW=1`) that a good set of decisions
beats a poor one in all five scenarios (it passes). The session ran end to end against a local broker, runner and API.
4c is written; its PC build and review shots are pending. `docs/worksite/TRAINING.md` covers running, scoring and writing
scenarios. Changes from the plan below: the scenarios as written differ in detail from the first-set table (see
`docs/worksite/TRAINING.md` for the shipped values); the Unity panel shows the briefing, and the teaching point only in the
debrief, so it does not give the answer away. Finding: on the drifting ΔP transmitter, the twin's advisor changes
good filters and finishes about 26,000 USD behind doing nothing, which is the scenario's lesson.

**Goal:** turn the worksite into a decision trainer. An instructor picks a scenario and runs it; a trainee walks the
site, reads the plant and decides when to wash, change filters or change load; at the end a debrief prices every
decision against the twin's own advice on the same simulated plant. This comes before the fuel gas skid and the
generator because it uses what is already built and is what makes the worksite useful to someone: the turbine
makers' suites cover monitoring and existing 3D training covers procedures, but none trains the wash and filter
judgement against the economics.

### What already exists and is reused

- `PlantSimulator` is deterministic for a seed: degradation, ambient and sensor noise. Its `DegradationRates`
  already has a dust season, and `SensorModel` already has drift.
- `MaintenanceAdvisor` and `LossModel` (`twin/advisor.py`) already price fouling and filter ΔP in USD/h and decide
  with the average-cost rule. `validation/gate5.py` already runs a policy over a simulated period in process and
  scores it on true net margin. The debrief is that machinery, pointed at a scenario.
- The Unity player already takes `-tiq-api <url>`, so it can join a training API instead of the live twin.

### Design decisions

1. **Training never touches the live twin.** A session runs its own simulator under a training asset id
   (`TIQ-TRAIN-01`) and its own API instance (port 8003, `TURBINEIQ_ASSET_ID=TIQ-TRAIN-01`), sharing the compose
   broker and database. The live twin on 8001 and its asset are not read or written.
2. **Scenarios are data, not code.** One TOML file each under `scenarios/` (read with `tomllib`, no new
   dependency): title, teaching point, start date (sets the ambient), seed, step and default speed, duration,
   initial degradation, plant rates, economics, advisor visibility, and a timeline of scripted events.
3. **Event types are a closed list.** Dust storm (loading and fouling multiplier for N hours), heat wave (ambient
   offset), price window (electricity price multiplier, economics only), dispatcher request (a load the unit
   should hold between two times), sensor fault (drift or stuck value on one tag), and a text notice. Anything
   else in a file is refused at load.
4. **A session runner owns the clock.** `turbineiq.training.session` wraps the simulator the way `plant.run` does,
   applies events at their simulated time, and adds instructor control on its own topic
   (`turbineiq/<asset>/instructor`): pause, resume, speed, inject one of the scenario's own events early, send a
   notice, end. It only starts for asset ids beginning `TIQ-TRAIN-`. Unit commands keep the existing allowlist
   and the operator's name.
5. **Training events reach the viewers on one topic** (`turbineiq/<asset>/training`): scenario card, simulated
   clock and speed, paused, notices, event start and end, and the shadow advisor's cost of waiting.
6. **The advisor always runs in the shadow.** It sees the same telemetry as the trainee. With `advisor = "shown"`
   its recommendations appear as they do on the live twin; with `"hidden"` (the default) only the instructor sees
   them.
7. **The debrief is a counterfactual on the same plant.** Same seed, same events, three runs: the trainee's (its
   recorded truth), the advisor policy, and doing nothing. It reports true net margin for each, the difference in
   USD, trips, refused commands, dispatcher compliance and the response time to each notice, and a timeline of
   who did what when. Reference runs depend only on the scenario, so they are computed once and cached; an
   instructor injection makes the session non-standard and the references are rerun after it ends.
8. **Placeholders stay labelled.** Economics are the advisor's placeholders unless a scenario sets its own, and
   every debrief says so.

### Scenarios (first set)

| Scenario | Start | What happens | Teaching point |
|---|---|---|---|
| Sandstorm warning | Filters at 24 mbar | Notice of a storm in 30 h, 6× loading for 36 h | Change before the storm, or ride it out and risk the 35 mbar trip |
| Wash in the heat | Compressor fouled about 3 % flow, July | Nothing scripted; day and night differ by 14 K | An 8 h wash costs less margin at night than in the afternoon |
| Peak prices next week | Fouled, filters fine | Dispatcher notice: price ×3 on days 4 to 7 | Wash before the peak, not during it |
| Leave it alone | Clean unit, 9 mbar | Nothing | Acting is the costly mistake |
| Drifting ΔP transmitter | Filters at 14 mbar | FILTER_DP reads high, drifting +0.05 mbar/h | Cross-check before spending 40,000 USD on filters |

### Steps (one branch and pull request each)

1. **4a. Scenario engine and debrief (Python only).** Scenario format and loader with validation, the five
   scenarios, event handling in the simulator, the session runner with instructor topic, the shadow advisor, the
   cached reference runs and the debrief (JSON plus a Markdown report under `data/generated/training/`). A
   headless mode runs a scenario with a scripted list of actions for tests.
   **Done when:** for every scenario, a scripted good action set beats a scripted poor one in the debrief, the
   tests pass, and the first task, measuring the step time, confirms a 7-day scenario runs in minutes. About 2 days.
2. **4b. Training API and instructor page.** `/api/training/*` routes (list scenarios, start with the trainee's
   name, pause, resume, speed, inject, notice, end, debrief), enabled with `TURBINEIQ_TRAINING=1` and only for a
   training asset. A new Instructor page in the React app: scenario picker, controls, the hidden truth (true
   fouling and ΔP), the shadow advisor, the trainee's actions as they happen, and the debrief.
   **Done when:** a whole session runs from the page against the training stack, and the API tests cover every
   route and refusal. About 1.5 days.
3. **4c. Unity training mode.** A banner with the scenario, teaching point, simulated clock, speed and pause state;
   notices as they arrive; cost of waiting (USD/h and USD since the last action) at the compressor and the filter
   house; and the debrief panel at the end. Nothing changes when the player is on the live twin.
   **Done when:** review shots show each element, and one scenario is played end to end in the built player. About
   1.5 days.
4. **4d. Verification and docs.** Each scenario played once through the player and the instructor page, the
   debriefs checked against the headless runs, `docs/worksite/TRAINING.md` written (running a session, writing a scenario,
   what the score means and its limits), and the stack put back as it was.

### Limits to keep in view

- The plant is simulated with assumed degradation rates and placeholder economics, so scores teach the reasoning,
  not site numbers.
- The debrief compares with the twin's advisor, which gate 5 showed is good but not optimal; a later version could
  add a hindsight-best reference.
- One trainee per session and one session at a time in this phase.

## Phase 5: fuel gas skid

**Status (6 Dec):** decision taken: synthetic tags (Anis, 6 Dec). `FUEL_P`, `FUEL_T` and `FUEL_VALVE` are derived from
the operating point in `plant/auxiliary.py`, labelled synthetic, measured on their own random stream so existing
results are unchanged. In Unity the skid inspector shows them and fuel gas pulses run along the header, riser and pipe
to the package at a speed set by fuel flow. Still to do: a detailed skid model (meter run, control and stop valves)
in Blender; the existing worksite skid is used meanwhile.

**Goal:** follow the fuel from the skid into the combustors.

- **3D:** skid with filter separators, the gas heater, the flow meter run and the control and stop valves, with
  the pipe run to the package.
- **Live:** fuel flow (FUEL_FLOW) at the meter run. A flow animation along the pipe, tied to fuel flow like the gas
  path.
- **New data:** fuel gas supply pressure and temperature, and valve position, are not published today. Either add
  them to the simulator as synthetic tags derived from the operating point (with tests), or show them as not
  measured. Decide at the start of the phase.
- **Commands:** none. The skid is for watching, not operating.
- **Done when:** the skid shows live fuel flow, with the pipe flow following load changes made from the control
  room.
- **Size:** about one day, plus about half a day if new simulator tags are added.

## Phase 6: generator

**Status (6 Dec):** synthetic `GEN_KV`, `GEN_AMPS`, `GEN_PF`, `GEN_WINDING_T`, `GEN_BRG_T` in the simulator and the
generator inspector (the transformer shows the low-voltage side). Still to do: the enclosure with door, rotor and stator
model, and the rotor turning with the shaft.

**Goal:** see the power leave the site.

- **3D:** generator enclosure with access door, the rotor and stator visible inside (as the turbine internals),
  the terminal box and the bus duct to the step-up transformer.
- **Live:** output (DWATT) on the generator and the transformer. The rotor turns with the turbine shaft.
- **New data:** voltage, current, power factor, winding and bearing temperatures are not published today. Same
  decision as phase 5: add them to the simulator as synthetic tags, or show them as not measured.
- **Commands:** none. Load is set from the control room.
- **Done when:** the generator shows live output and turns with the shaft, and any added tags are tested and
  documented.
- **Size:** about one day, plus about half a day for new tags.

## Phase 7: site sweep (optional)

Exhaust stack and silencer (TTXM at the stack, the plume already exists), weather mast (AMB_T, AMB_P), step-up
transformer and the pipe rack: inspector panels and small visual ties to the live data. A shorter phase to finish
the site so every listed asset has something live on it.

## Phase 8: switchyard and grid

**8a (Python model, done).** `plant/grid.py` adds synthetic tags past the generator terminals (grid frequency, HV bus
voltage, export MW and MVAr after the step-up transformer, transformer top-oil temperature, generator and line
breakers), a governor droop response, and line trips that take the unit off line until the line is back plus a
restart. Frequency dips, high frequency, voltage sags and line trips are training event kinds, with one new scenario.
Without grid events every existing result is unchanged. See [the grid model](../physics/GRID_MODEL.md).

**8b (API and web, done).** `GET /api/live/grid` and a `grid` message on the live stream give the breakers, the grid
readings and the grid events in force, read from the telemetry. The instructor can start a grid event of their own
(`POST /api/training/grid-event`). The live page has a switchyard panel with a one-line diagram. All of it is
synthetic. See [the grid model](../physics/GRID_MODEL.md#status-api-and-web-panel-phase-8b).

**8c (Unity switchyard, done in the editor).** A 132 kV yard past the step-up transformer (bus, line bay with breaker and disconnectors),
the generator breaker on the bus duct, inspectors, breakers that follow `GEN_BKR` and `LINE_BKR`, and an event banner.
Disconnectors don't move, because the grid model has no signal for them. See
[the Unity worksite](../worksite/UNITY_WORKSITE.md#switchyard).

## Phase 9: field service

**9a (thin model, done).** Crew rosters and a maintenance log for the wash-planning study. See
[field service](../physics/FIELD_SERVICE.md).

**9b (work orders, API and web, done).** A recommendation becomes a draft work order that a person plans, assigns and
approves for a crew slot, and that then follows the plant simulator to done. The web app has a board, a crew calendar
and a wash and filter log. Crews are synthetic. See [work orders](../physics/WORK_ORDERS.md).

**9c (Unity work orders, done in the editor).** A work order board in the control room, create, approve and cancel from the control room
or the equipment a job is on (offline wash, filter change), and crew markers placed by crew state. See
[the Unity worksite](../worksite/UNITY_WORKSITE.md#work-orders-and-crews).

## Open items, any time

- **Web artifact:** rebuild and republish so the online version has the control room. Unit commands stay off there.
- **Gas path visibility:** the flow is hard to see at normal viewing distance. A design choice, either a stronger
  flow or one shown only in close-up.
- **Build fault on the development PC:** process launches during Unity builds sometimes fail with "Access is
  denied". `BEE_BUILD_THREADS=2` works around it, and the cause is still unknown. Since 22 December 2026 the Windows
  player build stops at `BuildPlayerDataGenerator`, whose process never starts, also with that setting and after a
  restart. So no player has the switchyard and work orders yet: they were checked with the scene playing in the editor.
