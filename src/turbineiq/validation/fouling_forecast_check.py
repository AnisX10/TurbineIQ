"""Check of the 7 and 30-day fouling and fuel forecasts on simulated plants.

Fouling runs at the gate 5 speed (about 1,200 h), not the fast one of gate 4. To cover many
plants for 200 days the filter runs on the model's linear response at two operating points
(base load by day, 32 MW by night) instead of solving TESPy at each sample, so this checks the
forecast method and not the nonlinear twin.

Damping and range factors are chosen on plants 301-330 and then scored on 401-430. Both sets
were used for development before, so the result is exploratory.

    python -m turbineiq.validation.fouling_forecast_check --out docs/validation/fouling-forecast
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from turbineiq.engineering.offdesign import HealthState
from turbineiq.plant.degradation import (
    DEFAULT_RATES,
    DegradationState,
    advance,
    filter_change,
    offline_wash,
)
from turbineiq.twin.estimator import (
    INPUT_TAGS,
    MEASURED_TAGS,
    HealthEstimator,
    _tag_variance,
    tracking_config,
)
from turbineiq.twin.fouling_forecast import forecast

from .gate5 import plant_rates

CHOOSE, SCORE = range(301, 331), range(401, 431)
ENVIRONMENTS = ("constant", "dust_season")
HORIZONS_H = (168.0, 720.0)
STEP_H, DAYS, WASH_EVERY_DAYS = 4.0, 200, 50
DAMPINGS_H = (75.0, 150.0, 300.0, 600.0, 900.0, 1200.0, 2400.0)
COVERAGE = 0.9


def linear_response(estimator: HealthEstimator, inputs: dict[str, float]):
    """Response of the measurements to health, and their noise covariance, at one point."""

    def f(x, u):
        return estimator._model_prediction(np.array(x, float), u)

    clean = f([0, 0, 0], inputs)
    h = np.column_stack([(f(-0.02 * np.eye(3)[j], inputs) - clean) / -0.02 for j in range(3)])
    columns = []
    for tag in INPUT_TAGS:
        step = estimator.config.input_steps[tag]
        columns.append((f([0, 0, 0], {**inputs, tag: inputs[tag] + step}) - clean) / step)
    g = np.column_stack(columns)
    r = g @ np.diag([_tag_variance(t, inputs[t]) for t in INPUT_TAGS]) @ g.T
    r += np.diag([_tag_variance(t, clean[j]) for j, t in enumerate(MEASURED_TAGS)])
    return h, r


def setup():
    estimator = HealthEstimator(config=tracking_config())
    model = estimator.model
    base = model.base_load(22.0).point.net_output_mw
    common = {"AMB_P": 0.995, "FILTER_DP": 5.0}
    day = {**common, "CTIM": 22.0, "IGV": 0.0, "DWATT": base}
    closed = model.dispatch(32.0, 18.0).igv_closure_deg
    night = {**common, "CTIM": 18.0, "IGV": closed, "DWATT": 32.0}
    points = [linear_response(estimator, day), linear_response(estimator, night)]

    def heat_rate(flow, eff):
        model.apply_health(HealthState(flow, eff, 0.0))
        return model.base_load(22.0).point.heat_rate_kj_per_kwh

    clean = heat_rate(0.0, 0.0)
    fuel = np.array(
        [(heat_rate(-0.02, 0.0) / clean - 1) / -0.02, (heat_rate(0.0, -0.02) / clean - 1) / -0.02]
    )
    return points, 100.0 * fuel, estimator.config


def follow(seed: int, environment: str, points, config):
    """Simulate one plant and filter it; yields the filter state and the truth at each step."""

    rates, rng = plant_rates(environment, seed), np.random.default_rng([seed, 9])
    n, state = int(DAYS * 24 / STEP_H), DegradationState()
    washes = set(range(int(WASH_EVERY_DAYS * 24 / STEP_H), n, int(WASH_EVERY_DAYS * 24 / STEP_H)))
    f = np.eye(5)
    f[0, 3] = f[1, 4] = STEP_H
    q = np.diag([*np.square(config.process_std_per_sqrt_h), *[config.fouling_rate_process_std**2] * 2])
    x = np.zeros(5)
    p = np.diag([config.baseline_initial_std**2] * 3 + [config.fouling_rate_std**2] * 2)
    truth, states = np.zeros((n, 2)), []
    for i in range(n):
        if i in washes:
            state = offline_wash(state, rates)
            p[:2] = p[:, :2] = 0.0
            p[0, 0] = p[1, 1] = config.wash_reset_std**2
            p[[3, 4], [3, 4]] += config.fouling_rate_std**2
        multiplier = rates.season_multiplier(int(i * STEP_H // 24) + 1)
        state = advance(state, STEP_H, rates, multiplier)
        if state.filter_dp_mbar > 15.0:
            state = filter_change(state, rates)
        health = state.health()
        actual = np.array(
            [
                health.compressor_flow_delta,
                health.compressor_efficiency_delta,
                health.turbine_efficiency_delta,
            ]
        )
        truth[i] = actual[:2]
        h3, r = points[0] if (i * STEP_H) % 24 >= 8 else points[1]
        h = np.hstack([h3, np.zeros((len(h3), 2))])
        x, p = f @ x, f @ p @ f.T + q * STEP_H
        gain = p @ h.T @ np.linalg.inv(h @ p @ h.T + r)
        x = x + gain @ (h3 @ actual + rng.multivariate_normal(np.zeros(len(r)), r) - h @ x)
        p = (np.eye(5) - gain @ h) @ p
        keep = [0, 1, 3, 4]
        states.append((x[keep].copy(), p[np.ix_(keep, keep)].copy()))
    return truth, states, sorted(washes)


def errors(run, horizon_h: float, damping_h: float, fuel) -> np.ndarray:
    """Once a day, from five days after a wash: flow error, fuel error, their standard
    deviations, the errors if today's loss simply stayed, and the fuel error if the plant fouled
    from today's loss like the average plant, which the simulator knows and a site would not."""

    truth, states, washes = run
    ahead, rows = int(horizon_h / STEP_H), []
    typical = np.array([DEFAULT_RATES.fouling_flow_asymptote, DEFAULT_RATES.fouling_efficiency_asymptote])
    slowdown = np.exp(-horizon_h / DEFAULT_RATES.fouling_time_constant_h)
    for i in range(0, len(truth) - ahead, int(24 / STEP_H)):
        last = max([w for w in washes if w <= i], default=0)
        if (i - last) * STEP_H < 120 or any(i < w <= i + ahead for w in washes):
            continue
        mean, cov = states[i]
        out = forecast(mean, cov, horizon_h, fuel, (1.0, 1.0), damping_h)
        flow, fuel_rise = truth[i + ahead, 0], fuel @ truth[i + ahead]
        rows.append(
            [
                100 * (out.flow_delta - flow),
                out.fuel_rise_pct - fuel_rise,
                100 * out.flow_half_width,
                out.fuel_half_width_pct,
                100 * (mean[0] - flow),
                fuel @ mean[:2] - fuel_rise,
                fuel @ (typical + (mean[:2] - typical) * slowdown) - fuel_rise,
            ]
        )
    return np.array(rows)


