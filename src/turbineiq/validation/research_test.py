"""The test half of the research protocol: job plan and decision report.

    python -m turbineiq.validation.research_test plan tuning.json
    python -m turbineiq.validation.research_test report parts/ --tuning tuning.json --out results/

``plan`` turns the frozen tuning choices (``validation.tuning``) into gate 5 jobs on the
test seeds 2001-2030 (docs/project/RESEARCH_ROADMAP.md, sections 3, 6 and 7) and prints
them as a GitHub Actions matrix:

* C0 (no limits): twin and all six calendar intervals, so the hindsight calendar can be
  taken; 30 seeds per load pattern.
* C1 (``day_crew``) and C2 (``day_crew`` plus ``tight_grid``): twin with the frozen planner
  look-ahead, ``calendar_30d`` and ``calendar_tuned`` (the C1 interval); 30 seeds.
* Sensitivity, reported apart: four stress cases (C0), the Hassi R'Mel site (C0) and the
  night crew (``day_and_night_crew`` in place of ``day_crew``), seeds 2001-2010.

Each job's runs land in a folder named ``<group>__<pattern>__<part>``. ``report`` joins
them by group, summarises each with gate 5's ``summarise`` and applies the decision rule
stated in advance (section 5) to C0 (RQ2) and to C1 and C2 (RQ3).
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from dataclasses import asdict, replace
from pathlib import Path

from .gate5 import CALENDAR_POLICIES, ENVIRONMENTS, PolicyResult, paired_intervals, summarise
from .tuning import DEFAULT_HORIZON_H, SCORING

TEST_FIRST_SEED = 2001
TEST_SEEDS = 30
SENSITIVITY_SEEDS = 10
CHUNK = 5  # seeds per job, to stay well inside a 6 h runner limit
# Two simulated years, scored on the mean of every 365-day window (section 4).
DAYS = 730
STRESS_CASES = ("export_gas", "fast_fouling", "slow_fouling", "poor_wash")
DECISION_GROUPS = {"C0": "RQ2", "C1": "RQ3", "C2": "RQ3"}


def _job(group: str, pattern: str, part: str, policies, first_seed: int, seeds: int, **flags) -> dict:
    return {
        "name": f"{group}__{pattern}__{part}",
        "group": group,
        "environment": pattern,
        "first_seed": first_seed,
        "seeds": seeds,
        "policies": " ".join(dict.fromkeys(policies)),  # keep order, drop repeats
        "crews": flags.get("crews", ""),
        "grid": flags.get("grid", ""),
        "stress": flags.get("stress", ""),
        "climate": flags.get("climate", ""),
        "horizon_h": "" if flags.get("horizon_h") is None else f"{flags['horizon_h']:g}",
    }


def plan(tuning: dict) -> list[dict]:
    if tuning.get("scoring") != SCORING:
        raise ValueError(f"the tuning choices were not made with the {SCORING} score; rerun the tuning")
    jobs: list[dict] = []
    for pattern in ENVIRONMENTS:
        chosen = tuning[pattern]
        tuned_c0 = chosen["calendar_tuned"]["C0"]["best"]
        tuned_c1 = chosen["calendar_tuned"]["C1"]["best"]
        horizon = float(chosen.get("planner_horizon_h", {}).get("best", DEFAULT_HORIZON_H))
        for chunk, first in enumerate(range(TEST_FIRST_SEED, TEST_FIRST_SEED + TEST_SEEDS, CHUNK)):
            # C0: the twin and the six calendars in separate jobs.
            jobs.append(_job("C0", pattern, f"twin{chunk}", ["twin"], first, CHUNK))
            jobs.append(_job("C0", pattern, f"cal{chunk}", CALENDAR_POLICIES, first, CHUNK))
            for group, grid in (("C1", ""), ("C2", "tight_grid")):
                for part, policies in (("twin", ["twin"]), ("cal", ["calendar_30d", tuned_c1])):
                    jobs.append(
                        _job(
                            group,
                            pattern,
                            f"{part}{chunk}",
                            policies,
                            first,
                            CHUNK,
                            crews="day_crew",
                            grid=grid,
                            horizon_h=horizon,
                        )
                    )
        sensitivity = ["twin", "calendar_30d", tuned_c0]
        for part, first in enumerate(range(TEST_FIRST_SEED, TEST_FIRST_SEED + SENSITIVITY_SEEDS, CHUNK)):
            for stress in STRESS_CASES:
                jobs.append(_job(f"stress-{stress}", pattern, str(part), sensitivity, first, CHUNK, stress=stress))
            jobs.append(
                _job("site-hassi_rmel", pattern, str(part), sensitivity, first, CHUNK, climate="hassi_rmel")
            )
            jobs.append(
                _job(
                    "night_crew", pattern, str(part), ["twin", "calendar_30d", tuned_c1], first, CHUNK,
                    crews="day_and_night_crew", horizon_h=horizon,
                )
            )
    return jobs


def expected_runs(jobs: list[dict]) -> int:
    return sum(job["seeds"] * len(job["policies"].split()) for job in jobs)


def expected_seeds(group: str) -> list[int]:
    count = TEST_SEEDS if group in DECISION_GROUPS else SENSITIVITY_SEEDS
    return list(range(TEST_FIRST_SEED, TEST_FIRST_SEED + count))


def _by_plant(runs: list[PolicyResult]) -> dict[tuple[str, str, int], PolicyResult]:
    return {(r.policy, r.environment, r.seed): r for r in runs}


def _gains(runs: list[PolicyResult], pattern: str, reference: str) -> dict[int, float]:
    """Twin minus ``reference`` for every plant that ran both."""

    by = _by_plant(runs)
    return {
        seed: r.score_usd - by[reference, pattern, seed].score_usd
        for (policy, environment, seed), r in by.items()
        if policy == "twin" and environment == pattern and (reference, pattern, seed) in by
    }


def decide(runs: list[PolicyResult], tuned: dict[str, str], seeds: list[int]) -> dict:
    """Section 5's rule on twin minus calendar_tuned, per load pattern.

    Supported: the lower end of the 95 % interval is above zero in at least two of the three
    patterns and the mean gain is positive in all three. A pattern only counts as above
    zero if the t and the bootstrap interval agree. Refuted: the upper end of the 95 % t
    interval is below zero in at least two. Otherwise inconclusive. No verdict is given
    ("incomplete") unless every pattern has every plant.
    """

    rows = {}
    complete = True
    for pattern in ENVIRONMENTS:
        gains = _gains(runs, pattern, tuned[pattern])
        complete = complete and sorted(gains) == sorted(seeds)
        intervals = paired_intervals(list(gains.values()))
        rows[pattern] = {
            "reference": tuned[pattern],
            "mean_gain_usd": round(statistics.fmean(gains.values()), 0) if gains else None,
            "ci95_usd": intervals["mean_gain_ci95_usd"],
            "boot95_usd": intervals["mean_gain_boot95_usd"],
            "seeds": len(gains),
            "missing_seeds": sorted(set(seeds) - set(gains)),
        }
    if not complete:
        return {"verdict": "incomplete", "patterns": rows}
    above = sum(r["ci95_usd"][0] > 0 and r["boot95_usd"][0] > 0 for r in rows.values())
    below = sum(r["ci95_usd"][1] < 0 for r in rows.values())
    if above >= 2 and all(r["mean_gain_usd"] > 0 for r in rows.values()):
        verdict = "supported"
    elif below >= 2:
        verdict = "refuted"
    else:
        verdict = "inconclusive"
    return {"verdict": verdict, "patterns": rows}


def constraint_costs(by_group: dict, tuned_c0: dict[str, str], tuned_c1: dict[str, str]) -> dict:
    """Gain under C0 minus gain under C1 or C2, plant by plant (reported, no pass mark)."""

    out: dict = {}
    for group in ("C1", "C2"):
        for pattern in ENVIRONMENTS:
            free = _gains(by_group.get("C0", []), pattern, tuned_c0[pattern])
            held = _gains(by_group.get(group, []), pattern, tuned_c1[pattern])
            costs = [free[s] - held[s] for s in sorted(set(free) & set(held))]
            if costs:
                out.setdefault(group, {})[pattern] = {
                    "mean_cost_usd": round(statistics.fmean(costs), 0),
                    "ci95_usd": paired_intervals(costs)["mean_gain_ci95_usd"],
                    "seeds": len(costs),
                }
    return out


def hindsight_share(runs: list[PolicyResult]) -> dict:
    """Mean twin gain over calendar_30d as a share of the hindsight calendar's (C0 only)."""

    by = _by_plant(runs)
    out = {}
    for pattern in ENVIRONMENTS:
        twin, best = [], []
        for seed in sorted({r.seed for r in runs}):
            if ("twin", pattern, seed) not in by or any((c, pattern, seed) not in by for c in CALENDAR_POLICIES):
                continue
            base = by["calendar_30d", pattern, seed].score_usd
            twin.append(by["twin", pattern, seed].score_usd - base)
            best.append(max(by[c, pattern, seed].score_usd for c in CALENDAR_POLICIES) - base)
        if twin:
            top = statistics.fmean(best)
            out[pattern] = {
                "twin_gain_usd": round(statistics.fmean(twin), 0),
                "hindsight_gain_usd": round(top, 0),
                "share": round(statistics.fmean(twin) / top, 3) if top > 0 else None,
                "seeds": len(twin),
            }
    return out


