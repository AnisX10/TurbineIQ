"""Real-data check: how well does the twin predict a real gas turbine?

Data: UCI dataset 551, "Gas Turbine CO and NOx Emission Data Set" (CC BY 4.0,
https://archive.ics.uci.edu/dataset/551). 36,733 hourly averages from one
gas turbine in Turkey, 2011 to 2015, in time order within each yearly file
(the files carry no timestamps; the row number is used as running hours).
Get the files as described in ``uci551.py``, then run::

    python -m turbineiq.validation.real_data data/external/uci551 --out docs/real-data

What is tested, and against what:

1. **Base-load prediction.** The twin's physics model (the 6B.03 off-design
   model) predicts output, compressor discharge pressure and exhaust
   temperature from ambient conditions alone. The data unit is a larger
   machine, so the model is calibrated the way a commissioning would be:
   one scale factor per output (an offset for exhaust temperature), fitted
   on the first year (2011). Years 2012 to 2015 are the test. A linear
   regression on ambient temperature, pressure and humidity, fitted on the
   same year, is the data-only benchmark; the first-year mean is the naive
   benchmark.
2. **Inlet cooling variant.** On hot days the unit's output depends on
   humidity, which is the signature of an evaporative cooler or fogger (an
   inference: the data set does not document the inlet system). The variant
   feeds the model an estimated compressor inlet temperature with two more
   parameters, also fitted on 2011 only.
3. **Part-load prediction.** At part load the twin predicts compressor
   discharge pressure for the measured output with its generic IGV schedule.
4. **Filter changes.** Steps down in the base-load filter pressure drop are
   detected and compared with the simulator's filter loading assumptions.
5. **Exhaust temperature shifts.** Lasting steps in the exhaust temperature
   residual are detected; the data has no maintenance log to explain them.

This is advisory analysis on recorded data. Nothing here sends commands.
"""

from __future__ import annotations

import argparse
import json
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .uci551 import load_uci551

BASE_LOAD_TIT_C = 1098.0
TRAIN_FILE = "gt_2011.csv"
AMBIENT_GRID_C = tuple(float(t) for t in np.arange(-10.0, 42.0, 2.0))
PRESSURE_GRID_BAR = (0.98, 1.01325, 1.04)
LOAD_FRACTIONS = (0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 1.0)
PART_LOAD_AMBIENT_C = tuple(float(t) for t in np.arange(-8.0, 41.0, 3.0))


# -- model tables ---------------------------------------------------------------


@dataclass(frozen=True)
class ModelTables:
    """The off-design model solved on grids, so 36k rows interpolate quickly."""

    ambient_c: np.ndarray
    pressure_bar: np.ndarray
    base: np.ndarray  # [pressure, ambient, (power MW, exhaust C, CDP bar)]
    part_ambient_c: np.ndarray
    load_fraction: np.ndarray
    part_cdp_ratio: np.ndarray  # [ambient, fraction]: CDP / base-load CDP

    def base_load(self, ambient_c, pressure_bar) -> np.ndarray:
        from scipy.interpolate import RegularGridInterpolator

        f = RegularGridInterpolator((self.pressure_bar, self.ambient_c), self.base)
        t = np.clip(np.asarray(ambient_c, float), self.ambient_c[0], self.ambient_c[-1])
        p = np.clip(np.asarray(pressure_bar, float), self.pressure_bar[0], self.pressure_bar[-1])
        return f(np.c_[p, t])

    def cdp_ratio(self, ambient_c, fraction) -> np.ndarray:
        from scipy.interpolate import RegularGridInterpolator

        f = RegularGridInterpolator((self.part_ambient_c, self.load_fraction), self.part_cdp_ratio)
        t = np.clip(np.asarray(ambient_c, float), self.part_ambient_c[0], self.part_ambient_c[-1])
        x = np.clip(np.asarray(fraction, float), self.load_fraction[0], self.load_fraction[-1])
        return f(np.c_[t, x])

    def save(self, path: Path) -> None:
        np.savez(path, **{k: getattr(self, k) for k in self.__dataclass_fields__})

    @classmethod
    def load(cls, path: Path) -> ModelTables:
        with np.load(path) as data:
            return cls(**{k: data[k] for k in cls.__dataclass_fields__})


