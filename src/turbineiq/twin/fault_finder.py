"""Find faults that hide behind normal fouling: a vane fault or a sensor that reads wrong.

Three steps, physics first:

1. **Residuals.** The twin predicts four gas path tags from the measured inputs, and the base-load
   output at the firing limit. The differences from the readings are five residuals. The twin's
   model is used through tables of its solution and slopes, so a year takes under a second.
2. **Patterns.** A Kalman filter explains the residuals with what is normal: fouling and its rate,
   wear, the plant's fixed differences from the model, and scatter that lasts days to weeks, with
   its size taken from the unit's first 60 days. For
   each fault and each possible start date (every ten days) a likelihood ratio says how much
   better a step fault of that kind explains what is left (Willsky and Jones, 1976).
3. **Name.** A linear classifier (softmax) trained on simulated plants reads those likelihood ratios once a day and
   gives the probability of each fault. An alarm is raised when "no fault" becomes unlikely.

A fault present in the first 60 days looks like a difference between plant and model, and is not
found. Faults are assumed to start at once and stay.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FAULTS = ("vane", "exhaust_t", "discharge_t", "discharge_p", "fuel", "output")
# Size of each fault that counts as one unit for the classifier: deg, K, K, bar, relative, relative.
UNIT = np.array([1.0, 1.0, 1.0, 0.05, 0.01, 0.01])
GRID_C = np.array([0.0, 8.0, 16.0, 24.0, 32.0, 40.0, 47.0])
PRESSURE_BAR, FILTER_DP_MBAR, PART_LOAD_MW = 0.995, 5.0, 32.0
MODEL_PATH = Path(__file__).with_name("fault_finder_model.json")

# Scatter of a real unit around a good model, per residual: discharge temperature (K), discharge
# pressure (bar), exhaust temperature (K), fuel (kg/s), output (MW). Part that changes every sample,
# part that lasts about two days, part that lasts about a month. Pressure, exhaust temperature and
# output come from UCI 551 at base load; discharge temperature and fuel are assumed.
SCATTER_WHITE = np.array([1.0, 0.08, 0.9, 0.015, 0.61])
SCATTER_DAYS = np.array([0.8, 0.057, 0.85, 0.010, 0.25])
SCATTER_MONTH = np.array([0.6, 0.043, 1.0, 0.00875, 0.19])
SCATTER_HOURS = (48.0, 720.0)

STEP_H = 4.0
START_EVERY_DAYS = 10
POWER_BASELINE_DAYS, POWER_MEAN_DAYS = 60, 14
SCATTER_DAYS_SEEN = 60  # first days of running, taken as healthy, that show the unit's scatter
FIRST_ALARM_DAY = 60


# -- the twin's model as tables ---------------------------------------------------------------


def solve_tables(model, load_mw: float = PART_LOAD_MW) -> dict[str, np.ndarray]:
    """Solve the off-design model and its slopes over ambient temperature.

    Outputs: discharge temperature, discharge pressure, exhaust temperature, fuel flow, output,
    firing temperature. ``base`` is base load at the firing limit, with slopes to compressor flow,
    compressor efficiency, turbine efficiency, filter pressure drop, vane closure and firing
    temperature. ``base_fixed`` and ``part`` hold output and vanes fixed instead, with slopes to
    the same first five, then output, ambient temperature and pressure.
    """

    from turbineiq.engineering.offdesign import HealthState

    firing = model.limits.firing_temperature_limit_c
    health_steps = ((0, -0.02), (1, -0.02), (2, -0.01), (3, 10.0))

    def solve(change, t, p=PRESSURE_BAR, **specs):
        h = [0.0, 0.0, 0.0, FILTER_DP_MBAR]
        if change is not None:
            h[change[0]] += change[1]
        model.apply_health(HealthState(*h))
        point = model.solve(t, p, **specs).point
        return np.array(
            [
                point.compressor_discharge_temperature_c,
                point.compressor_discharge_pressure_bar,
                point.exhaust_temperature_c,
                point.fuel_mass_flow_kg_s,
                point.net_output_mw,
                point.firing_temperature_c,
            ]
        )

    def fixed(t, igv, mw):
        specs = {"igv_closure_deg": igv, "net_output_mw": mw}
        zero = solve(None, t, **specs)
        slopes = [(solve(c, t, **specs) - zero) / c[1] for c in health_steps]
        slopes.append((solve(None, t, igv_closure_deg=igv + 3.0, net_output_mw=mw) - zero) / 3.0)
        slopes.append((solve(None, t, igv_closure_deg=igv, net_output_mw=mw - 0.5) - zero) / -0.5)
        slopes.append(solve(None, t + 1.0, **specs) - zero)
        slopes.append((solve(None, t, PRESSURE_BAR + 0.004, **specs) - zero) / 0.004)
        return zero, np.array(slopes).T

    out: dict[str, list] = {k: [] for k in ("base", "base_slopes", "base_fixed", "part", "part_slopes", "part_igv")}
    for t in GRID_C:
        zero = solve(None, t, firing_temperature_c=firing)
        slopes = [(solve(c, t, firing_temperature_c=firing) - zero) / c[1] for c in health_steps]
        slopes.append((solve(None, t, igv_closure_deg=3.0, firing_temperature_c=firing) - zero) / 3.0)
        slopes.append((solve(None, t, firing_temperature_c=firing - 10.0) - zero) / -10.0)
        out["base"].append(zero)
        out["base_slopes"].append(np.array(slopes).T)
        out["base_fixed"].append(fixed(t, 0.0, zero[4])[1])
        solve(None, t, firing_temperature_c=firing)  # a clean start for the load search
        igv = model.dispatch(load_mw, t, PRESSURE_BAR).igv_closure_deg
        part, part_slopes = fixed(t, igv, load_mw)
        out["part_igv"].append(igv)
        out["part"].append(part)
        out["part_slopes"].append(part_slopes)
    return {k: np.array(v) for k, v in out.items()}


def fit_tables(tables: dict[str, np.ndarray]) -> dict[str, np.ndarray]:
    """Each table entry as a cubic in ambient temperature."""

    x = np.vander((GRID_C - 22.0) / 10.0, 4)
    return {
        k: np.linalg.lstsq(x, v.reshape(len(GRID_C), -1), rcond=None)[0].reshape((4, *v.shape[1:]))
        for k, v in tables.items()
    }


def at(curve: np.ndarray, t) -> np.ndarray:
    return np.tensordot(np.vander((np.atleast_1d(t) - 22.0) / 10.0, 4), curve, 1)


def offset_basis(t) -> np.ndarray:
    u = (np.asarray(t, float) - 22.0) / 10.0
    return np.stack([np.ones_like(u), u, u * u], -1)


# -- step 1: residuals ------------------------------------------------------------------------


@dataclass(frozen=True)
class Residuals:
    values: np.ndarray  # [sample, 5]
    health: np.ndarray  # [sample, 5, 3], response to flow, compressor and turbine efficiency
    fault: np.ndarray  # [sample, 5, 6], response to one unit of each fault
    noise: np.ndarray  # [sample, 5, 5], covariance from the instruments


def residuals(curves: dict[str, np.ndarray], part: np.ndarray, readings: dict[str, np.ndarray]) -> Residuals:
    """``part`` marks samples at the fixed part load; the others are at base load."""

    t, n = readings["CTIM"], len(part)
    base, base_slopes = at(curves["base"], t), at(curves["base_slopes"], t)
    wide = part[:, None, None]
    zero = np.where(part[:, None], at(curves["part"], t), base)
    slope = np.where(wide, at(curves["part_slopes"], t), at(curves["base_fixed"], t))
    igv, mw = np.where(part, at(curves["part_igv"], t), 0.0), zero[:, 4]
    dp = readings["FILTER_DP"] - FILTER_DP_MBAR
    moved = np.stack([dp, readings["IGV"] - igv, readings["DWATT"] - mw, 0 * t, readings["AMB_P"] - PRESSURE_BAR], 1)
    predicted = zero[:, :4] + np.einsum("nij,nj->ni", slope[:, :4, 3:], moved)

    r = np.zeros((n, 5))
    r[:, :4] = np.stack([readings[k] for k in ("CTD", "CPD", "TTXM", "FUEL_FLOW")], 1) - predicted
    r[:, 4] = readings["DWATT"] - base[:, 4] - base_slopes[:, 4, 3] * dp

    health = np.concatenate([slope[:, :4, :3], base_slopes[:, 4:5, :3]], 1)

    # Noise of the inputs (temperature, pressure, filter, vanes, output), then of the tags.
    gain = np.zeros((n, 5, 5))
    gain[:, :4] = -slope[:, :4][:, :, [6, 7, 3, 4, 5]]
    gain[:, 4, 0] = -(at(curves["base"], t + 0.5) - at(curves["base"], t - 0.5))[:, 4]
    gain[:, 4, 2], gain[:, 4, 4] = -base_slopes[:, 4, 3], 1.0
    one = np.ones(n)
    sd = np.stack([0.3 * one, 0.0005 * one, 0.3 * one, 0.1 * one, 0.002 * mw], 1)
    noise = np.einsum("nij,nj,nkj->nik", gain, sd**2, gain)
    noise[:, [0, 1, 2], [0, 1, 2]] += np.square([0.8, 0.02, 1.5])
    noise[:, 3, 3] += (0.003 * zero[:, 3]) ** 2
    noise[:, 4, 4] += 0.1**2

    fault = np.zeros((n, 5, 6))
    fault[:, :4, 0], fault[:, 4, 0] = slope[:, :4, 4], base_slopes[:, 4, 4]
    # The control holds the exhaust reading at base load, so a wrong reading also moves the firing.
    fault[:, 2, 1], fault[:, 4, 1] = 1.0, -base_slopes[:, 4, 5] / base_slopes[:, 2, 5]
    fault[:, 0, 2], fault[:, 1, 3], fault[:, 3, 4] = 1.0, 1.0, zero[:, 3]
    fault[:, :4, 5], fault[:, 4, 5] = -slope[:, :4, 5] * mw[:, None], mw

    # Away from base load the fifth residual says nothing.
    r[part, 4], health[part, 4], fault[part, 4] = 0.0, 0.0, 0.0
    noise[part, 4, :] = noise[part, :, 4] = 0.0
    noise[part, 4, 4] = 1e8
    return Residuals(r, health, fault, noise)


def model_offsets(curves, plant_curves) -> np.ndarray:
    """What the twin gets wrong on a clean plant, as coefficients of ``offset_basis``."""

    t, out = np.linspace(2.0, 44.0, 25), []
    for part in (False, True):
        y = at(plant_curves["part" if part else "base"], t)
        readings = {
            "CTIM": t,
            "AMB_P": np.full(25, PRESSURE_BAR),
            "FILTER_DP": np.full(25, FILTER_DP_MBAR),
            "IGV": at(plant_curves["part_igv"], t) if part else 0 * t,
            **dict(zip(("CTD", "CPD", "TTXM", "FUEL_FLOW", "DWATT"), y.T[:5], strict=True)),
        }
        r = residuals(curves, np.full(25, part), readings).values
        out.append(np.linalg.lstsq(offset_basis(t), r, rcond=None)[0].T.ravel())
    return np.concatenate(out)


def offset_prior(curves, plants) -> tuple[np.ndarray, np.ndarray]:
    offsets = np.array([model_offsets(curves, p) for p in plants])
    covariance = np.cov(offsets.T)
    return offsets.mean(0), covariance + np.diag(0.09 * np.diag(covariance) + 1e-12)


# -- step 2: patterns -------------------------------------------------------------------------


def site_scatter(res: Residuals, part, t, washes, prior, rounds: int = 5) -> np.ndarray:
    """How much this unit scatters in its first 60 days, per residual, relative to ``SCATTER_*``.

    Every alarm depends on it: with scatter half as large again as assumed, nearly every healthy
    year raised an alarm in development. The filter is run with a guess, and the guess is moved
    until the innovations are as large as the filter expects.
    """

    n = int(SCATTER_DAYS_SEEN * 24 / STEP_H)
    first = Residuals(res.values[:n], res.health[:n], res.fault[:n], res.noise[:n])
    guess = np.ones(5)
    for _ in range(rounds):
        out = likelihood_ratios(first, part[:n], t[:n], washes, prior, guess, search=False)
        guess = np.clip(guess * np.sqrt(out.seen / out.expected), 0.3, 4.0)
    return guess


@dataclass(frozen=True)
class Ratios:
    ratio: np.ndarray  # [sample, fault], best log likelihood ratio over the start dates
    amount: np.ndarray  # [sample, fault], its size
    nis: float  # mean normalised innovation squared, about 5 when the normal scatter is right
    seen: np.ndarray  # mean square of each innovation
    expected: np.ndarray  # what the filter expected


def likelihood_ratios(res: Residuals, part, t, washes, prior, scatter=1.0, search: bool = True) -> Ratios:
    """``scatter`` is one factor or one per residual. ``search=False`` only runs the filter."""

    scatter = np.maximum(np.broadcast_to(np.asarray(scatter, float), 5), 1e-6)
    n, size = len(part), 45
    seen, expected = np.zeros(5), np.zeros(5)
    x, p = np.zeros(size), np.zeros((size, size))
    x[5:35], p[5:35, 5:35] = prior
    p[:3, :3] = np.eye(3) * 0.002**2
    p[3, 3] = p[4, 4] = 4e-5**2
    move = np.eye(size)
    move[0, 3] = move[1, 4] = STEP_H
    q = np.zeros(size)
    q[:5] = np.square([0.8e-4, 0.8e-4, 1e-5, 2e-6, 2e-6]) * STEP_H
    lasting = np.square(np.concatenate([SCATTER_DAYS * scatter, SCATTER_MONTH * scatter]))
    keep = np.repeat(np.exp(-STEP_H / np.array(SCATTER_HOURS)), 5)
    p[range(35, 45), range(35, 45)] = lasting
    move[range(35, 45), range(35, 45)] = keep
    q[35:] = lasting * (1.0 - keep**2)
    noise = res.noise + np.diag(np.square(SCATTER_WHITE * scatter))

    starts = np.arange(int(START_EVERY_DAYS * 24 / STEP_H), n, int(START_EVERY_DAYS * 24 / STEP_H))
    # Effect of a unit fault since each start on the filter's state, and the sums of the test.
    effect = np.zeros((len(starts), 6, size))
    score, information = np.zeros((len(starts), 6)), np.zeros((len(starts), 6))
    ratio, amount, nis = np.zeros((n, 6)), np.zeros((n, 6)), 0.0
    basis, washes, faults = offset_basis(t), set(washes), range(6)
    for i in range(n):
        if i in washes:
            p[:2] = p[:, :2] = 0.0
            p[0, 0] = p[1, 1] = 0.02**2
            p[3, 3] += 4e-5**2
            p[4, 4] += 4e-5**2
        x, p = move @ x, move @ p @ move.T + np.diag(q)
        effect = effect @ move.T
        h = np.zeros((5, size))
        h[:, :3] = res.health[i]
        first = 20 if part[i] else 5
        for c in range(4 if part[i] else 5):
            h[c, first + 3 * c : first + 3 * c + 3] = basis[i]
        h[range(5), range(35, 40)] = h[range(5), range(40, 45)] = 1.0
        ph = p @ h.T
        total = h @ ph + noise[i]
        inverse = np.linalg.inv(total)
        gain = ph @ inverse
        innovation = res.values[i] - h @ x
        x, p = x + gain @ innovation, p - gain @ ph.T
        p = (p + p.T) / 2
        nis += innovation @ inverse @ innovation / n
        if not part[i]:
            seen += innovation**2
            expected += np.diag(total)
        active = np.searchsorted(starts, i, side="right") if search else 0
        if active:
            g = res.fault[i].T[None] - effect[:active] @ h.T
            score[:active] += g @ (inverse @ innovation)
            information[:active] += np.einsum("kfa,ab,kfb->kf", g, inverse, g)
            effect[:active] += g @ gain.T
            info = np.maximum(information[:active], 1e-12)
            gained = score[:active] ** 2 / info / 2
            best = gained.argmax(0)
            ratio[i], amount[i] = gained[best, faults], (score[:active] / info)[best, faults]
    return Ratios(ratio, amount, nis, seen, expected)


def power_drop(part, t, output) -> np.ndarray:
    """The usual alarm, for comparison and as an input: percent of base-load output lost against a
    weather curve fitted on the first 60 days, mean of the last 14 days. One value per day."""

    base, day = ~part, np.arange(len(part)) * STEP_H / 24
    fit = base & (day < POWER_BASELINE_DAYS)
    curve = np.linalg.lstsq(offset_basis(t[fit]), output[fit], rcond=None)[0]
    lost = np.where(base, 100 * (1 - output / (offset_basis(t) @ curve)), np.nan)
    per_day, window = int(24 / STEP_H), int(POWER_MEAN_DAYS * 24 / STEP_H)
    return np.array([np.nanmean(lost[max(0, i - window) : i]) for i in range(per_day, len(lost) + 1, per_day)])


# -- step 3: name -----------------------------------------------------------------------------


def features(ratio: np.ndarray, amount: np.ndarray, power: np.ndarray, cycling: bool) -> np.ndarray:
    """What the classifier sees each day; today's patterns and those of 14 and 45 days ago."""

    signed = np.sqrt(2 * ratio) * np.sign(amount)
    loss = np.nan_to_num(power)[:, None]

    def ago(x, days):
        return np.vstack([np.repeat(x[:1], min(days, len(x)), 0), x[:-days]])[: len(x)]

    return np.hstack(
        [
            signed,
            np.abs(signed),
            np.sort(ratio, 1)[:, -2:],
            np.tanh(amount / UNIT / 5),
            ago(signed, 14),
            ago(signed, 45),
            loss,
            ago(loss, 14),
            np.full((len(loss), 1), float(cycling)),
        ]
    )


