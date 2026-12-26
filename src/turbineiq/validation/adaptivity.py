"""The adaptivity protocol (docs/project/ADAPTIVITY_PROTOCOL.md): jobs, choices and decisions.

    python -m turbineiq.validation.adaptivity devcheck runs.jsonl --out devcheck.json
    python -m turbineiq.validation.adaptivity plan rule
    python -m turbineiq.validation.adaptivity rulecheck runs.jsonl --out rulecheck.json
    python -m turbineiq.validation.adaptivity plan tuning
    python -m turbineiq.validation.adaptivity choose runs.jsonl --out tuning.json
    python -m turbineiq.validation.adaptivity plan test --tuning tuning.json --tuning-runs tuning/runs.jsonl
        --rulecheck rulecheck.json --rulecheck-runs rule/runs.jsonl
    python -m turbineiq.validation.adaptivity report runs.jsonl --tuning tuning.json
        --tuning-runs tuning/runs.jsonl --rulecheck rulecheck.json --out results/

* ``devcheck`` is the first check of the whole-cycle wash rule (seeds 401-410, no go), kept so that
  its result can be recomputed. ``rulecheck`` is the last one: the rule at steady load only, on
  seeds 411-430. Each applies the go/no-go rule that the protocol fixed before its runs.
* ``plan`` prints the gate 5 jobs as a GitHub Actions matrix (``--count``: the number of runs). Before
  the test it first checks everything that the report will need.
* ``choose`` picks the nominal and the robust calendar from the tuning runs.
* ``report`` applies the decision rules. It refuses runs made with any other setting than the
  protocol's, and gives no verdict unless every run is there.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections.abc import Iterable
from pathlib import Path

from turbineiq.twin.advisor import Economics

from .gate5 import (
    DRAWN,
    ENVIRONMENTS,
    PolicyResult,
    _interval_days,
    drawn_conditions,
    paired_intervals,
    reprice,
    score_at,
)

DAYS = 730
# Gate 5's key of docs/validation/gate5-site/site.json: another profile is another experiment.
SITE_KEY = "UCI 551 filter on the simulated 6B.03#fc7daa48b2"
WASH_HOUR = {"constant": 8, "dust_season": 8, "daily_cycle": 0}
LOOK_AHEAD_H = 96.0
CANDIDATE_DAYS = (20, 30, 40, 50, 60, 75, 90, 120)
CANDIDATES = tuple(f"calendar_{days}d" for days in CANDIDATE_DAYS)
DEV_SEEDS = tuple(range(401, 411))
RULE_SEEDS = tuple(range(411, 431))
STEADY = ("constant", "dust_season")  # where the split rule differs from the old settings
CYCLING_SEEDS = RULE_SEEDS[:4]  # enough to see that a cycling unit is left alone
NOMINAL_TUNING_SEEDS = tuple(range(1001, 1011))
DRAWN_TUNING_SEEDS = tuple(range(1101, 1131))
TEST_SEEDS = tuple(range(3001, 3061))
CONDITIONS = ("nominal", DRAWN)
# Seeds per job, for a runner with four cores and a 6 h limit: calendars five (20 runs), twins one per core.
CHUNK = 5
TWIN_CHUNK = 4


def check_run(run: PolicyResult, conditions: str, new_rule: bool | None = None) -> None:
    """Refuse a run made with another setting than the protocol's.

    ``new_rule`` is the wash rule a twin must have used. None: only calendars are expected.
    """

    wanted: dict = {
        "days": DAYS,
        "site": SITE_KEY,
        "stress": None if conditions == "nominal" else conditions,
        "crews": None,
        "grid": None,
        "climate": None,
    }
    if run.policy == "twin":
        if new_rule is None:
            raise ValueError("a twin run where only calendars belong")
        wanted |= {
            "whole_cycle": new_rule,
            "planner": new_rule,
            "planner_horizon_h": LOOK_AHEAD_H if new_rule else None,
        }
    else:
        wanted["calendar_hour"] = WASH_HOUR[run.environment]
    where = f"{run.policy} {run.environment} seed {run.seed}"
    for name, value in wanted.items():
        if getattr(run, name) != value:
            raise ValueError(f"{where}: {name} is {getattr(run, name)!r}, the protocol says {value!r}")
    if run.rolling_year_usd is None or run.rolling_year_amounts is None:
        raise ValueError(f"{where}: not scored on the rolling year")
    prices = Economics() if conditions == "nominal" else Economics(**drawn_conditions(run.seed).economics)
    if abs(score_at(run, prices) - run.rolling_year_usd) > 1.0:  # the score is stored to the dollar
        raise ValueError(f"{where}: the score is not the one at this plant's prices")


def _index(runs: Iterable[PolicyResult]) -> dict[tuple[str, str, int], PolicyResult]:
    out: dict = {}
    for run in runs:
        key = run.policy, run.environment, run.seed
        if key in out:
            raise ValueError(f"the same run appears twice: {key}")
        out[key] = run
    return out


def _require(index: dict, policies: Iterable[str], seeds: Iterable[int], environments=ENVIRONMENTS) -> None:
    """Exactly these runs, no more and no fewer."""

    wanted = {(p, e, s) for p in policies for e in environments for s in seeds}
    if missing := sorted(wanted - index.keys()):
        raise ValueError(f"{len(missing)} runs are missing, the first is {missing[0]}")
    if extra := sorted(index.keys() - wanted):
        raise ValueError(f"{len(extra)} runs do not belong here, the first is {extra[0]}")


def _best(scores: dict[str, list[float]]) -> str:
    """Highest mean score; a tie goes to the shorter interval."""

    return max(scores, key=lambda c: (statistics.fmean(scores[c]), -_interval_days(c)))


def updated_calendar(tuning: list[PolicyResult], environment: str, economics: Economics) -> str:
    """Baseline B: the calendar that would have been tuned, had these prices been known.

    ``tuning`` holds the calendar runs of the nominal tuning plants, and nothing else: with a
    test plant's own runs this would be a hindsight calendar. They are repriced, not rerun, and
    the best mean wins. The fouling behind the choice stays the nominal one: an operator
    without a twin does not know the plant's own.
    """

    runs = [run for run in tuning if run.environment == environment]
    for run in runs:
        check_run(run, "nominal")
    index = _index(runs)
    _require(index, CANDIDATES, NOMINAL_TUNING_SEEDS, (environment,))
    return _best(
        {c: [reprice(index[c, environment, s], economics) for s in NOMINAL_TUNING_SEEDS] for c in CANDIDATES}
    )


def choose(runs: list[PolicyResult]) -> dict:
    """The frozen calendars: ``nominal`` (baseline A) and ``robust``, per load pattern."""

    groups = {
        "nominal": ([r for r in runs if r.stress is None], "nominal", NOMINAL_TUNING_SEEDS),
        "robust": ([r for r in runs if r.stress is not None], DRAWN, DRAWN_TUNING_SEEDS),
    }
    out: dict = {environment: {} for environment in ENVIRONMENTS}
    for name, (group, conditions, seeds) in groups.items():
        for run in group:
            check_run(run, conditions)
        index = _index(group)
        _require(index, CANDIDATES, seeds)
        for environment in ENVIRONMENTS:
            scores = {c: [index[c, environment, s].score_usd for s in seeds] for c in CANDIDATES}
            out[environment][name] = {
                "best": _best(scores),
                "means_usd": {c: round(statistics.fmean(v), 0) for c, v in scores.items()},
            }
    return out


def _jobs(group: str, stress: str, policies: tuple[str, ...], seeds: tuple[int, ...], chunk: int, flags: str = ""):
    for environment in ENVIRONMENTS:
        for first in range(seeds[0], seeds[-1] + 1, chunk):
            yield {
                "name": f"{group}__{environment}__{first}",
                "environment": environment,
                "first_seed": first,
                "seeds": min(chunk, seeds[-1] + 1 - first),
                "policies": " ".join(policies),
                "stress": stress,
                "calendar_hour": WASH_HOUR[environment],
                "twin_flags": flags,
            }


TWIN_FLAGS = f"--whole-cycle --planner on --planner-horizon-h {LOOK_AHEAD_H:g}"


def plan_rule() -> list[dict]:
    """The last check of the wash rule, and the calendars for a forecast against A and B."""

    jobs: list[dict] = []
    for name, stress in (("nominal", ""), ("drawn", DRAWN)):
        for rule, flags in (("old", ""), ("new", TWIN_FLAGS)):
            for job in _jobs(f"{name}-{rule}", stress, ("twin",), RULE_SEEDS, TWIN_CHUNK, flags):
                # Cycling: four plants, except the old settings under drawn conditions (forecast).
                forecast = (name, rule) == ("drawn", "old")
                if forecast or job["environment"] in STEADY or job["first_seed"] in CYCLING_SEEDS:
                    jobs.append(job)
    for half, policies in enumerate((CANDIDATES[:4], CANDIDATES[4:])):
        jobs += _jobs(f"drawn-cal{half}", DRAWN, policies, RULE_SEEDS, CHUNK)
    return jobs


def plan_tuning() -> list[dict]:
    jobs: list[dict] = []
    for name, stress, seeds in (("nominal", "", NOMINAL_TUNING_SEEDS), ("drawn", DRAWN, DRAWN_TUNING_SEEDS)):
        for half, policies in enumerate((CANDIDATES[:4], CANDIDATES[4:])):
            jobs += _jobs(f"{name}-cal{half}", stress, policies, seeds, CHUNK)
    return jobs


def plan_test(tuning: dict, new_rule: bool) -> list[dict]:
    """Drawn conditions: twin and every candidate. Nominal conditions: twin and the nominal calendar."""

    flags = TWIN_FLAGS if new_rule else ""
    jobs = list(_jobs("drawn-twin", DRAWN, ("twin",), TEST_SEEDS, TWIN_CHUNK, flags))
    for half, policies in enumerate((CANDIDATES[:4], CANDIDATES[4:])):
        jobs += _jobs(f"drawn-cal{half}", DRAWN, policies, TEST_SEEDS, CHUNK)
    jobs += _jobs("nominal-twin", "", ("twin",), TEST_SEEDS, TWIN_CHUNK, flags)
    for job in _jobs("nominal-cal", "", (), TEST_SEEDS, 2 * CHUNK):
        jobs.append(job | {"policies": tuning[job["environment"]]["nominal"]["best"]})
    return jobs


def expected_runs(jobs: list[dict]) -> int:
    return sum(job["seeds"] * len(job["policies"].split()) for job in jobs)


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
        key = r.stress or "nominal", r.environment, r.whole_cycle, r.seed
        if r.policy != "twin" or r.seed not in DEV_SEEDS:
            raise ValueError(f"not a run of the development check: {r.policy} {key}")
        check_run(r, key[0] if key[0] == "nominal" else DRAWN, r.whole_cycle)
        if key in scores:
            raise ValueError(f"the same run appears twice: {key}")
        scores[key] = r.score_usd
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


def rulecheck(results: list[PolicyResult]) -> dict:
    """The split rule (whole-cycle at steady load, old settings when cycling) minus the old settings.

    Go if all of these hold, over ``constant`` and ``dust_season``:

    * nominal conditions: the mean over the two patterns, plant by plant, is above zero;
    * drawn conditions: the same mean is positive;
    * no single case is below zero;

    and if the cycling plants washed on the same days for the same money.
    """

    twins: dict = {}
    for r in results:
        conditions = r.stress or "nominal"
        check_run(r, conditions, r.whole_cycle)
        if r.policy == "twin":
            key = conditions, r.environment, r.whole_cycle, r.seed
            if key in twins:
                raise ValueError(f"the same run appears twice: {key}")
            twins[key] = r
    wanted = {(c, e, rule, s) for c in CONDITIONS for e in STEADY for rule in (True, False) for s in RULE_SEEDS}
    wanted |= {(c, "daily_cycle", rule, s) for c in CONDITIONS for rule in (True, False) for s in CYCLING_SEEDS}
    wanted |= {(DRAWN, "daily_cycle", False, s) for s in RULE_SEEDS}
    if twins.keys() != wanted:
        raise ValueError(f"{len(twins.keys() ^ wanted)} twin runs are missing or do not belong")
    _require(_index(r for r in results if r.policy != "twin"), CANDIDATES, RULE_SEEDS)

    cases: dict = {}
    for c in CONDITIONS:
        gains = {
            e: {s: twins[c, e, True, s].score_usd - twins[c, e, False, s].score_usd for s in RULE_SEEDS} for e in STEADY
        }
        for e in STEADY:
            cases[f"{c} {e}"] = _row(gains[e]) | {"gains_usd": gains[e]}
        cases[f"{c} mean of both"] = _row({s: statistics.fmean(gains[e][s] for e in STEADY) for s in RULE_SEEDS})
    unchanged = all(
        abs(twins[c, "daily_cycle", True, s].score_usd - twins[c, "daily_cycle", False, s].score_usd) <= 1.0
        and twins[c, "daily_cycle", True, s].wash_days == twins[c, "daily_cycle", False, s].wash_days
        for c in CONDITIONS
        for s in CYCLING_SEEDS
    )
    go = (
        unchanged
        and cases["nominal mean of both"]["against_zero"] == "above"
        and cases[f"{DRAWN} mean of both"]["mean_gain_usd"] > 0
        and all(cases[f"{c} {e}"]["against_zero"] != "below" for c in CONDITIONS for e in STEADY)
    )
    return {"go": go, "cycling_unchanged": unchanged, "cases": cases}


def _row(gains: dict[int, float]) -> dict:
    values = list(gains.values())
    intervals = paired_intervals(values)
    return {
        "mean_gain_usd": round(statistics.fmean(values), 0),
        "ci95_usd": intervals["mean_gain_ci95_usd"],
        "boot95_usd": intervals["mean_gain_boot95_usd"],
        "against_zero": sign(values),
        "median_gain_usd": round(statistics.median(values), 0),
        "min_gain_usd": round(min(values), 0),
        "max_gain_usd": round(max(values), 0),
        "plants_won": sum(g > 0 for g in values),
        "plants": len(values),
    }


def outcome(patterns: dict[str, dict]) -> str:
    """One comparison over the three load patterns: positive, negative or unclear."""

    signs = [row["against_zero"] for row in patterns.values()]
    if signs.count("above") >= 2 and all(row["mean_gain_usd"] > 0 for row in patterns.values()):
        return "positive"
    return "negative" if signs.count("below") >= 2 else "unclear"


RANGES = (
    "Averaged over the assumed ranges; the size of the gain depends on them and is not an "
    "estimate for a real plant."
)


def verdict(a: str, b: str) -> str:
    """The protocol's words for the twin against A (nominal calendar) and B (updated for prices)."""

    if b == "negative":
        also = ", and so does the calendar nobody updated" if a == "negative" else ""
        return f"Refuted. A calendar updated for prices earns more than the twin{also}."
    if a == "negative":
        return "Refuted. The calendar nobody updated earns more than the twin."
    if a == "positive":
        if b == "positive":
            return "Supported."
        return (
            "Partly supported. The twin beats the unadjusted calendar; no advantage is shown over "
            "updating it for prices."
        )
    return "Inconclusive."


