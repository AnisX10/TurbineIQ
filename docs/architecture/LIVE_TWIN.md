# Phase 6: live twin UI and recorded-data replay

Phase 6 puts the running twin in the browser and lets the same twin run on
recorded plant data.

* **Loop A (simulator, closed loop).** The browser shows what the twin
  currently believes about the plant simulator: the latest tags, the
  estimated health with its uncertainty, sensor alarms and maintenance
  recommendations. A person can approve or reject a recommendation from the
  page. An approved command goes to the simulator only.
* **Loop B (recorded data, advisory).** A historian or DCS export (CSV) is
  mapped onto the TurbineIQ tags and replayed through the same estimator,
  baseline and advisor. The output is a CSV of estimates and advisory notes.
  Nothing is sent anywhere.

![Live twin page](../images/live-twin.png)

![Worksite 3D view](../images/live-worksite.png)

## Loop A: the live page

```
plant simulator ──telemetry──▶ MQTT ──▶ health service (UKF + advisor) ──health, recommendations──▶ MQTT
                                 │                                                               │
                                 └──────────────────────▶ API live bridge ◀──────────────────────┘
                                                              │  REST /api/live/state
                                                              │  WebSocket /api/live/stream
                                                              ▼
                                                           browser ──approve/reject (name)──▶ API
                                                                                               │
                         plant simulator ◀── turbineiq/<asset>/commands (request_id rec-<id>) ◀┘
```

Start it:

```bash
docker compose up -d                          # MQTT broker + TimescaleDB
python -m turbineiq.plant.run --steps 5000    # plant simulator
python -m turbineiq.twin.ingest               # telemetry and command log
python -m turbineiq.twin.health_service       # estimator + maintenance advisor
TURBINEIQ_LIVE=1 uvicorn turbineiq.api.main:app --port 8000
cd frontend && npm run dev                    # or open the built app on port 8000
```

Without `TURBINEIQ_LIVE=1` the API runs as before, and the live page shows
these start-up steps instead of data.

The app opens on the **Live twin** page (first item in the left rail, "Live"
on phones) when the API runs with `TURBINEIQ_LIVE=1` and the address has no
page in it. The synthetic workspace is still there as **Synthetic demo**.

What the page shows:

* a status line: stream state, "commands go to the plant simulator only", the
  asset, the last sample time and what the health is relative to;
* four measured tags from the latest sample (output, exhaust temperature,
  compressor discharge pressure, inlet filter ΔP);
* a **Worksite** 3D view, shown first (switch to **Turbine** for the
  machine model). It is a simplified, generic onshore layout, not a site
  drawing: inlet filter house, gas turbine package, generator, exhaust stack,
  step-up transformer, fuel gas skid, control room and weather mast inside a
  fenced pad in the desert. Each asset carries its live value and is coloured
  from the twin (filter house from ΔP, package and stack from estimated
  health, control room from the sensor check). Click an asset or pick it
  from the list for its values. Day and night follow the simulated time
  (screenshot below: the package turned amber as compressor flow passed −1 %);
* a **Site** panel for the onshore worksite the simulator stands in for: a
  hot inland desert (illustrative inland North African conditions, not a real
  location), with measured ambient temperature, pressure and compressor inlet
  temperature, and the ambient temperature over the last 24 h;
* the three health deltas (compressor flow, compressor efficiency, turbine
  efficiency) with ±2σ, and what they are relative to (the model, or a fitted
  baseline period);
* a trend of the estimates with their ±2σ band, a hover read-out and a
  table view of the last 12 estimates;
* the 3D model coloured by *estimated* health: amber from −1 %, red from
  −3 % (compressor uses the worse of flow and efficiency); the inlet is
  coloured from measured filter ΔP (amber from 12 mbar, red from 20 mbar).
  These are display bands only. The advisor decides on cost, not on them;
* a red banner when the parity test raises a sensor alarm, naming the
  suspect sensor only when the fit is clear;
