"""Gate 5: does the twin's maintenance advice beat a fixed calendar?

    python -m turbineiq.validation.gate5 [--days 365]

One simulated year at base load, telemetry every 4 h, nominal degradation
rates. Policies:

* ``twin``: the health estimator (48 h baseline) feeds the maintenance
  advisor. Each recommendation is approved at once. That stands in for a
  person who agrees with the advice; the harness never acts without a
  recommendation.
* ``calendar_30d``: offline wash every 30 days, filter change at the common
  20 mbar high-ΔP alarm. This is the gated reference, chosen before the run.
* ``calendar_15d``, ``calendar_60d``, ``calendar_90d``: reported for context.

Two environments: constant fouling all year, and a spring dust season
(day 60 to 150, fouling and filter loading three times faster). Both are
assumptions.

The score is net margin from the *true* plant output and fuel (simulator
truth), minus the direct cost of each action. Lost margin during downtime is
counted, because the unit produces nothing while offline. The gate passes if
the twin's net margin beats ``calendar_30d`` in both environments.
"""

from __future__ import annotations

import argparse
import json
import logging
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from turbineiq.engineering.offdesign import Ge6b03OffDesign
from turbineiq.plant.degradation import DegradationRates
from turbineiq.plant.sensors import SensorModel
from turbineiq.plant.simulator import RUNNING, PlantSimulator
from turbineiq.twin.advisor import FILTER, WASH, Economics, LossModel, MaintenanceAdvisor
from turbineiq.twin.estimator import HealthEstimator

STEP_H = 4
BASELINE_SAMPLES = 12  # 48 h at 4 h steps
FILTER_ALARM_MBAR = 20.0
ENVIRONMENTS = {
    "constant": DegradationRates(),
    "dust_season": DegradationRates(dust_season=(60, 150, 3.0)),
}
POLICIES = ("twin", "calendar_30d", "calendar_15d", "calendar_60d", "calendar_90d")


@dataclass
class PolicyResult:
    policy: str
    environment: str
    days: int
    net_margin_usd: float
    energy_mwh: float
    fuel_gj: float
    washes: int
    filter_changes: int
    direct_cost_usd: float
    offline_h: float
    wash_days: list[int]
    learned_wash_effectiveness: float | None = None


def run_policy(policy: str, environment: str, days: int = 365, seed: int = 51) -> PolicyResult:
    logging.disable(logging.WARNING)
    economics = Economics()
    sim = PlantSimulator(
        start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        step_minutes=STEP_H * 60,
        seed=seed,
        rates=ENVIRONMENTS[environment],
        sensors=SensorModel(seed=seed),
    )
    estimator = advisor = None
    if policy == "twin":
        twin_model = Ge6b03OffDesign()
        estimator = HealthEstimator(offdesign=twin_model)
        estimator.begin_baseline(BASELINE_SAMPLES)
        advisor = MaintenanceAdvisor(LossModel(twin_model, economics))
    interval_h = int(policy.split("_")[1].rstrip("d")) * 24 if policy != "twin" else None

    margin = energy = fuel = direct = offline = 0.0
    washes = filters = 0
    wash_days: list[int] = []
    last_wash_h = 0.0
    steps = days * 24 // STEP_H
    for step in range(steps):
        hour = step * STEP_H
        commands: list[str] = []
        if advisor is None:
            if hour - last_wash_h >= interval_h:
                commands.append(WASH)
            if sim.degradation.filter_dp_mbar >= FILTER_ALARM_MBAR:
                # The calendar policy reacts to the measured alarm, not truth;
                # the filter ΔP tag is a direct measurement, so this is fair.
                commands.append(FILTER)
        for kind in commands:
            result = sim.handle_command({"command": kind})
            if result.accepted:
                if kind == WASH:
                    washes += 1
                    last_wash_h = hour
                    wash_days.append(hour // 24)
                    direct += economics.wash_direct_cost
                else:
                    filters += 1
                    direct += economics.filter_direct_cost
                if advisor is not None:
                    estimator.on_maintenance(kind)
                    advisor.on_maintenance(kind, sim.time)

        telemetry, truth = sim.step()
        if truth.status == RUNNING:
            mw = truth.true_tags["DWATT"]
            kg_s = truth.true_tags["FUEL_FLOW"]
            margin += economics.margin_per_h(mw, kg_s) * STEP_H
            energy += mw * STEP_H
            fuel += kg_s * 3600 * STEP_H * economics.fuel_lhv_mj_per_kg / 1000
        else:
            offline += STEP_H

        if advisor is not None:
            estimate = estimator.update(telemetry.to_message())
            for rec in advisor.update(estimate, telemetry.tags):
                # Harness approval (see module docstring); applied next step.
                result = sim.handle_command(rec.command)
                if result.accepted:
                    if rec.kind == WASH:
                        washes += 1
                        wash_days.append(hour // 24)
                        direct += economics.wash_direct_cost
                    else:
                        filters += 1
                        direct += economics.filter_direct_cost
                    estimator.on_maintenance(rec.kind)
                    advisor.on_maintenance(rec.kind, sim.time)
                else:
                    advisor.on_decision(rec.kind, approved=False)

    return PolicyResult(
        policy=policy,
        environment=environment,
        days=days,
        net_margin_usd=round(margin - direct, 0),
        energy_mwh=round(energy, 1),
        fuel_gj=round(fuel, 0),
        washes=washes,
        filter_changes=filters,
        direct_cost_usd=round(direct, 0),
        offline_h=offline,
        wash_days=wash_days,
        learned_wash_effectiveness=None if advisor is None else round(advisor.effectiveness, 3),
    )


def _run(args: tuple[str, str, int]) -> PolicyResult:
    return run_policy(*args)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=365)
    args = parser.parse_args(argv)
    jobs = [(p, e, args.days) for e in ENVIRONMENTS for p in POLICIES]
    with ProcessPoolExecutor(max_workers=len(jobs)) as pool:
        results = list(pool.map(_run, jobs))
    for result in results:
        print(json.dumps(asdict(result)))
    for environment in ENVIRONMENTS:
        twin = next(r for r in results if r.environment == environment and r.policy == "twin")
        ref = next(
            r for r in results if r.environment == environment and r.policy == "calendar_30d"
        )
        gain = twin.net_margin_usd - ref.net_margin_usd
        verdict = "pass" if gain > 0 else "FAIL"
        print(f"{environment}: twin - calendar_30d = {gain:+,.0f} USD -> {verdict}")


if __name__ == "__main__":
    main()
