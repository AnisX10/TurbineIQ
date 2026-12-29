# Phase 3: plant simulator, bus and ingest

The simulator is the stand-in for the physical 6B.03. It is a separate
process with its own hidden state. The twin sees it only through sensor
readings on MQTT, as it would see a real unit through a historian.

```
plant/simulator.py ──telemetry──▶ Mosquitto ──▶ twin/ingest.py ──▶ TimescaleDB ──▶ Grafana
   (hidden truth)  ◀──commands───            ◀── (Phase 5: approved recommendations)
        │
        └──▶ data/generated/plant_truth/<asset>.jsonl   (for scoring only; the twin never reads it)
```

## Run it

```bash
docker compose up -d
pip install -e ".[twin]"
python -m turbineiq.twin.ingest &                     # MQTT -> TimescaleDB
python -m turbineiq.plant.run --steps 672 --speed 0   # one simulated week, as fast as possible
```

`--speed 900` runs one 15-minute step per second. You can send a command
from another shell, for example with the Mosquitto client in the container:

```bash
docker exec turbineiq-mosquitto mosquitto_pub -t turbineiq/TIQ-SIM-6B03-001/commands \
  -m '{"command":"load_setpoint","mw":32}'
```

## What is simulated

| Part | Model | Status of the numbers |
|---|---|---|
| Ambient | Seasonal and diurnal sine waves; mean 22 °C, ±11 K seasonal, ±7 K diurnal, 0.995 bar | Illustrative inland desert site, not measured data |
| Compressor fouling | Exponential approach to −3.5 % flow and −2.5 % efficiency, time constant 1,200 fired hours; an offline wash removes 85 % | Assumed rates, chosen to show visible effects within weeks |
| Non-recoverable wear | Compressor efficiency −0.04 % and turbine efficiency −0.06 % per 1,000 fired hours | Assumed |
| Inlet filter | 5 mbar clean; ΔP = 5 + 6·(exp(h/2000) − 1) mbar after h clean-equivalent fired hours (depth loading, then a dust cake), about 20 mbar at 2500 h; no cap. At 35 mbar the unit trips: filter change plus 8 h unplanned restart (12 h offline). Lowers compressor inlet pressure | Assumed |
| Physics | Phase 2 TESPy off-design model with the degradation applied to the compressor map and turbine efficiency characteristic | Gate 2 model |
| Control | Base load, or the Phase 2 IGV-then-firing-temperature logic for a load set point | Simplified, not Mark VIe logic |
| Sensors | 10 tags with Gaussian noise (seeded), optional linear drift per tag | Noise levels are typical orders of magnitude, not a specific instrument spec |

Effects on the calibrated model at 15 °C: fouling plus wear of (−3 % flow,
−2 % compressor efficiency, −1 % turbine efficiency) cuts base-load output
from 45.0 to 41.8 MW. A 15 mbar filter loss alone cuts it to 43.9 MW.

## Tags (the whole contract)

`AMB_T`, `AMB_P`, `FILTER_DP`, `CTIM`, `CTD`, `CPD`, `IGV`, `FUEL_FLOW`,
`TTXM`, `DWATT`. The names loosely follow common GE Mark conventions, but
this is not a real tag list. Firing temperature, component efficiencies and
degradation are never published: they are what Phase 4 has to estimate.

While the unit is offline (wash 8 h, filter change 4 h) only `AMB_T`,
`AMB_P` and `FILTER_DP` are published.

Besides these, the simulator publishes synthetic tags that no part of the
twin's estimate or advice uses: the fuel gas skid, generator and lube oil
readings (`plant/auxiliary.py`), and the switchyard and grid readings
`GRID_FREQ`, `HV_BUS_KV`, `EXPORT_MW`, `EXPORT_MVAR`, `XFMR_OIL_T`, `GEN_BKR`
and `LINE_BKR` ([grid model](GRID_MODEL.md)). The grid side keeps publishing
while the unit is offline. After a line trip the status is `grid_trip` until
the line is back plus a 2 h restart.

## Message contract

* `turbineiq/<asset>/telemetry`: `{"time", "asset_id", "seq", "status", "tags"}`.
  The validator rejects any other field, any tag outside the list above, and
  non-finite values. Both the publisher and the ingest run it.
* `turbineiq/<asset>/commands`: `{"command", "mw"?, "request_id"?}`, where
  `command` is one of `offline_wash`, `filter_change`, `load_setpoint`, or
  `base_load`. Set points below 22 MW are refused.
* `turbineiq/<asset>/commands/ack`: accepted or refused, with a reason.
  Ingest writes accepted commands to `command_log`, whose `target` column
  can only be `simulator`.

## Safety boundary

Commands act on this simulator only. Nothing in this code connects to a
DCS, SCADA, PLC or turbine controller, and the command allowlist has no
trip, start, or protection functions.

## Tests

`tests/test_plant_simulator.py` covers the degradation dynamics, the wash
and filter resets, sensor determinism and drift, contract rejection of
leaked fields, command handling, and ingest. The end-to-end test runs the
simulator through Mosquitto into TimescaleDB:

```bash
docker compose up -d
TURBINEIQ_INTEGRATION=1 pytest tests/test_plant_simulator.py -k end_to_end
TURBINEIQ_INTEGRATION=1 pytest tests/test_live_stack.py   # simulator, ingest, health service and API together
```

## Limits

* Steady state per step. There are no transients, and no start-up or shutdown curves.
* The ambient profile is deterministic, without weather noise or humidity.
* Degradation rates are assumptions. Phase 4 has to be judged against them, not against field data.
