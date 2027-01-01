# TurbineIQ documentation

Start with the [architecture overview](architecture/OVERVIEW.md), then the [real-data check](validation/REAL_DATA_CHECK.md).

## Architecture

| Document | What it covers |
|---|---|
| [Overview](architecture/OVERVIEW.md) | Components, data flow, package layers, safety boundaries |
| [Live twin](architecture/LIVE_TWIN.md) | Closed loop on the simulator, recorded-data replay, how to start the stack |
| [Assistant and privacy](architecture/AGENT_AND_PRIVACY.md) | Bounded assistant, tool allow-list, cloud opt-in |
| [Earlier workbench](architecture/LEGACY_WORKBENCH.md) | The first synthetic prototype |

## Physics and models

| Document | What it covers |
|---|---|
| [6B.03 calibration](physics/GE_6B03_CALIBRATION.md) | TESPy gas-path model and calibration to the public rating |
| [Off-design and load control](physics/GE_6B03_OFFDESIGN.md) | Part load, ambient effects, gate 2 |
| [Public data review](physics/GE_6B03_PUBLIC_DATA_REVIEW.md) | Which public sources were used and their limits |
| [Plant simulator](physics/PLANT_SIMULATOR.md) | Hidden degradation, sensors, control, MQTT contract |
| [Grid model](physics/GRID_MODEL.md) | Synthetic switchyard and grid tags, droop, line trips, grid events |
| [Field service](physics/FIELD_SERVICE.md) | Synthetic crew shifts, maintenance log with before and after readings, draft work orders |
| [Site climate](physics/SITE_CLIMATE.md) | Phase 11a: Hassi R'Mel temperatures, air pressure and dust days from station reports |
| [Work orders](physics/WORK_ORDERS.md) | Phase 9b: jobs from advice to done, synthetic crew calendar, wash and filter log |
| [Wash planner](physics/WASH_PLANNER.md) | Phase 10: books the cheapest wash slot the crews and the grid allow; synthetic grid calendar |
| [Health estimator](physics/HEALTH_ESTIMATOR.md) | Unscented Kalman filter, sensor-fault checks, gate 4 |
| [Maintenance advisor](physics/MAINTENANCE_ADVISOR.md) | Wash and filter timing, economics, gate 5 |

## Validation

| Document | What it covers |
|---|---|
| [Real-data check](validation/REAL_DATA_CHECK.md) | Twin against five years of a real gas turbine (UCI 551): accuracy, filter changes, limits |
| [Research test run](validation/research/RESULTS.md) | RQ2 and RQ3: the twin against tuned and 30-day calendars, 1,710 two-year runs |
| [Estimator that tracks the fouling rate](validation/estimator-v2/README.md) | Passed its one test on 30 new simulated plants: 25 inside the band against 22 |
| [Hybrid prediction](validation/hybrid/README.md) | Physics with a small learned correction on UCI 551, 7 and 30 days ahead (exploratory) |
| [Fouling forecast](validation/fouling-forecast/README.md) | Fouling and extra fuel 7 and 30 days ahead on simulated plants (exploratory) |
| [Fault finder](validation/fault-finder/README.md) | Faults hidden behind fouling: passed its one test on 300 simulated plant-years, but finds vane faults reliably only on plants that change load |
| [Synthetic scenarios](validation/SYNTHETIC_SCENARIOS.md) | Seeded scenario bank used by the earlier workbench |
| Raw results | [real-data/](validation/real-data/), [gate5/](validation/gate5/), [gate5-site/](validation/gate5-site/) |

## 3D worksite and training

| Document | What it covers |
|---|---|
| [Unity worksite](worksite/UNITY_WORKSITE.md) | Unity URP project, live connection, build steps |
| [Blender pipeline](worksite/BLENDER_INTEGRATION.md) | Reproducible equipment geometry and export contract |
| [Training and instructor station](worksite/TRAINING.md) | Scenarios, sessions, debrief |

## Project

| Document | What it covers |
|---|---|
| [Research roadmap](project/RESEARCH_ROADMAP.md) | Thesis research questions, evaluation protocol, and how phases 8 to 10 serve them |
| [Adaptivity protocol](project/ADAPTIVITY_PROTOCOL.md) | Protocol of the second final run: does the twin earn more on plants that differ from those its calendar was tuned for |
| [Adaptivity results](validation/research/ADAPTIVITY_RESULTS.md) | Its result: supported, a small gain on average over a price-updated calendar. Averaged over the assumed ranges; the size of the gain depends on them and is not an estimate for a real plant |
| [Roadmap](project/ROADMAP.md) | Worksite twin phases and status |
| [Real-twin roadmap](project/REAL_TWIN_ROADMAP.md) | From synthetic shadow to a twin of a real unit |
| [Scope](project/PROJECT_SCOPE.md) | What is in and out of scope |
| [Backlog](project/DEVELOPMENT_BACKLOG.md) | Open work |
| [Demo guide](project/DEMO_GUIDE.md) | A short walkthrough for meetings |
| [Open-source review](project/OPEN_SOURCE_REVIEW.md) | Libraries considered and reused |
