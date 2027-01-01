"""Hybrid prediction on the real turbine (UCI 551): errors and coverage 7 and 30 days ahead.

    python -m turbineiq.validation.hybrid_check data/external/uci551 --out docs/validation/hybrid --tables FILE.npz

Everything is fitted on the base-load hours of 2011 and scored on 2012 to 2015. Those years were
looked at many times before this was written, so this is an exploratory check, not a fresh test.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from turbineiq.twin.hybrid import Forecaster

from .real_data import (
    TRAIN_FILE,
    ModelTables,
    fit_cooler,
    mae,
    mape,
    predict_base,
    prepare,
    regression,
    solve_tables,
)
from .uci551 import load_uci551

WEATHER = ["AT", "AP", "AH"]
METRICS = {"TEY": mape, "CDP": mape, "TAT": mae}  # %, %, K
HORIZONS_H = (168, 720)


def run(data, tables: ModelTables) -> dict:
    frame = prepare(data)
    base = frame[frame["base_load"]]
    first = (base["source_file"] == TRAIN_FILE).to_numpy()
    train, later = base[first], ~first
    twin = predict_base(base, tables, fit_cooler(train, tables))
    hours, weather = base["hour"].to_numpy(), base[WEATHER].to_numpy()
    out: dict = {"train_rows": int(first.sum()), "test_rows": int(later.sum()), "units": "%, %, K"}
    for tag, metric in METRICS.items():
        y = base[tag].to_numpy()
        references = {
            "twin": twin[tag].to_numpy(),
            "regression": regression(train, tag, WEATHER)(base),
        }
        rows = {name: {"error": metric(y[later], p[later])} for name, p in references.items()}
        for horizon in HORIZONS_H:
            for name, physics in (("hybrid", references["twin"]), ("regression", references["regression"])):
                model = Forecaster(horizon).fit(hours[first], weather[first], y[first], physics[first])
                prediction = model.predict(hours, weather, y, physics)
                half = model.recalibrate(hours, y - prediction)
                miss = np.abs(y - prediction)
                rows[f"{name}_{horizon // 24}d"] = {
                    "error": metric(y[later], prediction[later]),
                    "coverage_first_year_range": float(np.mean(miss[later] <= model.half_width)),
                    "coverage": float(np.mean(miss[later] <= half[later])),
                    "mean_half_width": float(half[later].mean()),
                    "coverage_by_year": {
                        str(year): float(np.mean((miss <= half)[(base["year"] == year).to_numpy()]))
                        for year in sorted(base["year"].unique())[1:]
                    },
                }
        out[tag] = rows
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tables", type=Path)
    args = parser.parse_args(argv)
    if args.tables is not None and args.tables.exists():
        tables = ModelTables.load(args.tables)
    else:
        tables = solve_tables()
        if args.tables is not None:
            tables.save(args.tables)
    result = run(load_uci551(args.data), tables)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "summary.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