* open recommendations with Approve and Reject, and the last few decisions.
  The buttons stay disabled until a name is entered; the name is stored with
  the decision.

The Boundary sheet (header chip "Plant simulator") states the same limits:
simulator telemetry, a simplified model that is not OEM-validated, commands to
the simulator only, placeholder economics.

The API endpoints:

| Method | Path | What it does |
|---|---|---|
| GET | `/api/live/state` | Latest state and a bounded history (500 samples) |
| WS | `/api/live/stream` | A snapshot, then telemetry, health, recommendation, decision and ack events. A `connection` event says when the API loses or finds the broker, and a new `snapshot` follows a restart of the simulator |
| GET | `/api/live/grid` | Breakers, grid readings and grid events (synthetic); also `grid` in the state and on the stream |
| POST | `/api/live/recommendations/{id}/approve` | Body `{"decided_by": "name"}` |
| POST | `/api/live/recommendations/{id}/reject` | Same body |
| POST | `/api/live/unit/base-load`, `/load-setpoint`, `/offline-wash`, `/filter-change` | A person's own command to the simulated unit, with `decided_by` (and `mw` for the set point) |
| GET, POST | `/api/live/work-orders` | The work order board, or a new job; also `work_orders` and `crews` in the state and on the stream. See [work orders](../physics/WORK_ORDERS.md) |
| POST | `/api/live/work-orders/{id}/plan`, `/assign`, `/approve`, `/cancel` | A person's step on a job, with `decided_by` |

A decision needs a non-blank name, which is stored with the time in the
`recommendation` table. A recommendation can be decided once: a second
decision gets a 409. Approving does exactly what
`python -m turbineiq.twin.recommendations approve` does, so the command is
logged in `command_log` against the recommendation with
`target = 'simulator'`. There is no endpoint for an arbitrary command: a test
lists every route that writes. When the API is not connected to the broker, a
decision is refused with a 503 and not recorded, so it can be made again. When the API
starts it loads recommendations that are still open from the database, so a
restart does not hide them.

A recommendation also closes by itself, with the status `expired` and a reason, when it no longer
applies: the same work was done on a person's own command or a filter trip, or the simulator was
started again.

### When something stops or restarts

| What | What happens |
|---|---|
| Database | The ingest and health services reconnect and carry on. Samples that arrive while it is down are lost and counted in the log |
| MQTT broker | The simulator holds its clock until the broker is back. All services subscribe again. The live page says "No connection to the simulator" and the Unity app "No plant data" meanwhile |
| Plant simulator | A sample with sequence number 1 (or a clock more than an hour back) starts a new run: the pages clear, the health estimate starts again on the saved baseline, and open recommendations of the old run get the status `expired`, which also closes their work orders |
| Health service | It picks up the recommendations still waiting for a decision instead of raising them twice. Work done on a person's own command while it was down does not close them: reject them by hand. The advisor's running total of fouling loss starts again |
| A page | It reconnects by itself, with a growing pause between tries |

### End-to-end check

The full loop was run against the compose stack on 30 November 2026:
simulator → health service (8-sample baseline) → live page in headless
Chromium → approve from the page. The decision was recorded with the
name typed on the page, the simulator acknowledged `offline_wash` as
accepted, and `command_log` holds the command with `recommendation_id` and
`target = 'simulator'`. The recommendation in that run was inserted by the
check script (a short run does not foul enough for the advisor to raise
one); recommendations raised by the advisor take the same path, which the
Phase 5 integration test covers.

## Loop B: recorded data

```bash
python -m turbineiq.twin.replay export.csv --mapping mapping.json --out estimates.csv
```

The mapping names, for each TurbineIQ tag, the column in the export and how
to convert it into the contract units (degC, bar absolute, mbar, deg, kg/s,
MW):