@dataclass(frozen=True)
class FaultModel:
    """Everything fitted beforehand: the twin's curves, the prior of a plant's differences from
    the twin, the classifier and the alarm level."""

    curves: dict[str, np.ndarray]
    prior: tuple[np.ndarray, np.ndarray]
    mean: np.ndarray
    scale: np.ndarray
    weights: tuple[np.ndarray, ...]
    biases: tuple[np.ndarray, ...]
    alarm_level: float

    def log_probabilities(self, x: np.ndarray) -> np.ndarray:
        """Columns: no fault, then ``FAULTS``."""

        y = (x - self.mean) / self.scale
        for k, (w, b) in enumerate(zip(self.weights, self.biases, strict=True)):
            y = y @ w + b
            if k < len(self.weights) - 1:
                y = np.maximum(y, 0.0)
        y = y - y.max(1, keepdims=True)
        return y - np.log(np.exp(y).sum(1, keepdims=True))

    def save(self, path: Path = MODEL_PATH) -> None:
        def plain(a):
            return np.vectorize(lambda v: float(f"{v:.10g}"))(np.asarray(a)).tolist()

        payload = {
            "curves": {k: plain(v) for k, v in self.curves.items()},
            "prior": [plain(v) for v in self.prior],
            "mean": plain(self.mean),
            "scale": plain(self.scale),
            "weights": [plain(v) for v in self.weights],
            "biases": [plain(v) for v in self.biases],
            "alarm_level": self.alarm_level,
        }
        path.write_text(json.dumps(payload) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> FaultModel:
        d = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            curves={k: np.array(v) for k, v in d["curves"].items()},
            prior=(np.array(d["prior"][0]), np.array(d["prior"][1])),
            mean=np.array(d["mean"]),
            scale=np.array(d["scale"]),
            weights=tuple(np.array(v) for v in d["weights"]),
            biases=tuple(np.array(v) for v in d["biases"]),
            alarm_level=d["alarm_level"],
        )


