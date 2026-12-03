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
| 2. Gas turbine package | Walk-in enclosure, three doors, walkways and lamps, live readings by section, offline wash from the compressor | `claude/gt-package` |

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

## Phase 3: inlet filter house

**Goal:** see why the filter alarm is on, and act on it.

- **3D:** filter house with an access door and an inside view of the filter stages (weather hoods, pre-filters,
  final filters), and the duct to the compressor bellmouth.
- **Live:** filter ΔP (FILTER_DP) on the filter house itself, with its watch and alert bands (12 and 20 mbar) and
  trend. The filters visibly load as ΔP rises (colour or a fill level, labelled as illustrative).
- **Commands:** **Filter change**, already a simulator command (4 h). Confirmation step and name as before.
- **New data:** none needed.
- **Done when:** a filter change goes to the simulator and FILTER_DP falls back after it, on the filter house, in
  the HUD and on the control room screens.
- **Size:** about half a day to a day.

## Phase 4: fuel gas skid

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

## Phase 5: generator

**Goal:** see the power leave the site.

- **3D:** generator enclosure with access door, the rotor and stator visible inside (as the turbine internals),
  the terminal box and the bus duct to the step-up transformer.
- **Live:** output (DWATT) on the generator and the transformer. The rotor turns with the turbine shaft.
- **New data:** voltage, current, power factor, winding and bearing temperatures are not published today. Same
  decision as phase 4: add them to the simulator as synthetic tags, or show them as not measured.
- **Commands:** none. Load is set from the control room.
- **Done when:** the generator shows live output and turns with the shaft, and any added tags are tested and
  documented.
- **Size:** about one day, plus about half a day for new tags.

## Phase 6: site sweep (optional)

Exhaust stack and silencer (TTXM at the stack, the plume already exists), weather mast (AMB_T, AMB_P), step-up
transformer and the pipe rack: inspector panels and small visual ties to the live data. A shorter phase to finish
the site so every listed asset has something live on it.

## Open items, any time

- **Web artifact:** rebuild and republish so the online version has the control room. Unit commands stay off there.
- **Gas path visibility:** the flow is hard to see at normal viewing distance. A design choice, either a stronger
  flow or one shown only in close-up.
- **Build fault on the development PC:** process launches during Unity builds sometimes fail with "Access is
  denied". `BEE_BUILD_THREADS=2` works around it, and the cause is still unknown.
