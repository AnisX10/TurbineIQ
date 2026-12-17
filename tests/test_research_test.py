"""The research protocol's test run: job plan and decision rule."""

from dataclasses import replace

from turbineiq.validation.gate5 import PolicyResult
from turbineiq.validation.research_test import decide, expected_runs, plan, report

TUNING = {
    pattern: {
        "calendar_tuned": {"C0": {"best": "calendar_45d"}, "C1": {"best": "calendar_60d"}},
        "planner_horizon_h": {"best": 96.0},
    }
    for pattern in ("constant", "dust_season", "daily_cycle")
}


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
    assert {j["first_seed"] for j in by_group["C1"]} == {2001, 2011, 2021}
    for group in ("stress-export_gas", "site-hassi_rmel", "night_crew"):
        assert all(j["first_seed"] == 2001 and j["seeds"] == 10 for j in by_group[group])
    assert by_group["night_crew"][0]["crews"] == "day_and_night_crew"
    assert by_group["site-hassi_rmel"][0]["climate"] == "hassi_rmel"
    # 630 C0 + 540 C1/C2 + 4 stress x 90 + site 90 + night 90.
    assert expected_runs(jobs) == 630 + 540 + 360 + 90 + 90


def test_plan_drops_a_repeated_policy():
    tuning = {p: {**v, "calendar_tuned": {"C0": {"best": "calendar_30d"}, "C1": {"best": "calendar_30d"}}} for p, v in TUNING.items()}
    job = next(j for j in plan(tuning) if j["group"] == "C1" and j["policies"] != "twin")
    assert job["policies"] == "calendar_30d"


def _summary(ci_by_pattern, mean=10.0):
    return {
        p: {"calendar_45d": {"mean_gain_usd": mean, "mean_gain_ci95_usd": ci, "seeds": 30}}
        for p, ci in ci_by_pattern.items()
    }


TUNED = dict.fromkeys(("constant", "dust_season", "daily_cycle"), "calendar_45d")


def test_decision_rule():
    supported = _summary({"constant": [1, 20], "dust_season": [2, 30], "daily_cycle": [-5, 25]})
    assert decide(supported, TUNED)["verdict"] == "supported"
    refuted = _summary({"constant": [-20, -1], "dust_season": [-30, -2], "daily_cycle": [-5, 25]}, mean=-10.0)
    assert decide(refuted, TUNED)["verdict"] == "refuted"
    mixed = _summary({"constant": [1, 20], "dust_season": [-3, 30], "daily_cycle": [-5, 25]})
    assert decide(mixed, TUNED)["verdict"] == "inconclusive"
    one_negative_mean = _summary({"constant": [1, 20], "dust_season": [2, 30], "daily_cycle": [-5, 25]})
    one_negative_mean["daily_cycle"]["calendar_45d"]["mean_gain_usd"] = -1.0
    assert decide(one_negative_mean, TUNED)["verdict"] == "inconclusive"
    assert decide({}, TUNED)["verdict"] == "incomplete"


def test_report_groups_parts_and_writes_decisions(tmp_path):
    base = PolicyResult("twin", "constant", 2001, 365, 0, 0, 0, 0, 0, 0, 0, 0, [])
    rows = {
        "C0__constant__twin0": [replace(base, seed=s, net_margin_usd=100.0 + s % 3) for s in (2001, 2002)],
        "C0__constant__cal0": [
            replace(base, policy="calendar_45d", seed=s, net_margin_usd=90.0) for s in (2001, 2002)
        ],
    }
    for name, results in rows.items():
        folder = tmp_path / "parts" / name
        folder.mkdir(parents=True)
        (folder / "runs.jsonl").write_text(
            "".join(__import__("json").dumps(r.__dict__) + "\n" for r in results), encoding="utf-8"
        )
    out = report(tmp_path / "parts", tmp_path / "out", TUNING)
    assert out["C0"]["question"] == "RQ2"
    assert out["C0"]["runs"] == 4
    assert out["C0"]["decision"]["verdict"] == "incomplete"  # only one pattern ran
    assert (tmp_path / "out" / "C0" / "summary.json").exists()
    assert (tmp_path / "out" / "decisions.json").exists()
