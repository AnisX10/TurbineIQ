# Unity worksite twin

A real-time 3D view of the whole onshore worksite, driven by the live twin. It is a desktop app built with
Unity (URP), meant for a Windows laptop or PC. The web Live twin page stays; this is the high-fidelity view.

**Boundary.** The app reads the twin API's stream and posts approvals to the API, which forwards them to the
**plant simulator only** (`command_log.target = 'simulator'`). It never connects to a real DCS, SCADA, PLC or
turbine controller. On real data the twin is advisory. The layout is a generic, simplified single-shaft
gas turbine plant: proportions are class estimates from public photos, not a site drawing or OEM model.

## What is in the scene

| Asset id (object name) | Shown | Live values |
| --- | --- | --- |
| `filter_house` | Inlet filter house | `FILTER_DP` (display band 12 / 20 mbar), `CTIM` |
| `gas_turbine` | Gas turbine package | health deltas (watch ≤ −1 %, alert ≤ −3 %), `CPD`, `CTD` |
| `generator` | Generator | `DWATT` |
| `exhaust_stack` | Exhaust stack (with exhaust haze while running) | `TTXM` |
| `transformer` | Step-up transformer | `EXPORT_MW`, `EXPORT_MVAR`, `XFMR_OIL_T` (`DWATT` without grid tags) |
| `gen_breaker` | Generator breaker, on the bus duct | `GEN_BKR` |
| `switchyard` | 132 kV switchyard and line bay | `LINE_BKR`, `GRID_FREQ`, `HV_BUS_KV`, export |
| `fuel_gas_skid` | Fuel gas skid | `FUEL_FLOW` |
| `control_room` | Control room and twin | estimator status, sensor alarm |
| `met_mast` | Weather mast | `AMB_T`, `AMB_P` |

The tone rules are the same as the web page (`frontend/src/features/site/siteLayout.ts`), ported in
`Runtime/SiteModel.cs`. They are display bands only; the maintenance advisor decides on cost.
Green means fine now: with no reading, or when the live link is lost, an asset goes grey. A watch or alert from the last
readings stays.

## How it is made

1. **Model.** `models/build_worksite.py` builds the site in Blender with procedural materials (painted steel,
   galvanised grating, concrete, heat-stained stack, settled desert dust). `models/export_worksite_unity.py`
   joins each asset into one mesh named by its twin asset id, bakes colour with ambient occlusion and a
   metallic-roughness map, and writes `Assets/TurbineIQ/Models/worksite.glb`. It runs in the cloud with the
   `bpy` wheel; Blender is not needed on the PC.

       python models/export_worksite_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/worksite.glb

   The bake gives the desert one flat sand colour, so `models/make_desert_base.py` multiplies it by
   large-scale variation (gravel patches, dune ridges, wind streaks) into `Textures/desert_base.jpg`. Re-run it
   after re-exporting the model:

       python models/make_desert_base.py unity/TurbineIQSite/Assets/TurbineIQ/Models/worksite.glb unity/TurbineIQSite/Assets/TurbineIQ/Textures/desert_base.jpg

2. **Rendering.** URP with 4096 px soft shadows in four cascades, SSAO, HDR with ACES tonemapping, soft
   bloom, mild colour grading, a procedural desert sky, distance haze, sky-driven ambient light and a
   real-time reflection probe. The sun follows a solar path (illustrative inland desert latitude, June). By
   default the time is fixed at late afternoon for long, readable shadows; Settings can follow the twin's
   clock instead (the simulator runs faster than real time, so the shadows then sweep quickly).
   The desert keeps a tiling sand detail texture so it stays crisp near the camera.

3. **Live link.** `Runtime/TwinLink.cs` opens `ws://<api>/api/live/stream` on a background thread and applies
   frames on the main thread each frame, so there is no polling delay. If the API cannot be reached three
   times before any snapshot arrives, it replays a recording from `Assets/StreamingAssets`. Once it has been live it
   never falls back: it keeps trying and shows "No plant data". **Settings → Recording**
   chooses which: `grid-record.jsonl` (the default: two days with a line outage, a wash, the work orders and crews) or
   `live-record.jsonl` (six weeks of fouling on the cloud twin, from before the switchyard and the work orders).
   Approve, Reject and the order buttons are disabled in replay.

## Walk mode

Press **V** (or **Walk** in the top bar) to walk the site as a field operator in PPE. The operator starts beside the
control room, facing the plant.