def solve_tables(model=None) -> ModelTables:
    """About a minute and a half: ~80 base-load and ~170 part-load solves."""

    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    model = model or Ge6b03OffDesign()
    base = np.empty((len(PRESSURE_GRID_BAR), len(AMBIENT_GRID_C), 3))
    for i, p in enumerate(PRESSURE_GRID_BAR):
        for j, t in enumerate(AMBIENT_GRID_C):
            point = model.base_load(t, p).point
            base[i, j] = (
                point.net_output_mw,
                point.exhaust_temperature_c,
                point.compressor_discharge_pressure_bar,
            )
    ratio = np.empty((len(PART_LOAD_AMBIENT_C), len(LOAD_FRACTIONS)))
    for i, t in enumerate(PART_LOAD_AMBIENT_C):
        full = model.base_load(t).point
        for j, fraction in enumerate(LOAD_FRACTIONS):
            point = (
                full if fraction >= 1.0 else model.dispatch(full.net_output_mw * fraction, t).point
            )
            ratio[i, j] = (
                point.compressor_discharge_pressure_bar / full.compressor_discharge_pressure_bar
            )
    return ModelTables(
        np.array(AMBIENT_GRID_C),
        np.array(PRESSURE_GRID_BAR),
        base,
        np.array(PART_LOAD_AMBIENT_C),
        np.array(LOAD_FRACTIONS),
        ratio,
    )


# -- inlet cooling ----------------------------------------------------------------


def wet_bulb_c(dry_bulb_c, relative_humidity_pct):
    """Stull (2011) wet-bulb approximation, good to about 0.3 K at sea level."""

    t = np.asarray(dry_bulb_c, float)
    rh = np.clip(np.asarray(relative_humidity_pct, float), 5.0, 100.0)
    return (
        t * np.arctan(0.151977 * np.sqrt(rh + 8.313659))
        + np.arctan(t + rh)
        - np.arctan(rh - 1.676331)
        + 0.00391838 * rh**1.5 * np.arctan(0.023101 * rh)
        - 4.686035
    )


def compressor_inlet_c(ambient_c, humidity_pct, effectiveness: float, on_above_c: float):
    """Inlet temperature after an evaporative cooler that runs above a set ambient."""

    t = np.asarray(ambient_c, float)
    cooled = t - effectiveness * (t - wet_bulb_c(t, humidity_pct))
    return np.where(t > on_above_c, cooled, t)


# -- calibration and prediction ---------------------------------------------------


@dataclass(frozen=True)
class Calibration:
    power_scale: float
    cdp_scale: float
    exhaust_offset_k: float
    cooler_effectiveness: float = 0.0
    cooler_on_above_c: float = 99.0


def _base_predictions(frame: pd.DataFrame, tables: ModelTables, cal: Calibration) -> np.ndarray:
    inlet = compressor_inlet_c(
        frame["AT"], frame["AH"], cal.cooler_effectiveness, cal.cooler_on_above_c
    )
    return tables.base_load(inlet, frame["AP"] / 1000.0)


def calibrate(
    train: pd.DataFrame,
    tables: ModelTables,
    cooler_effectiveness: float = 0.0,
    cooler_on_above_c: float = 99.0,
) -> Calibration:
    raw = _base_predictions(
        train, tables, Calibration(1, 1, 0, cooler_effectiveness, cooler_on_above_c)
    )
    return Calibration(
        power_scale=float(np.mean(train["TEY"] / raw[:, 0])),
        cdp_scale=float(np.mean(train["CDP"] / raw[:, 2])),
        exhaust_offset_k=float(np.mean(train["TAT"] - raw[:, 1])),
        cooler_effectiveness=cooler_effectiveness,
        cooler_on_above_c=cooler_on_above_c,
    )


def fit_cooler(train: pd.DataFrame, tables: ModelTables) -> Calibration:
    """Grid search of cooler effectiveness and switch-on ambient on output error."""

    best = None
    for effectiveness in np.arange(0.0, 1.001, 0.05):
        for on_above in np.arange(5.0, 31.0, 1.0):
            cal = calibrate(train, tables, float(effectiveness), float(on_above))
            power = _base_predictions(train, tables, cal)[:, 0] * cal.power_scale
            error = float(np.mean((train["TEY"] - power) ** 2))
            if best is None or error < best[0]:
                best = (error, cal)
    return best[1]


