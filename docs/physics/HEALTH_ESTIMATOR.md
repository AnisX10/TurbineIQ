# Phase 4: health estimator

The twin now estimates the condition of the 6B.03 from sensor readings,
without access to the simulator's hidden state. That makes it a twin rather
than a replay: it holds its own belief about the machine and corrects that
belief each time new telemetry arrives.

```
Mosquitto ──telemetry──▶ twin/health_service.py ──▶ health_estimate (TimescaleDB)
          ──command acks─▶   (UKF over TESPy)     ──▶ turbineiq/<asset>/health (MQTT)
```

## What is estimated

| State | Meaning | Typical cause |
|---|---|---|
| `compressor_flow_delta` | Fractional change in corrected compressor flow | Fouling |
| `compressor_efficiency_delta` | Fractional change in compressor isentropic efficiency | Fouling and erosion |
| `turbine_efficiency_delta` | Fractional change in turbine isentropic efficiency | Wear and coating loss |

Turbine flow capacity was in the original plan but is deferred. With four
gas-path measurements, a fourth state would use up the only spare
measurement, and that spare measurement is what lets the twin tell sensor
drift from degradation (see below).

## How it works

* **Filter**: an unscented Kalman filter (filterpy). The states follow a
  random walk with small process noise. An accepted `offline_wash` command
  re-opens the compressor states' uncertainty, because the twin knows it sent
  that command. Nothing else about the wash is given to it.
* **Measurement model**: the Phase 2 TESPy off-design model with the sigma
  point's health applied, solved at the measured operating point.
  * Inputs: compressor inlet temperature, ambient pressure, filter ΔP, IGV
    angle and generator output.
  * Compared with the model: compressor discharge temperature and pressure,
    exhaust temperature and fuel flow.
* **Noise**: the measurement covariance includes the sensor noise plus the
  effect of noise on the inputs, which is propagated through a
  finite-difference sensitivity of the model.
* **Speed**: about 0.7 s per hourly update (seven TESPy solves).

## Telling sensor drift from degradation

Degradation can only move the four measurements in directions that some
health change explains. Three states span three of the four directions. The
remaining direction is the *parity* direction, which no health change can
produce. The estimator projects each whitened innovation onto that direction:

* without a sensor fault, the result is about N(0, 1);
* a drifting sensor pushes it steadily one way.

