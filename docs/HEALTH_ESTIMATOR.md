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

A windowed sum over 48 updates raises a sensor alarm when it passes 5σ.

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

## Gate 4

Two simulated weeks (336 hourly samples, daily cycle between base load and
32 MW). Fouling is accelerated to a 300 h time constant, and an offline wash
happens at hour 200. Errors are in percentage points of each health delta,
scored after a 24 h settling period and outside the 12 h after the wash. The
band was set before the run.

| Scenario | Flow, max / RMS | Comp. eff., max / RMS | Turb. eff., max / RMS | Sensor alarm | Result |
|---|---|---|---|---|---|
| `degradation_wash` (band 0.3 / 0.3 / 0.2) | 0.28 / 0.18 | 0.29 / 0.15 | 0.03 / 0.02 | none (correct) | **pass** |
| `ttxm_drift` (+0.05 K/h; pass if flagged before 5 K) | 0.72 / 0.37 | 0.24 / 0.09 | 0.60 / 0.34 | hour 92, at 4.6 K, suspect unknown | **pass** |
| `model_mismatch` (plant η_c 0.88, twin 0.86; not gated) | 0.52 / 0.41 | 2.60 / 2.45 | 0.79 / 0.77 | hour 212 | reported |

What this shows:

* With the twin's model matching the plant, the estimator tracks fouling and
  the wash recovery within the band. The compressor efficiency error is close
  to the band edge (0.29 against 0.3).
* Drift is flagged, but late: at 4.6 K, against the 5 K limit. Because the
  drifting sensor cannot be named, it is not excluded, and the health
  estimates are contaminated by about 0.6 points until someone checks the
  instrument. The alarm tells the user that the estimate is not trustworthy.
* **Model error matters most.** A 2-point difference in the assumed
  compressor efficiency shows up as a steady offset of about 2.4 points in
  estimated compressor efficiency. Changes (fouling rate, wash recovery) are
  still tracked, but the absolute level is not. The parity test also fires
  after the wash, because the mismatch varies with operating point. The fix
  is to set a baseline from commissioning or post-wash data and report health
  relative to it. That comes before any wash optimisation in Phase 5.

Reproduce with `python -m turbineiq.validation.gate4`. It takes about 10
minutes, with the three scenarios running in parallel.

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

* **Inverse crime**: in the main gate scenarios, the plant and the twin
  share the same model, so the error band is optimistic. The
  `model_mismatch` scenario shows the bias when they differ.
* Degradation rates and sensor noise are assumptions (see `PLANT_SIMULATOR.md`).
* Steady-state model only. Samples taken during load ramps would need
  filtering or a transient model.
* The estimator is advisory. Excluding a sensor after an isolated alarm
  affects only the twin's own estimate.
