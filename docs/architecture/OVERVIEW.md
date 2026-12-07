# Architecture overview

TurbineIQ is organised as a closed loop between a **plant** (simulated, or recorded data from a real unit) and a
**twin** that estimates the machine's health and advises on maintenance. A person approves every action.

```mermaid
flowchart LR
    subgraph Plant["Plant side"]
        SIM["Plant simulator<br/>plant/"]
        REC["Recorded plant data<br/>historian / DCS export (CSV)"]
    end

    subgraph Bus["Message bus and storage"]
        MQTT[("MQTT broker<br/>Mosquitto")]
        TSDB[("TimescaleDB")]
        GRAF["Grafana"]
    end

    subgraph Twin["Twin (turbineiq.twin + engineering)"]
        PHYS["Gas-path physics<br/>TESPy 6B.03-class model<br/>engineering/"]
        UKF["Health estimator<br/>UKF + sensor checks<br/>twin/estimator.py"]
        BASE["Measurement baseline<br/>and site profile"]
        ADV["Maintenance advisor<br/>wash / filter timing"]
        RECS["Recommendations<br/>review and approval"]
    end

    subgraph Apps["Operator applications"]
        API["FastAPI<br/>REST + WebSocket<br/>api/"]
        WEB["Web console<br/>React + Three.js<br/>frontend/"]
        UNITY["3D worksite<br/>Unity URP<br/>unity/"]
        INSTR["Instructor station<br/>training/"]
    end

    SIM -- telemetry --> MQTT
    MQTT --> TSDB --> GRAF
    MQTT --> UKF
    REC -- replay, advisory only --> UKF
    PHYS --> UKF
    BASE --> UKF
    UKF --> ADV --> RECS
    RECS -- health, recommendations --> MQTT
    MQTT --> API
    API <--> WEB
    API <--> UNITY
    INSTR --> API
    WEB -- approve / reject --> API
    API -- approved command --> MQTT -- simulator only --> SIM
```

## Layers and packages

All Python code is in one package, `src/turbineiq`. Each sub-package has one job and depends only on the layers
below it.

| Layer | Package | Responsibility |
|---|---|---|
| Physics | `engineering/` | Real-gas TESPy model of a 6B.03-class single-shaft unit (`ge6b03.py`), calibrated to the public catalog rating; off-design operation and simplified load control (`offdesign.py`). |
| Plant | `plant/` | Stand-in for the physical unit: hidden degradation (fouling, filter loading, wear), sensors with noise and faults, simple control, auxiliary tags (fuel gas skid, generator, lube oil). Publishes on MQTT (`bus.py` is the message contract). |
| Twin | `twin/` | What the operator's side knows. `estimator.py` (unscented Kalman filter on gas-path health), `baseline.py` (absorbs model-versus-machine offsets), `site.py` (per-unit settings fitted from history), `advisor.py` (when a wash or filter change pays), `recommendations.py` (a person decides), `ingest.py` (MQTT to TimescaleDB), `replay.py` (run the same twin on recorded data, advisory only). |
| Validation | `validation/` | Gates that test the twin against evidence: public GE ambient curves (gate 2), hidden-degradation recovery (gate 4), advisor versus calendar maintenance (gate 5), and five years of real turbine data (`real_data.py`). |
| Training | `training/` | Scenario files (`scenarios/*.toml`), the session runner, reference runs and the priced debrief behind the instructor station. |
| Interfaces | `api/` | FastAPI: live twin state over REST and WebSocket (`live.py`), training controls (`training.py`), and the earlier workbench endpoints (`main.py`). |
| Earlier workbench | `synthetic/`, `analytics/`, `rag/`, `agent/`, `ui/` | The first prototype: seeded synthetic scenarios, data-quality checks, cited local document search and a bounded engineering assistant. Kept and tested; see [LEGACY_WORKBENCH.md](LEGACY_WORKBENCH.md). |

Other top-level folders:

| Folder | Contents |
|---|---|
| `frontend/` | React + TypeScript web console (live twin page, worksite and turbine 3D views, instructor station). |
| `unity/` | Unity 6 URP project of the onshore worksite (`TurbineIQSite`) and the WebGL host page. Build output is never committed. |
| `models/` | Reproducible Blender scripts that generate the equipment geometry and export it to the web console and Unity. |
| `infra/` + `docker-compose.yml` | Local Mosquitto, TimescaleDB schema and Grafana provisioning, bound to localhost. |
| `scenarios/` | Training scenarios, one TOML file each. |
| `apps/` | Entry point of the earlier Streamlit workbench. |
| `tests/` | Unit, integration and validation tests (pytest), plus `frontend/e2e` (Playwright). |

## Two loops

* **Loop A, closed loop on the simulator.** Telemetry flows from the plant simulator over MQTT to the health service,
  which publishes health estimates and recommendations. The API bridges them to the web console and the Unity
  worksite. An approved recommendation becomes a command that reaches the **simulator only**. Details:
  [LIVE_TWIN.md](LIVE_TWIN.md).
* **Loop B, advisory on recorded data.** A historian or DCS export is mapped onto TurbineIQ tags and replayed
  through the same estimator, baseline and advisor. The output is a CSV of estimates and advisory notes. Nothing is
  sent to any machine. This is how the twin is checked on real data:
  [REAL_DATA_CHECK.md](../validation/REAL_DATA_CHECK.md).

## Safety and trust boundaries

* There is **no DCS, SCADA or PLC write path**. Commands reach the plant simulator only; on real data the twin is
  advisory.
* Every recommendation needs a named person to approve it, and the decision is logged.
* The local services bind to localhost. Credentials live in `.env`, which is never committed.
* The optional cloud language model in the earlier workbench is off by default and can only call an allow-listed set
  of local functions: [AGENT_AND_PRIVACY.md](AGENT_AND_PRIVACY.md).
