"""What the adaptivity protocol could show, from a reduced model. Direction and size only, not a result.

    python docs/validation/research/adaptivity-estimate/reduced_model.py

One fouling state per plant, deterministic weather, margins from a table of the TESPy model
(turbine_table.json), a constant part-worn filter, and 5 % noise on the twin's fouling estimate.
The wash rule is a copy of the idea of the whole-cycle rule, not the advisor's own code. Plants
are development seeds 301 to 330, which were also used while that rule was designed; the
calendars are tuned on tuning seeds 1001 to 1010 (nominal) and 1101 to 1130 (drawn conditions).
"""

from __future__ import annotations

import datetime as dt
import json
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from turbineiq.plant.simulator import AmbientProfile
from turbineiq.twin.advisor import Economics
from turbineiq.twin.site import SiteProfile
from turbineiq.validation.gate5 import ENVIRONMENTS, drawn_conditions, plant_rates

SITE = SiteProfile.load(Path("docs/validation/gate5-site/site.json"))
INTERVALS = (20, 30, 40, 50, 60, 75, 90, 120)
WASH_HOUR = {"constant": 8, "dust_season": 8, "daily_cycle": 0}
DAYS, STEP_H = 730, 4
N = DAYS * 24 // STEP_H
START = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
TIMES = [START + dt.timedelta(hours=STEP_H * (i + 1)) for i in range(N)]
AMBIENT = np.array([AmbientProfile().temperature_c(t) for t in TIMES])
DAY_OF_YEAR = [t.timetuple().tm_yday for t in TIMES]
NIGHT = np.isin((np.arange(N) * STEP_H + STEP_H) % 24, (0, 4, 8))
# Share of the 366 one-year windows that each day falls in.
WEIGHT = np.repeat([(min(d, 365) - max(0, d - 364) + 1) / 366 for d in range(DAYS)], 24 // STEP_H)
STEPS = {
    "compressor_flow_delta": -0.03,
    "compressor_efficiency_delta": -0.02,
    "inlet_pressure_loss_mbar": 10.0,
}
TABLE = {
    (t, load, name): np.array(v)
    for t, load, name, v in json.loads(Path(__file__).with_name("turbine_table.json").read_text())
}
TEMPS = np.arange(0, 45, 4)


def _output(load, flow, efficiency):
    """Power (MW) and fuel (GJ/h) at every step."""

    clean = np.array([TABLE[t, load, "clean"] for t in TEMPS])
    values = clean.copy()
    for name, change in zip(STEPS, (flow, efficiency, 4.5), strict=True):
        values += (np.array([TABLE[t, load, name] for t in TEMPS]) - clean) / STEPS[name] * change
    mw, kg_s = (np.interp(AMBIENT, TEMPS, values[:, i]) for i in (0, 1))
    return mw, kg_s * 3600 * Economics().fuel_lhv_mj_per_kg / 1000


class Plant:
    def __init__(self, environment, seed, stress=None):
        rates = plant_rates(environment, seed, SITE, stress)
        flow, eff = rates.fouling_flow_asymptote, rates.fouling_efficiency_asymptote
        power, fuel = [], []
        for share in (0.0, 1.0):
            mw, gj = _output(None, share * flow, share * eff)
            if environment == "daily_cycle":
                mw_night, gj_night = _output(30.0, share * flow, share * eff)
                mw, gj = np.where(NIGHT, mw_night, mw), np.where(NIGHT, gj_night, gj)
            power.append(mw * STEP_H)
            fuel.append(gj * STEP_H)
        self.clean = np.array([power[0], fuel[0]])
        self.lost = self.clean - np.array([power[1], fuel[1]])
        season = np.array([rates.season_multiplier(d) for d in DAY_OF_YEAR])
        self.decay = np.exp(-STEP_H * season / rates.fouling_time_constant_h)
        self.residual = rates.wash_residual_fraction
        self.environment = environment

    def run(self, starts) -> np.ndarray:
        """Rolling-year energy, fuel and washes for washes at these steps."""

        starts, fouling, i, total = set(starts), 0.0, 0, np.zeros(3)
        while i < N:
            if i in starts:
                total[2] += WEIGHT[i]
                fouling *= self.residual
                i += 2
                continue
            fouling = 1 - (1 - fouling) * self.decay[i]
            total[:2] += WEIGHT[i] * (self.clean[:, i] - fouling * self.lost[:, i])
            i += 1
        return total

    def calendar(self, days) -> np.ndarray:
        return self.run(range((days * 24 + WASH_HOUR[self.environment]) // STEP_H, N, days * 24 // STEP_H))

    def twin(self, prices, rng, noise=0.05) -> np.ndarray:
        price = np.array([prices.power_price_per_mwh, -prices.fuel_price_per_gj])
        clean, lost = price @ self.clean, price @ self.lost
        fouling = after = integral = 0.0
        losses, starts, cycles, i = [], [], [], 0
        while i < N:
            seen = max(fouling + noise * rng.normal(), 0.0)
            losses.append(max(seen - after, 0.0) * lost[i] / STEP_H)
            integral += losses[-1] * STEP_H
            n = len(losses)
            now, behind = np.mean(losses[-6:]), 0.0
            if n >= 24:
                half = np.mean(losses[max(n // 2 - 6, 0) : n // 2 + 6])
                ratio = np.mean(losses[-12:]) / max(half, 1e-6)  # 1 + sqrt(E) on an exponential
                kept = np.clip(ratio - 1, 0.2, 1.0) ** 2
                behind = now * self.residual * kept / (1 - self.residual * kept)
            score = (now + behind) * n * STEP_H - integral
            due = score >= prices.wash_direct_cost + 2 * clean[i]
            overdue = cycles and n >= np.median([c[0] for c in cycles]) and now >= np.median([c[1] for c in cycles])
            allowed = NIGHT[i] if self.environment == "daily_cycle" else i % 6 == 2
            if (due or overdue) and allowed and i > 12:
                if due:
                    cycles.append((n, now))
                starts.append(i)
                fouling *= self.residual
                after, integral, losses = fouling, 0.0, []
                i += 2
                continue
            fouling = 1 - (1 - fouling) * self.decay[i]
            i += 1
        return self.run(starts)


def value(amounts, prices) -> float:
    return float(
        amounts @ np.array([prices.power_price_per_mwh, -prices.fuel_price_per_gj, -prices.wash_direct_cost])
    )


def one(job):
    environment, seed, kind = job
    stress = None if kind == "nominal" else drawn_conditions(seed)
    prices = Economics(**(stress.economics if stress else {}))
    plant = Plant(environment, seed, stress)
    calendars = {d: plant.calendar(d) for d in INTERVALS}
    twin = value(plant.twin(prices, np.random.default_rng(seed)), prices) if kind != "tuning" and seed < 1000 else None
    return job, prices, calendars, twin


def show(name, gains):
    from scipy.stats import t

    g = np.array(gains) / 1e3
    half = t.ppf(0.975, len(g) - 1) * g.std(ddof=1) / len(g) ** 0.5
    print(f"  {name:34s} {g.mean():+6.1f} +/- {half:4.1f}  sd {g.std(ddof=1):4.1f}  won {(g > 0).sum()}/{len(g)}")


def main():
    jobs = [(e, s, "nominal") for e in ENVIRONMENTS for s in (*range(1001, 1011), *range(301, 331))]
    jobs += [(e, s, "drawn") for e in ENVIRONMENTS for s in (*range(1101, 1131), *range(301, 331))]
    with Pool() as pool:
        done = {job: rest for job, *rest in pool.imap_unordered(one, jobs, chunksize=4)}

    def best(rows):
        """Best interval on average; rows are (amounts by interval, prices)."""
        return max(INTERVALS, key=lambda d: np.mean([value(c[d], p) for c, p in rows]))

    print("USD thousand a year, twin minus calendar; +/- is the 95 % t half-width over plants")
    for e in ENVIRONMENTS:
        tuning = [done[e, s, "nominal"][1] for s in range(1001, 1011)]
        nominal = best([(c, Economics()) for c in tuning])
        robust = best([(done[e, s, "drawn"][1], done[e, s, "drawn"][0]) for s in range(1101, 1131)])
        print(f"{e}: nominal {nominal} d, robust {robust} d")
        gains, aware_days = {}, []
        for s in range(301, 331):
            prices, calendars, twin = done[e, s, "drawn"]
            aware = best([(c, prices) for c in tuning])
            aware_days.append(aware)
            for name, days in (("A nominal", nominal), ("B updated for prices", aware), ("robust", robust)):
                gains.setdefault(name, []).append(twin - value(calendars[days], prices))
            gains.setdefault("hindsight", []).append(twin - max(value(c, prices) for c in calendars.values()))
            gains.setdefault("B, poor-wash" if s % 2 else "B, good-wash", []).append(gains["B updated for prices"][-1])
            gas = "B, gas above 4.8" if prices.fuel_price_per_gj > 4.8 else "B, gas below 4.8"
            gains.setdefault(gas, []).append(gains["B updated for prices"][-1])
            prices, calendars, twin = done[e, s, "nominal"]
            gains.setdefault("nominal conditions, tuned", []).append(twin - value(calendars[nominal], prices))
        print("  B intervals:", sorted(aware_days))
        for name, g in gains.items():
            show(name, g)


if __name__ == "__main__":
    main()