def run() -> dict:
    points, fuel, config = setup()
    plants = {
        (e, s): follow(s, e, points, config) for e in ENVIRONMENTS for s in (*CHOOSE, *SCORE)
    }

    def gather(seeds, environment, horizon, damping):
        return [errors(plants[environment, s], horizon, damping, fuel) for s in seeds]

    def both(seeds, horizon, damping):
        return np.vstack([r for e in ENVIRONMENTS for r in gather(seeds, e, horizon, damping)])

    out: dict = {"fuel_pct_per_unit_flow_and_efficiency": fuel.tolist(), "horizons": {}}
    for horizon in HORIZONS_H:
        score = {d: float(np.abs(both(CHOOSE, horizon, d)[:, 1]).mean()) for d in DAMPINGS_H}
        damping = min(score, key=score.get)
        chosen = both(CHOOSE, horizon, damping)
        factors = [
            float(np.quantile(np.abs(chosen[:, k]) / chosen[:, k + 2], COVERAGE)) for k in (0, 1)
        ]
        block: dict = {"damping_h": damping, "fuel_error_by_damping": score, "range_factors": factors}
        for environment in ENVIRONMENTS:
            per_plant = gather(SCORE, environment, horizon, damping)
            r = np.vstack(per_plant)
            block[environment] = {
                "forecasts": len(r),
                "flow_error_pts": float(np.abs(r[:, 0]).mean()),
                "flow_error_if_unchanged_pts": float(np.abs(r[:, 4]).mean()),
                "flow_coverage": float(np.mean(np.abs(r[:, 0]) <= factors[0] * r[:, 2])),
                "fuel_error_pct": float(np.abs(r[:, 1]).mean()),
                "fuel_error_if_unchanged_pct": float(np.abs(r[:, 5]).mean()),
                "fuel_error_average_plant_pct": float(np.abs(r[:, 6]).mean()),
                "fuel_bias_pct": float(r[:, 1].mean()),
                "fuel_coverage": float(np.mean(np.abs(r[:, 1]) <= factors[1] * r[:, 3])),
                "plants_better_than_unchanged": int(
                    sum(np.abs(a[:, 1]).mean() < np.abs(a[:, 5]).mean() for a in per_plant)
                ),
            }
        out["horizons"][f"{int(horizon // 24)}d"] = block
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    result = run()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
