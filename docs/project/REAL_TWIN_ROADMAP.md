# Real-twin roadmap

Goal: a real digital twin of a GE 6B.03-class single-shaft unit, not a shadow. The twin (1) recalibrates its physics model to sensor data, (2) estimates component health that is not measured, (3) predicts, and (4) feeds back to the asset.

## Two loops

- **Loop A, fully automatic (now):** a separate plant-simulator process holds hidden degradation and acts as the physical machine. The twin sees only noisy sensors over MQTT, estimates health, and sends commands back to the simulator. Because the hidden truth is known, the twin can be scored.
- **Loop B, advisory (later):** the same twin runs on recorded or historian data from a real unit, with the owner's permission. It recommends actions and checks their effect. It never writes to a real control system.

## Reused open-source building blocks

| Layer | Package | Licence |
|---|---|---|
| Gas-path physics | [TESPy](https://github.com/oemof/tespy) | MIT |
| Health estimation (Phase 4) | [filterpy](https://github.com/rlabbe/filterpy) UKF | MIT |
| Bus / store / dashboards | Eclipse Mosquitto, TimescaleDB, Grafana (official images) | EPL/EDL, Apache-2.0 (TimescaleDB community features under the Timescale License), AGPL-3.0 |
| Later: transient plant | OpenModelica + ThermoPower/ThermoSysPro → FMU → [FMPy](https://github.com/CATIA-Systems/FMPy) | check each |
| Later: plant-style tags | [opcua-asyncio](https://github.com/FreeOpcUa/opcua-asyncio) | LGPL-3.0 |

## Phases and gates

| Phase | Delivers | Gate |
|---|---|---|
| **1 (done, #14)** | Scope change, Docker environment, TESPy 6B.03 model calibrated to the catalog | Design point within ±2 % of the catalog for output, efficiency, exhaust temperature and exhaust flow |
| **2 (done, #15; see GE_6B03_OFFDESIGN.md)** | Off-design: compressor map, turbine flow capacity, IGV and exhaust-temperature control, ambient corrections | Base-load output, exhaust flow and heat rate vs compressor inlet temperature within ±3.5 pts of GE GER-3567H Fig. 9 (passed). Trends compared with real [UCI 551](https://archive.ics.uci.edu/dataset/551) data: exhaust T and CDP agree, warm-side output diverges (documented) |
| **3 (done, #16; see PLANT_SIMULATOR.md)** | Plant simulator process (hidden degradation, sensor noise and drift) → MQTT → TimescaleDB | The simulator streams the 6B.03 tag set, and the twin stores it, with no access to the hidden truth (end-to-end test passes against the compose stack) |
| **4 (done, #17, #18; see HEALTH_ESTIMATOR.md)** | UKF health estimator (compressor flow and efficiency, turbine efficiency). Turbine flow capacity is deferred: with four gas-path measurements it would use up the one redundancy that drift detection needs. `synthetic_true_*` removed from the twin view. | Recovers injected degradation within a stated error band, and tells sensor drift apart from fouling (passed. A fitted baseline makes health relative to a reference period, which removes the model-mismatch offset) |
| **5 (done, #19; see MAINTENANCE_ADVISOR.md)** | Wash/filter advisor (average-cost rule on twin-estimated losses) + Approve → simulator command loop | Over a simulated year, the twin's recommendations beat a fixed-calendar wash on net margin (passed, by 0.35 % to 0.5 %, single seed, placeholder economics). An early result: against a well-tuned calendar the final tests found no clear advantage ([first run](../validation/research/RESULTS.md), [second run](../validation/research/ADAPTIVITY_RESULTS.md)) |
| **6 (see LIVE_TWIN.md)** | Live WebSocket UI, 3D coloured by *estimated* health, approve/reject from the page (simulator only), CSV/historian source for Loop B | Same twin runs on recorded data in advisory mode (passed on a simulator-generated export in US field units: replay matches the live estimate within 0.02 pts. No real 6B.03 export replayed yet) |