@dataclass(frozen=True)
class Patterns:
    """One value per day."""

    ratio: np.ndarray
    amount: np.ndarray
    power: np.ndarray
    cycling: bool
    nis: float
    scatter: np.ndarray  # found for this unit


def patterns(curves, prior, part, readings, washes) -> Patterns:
    res = residuals(curves, part, readings)
    given = (res, part, readings["CTIM"], washes, prior)
    scatter = site_scatter(*given)
    out = likelihood_ratios(*given, scatter)
    per_day = int(24 / STEP_H)
    power = power_drop(part, readings["CTIM"], readings["DWATT"])
    daily = slice(per_day - 1, None, per_day)
    return Patterns(out.ratio[daily], out.amount[daily], power, bool(part.any()), out.nis, scatter)


@dataclass(frozen=True)
class Finding:
    day: int  # day of the first alarm
    fault: str
    size: float  # deg, K, K, bar, relative, relative


def find(model: FaultModel, p: Patterns) -> Finding | None:
    """First alarm; the fault is named a week later, when more of it has been seen."""

    logp = model.log_probabilities(features(p.ratio, p.amount, p.power, p.cycling))
    days = np.flatnonzero(-logp[FIRST_ALARM_DAY:, 0] > model.alarm_level)
    if not len(days):
        return None
    day = int(days[0]) + FIRST_ALARM_DAY
    named = min(day + 7, len(logp) - 1)
    k = int(logp[named, 1:].argmax())
    return Finding(day + 1, FAULTS[k], float(p.amount[named, k]))
