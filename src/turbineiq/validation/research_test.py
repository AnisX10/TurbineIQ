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
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

from .gate5 import CALENDAR_POLICIES, ENVIRONMENTS, PolicyResult, summarise

TEST_FIRST_SEED = 2001
TEST_SEEDS = 30
SENSITIVITY_SEEDS = 10
CHUNK = 10  # seeds per job, to stay well inside a 6 h runner limit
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
    jobs: list[dict] = []
    for pattern in ENVIRONMENTS:
        chosen = tuning[pattern]
        tuned_c0 = chosen["calendar_tuned"]["C0"]["best"]
        tuned_c1 = chosen["calendar_tuned"]["C1"]["best"]
        horizon = float(chosen["planner_horizon_h"]["best"])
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
        for stress in STRESS_CASES:
            jobs.append(
                _job(
                    f"stress-{stress}", pattern, "0", sensitivity, TEST_FIRST_SEED, SENSITIVITY_SEEDS,
                    stress=stress,
                )
            )
        jobs.append(
            _job(
                "site-hassi_rmel", pattern, "0", sensitivity, TEST_FIRST_SEED, SENSITIVITY_SEEDS,
                climate="hassi_rmel",
            )
        )
        jobs.append(
            _job(
                "night_crew", pattern, "0", ["twin", "calendar_30d", tuned_c1], TEST_FIRST_SEED,
                SENSITIVITY_SEEDS, crews="day_and_night_crew", horizon_h=horizon,
            )
        )
    return jobs


def expected_runs(jobs: list[dict]) -> int:
    return sum(job["seeds"] * len(job["policies"].split()) for job in jobs)


def decide(summary: dict, tuned: dict[str, str]) -> dict:
    """Section 5's rule on twin minus calendar_tuned, per load pattern.

    Supported: the 95 % lower bound is above zero in at least two of the three patterns
    and the mean gain is positive in all three. Refuted: the 95 % upper bound is below
    zero in at least two. Otherwise inconclusive (or incomplete, if a pattern is missing).
    """

    rows = {}
    for pattern in ENVIRONMENTS:
        row = summary.get(pattern, {}).get(tuned.get(pattern, ""), {})
        rows[pattern] = {
            "reference": tuned.get(pattern),
            "mean_gain_usd": row.get("mean_gain_usd"),
            "ci95_usd": row.get("mean_gain_ci95_usd"),
            "seeds": row.get("seeds", 0),
        }
    if any(r["ci95_usd"] is None for r in rows.values()):
        verdict = "incomplete"
    else:
        above = sum(r["ci95_usd"][0] > 0 for r in rows.values())
        below = sum(r["ci95_usd"][1] < 0 for r in rows.values())
        positive = all(r["mean_gain_usd"] > 0 for r in rows.values())
        if above >= 2 and positive:
            verdict = "supported"
        elif below >= 2:
            verdict = "refuted"
        else:
            verdict = "inconclusive"
    return {"verdict": verdict, "patterns": rows}


def report(parts: Path, out: Path, tuning: dict) -> dict:
    by_group: dict[str, list[PolicyResult]] = defaultdict(list)
    for runs in sorted(parts.glob("*/runs.jsonl")):
        group = runs.parent.name.split("__")[0]
        for line in runs.read_text(encoding="utf-8").splitlines():
            if line.strip():
                by_group[group].append(PolicyResult(**json.loads(line)))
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
            "decision": decide(summary, reference),
        }
    (out / "decisions.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    return results


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan")
    p.add_argument("tuning", type=Path)
    p.add_argument("--count", action="store_true", help="print the expected number of runs")
    r = sub.add_parser("report")
    r.add_argument("parts", type=Path)
    r.add_argument("--tuning", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    tuning = json.loads(args.tuning.read_text(encoding="utf-8"))
    if args.command == "plan":
        jobs = plan(tuning)
        print(expected_runs(jobs) if args.count else json.dumps({"include": jobs}))
        return
    for group, entry in report(args.parts, args.out, tuning).items():
        print(f"{group} ({entry['question']}): {entry['decision']['verdict']}, {entry['runs']} runs")


if __name__ == "__main__":
    main()