A windowed sum over 48 updates raises a sensor alarm when it passes 5σ. After a
fitted baseline, σ also has to count the error of that fit (see
[below](#baseline)).

The estimator also tries to name the drifting sensor. It fits a constant bias
on each sensor in turn, and names one only if its fit is at least twice as
good as the next best. In practice the parity direction hardly changes over
the daily load and ambient cycle, so the alarm usually reports the suspect as
unknown. The estimator says so rather than guessing.

Detectability differs by sensor:

| Drifting sensor | Drift rate | Detected after | Drift at alarm |
|---|---|---|---|
| TTXM (exhaust T) | 0.05 K/h | 61 h | 3.1 K |
| CPD | 0.002 bar/h | 47 h | 0.09 bar |
| Fuel flow | 0.0003 kg/s/h | 50 h | 0.015 kg/s (≈0.6 %) |
| CTD | 0.03 K/h | not detected in 120 h | 3.6 K |
| none (two seeds) | none | no false alarm | max statistic 2.1 |

These numbers come from single-seed exploratory runs. CTD drift is the
blind spot: a discharge-temperature bias looks almost exactly like a
compressor-efficiency change, so it is absorbed as a −0.8 pt efficiency
error. Real units usually have several CTD thermocouples; adding their
spread as a measurement is the fix, and it is noted for Phase 6.

## Baseline: health relative to a reference period

No model matches a real unit exactly. Without correction, the twin reads any
model-versus-machine difference as health. In the first Phase 4 gate run, a
2-point difference in assumed compressor efficiency showed up as a steady
2.4-point offset in estimated compressor efficiency.

`twin/baseline.py` corrects for this the way performance engineers usually
do. Over a reference period, such as commissioning or the first days after an
overhaul, the unit is taken as the reference condition. For each measurement,
the residual against the model at reference health is fitted as a linear
function of the operating point:

    offset = a0 + a1·(CTIM−15)/10 + a2·(DWATT−40)/10 + a3·IGV/10

From then on the estimator adds that offset to the model prediction. Health
is therefore reported **relative to the reference period**, and each
`health_estimate` row carries the baseline in its `model_rev`, for example
`ge6b03-ukf-v1+baseline-20260403T0000Z`.

Behaviour of `twin.health_service`:

* On first start it learns a baseline from 48 running samples. That needs
  to cover the usual daily load and ambient range. Gate 4 uses hourly samples,
  so 48 is two days; the live simulator sends one every 15 minutes, so 48 is
  only 12 hours and `--baseline-samples 192` is needed for two days.
* It counts the baseline's own fit error in the parity test
  (`parity_counts_baseline_error`). That error is the same for every sample at
  the same operating point, so it adds up over the window instead of averaging
  out, and it grows in a season the baseline has not seen. Taken as exact, a
  48-sample baseline from January raised a false alarm on a healthy simulated
  plant on 23 March (seed 411; seed 412 had none by late May). In a Monte Carlo over
  that plant's operating points, 64 % of such baselines raised one within seven
  months, and 21 % of 192-sample ones. With the error counted, none of 3,000 did.
* The price is a less sensitive check until the baseline covers the season. With
  48 samples σ is 1.6 times larger in the first month and 6 times in July; with
  192 it is 1.1 and 2.5 times. Right after a 48-sample baseline, an exhaust
  temperature drift of 0.05 °C/h raised the alarm at 3.6 °C (seed 9). Prefer
  `--baseline-samples 192`, and learn a new baseline after an overhaul.
* A baseline file saved before 29 December 2026 has no fit error in it, so the
  check behaves as before until `--rebaseline`.
* The option is off by default, so gates 4 and 5 and both test runs keep the
  settings they were run with. There the alarm changes no estimate and no
  decision unless it names a sensor. It never came close to naming one in the
  four healthy runs above (fit ratio 0.99 or more, against a limit of 0.5).
* It saves the baseline to `data/generated/baseline/<asset>.json` and
  reuses it on later starts.
* `--rebaseline` discards the saved baseline, for example after an overhaul.

Trade-offs:

* Wear that happened before the reference period cannot be seen. The twin
  tracks change from the reference, not absolute condition.
* Degradation that happens during the reference period is absorbed into the
  offset. Keep the period short and right after a known clean state.
* The offset is linear in the operating point. A mismatch with a stronger
  non-linear shape would leave a residual error. The gate only tests the
  single-parameter mismatch below.
* Washes do not re-baseline, so recoveries and permanent wear stay visible.

## Gate 4

Two simulated weeks (336 hourly samples, daily cycle between base load and
32 MW):

* Each baselined run starts with a 48 h baseline at the nominal fouling
  rate. After that, fouling is accelerated to a 300 h time constant, and an
  offline wash happens at hour 200.
* Errors are in percentage points of each health delta. They are measured
  against the true health relative to its average over the baseline period.
* Errors are scored after a 24 h settling period, and outside the 12 h
  after the wash.
* The band was set before the first run.

| Scenario | Flow, max / RMS | Comp. eff., max / RMS | Turb. eff., max / RMS | Sensor alarm | Result |
|---|---|---|---|---|---|
| `degradation_wash` (band 0.3 / 0.3 / 0.2) | 0.29 / 0.16 | 0.29 / 0.18 | 0.04 / 0.02 | none (correct) | **pass** |
| `ttxm_drift` (+0.05 K/h after baseline; pass if flagged before 5 K) | 0.51 / 0.30 | 0.20 / 0.08 | 0.53 / 0.29 | at 3.6 K, suspect unknown | **pass** |
| `model_mismatch` (plant η_c 0.88, twin 0.86; same band) | 0.29 / 0.16 | 0.30 / 0.19 | 0.04 / 0.02 | none (correct) | **pass**, just inside |
| `model_mismatch_no_baseline` (Phase 4 behaviour; not gated) | 0.53 / 0.42 | 2.60 / 2.46 | 0.80 / 0.77 | false alarm at hour 213 | reported |

What this shows:

* With the baseline, a twin whose model differs from the plant does as well
  as one whose model matches it. Without the baseline, the same mismatch
  gives a 2.4-point offset and a false sensor alarm after the wash.
* Drift is flagged at 3.6 K. Because the drifting sensor cannot be named,
  it is not excluded, and the health estimates stay contaminated by up to
  about 0.6 points until someone checks the instrument. The alarm tells the
  user that the estimate is not trustworthy.
* Compressor efficiency is still the parameter closest to its band edge
  (0.298 against 0.3), and compressor flow is close behind (0.286).
* The numbers are from a rerun on 29 Dec 2026 with TESPy 0.12.4. The first
  run gave slightly smaller errors (0.22 and 0.27).

Reproduce with `python -m turbineiq.validation.gate4`. It takes about 10
minutes, with the four scenarios running in parallel.

### Ten plants

Gate 4 uses one plant. Repeated on ten others, each with its own fouling and its own model errors, **6 of 10 stay inside
the band**; the largest error is 0.43 points. The four failures fail with a matching model too, so model error is not the
cause, and the twin tends to report too little fouling. Table and raw results:
[`docs/validation/gate4-plants/`](../validation/gate4-plants/README.md).

### Tracking the fouling rate

The random walk lags behind steady fouling, so it reports too little. `tracking_config()` adds the two fouling rates as
states. On 30 new plants it kept 25 inside the band, against 22, and passed rules fixed before the run:
[`docs/validation/estimator-v2/`](../validation/estimator-v2/README.md). Off by default.

## Solver robustness fix

While testing, the off-design solve was found to depend on Python's hash
seed. TESPy's internal variable order changes with `PYTHONHASHSEED`, and
with some orders Newton converged to a non-physical root (combustor lambda
below 1, compressor flow about 10 % of nominal). The test suite passed only
because of the seed it happened to run under. `Ge6b03OffDesign.solve` now
retries in this order:

1. a cold start explicitly from the design state;
2. a firing-temperature anchor solve, then the requested specs warm;
3. TESPy's robust relaxation.

It also treats CoolProp range errors from a diverging step as a failed
solve. The off-design, simulator and estimator tests pass under several hash
seeds.

## Limits

* **Model mismatch**: the gate tests one kind of mismatch and the ten-plant
  check four, all inside the same equations. Real model error is broader, so
  the band is still optimistic for a real unit.
* Degradation rates and sensor noise are assumptions (see `PLANT_SIMULATOR.md`).
* Steady-state model only. Samples taken during load ramps would need
  filtering or a transient model.
* The estimator is advisory. Excluding a sensor after an isolated alarm
  affects only the twin's own estimate.