def predict_base(frame: pd.DataFrame, tables: ModelTables, cal: Calibration) -> pd.DataFrame:
    raw = _base_predictions(frame, tables, cal)
    return pd.DataFrame(
        {
            "TEY": raw[:, 0] * cal.power_scale,
            "TAT": raw[:, 1] + cal.exhaust_offset_k,
            "CDP": raw[:, 2] * cal.cdp_scale,
        },
        index=frame.index,
    )


def predict_part_load_cdp(frame: pd.DataFrame, tables: ModelTables, cal: Calibration) -> pd.Series:
    full = predict_base(frame, tables, cal)
    fraction = (frame["TEY"] / full["TEY"]).clip(upper=1.0)
    return full["CDP"] * tables.cdp_ratio(frame["AT"], fraction)


def regression(train: pd.DataFrame, target: str, columns: list[str]):
    x = np.c_[np.ones(len(train)), train[columns].to_numpy()]
    coef, *_ = np.linalg.lstsq(x, train[target].to_numpy(), rcond=None)

    def predict(frame: pd.DataFrame) -> np.ndarray:
        return np.c_[np.ones(len(frame)), frame[columns].to_numpy()] @ coef

    return predict


def mape(actual, predicted) -> float:
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    return float(np.mean(np.abs(actual - predicted) / np.abs(actual)) * 100)


def mae(actual, predicted) -> float:
    return float(np.mean(np.abs(np.asarray(actual, float) - np.asarray(predicted, float))))


def p95_abs_pct(actual, predicted) -> float:
    actual, predicted = np.asarray(actual, float), np.asarray(predicted, float)
    return float(np.percentile(np.abs(actual - predicted) / np.abs(actual) * 100, 95))


# -- events -------------------------------------------------------------------------


