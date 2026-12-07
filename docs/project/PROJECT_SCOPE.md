# TurbineIQ project scope

## Finalized configuration

- **Machine model:** simplified single-shaft, open-cycle industrial gas turbine (Brayton cycle).
- **LLM deployment:** hybrid. Local deterministic engineering, synthetic-data, analytics, and retrieval components; optional cloud LLM for natural-language planning and explanation.
- **Demonstration data:** synthetic only, generated reproducibly from explicit model assumptions.
- **Interface:** local Streamlit prototype.

## Included in the MVP

1. Validated compressor, combustor, turbine, shaft, and generator calculations with state-point outputs and stated assumptions.
2. Seeded baseline and perturbation scenarios derived from the deterministic model, plus labelled sensor faults.
3. Data completeness, timestamp, range, flat-line, and robust outlier checks.
4. An offline synthetic digital-twin demonstrator with a synthetic asset ID, time-selected state, model/observation comparison, and explicit provenance.
5. Local document ingestion and search that returns source and page/section citations.
6. One constrained assistant with allow-listed calculation, scenario, analytics, and retrieval tools.
7. Streamlit views for a three-minute end-to-end demonstration.

## Explicit exclusions

- A physical digital twin synchronized to a real turbine, real-time monitoring, live turbine connectivity, DCS/SCADA/PLC data or control.
- Autonomous maintenance decisions or commands.
- OEM-specific performance curves, fabricated OEM specifications, or unsourced operating thresholds.
- Real or confidential FieldCore data or documents.

## Modeling and safety boundaries

The cycle model is a transparent constant-property approximation. The twin represents a synthetic asset and is synchronized only to generated samples; it does not mirror or predict a real machine. Inputs and assumptions are illustrative and are not certified as safe for any real equipment. Synthetic anomalies demonstrate software behavior, not actual failure modes.

## Scope change

On 2 November 2026, the user changed the earlier no-digital-twin exclusion. TurbineIQ now includes a **synthetic, offline digital-twin demonstrator**. No real-time connection, industrial interface, or control capability was added.


## Scope change: real-twin roadmap (29 November 2026)

The user changed the project goal from a synthetic *shadow* to a **real digital twin** of a GE 6B.03-class single-shaft unit. A twin here means four things: the physics model is continuously recalibrated to sensor data, it estimates states that are not measured (component health), it predicts, and its output feeds back to the asset. See [REAL_TWIN_ROADMAP.md](REAL_TWIN_ROADMAP.md).

**Now in scope:**

- A real-gas TESPy model of the 6B.03 gas path, calibrated to the public GE Vernova catalog rating ([GE_6B03_CALIBRATION.md](../physics/GE_6B03_CALIBRATION.md)).
- A separate plant-simulator process that holds hidden degradation and plays the role of the physical machine. The twin sees only its noisy sensor stream.
- Estimation of component health parameters from sensor data (state estimation), with uncertainty.
- Prognostics and recommendations such as offline-wash timing, inlet-filter change and load setpoints.
- A command channel from the twin to the **simulator only**, so the loop is closed and the twin's benefit can be measured against the simulator's hidden truth.
- A local message bus, time-series store and dashboards (Docker Compose: Mosquitto, TimescaleDB, Grafana).
- Later, advisory operation on recorded or historian data from a real unit, with the owner's written permission.

**Still excluded:**

- Any connection that writes to a real DCS, SCADA, PLC, turbine controller or protection system. On real data the twin is advisory only, and people make the decisions.
- OEM-confidential documents, maps, limits or manuals. Every calibrated value is an *effective* model parameter derived from public data, not an OEM specification or an operating limit.
- Publishing any employer or customer data.

The earlier exclusions on physical synchronization and inferring machine health are superseded by this section. The safety and confidentiality exclusions stand.
