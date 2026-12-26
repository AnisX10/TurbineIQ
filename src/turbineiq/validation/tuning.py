"""Choose the frozen settings of the research protocol from the tuning runs.

    python -m turbineiq.validation.tuning runs.jsonl [more.jsonl ...] --out tuning.json

Reads gate 5 runs on the tuning seeds (1001 to 1010) and writes, per load pattern:

* ``calendar_tuned``: for constraint sets C0 (no crews) and C1 (``day_crew``), the
  candidate interval with the highest mean net margin (a tie goes to the shorter
  interval). C2 uses the C1 interval (docs/project/RESEARCH_ROADMAP.md);
* ``planner_horizon_h``: under C1, the planner look-ahead whose twin runs have the
  highest mean net margin (a tie goes to the default, 96 h, then the shorter). Only
  written if such runs are given: the protocol fixes it at 96 h.

Only plants that ran every candidate are compared, so each choice is paired.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from .gate5 import CALENDAR_POLICIES, PolicyResult, _interval_days

DEFAULT_HORIZON_H = 96.0
SCORING = "rolling_year"  # what the protocol's test run is scored on


def _paired_best(groups: dict, key_order) -> dict:
    """``groups``: candidate -> {seed: margin}. Best mean over seeds every candidate has."""

    seeds = set.intersection(*(set(v) for v in groups.values())) if groups else set()
    if not seeds:
        return {}
    means = {c: statistics.fmean(groups[c][s] for s in seeds) for c in groups}
    best = max(groups, key=lambda c: (means[c], *key_order(c)))
    return {"best": best, "seeds": len(seeds), "means_usd": {str(c): round(m, 0) for c, m in means.items()}}


def choose(results: list[PolicyResult]) -> dict:
    calendars: dict = defaultdict(lambda: defaultdict(dict))
    horizons: dict = defaultdict(lambda: defaultdict(dict))
    for r in results:
        crews = r.crews or "none"
        if r.policy in CALENDAR_POLICIES and r.grid is None:
            calendars[r.environment, crews][r.policy][r.seed] = r.score_usd
        elif r.policy == "twin" and r.planner and crews == "day_crew" and r.grid is None:
            horizon = r.planner_horizon_h or DEFAULT_HORIZON_H
            horizons[r.environment][horizon][r.seed] = r.score_usd
    out: dict = {}
    for (environment, crews), groups in sorted(calendars.items()):
        choice = _paired_best(groups, lambda c: (-_interval_days(c),))
        if choice:
            constraint = {"none": "C0", "day_crew": "C1"}.get(crews, crews)
            out.setdefault(environment, {}).setdefault("calendar_tuned", {})[constraint] = choice
    for environment, groups in sorted(horizons.items()):
        choice = _paired_best(groups, lambda h: (h == DEFAULT_HORIZON_H, -h))
        if choice:
            out.setdefault(environment, {})["planner_horizon_h"] = choice
    for rows in out.values():
        c1 = rows.get("calendar_tuned", {}).get("C1")
        if c1:
            rows["calendar_tuned"]["C2"] = {"best": c1["best"], "note": "C2 uses the C1 interval"}
    return out


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    results = [
        PolicyResult(**json.loads(line))
        for path in args.runs
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    kinds = {(r.days, r.rolling_year_usd is not None) for r in results}
    if len(kinds) != 1:
        raise SystemExit(f"runs of different lengths or scores cannot be ranked together: {sorted(kinds)}")
    chosen = choose(results)
    scored = {**chosen, "scoring": SCORING if next(iter(kinds))[1] else "whole_run"}
    args.out.write_text(json.dumps(scored, indent=1), encoding="utf-8")
    for environment, rows in chosen.items():
        for constraint, choice in rows.get("calendar_tuned", {}).items():
            print(f"{environment} {constraint}: calendar_tuned = {choice['best']}")
        if "planner_horizon_h" in rows:
            print(f"{environment} C1: planner look-ahead = {rows['planner_horizon_h']['best']:g} h")


if __name__ == "__main__":
    main()