GAS_SPLIT_USD_PER_GJ = 4.8  # the middle of the drawn range on a log scale


def _splits(seed: int) -> tuple[str, str, str]:
    drawn = drawn_conditions(seed)
    return (
        "poor wash" if seed % 2 else "good wash",
        "dear gas" if drawn.economics["fuel_price_per_gj"] > GAS_SPLIT_USD_PER_GJ else "cheap gas",
        "fast fouling" if drawn.fouling_speed > 1 else "slow fouling",
    )


def check_inputs(
    tuning: dict, tuning_runs: list[PolicyResult], rule_result: dict, rule_runs: list[PolicyResult]
) -> bool:
    """Everything the report will need, checked before any test plant is simulated.

    Returns the wash rule of the test (True: the whole-cycle rule).
    """

    if choose(tuning_runs) != tuning:
        raise ValueError("the frozen calendars are not the ones these tuning runs give")
    nominal = [r for r in tuning_runs if r.stress is None]
    for environment in ENVIRONMENTS:
        for seed in TEST_SEEDS:
            updated_calendar(nominal, environment, Economics(**drawn_conditions(seed).economics))
    if json.loads(json.dumps(rulecheck(rule_runs))) != rule_result:
        raise ValueError("the wash rule decision is not the one these development runs give")
    return bool(rule_result["go"])


