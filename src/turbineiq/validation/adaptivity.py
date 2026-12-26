"""The adaptivity protocol (docs/project/ADAPTIVITY_PROTOCOL.md): choosing calendars and reading results.

    python -m turbineiq.validation.adaptivity devcheck runs.jsonl [more.jsonl ...] --out devcheck.json

``devcheck`` compares the whole-cycle wash rule with the rule of the first test run, on
development plants, and applies the go/no-go rule that the protocol fixed before the runs.
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from turbineiq.twin.advisor import Economics

from .gate5 import DRAWN, ENVIRONMENTS, PolicyResult, paired_intervals, reprice

CANDIDATE_DAYS = (20, 30, 40, 50, 60, 75, 90, 120)
DEV_SEEDS = tuple(range(401, 411))
CONDITIONS = ("nominal", DRAWN)


def updated_calendar(tuning: list[PolicyResult], environment: str, economics: Economics) -> str:
    """Baseline B: the calendar that would have been tuned, had these prices been known.

    ``tuning`` holds the calendar runs of the nominal tuning plants. They are repriced, not
    rerun, and the best mean wins (a tie goes to the shorter interval). The fouling behind the
    choice stays the nominal one: an operator without a twin does not know the plant's own.
    """

    groups: dict[int, dict[int, float]] = {days: {} for days in CANDIDATE_DAYS}
    for run in tuning:
        if run.environment == environment and run.policy != "twin":
            days = int(run.policy.split("_")[1].rstrip("d"))
            if days in groups:
                groups[days][run.seed] = reprice(run, economics)
    seeds = {frozenset(g) for g in groups.values()}
    if len(seeds) != 1 or not next(iter(seeds)):
        raise ValueError(f"{environment}: every candidate interval must have run on the same tuning plants")
    best = max(CANDIDATE_DAYS, key=lambda d: (statistics.fmean(groups[d].values()), -d))
    return f"calendar_{best}d"


def sign(gains: list[float]) -> str:
    """One load pattern: "above" or "below" zero only if the t and bootstrap intervals agree."""

    rows = paired_intervals(gains)
    intervals = rows["mean_gain_ci95_usd"], rows["mean_gain_boot95_usd"]
    if all(low > 0 for low, _ in intervals):
        return "above"
    if all(high < 0 for _, high in intervals):
        return "below"
    return "unclear"


def devcheck(results: list[PolicyResult]) -> dict:
    """New minus old wash rule. Go: a positive mean over the load patterns under both sets of
    conditions, and no single case below zero."""

    scores: dict = {}
    for r in results:
        if r.policy == "twin" and r.seed in DEV_SEEDS and r.stress in (None, DRAWN):
            if r.whole_cycle != r.planner:
                raise ValueError("the new rule runs with the planner, the old one without it")
            scores[r.stress or "nominal", r.environment, r.whole_cycle, r.seed] = r.score_usd
    cases, go = {}, True
    for condition in CONDITIONS:
        means = []
        for environment in ENVIRONMENTS:
            key = condition, environment
            missing = [(rule, s) for rule in (True, False) for s in DEV_SEEDS if (*key, rule, s) not in scores]
            if missing:
                raise ValueError(f"{condition} {environment}: missing runs {missing}")
            gains = [scores[(*key, True, s)] - scores[(*key, False, s)] for s in DEV_SEEDS]
            means.append(statistics.fmean(gains))
            cases[f"{condition} {environment}"] = {
                "mean_gain_usd": round(means[-1], 0),
                **paired_intervals(gains),
                "against_zero": sign(gains),
                "seeds_won": sum(g > 0 for g in gains),
                "gains_usd": gains,
            }
            go = go and sign(gains) != "below"
        cases[f"{condition} mean of the load patterns"] = {"mean_gain_usd": round(statistics.fmean(means), 0)}
        go = go and statistics.fmean(means) > 0
    return {"go": go, "cases": cases}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("devcheck",))
    parser.add_argument("runs", type=Path, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    results = [
        PolicyResult(**json.loads(line))
        for path in args.runs
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    decision = devcheck(results)
    args.out.write_text(json.dumps(decision, indent=1), encoding="utf-8")
    for name, row in decision["cases"].items():
        interval = row.get("mean_gain_ci95_usd")
        spread = f", 95 % {interval}" if interval else ""
        print(f"{name}: new rule minus old {row['mean_gain_usd']:+,.0f} USD a year{spread}")
    print("GO: use the whole-cycle rule" if decision["go"] else "NO GO: keep the rule of the first test run")


if __name__ == "__main__":
    main()