```json
{
  "asset_id": "SITE-GT1",
  "time_column": "Timestamp",
  "timezone": "Europe/Paris",
  "tags": {
    "AMB_T":     {"column": "AMB_F",     "scale": 0.5555556, "offset": -17.7777778},
    "AMB_P":     {"column": "BARO_PSIA", "scale": 0.0689476},
    "FILTER_DP": {"column": "FILT_INH2O", "scale": 2.4908891},
    "CTIM":      {"column": "CTIM_F",    "scale": 0.5555556, "offset": -17.7777778},
    "CTD":       {"column": "CTD_F",     "scale": 0.5555556, "offset": -17.7777778},
    "CPD":       {"column": "CPD_PSIG",  "scale": 0.0689476, "plus": "AMB_P"},
    "IGV":       {"column": "IGV_DEG"},
    "FUEL_FLOW": {"column": "FQG_LBS",   "scale": 0.4535924},
    "TTXM":      {"column": "TTXM_F",    "scale": 0.5555556, "offset": -17.7777778},
    "DWATT":     {"column": "MW"}
  },
  "running_if": {"tag": "DWATT", "above": 5.0}
}
```

* Each value becomes `value × scale + offset`. A gauge pressure becomes
  absolute with `"plus": "AMB_P"`, which adds that row's measured ambient
  pressure. A constant 1.01325 bar would be off by the weather, which is
  about one CPD noise sigma.
* Timestamps without a time zone are read in `timezone`. Rows are replayed in
  time order.
* A blank or non-numeric cell leaves that tag out of the sample (it is not
  read as zero). A sample without all four gas-path measurements does not
  update the health estimate; it only widens the uncertainty.
* A row is "running" when the `running_if` tag is above its threshold.
  Stopped rows do not update the estimate.
* The first 48 running samples form the baseline (`--baseline-samples`), so
  health is relative to the start of the file. Choose a file that starts
  after a wash or an overhaul if you want that as the reference.
* The estimator needs CTIM, AMB_T, AMB_P, FILTER_DP, IGV, DWATT, CTD, CPD,
  TTXM and FUEL_FLOW. The replay refuses a mapping without them. The public
  [UCI CCPP data set](https://archive.ics.uci.edu/dataset/294) (ambient
  temperature, pressure, humidity, exhaust vacuum and output), for example,
  cannot be replayed.

The output has one row per sample: time, status, reference, the three health
deltas and their standard deviations, the parity statistic, whether a sensor
alarm was raised, and `advisory_recommendation`. A recommendation there is a
JSON list marked `"advisory": true`. It is never stored in the
`recommendation` table, so it cannot be approved through the twin's approval
path, and the replay module has no MQTT, database or command code (a test
checks this).

### Gate 6

"The same twin runs on recorded data in advisory mode." The test
`test_replay_of_a_field_unit_export_recovers_hidden_degradation`:

1. runs the plant simulator for 16 hours with hidden degradation and a load
   change;
2. writes the telemetry as a historian-style CSV in US field units (degF,
   psig, psia, inH2O, lb/s) with its own column names;
3. replays the file through a mapping like the one above.

Result: the replayed estimate matches the estimator run on the original live
messages to within 0.02 percentage points, and it recovers the hidden
degradation to within 0.3 / 0.3 / 0.2 points (compressor flow, compressor
efficiency, turbine efficiency), with no sensor alarm. **Pass**, with one
caveat: the recorded file came from the simulator. No real 6B.03 export has
been replayed yet, because none is available to the project. On real data,
expect the baseline to absorb a model-versus-machine offset and the parity
test to be noisier than on simulated sensors.

## Limits

* The live page is for one asset, and keeps the last 500 samples in memory.
  Older data is in TimescaleDB (and Grafana).
* There is no login. The name on a decision is what the person types. That
  is enough for a local simulator; it would not be enough for a shared
  deployment.
* The 3D colours use fixed display bands, not the advisor's economics.
* The replay reads the whole CSV into memory. Very large exports should be
  split by month.
* The replay does not know when maintenance happened in the recorded period.
  A wash in the file shows as a step in compressor health. Feeding a
  maintenance log is a next step.
