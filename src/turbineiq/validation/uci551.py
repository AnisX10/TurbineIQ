"""Gate 2: compare the model's ambient-temperature trends with real data.

Data: UCI Machine Learning Repository dataset 551, "Gas Turbine CO and NOx
Emission Data Set" (CC BY 4.0, https://archive.ics.uci.edu/dataset/551).
Hourly sensor averages from a gas turbine in Turkey, 2011-2015. It is a
different and larger machine than the 6B.03, so only *normalized* trends are
compared, never absolute values.

The files are not stored in this repository. Download the zip from UCI and
extract the ``gt_20XX.csv`` files to ``data/external/uci551/`` (ignored by Git),
then run::

    python -m turbineiq.validation.uci551 data/external/uci551
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

COLUMNS = ("AT", "AP", "AH", "AFDP", "GTEP", "TIT", "TAT", "TEY", "CDP", "CO", "NOX")
DEFAULT_BINS = (-7.0, 0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 40.0)
REFERENCE_AMBIENT_C = 15.0


def load_uci551(source: str | Path) -> pd.DataFrame:
    """Load one CSV or every ``*.csv`` in a folder. Accepts files with or without a header."""

    path = Path(source)
    files = sorted(path.glob("*.csv")) if path.is_dir() else [path]
    if not files:
        raise FileNotFoundError(f"no CSV files found at {path}")
    frames = []
    for file in files:
        first = file.read_text(encoding="utf-8", errors="replace").splitlines()[0]
        has_header = first.strip().upper().startswith("AT")
        frame = pd.read_csv(file, header=0 if has_header else None)
        if not has_header:
            frame.columns = list(COLUMNS)
        frame.columns = [str(c).strip().upper() for c in frame.columns]
        missing = set(COLUMNS) - set(frame.columns)
        if missing:
            raise ValueError(f"{file.name} is missing columns: {sorted(missing)}")
        frame["source_file"] = file.name
        frames.append(frame[[*COLUMNS, "source_file"]])
    return pd.concat(frames, ignore_index=True)


def base_load_subset(data: pd.DataFrame, tit_min_c: float = 1098.0) -> pd.DataFrame:
    """Rows near base load: the dataset's TIT column sits at about 1100 C when firing is capped."""

    subset = data[data["TIT"] >= tit_min_c]
    if len(subset) < 20:
        raise ValueError("too few base-load rows to estimate a trend")
    return subset


def binned_trend(data: pd.DataFrame, bins: tuple[float, ...] = DEFAULT_BINS) -> pd.DataFrame:
    """Mean output, exhaust temperature and discharge pressure per ambient bin."""

    frame = data.assign(bin=pd.cut(data["AT"], list(bins)))
    grouped = frame.groupby("bin", observed=True)
    table = grouped[["AT", "TEY", "TAT", "CDP"]].mean()
    table["rows"] = grouped.size()
    return table.reset_index(drop=True)


@dataclass(frozen=True)
class Trend:
    """Normalized trends: output and CDP in %/K, exhaust temperature in K/K."""

    cold_power_pct_per_k: float
    warm_power_pct_per_k: float
    overall_power_pct_per_k: float
    exhaust_temperature_k_per_k: float
    pressure_pct_per_k: float


def trend_from_points(
    ambient_c, power, exhaust_c, pressure, split_c: float = REFERENCE_AMBIENT_C
) -> Trend:
    t = np.asarray(ambient_c, dtype=float)
    p = np.asarray(power, dtype=float)
    x = np.asarray(exhaust_c, dtype=float)
    c = np.asarray(pressure, dtype=float)
    p_ref = float(np.interp(split_c, t, p))
    c_ref = float(np.interp(split_c, t, c))

    def slope(mask, values) -> float:
        return float(np.polyfit(t[mask], values[mask], 1)[0])

    cold = t <= split_c + 1e-9
    warm = t >= split_c - 1e-9
    every = np.ones_like(t, dtype=bool)
    return Trend(
        cold_power_pct_per_k=slope(cold, p) / p_ref * 100,
        warm_power_pct_per_k=slope(warm, p) / p_ref * 100,
        overall_power_pct_per_k=slope(every, p) / p_ref * 100,
        exhaust_temperature_k_per_k=slope(every, x),
        pressure_pct_per_k=slope(every, c) / c_ref * 100,
    )


def data_trend(data: pd.DataFrame) -> Trend:
    table = binned_trend(base_load_subset(data))
    return trend_from_points(table["AT"], table["TEY"], table["TAT"], table["CDP"])


def model_trend(ambient_points_c, offdesign=None) -> tuple[Trend, pd.DataFrame]:
    """Base-load model trend at the given ambient temperatures."""

    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    model = offdesign or Ge6b03OffDesign()
    rows = []
    for ambient in ambient_points_c:
        state = model.base_load(float(ambient))
        rows.append(
            {
                "AT": float(ambient),
                "power_mw": state.point.net_output_mw,
                "exhaust_c": state.point.exhaust_temperature_c,
                "cdp_bar": state.point.compressor_discharge_pressure_bar,
            }
        )
    table = pd.DataFrame(rows)
    trend = trend_from_points(table["AT"], table["power_mw"], table["exhaust_c"], table["cdp_bar"])
    return trend, table


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    data = load_uci551(argv[1])
    table = binned_trend(base_load_subset(data))
    observed = trend_from_points(table["AT"], table["TEY"], table["TAT"], table["CDP"])
    modelled, _ = model_trend(table["AT"].round(1).tolist())
    print(f"Rows: {len(data)}; base-load rows: {int(table['rows'].sum())}")
    print(table.round(2).to_string(index=False))
    print(f"{'trend':34s}{'data':>10s}{'model':>10s}")
    for field in Trend.__dataclass_fields__:
        print(f"{field:34s}{getattr(observed, field):10.3f}{getattr(modelled, field):10.3f}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main(sys.argv))
