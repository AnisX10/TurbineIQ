"""The grid study (docs/project/GRID_STUDY_PLAN.md): job plan, calendar choice and report.

    python -m turbineiq.validation.grid_study plan tuning
    python -m turbineiq.validation.grid_study choose runs.jsonl --out tuning.json
    python -m turbineiq.validation.grid_study plan test --tuning tuning.json
    python -m turbineiq.validation.grid_study report runs.jsonl --tuning tuning.json --out folder
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from .adaptivity import sign
from .gate5 import CALENDAR_POLICIES, PolicyResult, calendar_policies_in, paired_intervals

PATTERNS = ("constant", "daily_cycle")
TUNING_SEEDS = (5001, 10)
TEST_SEEDS = (6001, 30)
SENSITIVITY_SEEDS = (6001, 10)
CHUNK = 4  # plants per job, one per core of the runner
YEARS = 2
CO2_KG_PER_GJ = 44.0095 / 16.0425 / 50.03e-3  # pure methane, the model's fuel
NEVER_WASHED = "calendar_9999d"
# Summer months, and the 4 h blocks of the simulator's UTC day (12:00 to 20:00 is 13:00 to 21:00 in Algeria).
SUMMER = (6, 7, 8)
PEAK_BLOCKS = (3, 4)
WINDOWS = {"main": PEAK_BLOCKS, "12-16 UTC": (3,), "16-20 UTC": (4,), "16-24 UTC": (4, 5), "all day": tuple(range(6))}


def _jobs(group: str, policies, seeds: tuple[int, int], crews="day_crew", stress="") -> list[dict]:
    policies = list(dict.fromkeys(policies))
    first, count = seeds
    return [
        {
            "name": f"{group}__{pattern}__{'twin' if policies == ['twin'] else 'cal'}{part}",
            "environment": pattern,
            "policies": " ".join(policies),
            "first_seed": start,
            "seeds": min(CHUNK, first + count - start),
            "crews": crews,
            "stress": stress,
        }
        for pattern in PATTERNS
        for part, start in enumerate(range(first, first + count, CHUNK))
    ]


def plan_tuning() -> list[dict]:
    return _jobs("tuning", CALENDAR_POLICIES, TUNING_SEEDS)


def plan_test(tuning: dict) -> list[dict]:
    jobs = (
        _jobs("main", ["twin"], TEST_SEEDS)
        + _jobs("clean", [NEVER_WASHED], TEST_SEEDS, stress="no_fouling")
        + _jobs("night_crew", ["twin"], SENSITIVITY_SEEDS, crews="day_and_night_crew")
        + _jobs("dear_wash", ["twin"], SENSITIVITY_SEEDS, stress="dear_wash")
        # A 24 h stop does not fit in a crew shift, so this case has grid limits only.
        + _jobs("long_stop", ["twin"], SENSITIVITY_SEEDS, crews="", stress="long_stop")
        + _jobs("long_stop", CALENDAR_POLICIES, SENSITIVITY_SEEDS, crews="", stress="long_stop")
    )
    for pattern in PATTERNS:
        tuned = tuning[pattern]["best"]
        calendars = (
            _jobs("main", [tuned, "calendar_30d"], TEST_SEEDS)
            + _jobs("night_crew", [tuned], SENSITIVITY_SEEDS, crews="day_and_night_crew")
            + _jobs("dear_wash", [tuned], SENSITIVITY_SEEDS, stress="dear_wash")
        )
        jobs += [job for job in calendars if job["environment"] == pattern]
    return jobs


def expected(jobs: list[dict]) -> Counter:
    """Every run the jobs make, as (stress, crews, policy, pattern, seed)."""

    return Counter(
        (job["stress"] or None, job["crews"] or None, policy, job["environment"], seed)
        for job in jobs
        for policy in job["policies"].split()
        for seed in range(job["first_seed"], job["first_seed"] + job["seeds"])
    )


def check(runs: list[PolicyResult], jobs: list[dict]) -> None:
    """Refuse a missing, extra or repeated run, or one made with other settings."""

    got = Counter((r.stress, r.crews, r.policy, r.environment, r.seed) for r in runs)
    if got != expected(jobs):
        raise ValueError(f"runs do not match the plan: missing {expected(jobs) - got}, extra {got - expected(jobs)}")
    for r in runs:
        hour_or_rule = r.whole_cycle and r.planner if r.policy == "twin" else r.calendar_hour == 8
        if not (r.days == 365 * YEARS and r.grid == "tight_grid" and r.climate == "hassi_rmel" and hour_or_rule):
            raise ValueError(f"wrong settings: {r.policy} {r.environment} seed {r.seed}")
        if r.rolling_year_usd is None or r.energy_by_month_block is None:
            raise ValueError(f"no rolling-year score or block energy: {r.policy} {r.environment} seed {r.seed}")


def choose(runs: list[PolicyResult]) -> dict:
    """The candidate with the best mean score per pattern; a tie goes to the shorter interval."""

    check(runs, plan_tuning())
    chosen = {}
    for pattern in PATTERNS:
        means = {
            policy: statistics.fmean(r.score_usd for r in runs if (r.policy, r.environment) == (policy, pattern))
            for policy in calendar_policies_in(runs)
        }
        chosen[pattern] = {"best": max(means, key=means.get), "mean_score_usd": means}
    return chosen


def peak(result: PolicyResult, blocks=PEAK_BLOCKS, online: bool = False) -> float:
    """Energy (MWh a year), or hours on line, in these blocks of the summer months."""

    table = result.online_h_by_month_block if online else result.energy_by_month_block
    return sum(table[month - 1][block] for month in SUMMER for block in blocks) / YEARS


def measures(r: PolicyResult) -> dict[str, float]:
    a = r.rolling_year_amounts
    return {
        "peak_mwh": peak(r),
        "peak_online_h": peak(r, online=True),
        "margin_usd": r.score_usd,
        "energy_mwh": a["energy_mwh"],
        "co2_kg_per_mwh": a["fuel_gj"] / a["energy_mwh"] * CO2_KG_PER_GJ,
        "washes": a["washes"],
    }


def _row(values: list[float]) -> dict:
    # ``paired_intervals`` rounds to whole numbers, so small quantities are scaled first.
    scaled = paired_intervals([1000 * v for v in values])
    return {
        "mean": statistics.fmean(values),
        "ci95": [v / 1000 for v in scaled["mean_gain_ci95_usd"]],
        "boot95": [v / 1000 for v in scaled["mean_gain_boot95_usd"]],
        "median": statistics.median(values),
        "against_zero": sign([1000 * v for v in values]),
        "plants_above": sum(v > 0 for v in values),
        "plants": len(values),
    }


def compare(left: dict[int, PolicyResult], right: dict[int, PolicyResult]) -> dict:
    """Left minus right, paired by plant, for every measure and every peak window."""

    if left.keys() != right.keys():
        raise ValueError("the two sides have different plants")
    seeds = sorted(left)
    a, b = {s: measures(left[s]) for s in seeds}, {s: measures(right[s]) for s in seeds}
    rows = {name: _row([a[s][name] - b[s][name] for s in seeds]) for name in a[seeds[0]]}
    rows["peak_windows_mwh"] = {
        name: _row([peak(left[s], blocks) - peak(right[s], blocks) for s in seeds]) for name, blocks in WINDOWS.items()
    }
    return rows


def verdict(peak_signs: list[str], margin_signs: list[str]) -> str:
    if all(s == "above" for s in peak_signs):
        return "supported, as a trade against margin" if "below" in margin_signs else "supported"
    return "refuted" if all(s == "below" for s in peak_signs) else "inconclusive"


def report(runs: list[PolicyResult], tuning: dict) -> dict:
    check(runs, plan_test(tuning))
    by: dict[tuple, dict[int, PolicyResult]] = {}
    for r in runs:
        by.setdefault((r.stress, r.crews, r.policy, r.environment), {})[r.seed] = r
    out: dict = {"patterns": {}, "sensitivity": {}}
    for pattern in PATTERNS:
        tuned = tuning[pattern]["best"]
        clean = by["no_fouling", "day_crew", NEVER_WASHED, pattern]
        policies = {"twin": by[None, "day_crew", "twin", pattern], "tuned": by[None, "day_crew", tuned, pattern]}
        policies["calendar_30d"] = by[None, "day_crew", "calendar_30d", pattern]
        everyone = {**policies, "no_fouling": clean}
        out["patterns"][pattern] = {
            "calendar_tuned": tuned,
            "means": {
                name: {k: statistics.fmean(measures(r)[k] for r in group.values()) for k in measures(clean[6001])}
                | {
                    "grid_refusals": statistics.fmean(r.grid_refusals for r in group.values()),
                    "crew_refusals": statistics.fmean(r.crew_refusals for r in group.values()),
                    "longest_wait_h": max(r.max_wash_wait_h for r in group.values()),
                }
                for name, group in everyone.items()
            },
            "fouling_cost": {name: compare(group, clean) for name, group in policies.items()},
            "twin_minus_tuned": compare(policies["twin"], policies["tuned"]),
            "twin_minus_30d": compare(policies["twin"], policies["calendar_30d"]),
        }
        few = range(SENSITIVITY_SEEDS[0], sum(SENSITIVITY_SEEDS))
        pair = (("twin", "twin"), ("tuned", tuned))
        cases = {
            "main_first_10": {n: {s: g[s] for s in few} for n, g in policies.items() if n != "calendar_30d"},
            "night_crew": {n: by[None, "day_and_night_crew", p, pattern] for n, p in pair},
            "dear_wash": {n: by["dear_wash", "day_crew", p, pattern] for n, p in pair},
        }
        out["sensitivity"][pattern] = {name: compare(g["twin"], g["tuned"]) for name, g in cases.items()}
        # Every calendar was run here: also the one best on these same plants, which favours the calendar.
        long = {p: by["long_stop", None, p, pattern] for p in ("twin", *CALENDAR_POLICIES)}
        best = max(CALENDAR_POLICIES, key=lambda p: statistics.fmean(r.score_usd for r in long[p].values()))
        out["sensitivity"][pattern]["long_stop"] = compare(long["twin"], long[tuned])
        out["sensitivity"][pattern]["long_stop_retuned"] = {"calendar": best, **compare(long["twin"], long[best])}
    rows = [out["patterns"][p]["twin_minus_tuned"] for p in PATTERNS]
    out["verdict"] = verdict(
        [r["peak_mwh"]["against_zero"] for r in rows], [r["margin_usd"]["against_zero"] for r in rows]
    )
    return out


def _read(path: Path) -> list[PolicyResult]:
    return [PolicyResult(**json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    jobs = commands.add_parser("plan")
    jobs.add_argument("half", choices=("tuning", "test"))
    jobs.add_argument("--tuning", type=Path)
    jobs.add_argument("--count", action="store_true", help="print the expected number of runs")
    for name in ("choose", "report"):
        reader = commands.add_parser(name)
        reader.add_argument("runs", type=Path)
        reader.add_argument("--out", type=Path, required=True)
    commands.choices["report"].add_argument("--tuning", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "plan":
        plan = plan_tuning() if args.half == "tuning" else plan_test(json.loads(args.tuning.read_text()))
        print(sum(expected(plan).values()) if args.count else json.dumps({"include": plan}))
        return
    runs = _read(args.runs)
    result = choose(runs) if args.command == "choose" else report(runs, json.loads(args.tuning.read_text()))
    args.out.write_text(json.dumps(result, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
