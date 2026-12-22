"""The research protocol's test run: job plan and decision rule."""

import json
from dataclasses import asdict, replace

import pytest

from turbineiq.validation.gate5 import PolicyResult
from turbineiq.validation.research_test import DAYS, decide, expected_runs, plan, report

TUNING = {
    pattern: {
        "calendar_tuned": {"C0": {"best": "calendar_45d"}, "C1": {"best": "calendar_60d"}},
        "planner_horizon_h": {"best": 96.0},
    }
    for pattern in ("constant", "dust_season", "daily_cycle")
} | {"scoring": "rolling_year"}


def test_plan_covers_the_protocol():
    jobs = plan(TUNING)
    names = [j["name"] for j in jobs]
    assert len(names) == len(set(names))
    by_group = {}
    for job in jobs:
        by_group.setdefault(job["group"], []).append(job)
    # C0: twin plus six calendars, 30 seeds, 3 patterns.
    c0 = by_group["C0"]
    assert sum(j["seeds"] for j in c0 if j["policies"] == "twin") == 90
    assert sum(len(j["policies"].split()) * j["seeds"] for j in c0) == 90 * 7
    for group, grid in (("C1", ""), ("C2", "tight_grid")):
        for job in by_group[group]:
            assert job["policies"] in ("twin", "calendar_30d calendar_60d")
            assert job["crews"] == "day_crew" and job["grid"] == grid and job["horizon_h"] == "96"
        assert sum(j["seeds"] for j in by_group[group] if j["policies"] == "twin") == 90
    assert {j["first_seed"] for j in by_group["C1"]} == {2001, 2006, 2011, 2016, 2021, 2026}
    for group in ("stress-export_gas", "site-hassi_rmel", "night_crew"):
        assert {(j["first_seed"], j["seeds"]) for j in by_group[group]} == {(2001, 5), (2006, 5)}
    assert by_group["night_crew"][0]["crews"] == "day_and_night_crew"
    assert by_group["site-hassi_rmel"][0]["climate"] == "hassi_rmel"
    # 630 C0 + 540 C1/C2 + 4 stress x 90 + site 90 + night 90.
    assert expected_runs(jobs) == 630 + 540 + 360 + 90 + 90


def test_plan_drops_a_repeated_policy():
    tuning = {p: {**v, "calendar_tuned": {"C0": {"best": "calendar_30d"}, "C1": {"best": "calendar_30d"}}} for p, v in TUNING.items() if p != "scoring"}
    tuning["scoring"] = "rolling_year"
    job = next(j for j in plan(tuning) if j["group"] == "C1" and j["policies"] != "twin")
    assert job["policies"] == "calendar_30d"


PATTERNS = ("constant", "dust_season", "daily_cycle")
SEEDS = list(range(2001, 2031))
TUNED = dict.fromkeys(PATTERNS, "calendar_45d")
BASE = PolicyResult(
    "twin", "constant", 2001, DAYS, 0, 0, 0, 0, 0, 0, 0, 0, [],
    rolling_year_usd=0.0, first_year_usd=0.0,
)


def test_plan_refuses_choices_made_with_another_score():
    with pytest.raises(ValueError, match="rerun the tuning"):
        plan({**TUNING, "scoring": "whole_run"})


def _runs(gains_by_pattern, policy="calendar_45d", **settings):
    """Twin and one calendar per plant, with the given twin gains from seed 2001 on."""

    out = []
    for pattern, gains in gains_by_pattern.items():
        for seed, gain in enumerate(gains, 2001):
            run = replace(BASE, environment=pattern, seed=seed, **settings)
            out += [replace(run, rolling_year_usd=100.0 + gain), replace(run, policy=policy, rolling_year_usd=100.0)]
    return out


def _spread(mean, half=1.0):
    return [mean + half * (-1) ** k for k in range(30)]