def report(runs: list[PolicyResult], tuning_runs: list[PolicyResult], tuning: dict, new_rule: bool) -> dict:
    if choose(tuning_runs) != tuning:
        raise ValueError("the frozen calendars are not the ones these tuning runs give")
    nominal_tuning = [r for r in tuning_runs if r.stress is None]
    drawn = _index(r for r in runs if r.stress is not None)
    nominal = _index(r for r in runs if r.stress is None)
    for index, conditions in ((drawn, DRAWN), (nominal, "nominal")):
        for run in index.values():
            check_run(run, conditions, new_rule)
    _require(drawn, ("twin", *CANDIDATES), TEST_SEEDS)
    wanted = {(p, e, s) for e in ENVIRONMENTS for p in ("twin", tuning[e]["nominal"]["best"]) for s in TEST_SEEDS}
    if nominal.keys() != wanted:
        raise ValueError(f"nominal conditions: {len(nominal.keys() ^ wanted)} runs are missing or do not belong")
    prices = {s: Economics(**drawn_conditions(s).economics) for s in TEST_SEEDS}

    names = "A_nominal_calendar", "B_updated_calendar", "robust_calendar", "hindsight_calendar"
    results: dict = {name: {} for name in names}
    beside: dict = {}
    details: dict = {}
    for environment in ENVIRONMENTS:
        updated = {s: updated_calendar(nominal_tuning, environment, prices[s]) for s in TEST_SEEDS}
        used = {
            "A_nominal_calendar": dict.fromkeys(TEST_SEEDS, tuning[environment]["nominal"]["best"]),
            "B_updated_calendar": updated,
            "robust_calendar": dict.fromkeys(TEST_SEEDS, tuning[environment]["robust"]["best"]),
            # The only one that looks at the test plant's own runs.
            "hindsight_calendar": {
                s: max(CANDIDATES, key=lambda c, s=s: drawn[c, environment, s].score_usd) for s in TEST_SEEDS
            },
        }
        gains = {
            name: {
                s: drawn["twin", environment, s].score_usd - drawn[c, environment, s].score_usd
                for s, c in by.items()
            }
            for name, by in used.items()
        }
        for name in names:
            results[name][environment] = _row(gains[name])
        over_b = gains["B_updated_calendar"]
        groups = sorted({label for s in TEST_SEEDS for label in _splits(s)})
        details[environment] = {
            "over_B_by_group": {g: _row({s: v for s, v in over_b.items() if g in _splits(s)}) for g in groups},
            "plants_where_the_twin_loses_to_B": sorted(s for s, v in over_b.items() if v < 0),
            "gains_usd": {name: {str(s): v for s, v in rows.items()} for name, rows in gains.items()},
            "calendar_used": {name: {str(s): c for s, c in by.items()} for name, by in used.items()},
        }
        best = tuning[environment]["nominal"]["best"]
        beside[environment] = _row(
            {s: nominal["twin", environment, s].score_usd - nominal[best, environment, s].score_usd for s in TEST_SEEDS}
        )
    a, b = outcome(results["A_nominal_calendar"]), outcome(results["B_updated_calendar"])
    below = [
        f"{environment} against {name[0]}"
        for name in names[:2]
        for environment, row in results[name].items()
        if row["against_zero"] == "below"
    ]
    return {
        "verdict": verdict(a, b),
        "ranges": RANGES,
        "against_A": a,
        "against_B": b,
        "patterns_below_zero": below,
        "wash_rule": "new" if new_rule else "old",
        "comparisons": results,
        "nominal_conditions_tuned_calendar": beside,
        "details": details,
    }