def waiting(runs: list[PolicyResult]) -> dict:
    """Refusals and waits per run, by pattern and policy."""

    groups: dict = defaultdict(list)
    for r in runs:
        groups[r.environment, r.policy].append(r)
    out: dict = {}
    for (pattern, policy), rs in sorted(groups.items()):
        out.setdefault(pattern, {})[policy] = {
            "washes": round(statistics.fmean(r.washes for r in rs), 2),
            "crew_refusals": round(statistics.fmean(r.crew_refusals for r in rs), 2),
            "grid_refusals": round(statistics.fmean(r.grid_refusals for r in rs), 2),
            "mean_wash_wait_h": round(statistics.fmean(r.mean_wash_wait_h for r in rs), 1),
            "max_wash_wait_h": max(r.max_wash_wait_h for r in rs),
        }
    return out


def report(parts: Path, out: Path, tuning: dict) -> dict:
    by_group: dict[str, list[PolicyResult]] = defaultdict(list)
    for runs in sorted(parts.glob("*/runs.jsonl")):
        group = runs.parent.name.split("__")[0]
        for line in runs.read_text(encoding="utf-8").splitlines():
            if line.strip():
                by_group[group].append(PolicyResult(**json.loads(line)))
    for group, runs in by_group.items():
        if any(r.days != DAYS or None in (r.rolling_year_usd, r.first_year_usd) for r in runs):
            raise ValueError(f"{group}: runs scored another way than the protocol's two years")
        if len(_by_plant(runs)) != len(runs):
            raise ValueError(f"{group}: the same run appears twice")
    tuned_c0 = {p: tuning[p]["calendar_tuned"]["C0"]["best"] for p in ENVIRONMENTS}
    tuned_c1 = {p: tuning[p]["calendar_tuned"]["C1"]["best"] for p in ENVIRONMENTS}
    out.mkdir(parents=True, exist_ok=True)
    results: dict = {}
    for group, runs in sorted(by_group.items()):
        folder = out / group
        folder.mkdir(exist_ok=True)
        (folder / "runs.jsonl").write_text(
            "".join(json.dumps(asdict(r)) + "\n" for r in runs), encoding="utf-8"
        )
        summary = summarise(runs)
        (folder / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
        reference = tuned_c1 if group in ("C1", "C2", "night_crew") else tuned_c0
        results[group] = {
            "question": DECISION_GROUPS.get(group, "sensitivity (reported, not decided on)"),
            "runs": len(runs),
            "decision": decide(runs, reference, expected_seeds(group)),
            # Reported beside the decision, never in place of it (section 8, change 1).
            "one_year_score": decide(
                [replace(r, rolling_year_usd=r.first_year_usd) for r in runs], reference, expected_seeds(group)
            ),
            "waiting": waiting(runs),
        }
    if "C0" in results:
        results["C0"]["hindsight_share"] = hindsight_share(by_group["C0"])
    costs = constraint_costs(by_group, tuned_c0, tuned_c1)
    for group, rows in costs.items():
        results[group]["constraint_cost"] = rows
    (out / "decisions.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return results


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("tuning", type=Path)
    p.add_argument("--scoring", action="store_true", help="print gate 5's length and scoring options")
    p.add_argument("--count", action="store_true", help="print the expected number of runs")
    r = sub.add_parser("report")
    r.add_argument("parts", type=Path)
    r.add_argument("--tuning", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "plan" and args.scoring:
        print(f"--days {DAYS} --rolling-year")
        return
    tuning = json.loads(args.tuning.read_text(encoding="utf-8"))
    if args.command == "plan":
        jobs = plan(tuning)
        print(expected_runs(jobs) if args.count else json.dumps({"include": jobs}))
        return
    for group, entry in report(args.parts, args.out, tuning).items():
        print(
            f"{group} ({entry['question']}): {entry['decision']['verdict']}, {entry['runs']} runs "
            f"(one-year score, reported only: {entry['one_year_score']['verdict']})"
        )


if __name__ == "__main__":
    main()
