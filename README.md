<div align="center">

# TurbineIQ

**Physics-based digital twin and predictive maintenance for industrial gas turbines**

[![CI](https://github.com/AnisX10/TurbineIQ/actions/workflows/ci.yml/badge.svg)](https://github.com/AnisX10/TurbineIQ/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB)
![TypeScript](https://img.shields.io/badge/frontend-React%20%2B%20Three.js-61DAFB)
![Unity 6 URP](https://img.shields.io/badge/3D-Unity%206%20URP-222222)
![Status](https://img.shields.io/badge/status-pilot--ready%20prototype-orange)

![Onshore worksite twin](docs/images/worksite-overview.jpg)

</div>

TurbineIQ estimates the gas-path health of a heavy-duty, single-shaft gas turbine from ordinary plant tags, flags
when a compressor wash or an inlet filter change may be worth scheduling, and shows the whole onshore site
live in 3D. A person approves every action; the twin never writes to a control system.

## Tested on real turbine data

The twin was run on five years of hourly data from a real gas turbine (public UCI 551 data set, 36,733 hours,
2011 to 2015). It was calibrated with three numbers on 2011 only, then asked to predict 2012 to 2015.

| Base load, four unseen years | Twin | Twin + inferred inlet cooling | Data-only regression |
|---|---:|---:|---:|
| Power output, mean error | 2.4 % | **1.3 %** | 1.3 % |
| Compressor discharge pressure, mean error | 1.2 % | 1.2 % | 1.1 % |
| Exhaust temperature, mean error | 4.7 K | 5.3 K | 4.3 K |

* **Five inlet filter changes found without a maintenance log**, from the residuals alone, plus a lasting +5 K
  exhaust temperature shift in 2014 that an engineer would want explained.
* The fitted filter history became a **site profile** (clean pressure drop, change limit, loading rate, inlet
  cooler, part-load exhaust isotherm) that the advisor and simulator now use.

![Filter changes and exhaust shift found in the real data](docs/validation/real-data/filter-and-exhaust-timeline.png)

**What this does not show yet.** Accuracy is established at base load; part load depends on the site's control
curve (1.3 % CDP error once fitted). The health estimator itself has not run on real data, because UCI 551 has no
compressor discharge temperature or fuel flow. Inside the calibration range the physics ties a data-only model; its
advantage is that it explains *why* and extrapolates when the site's inlet system is known. Full method and limits:
[docs/validation/REAL_DATA_CHECK.md](docs/validation/REAL_DATA_CHECK.md).

## What it does

| Capability | How |
|---|---|
| **Gas-path physics** | Real-gas TESPy model of a 6B.03-class unit, calibrated to the public catalog rating, with off-design and load control. |
| **Health estimation** | Unscented Kalman filter on compressor flow, compressor efficiency and turbine efficiency, with ±2σ uncertainty and sensor-drift detection. |
| **Maintenance advice** | Prices each health loss in money per hour and proposes a wash or filter change for a named person to approve or reject. |
| **Live 3D worksite** | Unity URP model of the whole onshore site (filter house, package, generator, fuel gas skid, transformer, control room) bound to live tags. Walk in, open the enclosure, inspect each asset. |
| **Web console** | React and Three.js: live tags, health trends, recommendations, worksite and turbine views. |
| **Operator training** | Instructor station with scripted scenarios (sandstorm, drifting filter, price peaks). The debrief prices every trainee decision against the twin's own advice. |
| **Recorded-data replay** | Run the same twin on a historian or DCS export, advisory only. |

<p align="center">
  <img src="docs/images/gas-turbine-package.jpg" width="49%" alt="Gas turbine package opened in the 3D worksite">
  <img src="docs/images/live-twin.png" width="49%" alt="Live twin web console">
</p>

## Architecture

```mermaid
flowchart LR
    SIM["Plant simulator<br/>or recorded data"] -- telemetry --> MQTT[("MQTT")]
    MQTT --> TSDB[("TimescaleDB<br/>+ Grafana")]
    MQTT --> UKF["Health estimator<br/>UKF on TESPy physics"]
    UKF --> ADV["Maintenance advisor"]
    ADV --> REC["Recommendations<br/>person approves"]
    REC --> API["FastAPI<br/>REST + WebSocket"]
    API <--> WEB["Web console"]
    API <--> UNITY["Unity 3D worksite"]
    API -- approved command,<br/>simulator only --> SIM
```

Package layers, data flow and safety boundaries: [docs/architecture/OVERVIEW.md](docs/architecture/OVERVIEW.md).

```text
src/turbineiq/
  engineering/   gas-path physics (TESPy 6B.03-class model, off-design, load control)
  plant/         plant simulator: degradation, sensors, control, MQTT contract
  twin/          health estimator, baseline, site profile, advisor, recommendations, replay
  validation/    gates against public and real data
  training/      scenarios, sessions, reference runs, debrief
  api/           FastAPI: live twin, training, workbench endpoints
frontend/        React + TypeScript web console
unity/           Unity 6 URP worksite and WebGL host
models/          reproducible Blender scripts for the equipment geometry
infra/           Mosquitto, TimescaleDB schema, Grafana provisioning
scenarios/       training scenarios (TOML)
docs/            architecture, physics, validation, worksite, project
```

## Quickstart

Requirements: Python 3.11+, Node 20+, Docker. Unity 6 only for the 3D worksite.

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev,twin]"
cp .env.example .env                                     # change the local passwords
docker compose up -d                                     # MQTT, TimescaleDB, Grafana on localhost

python -m turbineiq.plant.run --steps 5000               # plant simulator
python -m turbineiq.twin.ingest                          # telemetry to TimescaleDB
python -m turbineiq.twin.health_service                  # estimator + advisor
TURBINEIQ_LIVE=1 uvicorn turbineiq.api.main:app --port 8000

cd frontend && npm ci && npm run dev                     # web console on http://localhost:5173
```

Run the twin on recorded data, or repeat the real-data check:

```bash
python -m turbineiq.twin.replay export.csv --mapping tags.json --out estimates.csv --site site.json
python -m turbineiq.validation.real_data data/external/uci551 --out docs/validation/real-data
```

The Unity worksite: [docs/worksite/UNITY_WORKSITE.md](docs/worksite/UNITY_WORKSITE.md).
Training sessions: [docs/worksite/TRAINING.md](docs/worksite/TRAINING.md).

## Quality

```bash
pytest -q                       # Python unit, integration and validation tests
ruff check src tests
cd frontend && npm test && npm run build
```

Every push runs these in GitHub Actions. Validation gates and their results are in [docs/](docs/README.md).

## Scope and honesty

* **Simulated plant, real physics.** Closed-loop results run on the plant simulator. Maintenance savings are
  simulated and use placeholder economics (electricity, fuel, wash and filter costs) until a site supplies its own.
* **No proven savings on a real plant.** In simulation, on plants that differ from those the wash calendar was tuned for,
  the twin earned slightly more on average than a calendar updated for prices (about 0.13 % of the margin). Averaged over
  the assumed ranges; the size of the gain depends on them and is not an estimate for a real plant. Against a calendar tuned
  for the plant's own conditions it showed no clear advantage
  ([results](docs/validation/research/ADAPTIVITY_RESULTS.md), [first run](docs/validation/research/RESULTS.md)). In the first
  run it also clearly lost in one case, daily cycling without crew or grid limits. The second run used an improved wash
  rule that is off by default in the live twin.
* **Advisory only.** No DCS, SCADA or PLC write path exists. Commands reach the simulator only.
* **Generic geometry.** The 3D site is a simplified onshore layout with class-level proportions from public photos,
  not a site or OEM drawing. "6B.03-class" refers to the public rating used for calibration. TurbineIQ is
  independent and not affiliated with or endorsed by any turbine manufacturer.
* **No proprietary data** is in this repository. Third-party assets licensed to the author (such as the operator
  character) are not redistributed.

## Working with real plant data

The next step is a pilot on one unit. An export with compressor discharge temperature, fuel flow, IGV angle,
timestamps and a wash and filter-change log would allow the first test of the health estimator on a real machine
and a site profile fitted to that unit. Data stays on site; the twin runs locally.

Contact: [AnisX10 on GitHub](https://github.com/AnisX10).

## License

Copyright © 2026 AnisX10. All rights reserved. See [LICENSE](LICENSE).

The Unity worksite includes the font Liberation Sans under the [SIL Open Font License](unity/TurbineIQSite/Assets/TurbineIQ/Resources/Fonts/LiberationSans-LICENSE.txt).