* **WASD** or the arrow keys move relative to the camera. **Shift** runs. Left-drag looks around, and scroll moves
  the camera in or out. **V** goes back to the site view.
* The operator collides with the equipment, pipe rack and fence. The camera pulls in rather than clip through them.
* Walk up to a piece of equipment and it is highlighted, with a prompt. **E** opens its live values and health, the
  same panel as clicking it in the site view.
* Operating is the existing approval loop, plus the unit commands. An open maintenance recommendation can be
  approved or rejected, with your name; load is set from the control room, an offline wash from the compressor
  inside the package and a filter change from the inlet filter house. Every command goes to the plant simulator only.
* The control room, the gas turbine package and the inlet filter house can be walked into: their doors open as you
  come up to them. The filter house is up its stair tower, on the deck over the package's cold end.

The operator is a placeholder built from primitives, with a procedural gait. A rigged character replaces it when a
prefab named `TurbineIQOperator` is in a `Resources` folder. It needs an Animator with a float parameter `Speed`
(m/s) that blends idle, walk and run.

**TurbineIQ > 4. Import Mixamo operator** builds that prefab from Mixamo downloads: one character (FBX for Unity,
T-pose, with skin) and Idle, Walking and Running animations (FBX for Unity, without skin, In Place), plus an optional
Button Pushing. It sets a Humanoid rig, a `Speed` blend tree (idle 0, walk 1.5, run 4.2 m/s), scales the figure to
1.78 m and puts a hard hat on the head bone. In batch mode use
`-executeMethod TurbineIQ.EditorTools.OperatorImporter.ImportFromArgs -tiq-mixamo <folder>`, then rebuild the scene and
player. Mixamo files are not committed to the repository.

## Inside the gas turbine package

Select the gas turbine package from the site view and the enclosure fades to a see-through shell. Inside is the
machine: inlet and guide vanes, the axial compressor, the can combustors and the turbine section, with a cutaway
facing the walkway. Each section can be inspected (click it) and shows its own live values and health. Where the
advisor has a command for that equipment (an offline wash for the compressor, a filter change for the inlet), its
inspector shows the open recommendation with Approve and Reject. Commands reach the plant simulator only.

### Walking into the package

On foot the package is a compartment you can enter (`models/export_package_unity.py`, baked to
`Assets/TurbineIQ/Models/gas_turbine_package.glb`; the scene builder swaps it in for the closed box under the same
`gas_turbine` node, as for the control room):

    python models/export_package_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/gas_turbine_package.glb

- **Doors:** two on the walkway side the cutaway faces (cold end and hot end) and one at the hot end of the far side.
  They open as the operator comes up to them. The machine is drawn once the operator is at the package, so it shows
  through an open door. The enclosure stays solid while walking; the see-through shell is for the site view.
- **Inside:** grating walkways down both sides and across the cold-end platform, with a handrail between them and the
  machine, wall lamps that come on as the operator comes near, and the compressor wash local panel on the cold-end
  platform. The roof stops drawing while the operator is inside (it still casts its shadow), so the camera can follow.
  The walkways are narrow beside the combustion cans (about 0.8 m), as in a real package.
- **Inspect by section:** walking up to the inlet, compressor, combustion system or turbine selects it and shows its
  readings: CTIM, CTD, CPD and IGV with compressor efficiency and flow at the compressor, fuel flow at the
  combustors, TTXM and output with turbine efficiency at the turbine.
- **Offline wash:** the compressor's inspector has **Offline wash**, on the operator's own call, besides any open
  recommendation. It asks for confirmation and the name it is recorded under, like the control room's unit control,
  and is offered while the unit runs or the line is out (the simulator refuses it during another job). The API
  (`POST /api/live/unit/offline-wash`) forwards it to the plant simulator's command topic. The unit then stops for an
  8 h simulated outage and compressor efficiency and flow recover most of their loss. The ack, the outage (unit
  status) and the recovery show in the HUD and on the control room screens. The operator reaches for the wash panel
  while it goes.

The machine is the conceptual 6B.03-class reference model (`models/ge_6b03_reference.blend`, a visual proxy, not OEM
geometry), fitted into the enclosure by `models/export_turbine_unity.py`:

    python models/export_turbine_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/gas_turbine_internals.glb

It needs Blender 5.3 or newer, or the `bpy` module from PyPI (`pip install bpy==5.3.0`, Python 3.13). Each section is
split into parts: casing, stationary vanes (IGVs, stators, nozzles), rotating parts and, for the combustor, the liners
and transition pieces. Every part has its origin on the shaft axis. Empties `gt_frame`, `gt_frame_x/y/z` mark reference
model points so Unity can place things in the machine's own coordinates.