def block_medians(series: pd.Series, hours: pd.Series, block_h: int, min_rows: int) -> pd.Series:
    block = (hours // block_h).astype(int)
    grouped = series.groupby(block)
    medians = grouped.median()[grouped.size() >= min_rows]
    medians.index = medians.index * block_h + block_h // 2
    return medians


def filter_changes(
    base: pd.DataFrame, block_h: int = 250, min_rows: int = 10, min_drop_mbar: float = 0.4
) -> list[dict]:
    """Steps down in the base-load filter pressure drop between consecutive blocks.

    A filter only loads up while it is in service, so a lasting drop between
    neighbouring blocks marks a change (or a cleaning). A drop must hold: the
    next block must stay low too.
    """

    dp = block_medians(base["AFDP"], base["hour"], block_h, min_rows)
    values, hours = dp.to_numpy(), dp.index.to_numpy()
    events = []
    for i in range(1, len(values) - 1):
        drop = values[i - 1] - values[i]
        if drop >= min_drop_mbar and values[i - 1] - values[i + 1] >= min_drop_mbar:
            events.append(
                {
                    "hour": int(hours[i]),
                    "before_mbar": round(float(values[i - 1]), 2),
                    "after_mbar": round(float(values[i]), 2),
                }
            )
    return events


def loading_rates(base: pd.DataFrame, events: list[dict], block_h: int = 250) -> list[float]:
    """Rise in pressure drop per 1000 running hours between detected changes."""

    dp = block_medians(base["AFDP"], base["hour"], block_h, 10)
    edges = [int(dp.index[0]) - 1] + [e["hour"] for e in events] + [int(dp.index[-1]) + 1]
    rates = []
    for start, stop in zip(edges[:-1], edges[1:], strict=True):
        segment = dp[(dp.index >= start) & (dp.index < stop)]
        if len(segment) >= 4 and segment.index[-1] - segment.index[0] >= 1500:
            slope = np.polyfit(segment.index.to_numpy(float), segment.to_numpy(), 1)[0]
            rates.append(round(float(slope * 1000), 3))
    return rates


def level_shifts(
    residual: pd.Series, hours: pd.Series, block_h: int = 1000, min_shift: float = 4.0
) -> list[dict]:
    """Lasting steps in a residual: compare the mean of the 3 blocks before and after."""

    med = block_medians(residual, hours, block_h, 20)
    values, idx = med.to_numpy(), med.index.to_numpy()
    found = []
    for i in range(3, len(values) - 2):
        before, after = values[i - 3 : i].mean(), values[i : i + 3].mean()
        if abs(after - before) >= min_shift:
            found.append(
                {
                    "hour": int(idx[i]),
                    "before": round(float(before), 2),
                    "after": round(float(after), 2),
                }
            )
    # Keep the largest step of each run of neighbouring detections.
    merged: list[dict] = []
    for event in found:
        if merged and event["hour"] - merged[-1]["hour"] <= 3 * block_h:
            if abs(event["after"] - event["before"]) > abs(
                merged[-1]["after"] - merged[-1]["before"]
            ):
                merged[-1] = event
        else:
            merged.append(event)
    return merged


# -- the whole check ---------------------------------------------------------------


def prepare(data: pd.DataFrame) -> pd.DataFrame:
    frame = data.reset_index(drop=True).copy()
    frame["hour"] = np.arange(len(frame))
    frame["year"] = frame["source_file"].str.extract(r"(\d{4})")[0]
    frame["base_load"] = frame["TIT"] >= BASE_LOAD_TIT_C
    return frame


def run(data: pd.DataFrame, tables: ModelTables) -> dict:
    frame = prepare(data)
    base = frame[frame["base_load"]]
    part = frame[~frame["base_load"]]
    train_mask = frame["source_file"] == TRAIN_FILE
    base_train, base_test = base[train_mask[base.index]], base[~train_mask[base.index]]
    part_train, part_test = part[train_mask[part.index]], part[~train_mask[part.index]]

    plain = calibrate(base_train, tables)
    cooled = fit_cooler(base_train, tables)
    ambient = ["AT", "AP", "AH"]

    def scores(test: pd.DataFrame) -> dict:
        twin = predict_base(test, tables, plain)
        twin_cooled = predict_base(test, tables, cooled)
        out = {}
        for tag, metric in (("TEY", mape), ("CDP", mape), ("TAT", mae)):
            reg = regression(base_train, tag, ambient)(test)
            out[tag] = {
                "twin": metric(test[tag], twin[tag]),
                "twin_with_inlet_cooling": metric(test[tag], twin_cooled[tag]),
                "regression_on_2011": metric(test[tag], reg),
                "first_year_mean": metric(test[tag], np.full(len(test), base_train[tag].mean())),
            }
        out["TEY"]["twin_p95"] = p95_abs_pct(test["TEY"], twin["TEY"])
        out["TEY"]["twin_with_inlet_cooling_p95"] = p95_abs_pct(test["TEY"], twin_cooled["TEY"])
        out["TEY"]["twin_bias_pct"] = float(((test["TEY"] / twin["TEY"]) - 1).mean() * 100)
        out["rows"] = int(len(test))
        return out

    by_year = {year: scores(group) for year, group in base_test.groupby("year")}

    pred_cooled = predict_base(base, tables, cooled)
    ambient_bins = pd.cut(base["AT"], [-10, 5, 10, 15, 20, 25, 30, 40])
    twin_plain = predict_base(base, tables, plain)
    by_ambient = (
        pd.DataFrame(
            {
                "twin": (base["TEY"] / twin_plain["TEY"] - 1) * 100,
                "twin_with_inlet_cooling": (base["TEY"] / pred_cooled["TEY"] - 1) * 100,
            }
        )
        .groupby(ambient_bins, observed=True)
        .mean()
    )

    part_cdp = predict_part_load_cdp(part_test, tables, plain)
    part_reg = regression(part_train, "CDP", [*ambient, "TEY"])(part_test)

    exhaust_residual = base["TAT"] - twin_plain["TAT"]
    filters = filter_changes(base)

    return {
        "data": {
            "rows": int(len(frame)),
            "base_load_rows": int(len(base)),
            "part_load_rows": int(len(part)),
            "train": TRAIN_FILE,
            "test_base_load_rows": int(len(base_test)),
        },
        "calibration": {"plain": asdict(plain), "with_inlet_cooling": asdict(cooled)},
        "base_load_test": scores(base_test),
        "base_load_test_by_year": by_year,
        "output_bias_by_ambient_pct": {
            str(k): {c: round(float(v), 2) for c, v in row.items()}
            for k, row in by_ambient.iterrows()
        },
        "humidity_effect_on_output_mw_per_pct_rh": {
            "cold_at_or_below_15c": _humidity_slope(base[base["AT"] <= 15]),
            "warm_above_15c": _humidity_slope(base[base["AT"] > 15]),
        },
        "part_load_test": {
            "rows": int(len(part_test)),
            "CDP_twin_mape": mape(part_test["CDP"], part_cdp),
            "CDP_twin_bias_pct": float(((part_test["CDP"] / part_cdp) - 1).mean() * 100),
            "CDP_regression_mape": mape(part_test["CDP"], part_reg),
            "exhaust_c_median_data": float(part["TAT"].median()),
            "exhaust_c_median_data_base_load": float(base["TAT"].median()),
        },
        "filter": {
            "changes": filters,
            "loading_mbar_per_1000h": loading_rates(base, filters),
            "max_block_median_mbar": float(
                block_medians(base["AFDP"], base["hour"], 250, 10).max()
            ),
        },
        "exhaust_temperature_shifts_k": level_shifts(exhaust_residual, base["hour"]),
    }


def _humidity_slope(frame: pd.DataFrame) -> float:
    x = np.c_[np.ones(len(frame)), frame[["AT", "AH", "AP"]].to_numpy()]
    coef, *_ = np.linalg.lstsq(x, frame["TEY"].to_numpy(), rcond=None)
    return round(float(coef[2]), 4)


def plots(data: pd.DataFrame, tables: ModelTables, result: dict, out: Path) -> list[Path]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    frame = prepare(data)
    base = frame[frame["base_load"]]
    plain = Calibration(**result["calibration"]["plain"])
    cooled = Calibration(**result["calibration"]["with_inlet_cooling"])
    files = []

    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=150)
    order = np.argsort(base["AT"].to_numpy())
    sample = base.iloc[order]
    ax.scatter(
        sample["AT"], sample["TEY"], s=2, alpha=0.15, color="#7a8794", label="measured (hourly)"
    )
    for cal, colour, label in (
        (plain, "#c2410c", "twin"),
        (cooled, "#1d4ed8", "twin + inlet cooling"),
    ):
        pred = predict_base(sample, tables, cal)["TEY"].rolling(300, center=True).median()
        ax.plot(sample["AT"], pred, color=colour, lw=2, label=label)
    ax.set_xlabel("Ambient temperature (°C)")
    ax.set_ylabel("Base-load output (MWh per hour)")
    ax.set_title("Base-load output vs ambient: UCI 551 unit, 2011-2015")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    files.append(out / "output-vs-ambient.png")
    fig.savefig(files[-1])
    plt.close(fig)

    fig, axes = plt.subplots(2, 1, figsize=(9, 5.5), dpi=150, sharex=True)
    dp = block_medians(base["AFDP"], base["hour"], 250, 10)
    axes[0].plot(dp.index / 1000, dp.values, color="#7a8794", marker=".", lw=1)
    for event in result["filter"]["changes"]:
        axes[0].axvline(event["hour"] / 1000, color="#c2410c", lw=1, ls="--")
    axes[0].set_ylabel("Filter ΔP (mbar)")
    axes[0].set_title("Base-load filter pressure drop (dashed: detected changes)")
    resid = base["TAT"] - predict_base(base, tables, plain)["TAT"]
    rb = block_medians(resid, base["hour"], 250, 10)
    axes[1].plot(rb.index / 1000, rb.values, color="#1d4ed8", marker=".", lw=1)
    for event in result["exhaust_temperature_shifts_k"]:
        axes[1].axvline(event["hour"] / 1000, color="#c2410c", lw=1, ls="--")
    axes[1].axhline(0, color="#999", lw=0.8)
    axes[1].set_ylabel("Exhaust T, measured − twin (K)")
    axes[1].set_xlabel("Running hours in the data set (thousands)")
    for ax in axes:
        ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    files.append(out / "filter-and-exhaust-timeline.png")
    fig.savefig(files[-1])
    plt.close(fig)
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data", type=Path, help="folder with the UCI 551 gt_20XX.csv files")
    parser.add_argument("--out", type=Path, default=None, help="write summary.json and charts here")
    parser.add_argument(
        "--tables", type=Path, default=None, help="cache for the model grids (.npz)"
    )
    args = parser.parse_args(argv)

    warnings.filterwarnings("ignore", category=FutureWarning)
    data = load_uci551(args.data)
    if args.tables and args.tables.exists():
        tables = ModelTables.load(args.tables)
    else:
        tables = solve_tables()
        if args.tables:
            tables.save(args.tables)
    result = run(data, tables)
    text = json.dumps(result, indent=2, default=float)
    print(text)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "summary.json").write_text(text + "\n", encoding="utf-8")
        plots(data, tables, result, args.out)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
