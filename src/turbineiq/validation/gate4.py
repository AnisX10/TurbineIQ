"""Gate 4: does the estimator recover the simulator's hidden degradation?

    python -m turbineiq.validation.gate4 [--hours 336] [--scenario all]

Scenarios (hourly telemetry, daily load cycle between base load and 32 MW).
Each run starts with a 48 h baseline at the nominal fouling rate; fouling is
then accelerated (300 h time constant) and the unit is washed at hour 200.
The twin learns of the wash only from its own accepted command. Health is
scored relative to the true state averaged over the baseline period.

* ``degradation_wash``: the twin's model matches the plant.
* ``ttxm_drift``: as above, with the exhaust thermocouple average drifting
  +0.05 K/h from the end of the baseline. The twin must raise a sensor alarm
  rather than read the drift as degradation.
* ``model_mismatch``: the plant uses a different compressor efficiency
  assumption (0.88 instead of 0.86, both calibrated to the catalog), so the
  twin's model is not the plant's model. Gated like ``degradation_wash``.
* ``model_mismatch_no_baseline``: the same mismatch without a baseline, as
  in Phase 4. Reported, not gated.

Truth is read from the simulator here only to score the twin.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from turbineiq.engineering.ge6b03 import ModelAssumptions
from turbineiq.engineering.offdesign import Ge6b03OffDesign
from turbineiq.plant.degradation import DegradationRates
from turbineiq.plant.sensors import SensorModel
from turbineiq.plant.simulator import RUNNING, PlantSimulator
from turbineiq.twin.estimator import (
    BASELINING,
    HEALTH_PARAMETERS,
    UPDATED,
    EstimatorConfig,
    HealthEstimator,
)

# Gate band, in percentage points of each health delta, after the 24 h settling
# period and outside the 12 h after a wash.
ERROR_BAND_PTS = {
    "compressor_flow_delta": 0.3,
    "compressor_efficiency_delta": 0.3,
    "turbine_efficiency_delta": 0.2,
}
SETTLING_H = 24
WASH_SETTLING_H = 12
WASH_HOUR = 200
TTXM_DRIFT_K_PER_H = 0.05

SCENARIOS = ("degradation_wash", "ttxm_drift", "model_mismatch", "model_mismatch_no_baseline")
BASELINE_H = 48
ACCELERATED = DegradationRates(fouling_time_constant_h=300.0)


@dataclass
class ScenarioResult:
    scenario: str
    hours: int
    updates: int
    max_abs_error_pts: dict[str, float]
    rms_error_pts: dict[str, float]
    final_error_pts: dict[str, float]
    final_truth_pts: dict[str, float]
    alarm_hour: int | None
    alarm_drift_k: float | None
    alarm_suspect: str | None
    false_alarm: bool
    gated: bool
    passed: bool | None


def _truth(sim: PlantSimulator) -> dict[str, float]:
    health = sim.degradation.health()
    return {name: getattr(health, name) for name in HEALTH_PARAMETERS}


def run_scenario(
    scenario: str,
    hours: int = 336,
    seed: int = 41,
    plant_assumptions: ModelAssumptions | None = None,
    fouled_rates: DegradationRates = ACCELERATED,
    estimator_config: EstimatorConfig | None = None,
) -> ScenarioResult:
    """Run one scenario.

    ``plant_assumptions`` replaces the simulated plant's model assumptions (the twin
    keeps its own), ``fouled_rates`` the fouling after the baseline and
    ``estimator_config`` the estimator's settings; the defaults are the gate as frozen in
    Phase 4.
    """

    logging.disable(logging.WARNING)
    use_baseline = scenario != "model_mismatch_no_baseline"
    drift = {"TTXM": TTXM_DRIFT_K_PER_H} if scenario == "ttxm_drift" else {}
    plant_model = None
    if plant_assumptions is not None:
        plant_model = Ge6b03OffDesign(assumptions=plant_assumptions)
    elif scenario.startswith("model_mismatch"):
        plant_model = Ge6b03OffDesign(
            assumptions=ModelAssumptions(compressor_isentropic_efficiency=0.88)
        )
    sim = PlantSimulator(
        start=datetime(2026, 4, 1, tzinfo=timezone.utc),
        step_minutes=60,
        seed=seed,
        # Nominal fouling while the baseline is taken, accelerated afterwards.
        rates=DegradationRates(),
        offdesign=plant_model,
        sensors=SensorModel(
            seed=seed, drift_per_hour=drift, drift_start_h=BASELINE_H if use_baseline else 0.0
        ),
    )
    estimator = HealthEstimator(config=estimator_config)
    if use_baseline:
        estimator.begin_baseline(BASELINE_H)
    else:
        sim.rates = fouled_rates

    errors: dict[str, list[float]] = {name: [] for name in HEALTH_PARAMETERS}
    reference_samples: list[dict[str, float]] = []
    reference = dict.fromkeys(HEALTH_PARAMETERS, 0.0)
    updates = 0
    alarm_hour = None
    alarm_suspect = None
    last_wash = None
    estimate = None
    scoring_from = (BASELINE_H if use_baseline else 0) + SETTLING_H
    for hour in range(1, hours + 1):
        if hour % 24 == 7:
            sim.handle_command({"command": "load_setpoint", "mw": 32})
        elif hour % 24 == 15:
            sim.handle_command({"command": "base_load"})
        if hour == WASH_HOUR:
            result = sim.handle_command({"command": "offline_wash"})
            if result.accepted:
                estimator.on_maintenance("offline_wash")
                last_wash = hour
        telemetry, _ = sim.step()
        estimate = estimator.update(telemetry.to_message())
        if estimate.status == BASELINING:
            reference_samples.append(_truth(sim))
            continue
        if reference_samples and sim.rates is not fouled_rates:
            # Baseline just completed: score against truth relative to it.
            reference_samples.append(_truth(sim))
            reference = {
                n: sum(r[n] for r in reference_samples) / len(reference_samples)
                for n in HEALTH_PARAMETERS
            }
            sim.rates = fouled_rates
        if estimate.status != UPDATED:
            continue
        updates += 1
        if estimate.alarm is not None and alarm_hour is None:
            alarm_hour, alarm_suspect = hour, estimate.alarm.suspect
        settled = hour > scoring_from and (
            last_wash is None or hour > last_wash + 8 + WASH_SETTLING_H
        )
        if settled and telemetry.status == RUNNING:
            truth = _truth(sim)
            for name in HEALTH_PARAMETERS:
                errors[name].append((estimate.mean[name] - truth[name] + reference[name]) * 100)

    truth = _truth(sim)
    final = {
        n: round((estimate.mean[n] - truth[n] + reference[n]) * 100, 3) for n in HEALTH_PARAMETERS
    }
    max_err = {n: round(max(map(abs, e)), 3) for n, e in errors.items()}
    rms = {n: round(math.sqrt(sum(v * v for v in e) / len(e)), 3) for n, e in errors.items()}
    false_alarm = scenario != "ttxm_drift" and alarm_hour is not None
    drift_start = BASELINE_H if use_baseline else 0
    alarm_drift = (
        None if alarm_hour is None or not drift else (alarm_hour - drift_start) * TTXM_DRIFT_K_PER_H
    )

    gated = use_baseline
    passed: bool | None = None
    if scenario in ("degradation_wash", "model_mismatch"):
        passed = not false_alarm and all(max_err[n] <= ERROR_BAND_PTS[n] for n in max_err)
    elif scenario == "ttxm_drift":
        # Pass if the drift is flagged before it reaches 5 K.
        passed = alarm_drift is not None and alarm_drift <= 5.0
    return ScenarioResult(
        scenario=scenario,
        hours=hours,
        updates=updates,
        max_abs_error_pts=max_err,
        rms_error_pts=rms,
        final_error_pts=final,
        final_truth_pts={n: round((truth[n] - reference[n]) * 100, 3) for n in HEALTH_PARAMETERS},
        alarm_hour=alarm_hour,
        alarm_drift_k=alarm_drift,
        alarm_suspect=alarm_suspect,
        false_alarm=false_alarm,
        gated=gated,
        passed=passed,
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--hours", type=int, default=336)
    parser.add_argument("--scenario", choices=(*SCENARIOS, "all"), default="all")
    args = parser.parse_args(argv)
    names = SCENARIOS if args.scenario == "all" else (args.scenario,)
    with ProcessPoolExecutor(max_workers=len(names)) as pool:
        results = list(pool.map(run_scenario, names, [args.hours] * len(names)))
    for result in results:
        print(json.dumps(asdict(result)))


if __name__ == "__main__":
    main()