### Exploded view, rotor and gas path

While the package is open, the **Inside the machine** panel (and the keys X and G) controls two views:

- **Exploded view** slides the sections apart along the shaft and lifts the casings and stationary vanes clear of the
  rotor, as when the upper casing half comes off. The rotor line, combustion liners and exhaust outlet stay in place.
  Labels and selection rings follow the sections. Closing the package reassembles the machine.
- **Gas path** shows the flow as particles. Air enters the bellmouth, passes through the compressor annulus, flows
  forward around the ten reverse-flow cans, burns aft through the liners and transition pieces, expands through the
  turbine and leaves down the exhaust outlet. The twin drives it: colour follows the measured temperatures (CTIM, CTD,
  TTXM). Firing temperature is not measured, so the combustor glow scales with fuel flow relative to the highest fuel
  flow seen this session. Flow speed scales with compressor discharge pressure relative to the highest CPD seen, and
  is slowed far below the real gas velocity. The flow fades out when the unit isn't running and while exploded.

The rotating parts spin while the twin reports the unit running and coast down when it stops. The spin is
illustrative: it is not the shaft speed, which isn't in the telemetry.

## Inlet filter house

The filter house sits on a 13.5 m deck over the package's cold end. On foot it is a building you climb up to and walk
into (`models/export_filterhouse_unity.py`, baked to `Assets/TurbineIQ/Models/filter_house.glb`; the scene builder
swaps it in under the same `filter_house` node, columns, deck and inlet duct included):

    python models/export_filterhouse_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/filter_house.glb

- **Stair tower:** five flights with landings, against the deck's south edge, in place of the closed model's caged
  ladder. Each flight has a plain slope (`fh_ramps`) that Unity keeps as a collider and doesn't draw, so the operator
  walks up smoothly. The weather hoods start above head height so the deck round the house stays clear.
- **Doors:** two on the east face (the one without hoods), one into each end of the aisle. They open as the operator
  comes up to them.
- **Inside:** a U-shaped aisle on the dirty-air side, between the hooded walls (their inlet screens) and the filter
  banks, floor to ceiling. An inspection bay near the south door has its pre-filters out, so the final filter
  cartridges behind show. Aisle lamps come on as the operator comes near; the roof stops drawing while they are
  inside, or while the filter house is selected from the site view.
- **Loading:** the pre-filters darken from clean to dusty as `FILTER_DP` rises from 5 mbar (clean) to 35 mbar (the
  simulator's trip). That is an illustration of loading, not a measurement.
- **Readings:** walking in selects the filter house: `FILTER_DP` with its bands (watch 12, alert 20 mbar), `CTIM`, and
  the ΔP trend in the top bar.
- **Filter change:** the filter house's inspector (and the inlet section's) has **Change filters**, on the operator's
  own call, besides any open recommendation. Same confirmation step and name as the control room, and offered
  while the unit runs or the line is out. The API (`POST /api/live/unit/filter-change`) forwards it to the plant simulator, which stops
  the unit for 4 h and puts the pressure drop back to clean. The operator reaches for the filter ΔP local panel
  while it goes; the ack, the outage and the falling ΔP show in the HUD and on the control room screens.

## Switchyard

Past the step-up transformer the site has a 132 kV yard: landing gantry, transformer bay, a three-phase tubular bus,
and one line bay with its breaker, disconnectors, instrument transformers and gantry, then two towers of outgoing
line (`models/export_switchyard_unity.py`, baked to `Assets/TurbineIQ/Models/switchyard.glb`):

    python models/export_switchyard_unity.py --out unity/TurbineIQSite/Assets/TurbineIQ/Models/switchyard.glb

The layout is generic and its clearances are class estimates, not a design. All grid values are synthetic
([grid model](../physics/GRID_MODEL.md)).

- **Breakers follow the tags.** The generator breaker shows `GEN_BKR` and the line breaker `LINE_BKR`. Each has a
  position plate (I closed, O open) and two lamps: red for closed, green for open, the usual switchgear convention.
  Without a reading there is no plate and both lamps are off. The panels also write the state in words.
- **Generator breaker position.** It is on the generator side of the transformer, because the grid model keeps the
  transformer energised from the grid while the unit is off line.