def describe(decision: dict) -> str:
    lines = [
        f"{decision['verdict']} {decision['ranges']}",
        f"Against A: {decision['against_A']}. Against B: {decision['against_B']}. "
        f"Wash rule: {decision['wash_rule']}.",
        "Load patterns below zero: " + (", ".join(decision["patterns_below_zero"]) or "none") + ".",
        "",
        "Twin minus calendar, USD a year: mean, 95 % t interval, 95 % bootstrap interval, against zero, plants won",
    ]
    order = ("B_updated_calendar", "A_nominal_calendar", "robust_calendar", "hindsight_calendar")
    tables = [(name, decision["comparisons"][name]) for name in order]
    tables.append(("nominal conditions, tuned calendar (secondary)", decision["nominal_conditions_tuned_calendar"]))
    for name, rows in tables:
        lines.append(name.replace("_", " "))
        for environment, r in rows.items():
            lines.append(
                f"  {environment:12s} {r['mean_gain_usd']:+9,.0f}  {r['ci95_usd']}  {r['boot95_usd']}  "
                f"{r['against_zero']}  {r['plants_won']}/{r['plants']}"
            )
    return "\n".join(lines)


def _read(paths: list[Path]) -> list[PolicyResult]:
    return [
        PolicyResult(**json.loads(line))
        for path in paths
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, content: dict) -> None:
    path.write_text(json.dumps(content, indent=1) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("devcheck", "rulecheck"):
        check = sub.add_parser(name)
        check.add_argument("runs", type=Path, nargs="+")
        check.add_argument("--out", type=Path, required=True)
    jobs = sub.add_parser("plan")
    jobs.add_argument("half", choices=("rule", "tuning", "test"))
    jobs.add_argument("--tuning", type=Path)
    jobs.add_argument("--tuning-runs", type=Path)
    jobs.add_argument("--rulecheck", type=Path)
    jobs.add_argument("--rulecheck-runs", type=Path)
    jobs.add_argument("--count", action="store_true", help="print the expected number of runs")
    pick = sub.add_parser("choose")
    pick.add_argument("runs", type=Path, nargs="+")
    pick.add_argument("--out", type=Path, required=True)
    final = sub.add_parser("report")
    final.add_argument("runs", type=Path, nargs="+")
    final.add_argument("--tuning", type=Path, required=True)
    final.add_argument("--tuning-runs", type=Path, required=True)
    final.add_argument("--rulecheck", type=Path, required=True)
    final.add_argument("--out", type=Path, required=True, help="folder for decisions.json and decisions.txt")
    args = parser.parse_args(argv)

    if args.command == "devcheck":
        decision = devcheck(_read(args.runs))
        args.out.write_text(json.dumps(decision, indent=1), encoding="utf-8")
        for name, row in decision["cases"].items():
            interval = row.get("mean_gain_ci95_usd")
            spread = f", 95 % {interval}" if interval else ""
            print(f"{name}: new rule minus old {row['mean_gain_usd']:+,.0f} USD a year{spread}")
        print("GO: use the whole-cycle rule" if decision["go"] else "NO GO: keep the rule of the first test run")
    elif args.command == "rulecheck":
        decision = rulecheck(_read(args.runs))
        _write(args.out, decision)
        for name, r in decision["cases"].items():
            print(f"{name}: new minus old {r['mean_gain_usd']:+,.0f} USD a year, 95 % {r['ci95_usd']}, "
                  f"bootstrap {r['boot95_usd']}, {r['against_zero']}, won {r['plants_won']}/{r['plants']}")
        print(f"cycling plants unchanged: {decision['cycling_unchanged']}")
        print("GO: use the split rule" if decision["go"] else "NO GO: keep the rule of the first test run")
    elif args.command == "plan":
        if args.half in ("rule", "tuning"):
            planned = plan_rule() if args.half == "rule" else plan_tuning()
        else:
            if not (args.tuning and args.tuning_runs and args.rulecheck and args.rulecheck_runs):
                parser.error("plan test needs --tuning, --tuning-runs, --rulecheck and --rulecheck-runs")
            tuning = _json(args.tuning)
            new_rule = check_inputs(
                tuning, _read([args.tuning_runs]), _json(args.rulecheck), _read([args.rulecheck_runs])
            )
            planned = plan_test(tuning, new_rule)
        print(expected_runs(planned) if args.count else json.dumps({"include": planned}))
    elif args.command == "choose":
        chosen = choose(_read(args.runs))
        _write(args.out, chosen)
        for environment, rows in chosen.items():
            print(f"{environment}: " + ", ".join(f"{name} {row['best']}" for name, row in rows.items()))
    else:
        decision = report(
            _read(args.runs), _read([args.tuning_runs]), _json(args.tuning), _json(args.rulecheck)["go"]
        )
        args.out.mkdir(parents=True, exist_ok=True)
        _write(args.out / "decisions.json", decision)
        text = describe(decision)
        (args.out / "decisions.txt").write_text(text + "\n", encoding="utf-8")
        print(text)


if __name__ == "__main__":
    main()
