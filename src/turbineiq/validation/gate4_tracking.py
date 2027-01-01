"""Present estimator against the one that tracks the fouling rate, on 30 unused plants.

    python -m turbineiq.validation.gate4_tracking run --out DIR [--workers 4] [--seeds 7001 ...] [--drift]
    python -m turbineiq.validation.gate4_tracking report --out DIR

Rules, fixed before the run: ``docs/validation/estimator-v2/PROTOCOL.md``. Finished runs are kept,
so an interrupted run continues where it stopped.
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

import numpy as np
from scipy.stats import t as student

from turbineiq.twin.estimator import EstimatorConfig, tracking_config

from .gate4 import ERROR_BAND_PTS, run_scenario
from .gate4_plants import run_plant

SEEDS = tuple(range(7001, 7031))
NEEDED_INSIDE = 24
ESTIMATORS = {"present": EstimatorConfig, "tracking": tracking_config}
DRIFT = "drift"  # gate 4's exhaust sensor drift, seed 41; not part of the decision


def one(seed: int | str, estimator: str) -> dict:
    config = ESTIMATORS[estimator]()
    if seed == DRIFT:
        row = {"seed": seed, "result": asdict(run_scenario("ttxm_drift", estimator_config=config))}
    else:
        row = run_plant(seed, "mismatch", estimator_config=config)
    return {**row, "estimator": estimator}


def inside(row: dict) -> bool:
    errors = row.get("result", {}).get("max_abs_error_pts")
    return errors is not None and all(errors[n] <= ERROR_BAND_PTS[n] for n in ERROR_BAND_PTS)


def _paired(change: list[float]) -> dict:
    d = np.array(change)
    half = float(student.ppf(0.975, len(d) - 1) * d.std(ddof=1) / len(d) ** 0.5)
    return {"mean": float(d.mean()), "low": float(d.mean() - half), "high": float(d.mean() + half)}


def report(rows: list[dict], seeds: tuple[int, ...] = SEEDS) -> dict:
    """Apply the protocol. No verdict unless every plant was run with both estimators."""

    by = {(r["seed"], r["estimator"]): r for r in rows}
    missing = [f"{s}-{e}" for s in seeds for e in ESTIMATORS if (s, e) not in by]
    if missing:
        return {"verdict": None, "missing": missing}
    out: dict = {"plants": len(seeds)}
    for e in ESTIMATORS:
        group = [by[s, e] for s in seeds]
        done = [r["result"] for r in group if "result" in r]
        out[e] = {
            "inside_band": sum(map(inside, group)),
            "false_alarms": sum(r["false_alarm"] for r in done),
            "crashed": len(group) - len(done),
            "mean_largest_error_pts": {
                n: float(np.mean([r["max_abs_error_pts"][n] for r in done])) for n in ERROR_BAND_PTS
            },
            "worst_error_pts": max(max(r["max_abs_error_pts"].values()) for r in done),
            "mean_final_flow_error_pts": float(
                np.mean([r["final_error_pts"]["compressor_flow_delta"] for r in done])
            ),
        }
        if (DRIFT, e) in by:
            out[e]["drift_flagged_at_k"] = by[DRIFT, e]["result"]["alarm_drift_k"]
    both = [s for s in seeds if all("result" in by[s, e] for e in ESTIMATORS)]
    out["change_in_largest_error_pts"] = {
        n: _paired(
            [
                by[s, "tracking"]["result"]["max_abs_error_pts"][n]
                - by[s, "present"]["result"]["max_abs_error_pts"][n]
                for s in both
            ]
        )
        for n in ERROR_BAND_PTS
    }
    out["verdict"] = (
        "pass"
        if out["tracking"]["inside_band"] >= NEEDED_INSIDE
        and out["tracking"]["false_alarms"] <= out["present"]["false_alarms"]
        else "fail"
    )
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("run", "report"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seeds", type=int, nargs="+", choices=SEEDS, default=SEEDS)
    parser.add_argument("--drift", action="store_true", help="also run the exhaust sensor drift")
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    if args.action == "run":
        todo = [(s, e) for s in (*args.seeds, *([DRIFT] if args.drift else [])) for e in ESTIMATORS]
        todo = [(s, e) for s, e in todo if not (args.out / f"{s}-{e}.json").exists()]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for job in as_completed([pool.submit(one, s, e) for s, e in todo]):
                row = job.result()
                name = f"{row['seed']}-{row['estimator']}.json"
                (args.out / name).write_text(json.dumps(row, indent=1) + "\n")
                print(name, row.get("error") or "done", flush=True)
    rows = [json.loads(p.read_text()) for p in sorted(args.out.glob("*-*.json"))]
    result = report(rows)
    (args.out / "summary.json").write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