- **Disconnectors are fixed closed.** The grid model has no signal for them, so they don't move.
- **Inspector.** The switchyard, generator breaker and transformer show the grid tags. Frequency is flagged beyond
  0.05 Hz from nominal and voltage beyond 2 %, the same bands as the API.
- **Event banner.** While a grid event is active (frequency dip, high frequency, voltage sag, line trip) a banner
  names it. It uses the API's `grid` events, and works them out from the tags when the API sends none.

## Work orders and crews

The control room has a work order board on its south wall and a **WORK ORDERS** panel in the HUD. Both show the live
orders (planned, assigned, in progress, done, cancelled) with crew and planned start, and the state of each crew.
Orders and crews are synthetic ([field service](../physics/FIELD_SERVICE.md)).

- **Tied to the equipment.** An offline wash order also shows on the compressor's inspector and a filter change order
  on the filter house's. Both can be created, approved or cancelled there or in the control room, with a name and a
  confirmation step. An approved order waits for its planned start; the API then sends the command to the plant
  simulator. A job that has been sent can't be changed until the simulator answers.
- **What went wrong is said.** An approved job that could not be sent comes back unapproved, with the API's reason.
  A request without an answer gives up after 20 s, with a warning that it may still have gone through.
- **Crew markers.** Each crew on shift is two figures with a ring and a label. They stand at the control room when
  available, at the package's cold-end door during a wash, and at the filter house stair during a filter change.
  Their positions follow the crew state; they are not tracked positions.
- **Needs the work order API.** Without `work_orders` in the stream the board says so and the actions are hidden.
  In recorded replay the orders show but can't be changed.

`unity/record_grid_demo.py` records `StreamingAssets/grid-record.jsonl`, the grid disturbance scenario with a wash
planned for the second morning, using the API's own live state and work order board.

