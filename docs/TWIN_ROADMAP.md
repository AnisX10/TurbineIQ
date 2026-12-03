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

## Phase 2: gas turbine package, full access

**Goal:** walk into the enclosure and work around the machine, not only look at it through the cutaway.

- **3D:** enclosure doors (as in the control room, opening on approach), an inner walkway and platform along the
  machine with handrails, lighting inside the enclosure. The cutaway stays for the site view.
- **Inspect by section:** walking up to the compressor, combustion section or turbine selects it and shows that
  section's live readings: CTIM, CTD, CPD and IGV at the compressor, fuel flow at the combustors, TTXM at the
  turbine exit, with health (compressor efficiency and flow, turbine efficiency) from the twin's estimate.
- **Commands:** **Offline wash** from the compressor section, already a simulator command (8 h outage). Same
  confirmation step and name as the control room, and only while the unit is in a state the simulator accepts.
- **New data:** none needed.
- **Done when:** the operator can walk in, round the machine and out without clipping; each section shows its
  readings; an offline wash goes to the simulator and its ack, outage and recovery show in the HUD and on the
  control room screens.
- **Size:** about one working day.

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