def test_decision_rule():
    def verdict(*means, half=5.0):
        return decide(_runs({p: _spread(m, half) for p, m in zip(PATTERNS, means, strict=True)}), TUNED, SEEDS)["verdict"]

    assert verdict(10, 10, 10) == "supported"
    assert verdict(10, 10, 1) == "supported"  # third pattern positive but not clear of zero
    assert verdict(10, 10, -1) == "inconclusive"
    assert verdict(10, 1, 1) == "inconclusive"
    assert verdict(-10, -10, 10) == "refuted"


def test_a_pattern_counts_only_if_the_t_and_bootstrap_intervals_agree():
    # Skewed: t lower end just above zero, bootstrap lower end below it, or the reverse.
    from turbineiq.validation.gate5 import paired_intervals

    for shift in range(-400, 400):
        gains = [-900.0 + shift / 10] * 4 + [300.0 + shift / 10] * 26
        row = paired_intervals(gains)
        if row["mean_gain_ci95_usd"][0] > 0 >= row["mean_gain_boot95_usd"][0]:
            break
    else:
        pytest.skip("no disagreeing sample found")
    assert decide(_runs(dict.fromkeys(PATTERNS, gains)), TUNED, SEEDS)["verdict"] == "inconclusive"


def test_no_verdict_from_missing_plants():
    runs = _runs(dict.fromkeys(PATTERNS, _spread(10)))
    partial = [r for r in runs if not (r.environment == "daily_cycle" and r.seed == 2030 and r.policy == "twin")]
    result = decide(partial, TUNED, SEEDS)
    assert result["verdict"] == "incomplete"
    assert result["patterns"]["daily_cycle"]["missing_seeds"] == [2030]
    assert decide([], TUNED, SEEDS)["verdict"] == "incomplete"


def _write(parts, name, runs):
    folder = parts / name
    folder.mkdir(parents=True)
    (folder / "runs.jsonl").write_text("".join(json.dumps(asdict(r)) + "\n" for r in runs))


def test_report_writes_decisions_costs_and_hindsight(tmp_path):
    parts = tmp_path / "parts"
    c0 = _runs(dict.fromkeys(PATTERNS, _spread(20)))
    twin = [r for r in c0 if r.policy == "twin"]
    others = [
        replace(r, policy=f"calendar_{d}d", rolling_year_usd=m)
        for r in twin
        for d, m in ((20, 50.0), (30, 90.0), (60, 95.0), (90, 40.0), (120, 30.0))
    ]
    _write(parts, "C0__all__0", c0 + others)
    _write(parts, "C1__all__0", _runs(dict.fromkeys(PATTERNS, _spread(12)), "calendar_60d", crews="day_crew"))
    results = report(parts, tmp_path / "out", TUNING)
    assert results["C0"]["decision"]["verdict"] == results["C1"]["decision"]["verdict"] == "supported"
    # The one-year score is reported beside the decision, from its own numbers (all equal here).
    assert results["C0"]["one_year_score"]["verdict"] == "inconclusive"
    assert results["C0"]["one_year_score"]["patterns"]["constant"]["mean_gain_usd"] == 0
    assert results["C1"]["constraint_cost"]["constant"]["mean_cost_usd"] == pytest.approx(8)
    share = results["C0"]["hindsight_share"]["constant"]
    assert (share["twin_gain_usd"], share["hindsight_gain_usd"], share["share"]) == (30, 10, 3.0)
    assert json.loads((tmp_path / "out" / "decisions.json").read_text()) == results


def test_report_refuses_runs_scored_another_way_or_twice(tmp_path):
    _write(tmp_path / "a", "C0__constant__0", [replace(BASE, days=365)])
    with pytest.raises(ValueError, match="scored"):
        report(tmp_path / "a", tmp_path / "out", TUNING)
    _write(tmp_path / "b", "C0__constant__0", [BASE, BASE])
    with pytest.raises(ValueError, match="twice"):
        report(tmp_path / "b", tmp_path / "out", TUNING)