`unity/serve_demo_plant.py` serves a live demo plant without a broker or a database: the API's own routes and board,
with the simulator answering in the same process. With it, `-tiq-order-check` presses the order buttons in the running
scene (create, approve, cancel, a send that fails, an API that doesn't answer) and writes each check to `orders.txt`:

    python unity/serve_demo_plant.py --faults
    Unity.exe -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.ReviewShots.Run -tiq-api http://127.0.0.1:8011 -tiq-order-check <folder> -logFile orders.log

`-tiq-own-call-check <folder>`, with the server started without `--faults`, presses the wash and filter buttons in the
compressor and filter house inspectors: ask, cancel, ask again, send. It checks the name that is recorded, the
simulator's answer and that an open order for the same job closes, and writes `own-calls.txt`.

## Control room

The control room is an enterable building (`models/export_control_room_unity.py`, baked in Blender like the rest of
the site, to `Assets/TurbineIQ/Models/control_room.glb`). The scene builder swaps it in for the closed box in
`worksite.glb`, under the same `control_room` node, so picking, rings and the inspector work as before.

- **Doors** swing open as the field operator walks up to them, and close behind.
- **Roof**: while the operator is inside, the roof and ceiling stop drawing but still cast their shadow, so the
  camera can look in. Selecting the control room from the site view lifts the roof off the same way. The ceiling
  lights come on while the room is selected or the operator is near.
- **Screens**: three wall screens, two desk screens and the console screen show the twin live. They show the unit
  (output, status, dispatch, key tags), trends, alarms and advice, machine health, the unit command log with the
  simulator's answers, and the unit console. They are one UI Toolkit panel drawn into a render texture
  (`ControlRoomScreens`), so they never take the mouse from the HUD.
- **Unit control** (HUD panel when the control room is selected): **Base load**, or a **Load set point** from 22 to
  60 MW. Nothing is sent until the operator confirms the command and the name it is recorded under. The API
  (`POST /api/live/unit/base-load` and `/api/live/unit/load-setpoint`, plus `/api/live/unit/offline-wash` from the
  package and `/api/live/unit/filter-change` from the filter house) forwards only these unit commands, and only to the plant simulator's command topic. The simulator refuses set points below 22 MW. Its ack shows in the HUD log and
  on the screens. In recorded replay and in the web build, unit commands are off.

A second API (for example a test instance on another port) can run beside the live one: each API process connects to
the MQTT broker with its own client id.

## Set up on Windows

Needs Unity 6 (6000.x) with Windows Build Support. Signing in to Unity Hub and accepting the licence is
done by you.

    cd unity\TurbineIQSite
    "C:\Program Files\Unity\Hub\Editor\<version>\Editor\Unity.exe" -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.Bootstrap.Run -logFile bootstrap.log
    "C:\Program Files\Unity\Hub\Editor\<version>\Editor\Unity.exe" -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.SceneBuilder.Build -quit -logFile scene.log
    "C:\Program Files\Unity\Hub\Editor\<version>\Editor\Unity.exe" -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.SceneBuilder.BuildPlayer -logFile build.log

The same three steps are in the editor's **TurbineIQ** menu. Then run `Build\TurbineIQ Worksite.exe`, or open
`Assets/TurbineIQ/Scenes/Worksite.unity` and press Play. Add `-tiq-out "<folder>\TurbineIQ Worksite.exe"` to the
player build to write it somewhere else (for example while the usual player is open).

To use the live twin, run the API with the live bridge (`TURBINEIQ_LIVE=1`) and the plant, health and MQTT
services, then set the API address in Settings (default `http://127.0.0.1:8001`).

Command-line options for the player:

| Option | Effect |
| --- | --- |
| `-tiq-api http://host:port` | API address for this run |
| `-tiq-replay` | start on the recording last chosen in Settings (at first `grid-record.jsonl`) |
| `-tiq-replay-file <name>` | replay this recording from `StreamingAssets`: `grid-record.jsonl` or `live-record.jsonl` |
| `-tiq-grid-shots <folder>` | the same as `-tiq-shots`, for the switchyard, work orders and crews |
| `-tiq-order-check <folder>` | press the work order buttons against a live API and write what came back, then quit |
| `-tiq-own-call-check <folder>` | the same for the wash and filter buttons on the operator's own call |
| `-tiq-shots <folder>` | fly through a set of views, save a PNG of each, then quit (for reviews). Add `-tiq-replay-file live-record.jsonl`, or the views depend on the recording chosen in Settings |

The review screenshots also work without a player build. This plays the scene in the editor in batch mode and draws the
same views into textures (no `-quit`: it exits when done):

    Unity.exe -batchmode -projectPath . -executeMethod TurbineIQ.EditorTools.ReviewShots.Run -tiq-replay-file grid-record.jsonl -tiq-grid-shots <folder> -logFile shots.log

## Controls

Left-drag orbits (with momentum), right- or middle-drag pans, the scroll wheel zooms toward the cursor,
WASD moves, Q/E turns. Click equipment, its label or its row to fly to it and open its card. F frames the
whole site, T starts a slow tour, Esc clears the selection. After 45 s idle the camera tours on its own. With the turbine package open, X toggles
the exploded view and G the gas path.

## Performance

Aimed at a laptop with a 2 GB GPU (MX570). Frame rate on that laptop is not measured yet. **Settings → Rendering → Balanced** lowers the
render scale to 85 %, shadow distance to 200 m and MSAA to 2×. The HUD shows frames per second in Settings.

## Online version (web build)

**TurbineIQ > 5. Build web player** (or `-buildTarget WebGL -executeMethod TurbineIQ.EditorTools.SceneBuilder.BuildWeb`)
writes a WebGL 2 build to `Build/Web`, gzip-compressed with the loader's own decompression so any static host can
serve it. It needs the Web Build Support module. A browser page has no threads or socket client, so the web build
always plays a recorded stream; Live twin, Connect and approvals are turned
off there and stay in the Windows app.

`unity/web-host/package_web.py Build/Web <out> --part-mb 10` splits the large build files into parts and writes each
as base64 text (`.txt`, about 14 MB each), since the artifact host serves text and web types but not raw binary
files. It gives StreamingAssets files the host would not serve a `.txt` name (`live-record.jsonl.txt`), fills
`unity/web-host/index.html` (loader page with real download progress, which decodes the parts and maps the renamed
files) with the part list, and prints the files to publish. The part names carry a hash of the build, because browsers
keep the parts: after publishing a new build, remove the old parts. Size: about 102 MB for a 73 MB build, in two publish calls
under the 64 MB per-call limit.

A browser gives Unity no system fonts, so the HUD's font is included: Liberation Sans
(`Assets/TurbineIQ/Resources/Fonts`, SIL Open Font License), set in `TurbineIQTheme.tss`. Unity's own default font has no
minus sign, Δ or σ: without it, a loss of 2 % reads as a gain online.

On a PC where process launches during the build sometimes fail with "Access is denied", set `BEE_BUILD_THREADS=2`
before the batch-mode build: fewer build jobs at once avoided the failures here. The build includes the Mixamo operator, so it is published privately and never committed to this public
repository.
