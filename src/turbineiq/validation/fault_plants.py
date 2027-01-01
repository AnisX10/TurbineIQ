"""Simulated plant-years with a hidden fault, for the fault finder.

Each plant differs from the twin's model (``gate4_plants.draw_plant``), fouls at the gate 5
speed, is washed at a fixed interval and has its filter changed. Readings come every four hours,
with instrument noise and with the scatter a real unit shows around a good model
(``twin.fault_finder.SCATTER_*``).

Two engines give the plant's true state: ``tables`` interpolates a linearised plant (0.1 s a year,
for training) and ``solve`` solves TESPy at every sample (minutes a year, for the test).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from turbineiq.engineering.ge6b03 import ModelAssumptions
from turbineiq.engineering.offdesign import Ge6b03OffDesign, HealthState
from turbineiq.plant.degradation import DegradationState, advance, offline_wash
from turbineiq.twin.fault_finder import (
    FAULTS,
    FILTER_DP_MBAR,
    PART_LOAD_MW,
    PRESSURE_BAR,
    SCATTER_DAYS,
    SCATTER_HOURS,
    SCATTER_MONTH,
    SCATTER_WHITE,
    STEP_H,
    at,
    fit_tables,
    solve_tables,
)

from .gate4_plants import MODEL_KEYS, draw_plant
from .gate5 import plant_rates

DAYS = 365
MAX_FAILED_SOLVES = 0.01
SCATTER_RANGE = (0.6, 1.7)  # each residual's scatter, drawn per plant-year as a factor (assumed)
# Sizes drawn for each fault (assumed): vanes this many degrees more closed than they read;
# sensors off by this much, either way. K, K, bar, then relative.
SIZES = {
    "vane": (1.0, 4.0),
    "exhaust_t": (3.0, 10.0),
    "discharge_t": (2.0, 6.0),
    "discharge_p": (0.1, 0.3),
    "fuel": (0.01, 0.03),
    "output": (0.005, 0.02),
}


@dataclass(frozen=True)
class Case:
    seed: int
    plant: int  # seed of gate4_plants.draw_plant
    cycling: bool  # 32 MW from midnight to 08:00, base load otherwise
    fault: str | None
    size: float
    onset_day: int
    wash_every_days: int
    dusty: bool  # a dust season with faster fouling
    filter_every_days: int


def draw_case(seed: int, plant: int, cycling: bool, fault: str | None) -> Case:
    rng = np.random.default_rng([seed, 14])
    size, onset = 0.0, DAYS + 1
    low, high = SIZES[fault or "vane"]
    drawn = float(rng.uniform(low, high)) * (1 if fault == "vane" else int(rng.choice([-1, 1])))
    day = int(rng.integers(60, 271))
    if fault is not None:
        size, onset = drawn, day
    wash, dusty, change = int(rng.integers(30, 76)), bool(rng.random() < 0.5), int(rng.integers(60, 151))
    return Case(seed, plant, cycling, fault, size, onset, wash, dusty, change)


def plant_model(plant: int) -> Ge6b03OffDesign:
    values = {k: v for k, v in draw_plant(plant).items() if k in MODEL_KEYS}
    return Ge6b03OffDesign(assumptions=ModelAssumptions(**values))


def plant_curves(plant: int) -> dict[str, np.ndarray]:
    return fit_tables(solve_tables(plant_model(plant)))


def ambient(seed: int, hours: np.ndarray) -> np.ndarray:
    """Season and day as in the plant simulator, plus weather that lasts a few days."""

    rng, day, weather = np.random.default_rng([seed, 11]), hours / 24.0, [0.0]
    for _ in range(int(day[-1]) + 1):
        weather.append(0.8 * weather[-1] + rng.normal(0, 2.0))
    season = 11 * np.cos(2 * np.pi * (day - 200) / 365.25)
    return 22 + season + 7 * np.cos(2 * np.pi * (hours % 24 - 15) / 24) + np.array(weather)[day.astype(int)]


def scatter(seed: int, n: int) -> np.ndarray:
    rng = np.random.default_rng([seed, 13])
    draws = rng.normal(size=(3, n, 5))
    out = draws[0] * SCATTER_WHITE
    for noise, sd, tau in zip(draws[1:], (SCATTER_DAYS, SCATTER_MONTH), SCATTER_HOURS, strict=True):
        keep = np.exp(-STEP_H / tau)
        y = noise[0]
        for i in range(n):
            y = keep * y + np.sqrt(1 - keep**2) * noise[i] if i else y
            out[i] += y * sd
    low, high = np.log(SCATTER_RANGE)
    return out * np.exp(np.random.default_rng([seed, 15]).uniform(low, high, 5))


def simulate(case: Case, curves: dict[str, np.ndarray], model: Ge6b03OffDesign | None = None, scale: float = 1.0):
    """Returns the part-load marks, the readings and the wash samples. With ``model`` every sample
    is solved; without it the plant's ``curves`` are used. ``scale`` multiplies the scatter."""

    n = int(DAYS * 24 / STEP_H)
    hours = (np.arange(n) + 1) * STEP_H
    t, rng = ambient(case.seed, hours), np.random.default_rng([case.seed, 12])
    rates = plant_rates("dust_season" if case.dusty else "constant", case.seed)
    state, health, washes = DegradationState(), np.zeros((n, 3)), []
    for i in range(n):
        if i and i % int(case.wash_every_days * 24 / STEP_H) == 0:
            state = offline_wash(state, rates)
            washes.append(i)
        # The filter is followed below, so its loading here is ignored.
        state = advance(
            DegradationState(**{**state.__dict__, "filter_dp_mbar": rates.filter_clean_dp_mbar}),
            STEP_H,
            rates,
            rates.season_multiplier(int(hours[i] // 24) % 365 + 1),
        )
        health[i] = state.fouling_flow, state.fouling_efficiency + state.compressor_wear, state.turbine_wear
    dp = 4.0 + 8.0 * (hours / 24 % case.filter_every_days) / case.filter_every_days
    part = (hours % 24 <= 8) & (hours % 24 > 0) if case.cycling else np.zeros(n, bool)
    on = hours / 24 >= case.onset_day
    off = {f: np.where(on & (case.fault == f), case.size, 0.0) for f in FAULTS}

    base_slopes, part_slopes = at(curves["base_slopes"], t), at(curves["part_slopes"], t)
    igv = np.where(part, at(curves["part_igv"], t), 0.0)
    change, firing = dp - FILTER_DP_MBAR, -off["exhaust_t"] / base_slopes[:, 2, 5]
    u = np.stack([*health.T, change, off["vane"], firing], 1)
    v = np.stack([*health.T, change, off["vane"], -PART_LOAD_MW * off["output"]], 1)
    y_base = at(curves["base"], t) + np.einsum("nij,nj->ni", base_slopes, u)
    y_part = at(curves["part"], t) + np.einsum("nij,nj->ni", part_slopes[:, :, :6], v)
    true = np.where(part[:, None], y_part, y_base)[:, :5]
    if model is not None:
        failed = 0
        for i in range(n):
            try:
                true[i] = _solve(model, i, t, part, health, dp, igv, off)
            except RuntimeError:  # the solver gave up: this sample stays linearised
                failed += 1
        if failed > MAX_FAILED_SOLVES * n:
            raise RuntimeError(f"{failed} of {n} samples could not be solved")

    extra = scatter(case.seed, n) * scale
    # Output scatter is a real change of output at base load, so the other tags follow it; at
    # part load the control holds the output.
    shift = np.where(part, 0.0, extra[:, 4])
    true = true + np.column_stack([extra[:, :4] + at(curves["base_fixed"], t)[:, :4, 5] * shift[:, None], shift])
    e = rng.normal(size=(n, 9))
    readings = {
        "CTIM": t + 0.3 * e[:, 0],
        "AMB_P": PRESSURE_BAR + 0.0005 * e[:, 1],
        "FILTER_DP": dp + 0.3 * e[:, 2],
        "IGV": igv + 0.1 * e[:, 3],
        "CTD": true[:, 0] + off["discharge_t"] + 0.8 * e[:, 4],
        "CPD": true[:, 1] + off["discharge_p"] + 0.02 * e[:, 5],
        "TTXM": true[:, 2] + off["exhaust_t"] + 1.5 * e[:, 6],
        "FUEL_FLOW": true[:, 3] * (1 + off["fuel"]) * (1 + 0.003 * e[:, 7]),
        "DWATT": true[:, 4] * (1 + off["output"]) * (1 + 0.002 * e[:, 8]),
    }
    return part, readings, washes


def _solve(model, i, t, part, health, dp, igv, off) -> np.ndarray:
    model.apply_health(HealthState(*health[i], float(dp[i])))
    where = (float(t[i]), PRESSURE_BAR)
    closed = float(igv[i] + off["vane"][i])
    if part[i]:
        mw = PART_LOAD_MW / (1 + off["output"][i])
        s = model.solve(*where, igv_closure_deg=closed, net_output_mw=float(mw))
    else:
        s = model.solve(*where, igv_closure_deg=closed, firing_temperature_c=model.limits.firing_temperature_limit_c)
        if off["exhaust_t"][i]:
            # The control brings the reading, not the temperature, to where it was.
            target = s.point.exhaust_temperature_c - off["exhaust_t"][i]
            s = model.solve(*where, igv_closure_deg=closed, exhaust_temperature_c=float(target))
    p = s.point
    return np.array(
        [
            p.compressor_discharge_temperature_c,
            p.compressor_discharge_pressure_bar,
            p.exhaust_temperature_c,
            p.fuel_mass_flow_kg_s,
            p.net_output_mw,
        ]
    )
