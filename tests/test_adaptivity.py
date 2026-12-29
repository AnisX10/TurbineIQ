import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from turbineiq.twin.advisor import Economics
from turbineiq.twin.site import SiteProfile
from turbineiq.validation import adaptivity
from turbineiq.validation.adaptivity import (
    CANDIDATES,
    DEV_SEEDS,
    DRAWN_TUNING_SEEDS,
    NOMINAL_TUNING_SEEDS,
    RULE_SEEDS,
    SITE_KEY,
    TEST_SEEDS,
    WASH_HOUR,
    check_inputs,
    choose,
    devcheck,
    outcome,
    plan_rule,
    plan_test,
    plan_tuning,
    report,
    rulecheck,
    sign,
    updated_calendar,
    verdict,
)
from turbineiq.validation.gate5 import DRAWN, ENVIRONMENTS, PolicyResult, drawn_conditions, reprice, site_key


def _run(policy: str, environment: str, seed: int, score: float = 0.0, **extra) -> PolicyResult:
    return PolicyResult(policy, environment, seed, 730, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0.0, [],
                        rolling_year_usd=score, **extra)


def _prices(seed: int, stress: str | None) -> Economics:
    return Economics(**(drawn_conditions(seed).economics if stress else {}))


def _calendar(policy: str, environment: str, seed: int, stress: str | None = None) -> PolicyResult:
    """Energy lost to fouling grows with the interval; washes fall with it."""

    days = int(policy.split("_")[1].rstrip("d"))
    amounts = {"energy_mwh": 300_000 - 100.0 * days, "fuel_gj": 3e6, "washes": 365 / days, "filter_jobs": 1}
    run = _run(policy, environment, seed, stress=stress, site=SITE_KEY, calendar_hour=WASH_HOUR[environment],
               rolling_year_amounts=amounts)
    return replace(run, rolling_year_usd=reprice(run, _prices(seed, stress)))


def _twin(environment: str, seed: int, score: float, stress: str | None, new: bool) -> PolicyResult:
    """A twin run whose stored energy gives this score at the plant's prices."""

    energy = score / _prices(seed, stress).power_price_per_mwh
    return _run("twin", environment, seed, score, stress=stress, site=SITE_KEY, whole_cycle=new, planner=new,
                planner_horizon_h=96.0 if new else None,
                rolling_year_amounts={"energy_mwh": energy, "fuel_gj": 0.0, "washes": 0, "filter_jobs": 0})


def _tuning() -> list[PolicyResult]:
    return [
        _calendar(c, e, s, stress)
        for stress, seeds in ((None, NOMINAL_TUNING_SEEDS), (DRAWN, DRAWN_TUNING_SEEDS))
        for c in CANDIDATES
        for e in ENVIRONMENTS
        for s in seeds
    ]


def test_the_site_key_is_the_protocol_profile() -> None:
    assert site_key(SiteProfile.load(Path("docs/validation/gate5-site/site.json"))) == SITE_KEY


def test_updated_calendar_follows_prices() -> None:
    # Cost per year = 5000 USD/day x interval + 365 x 15k / interval: best near 33 days.
    nominal = [r for r in _tuning() if r.stress is None]
    assert updated_calendar(nominal, "constant", Economics()) == "calendar_30d"
    assert updated_calendar(nominal, "constant", Economics(wash_direct_cost=60_000.0)) == "calendar_60d"
    assert updated_calendar(nominal, "constant", Economics(power_price_per_mwh=200.0)) == "calendar_20d"


def test_updated_calendar_takes_only_the_nominal_tuning_runs() -> None:
    nominal = [r for r in _tuning() if r.stress is None]
    with pytest.raises(ValueError, match="stress"):  # mixed with drawn conditions
        updated_calendar(_tuning(), "constant", Economics())
    with pytest.raises(ValueError, match="missing"):  # a test plant's own runs: hindsight
        updated_calendar([_calendar(c, "constant", 3001) for c in CANDIDATES], "constant", Economics())
    with pytest.raises(ValueError, match="do not belong"):
        updated_calendar([*nominal, _calendar("calendar_30d", "constant", 3001)], "constant", Economics())
    with pytest.raises(ValueError, match="missing"):
        updated_calendar(nominal[1:], nominal[0].environment, Economics())
    with pytest.raises(ValueError, match="twice"):
        updated_calendar([*nominal, nominal[0]], nominal[0].environment, Economics())
    for change in ({"days": 365}, {"site": None}, {"calendar_hour": 4}, {"crews": "day_crew"}):
        with pytest.raises(ValueError, match=next(iter(change))):
            updated_calendar([replace(nominal[0], **change), *nominal[1:]], nominal[0].environment, Economics())


def _dev(gain) -> list[PolicyResult]:
    return [
        _twin(e, s, (gain(c, e) + s % 3) if new else 0.0, c, new)
        for c in (None, DRAWN)
        for e in ENVIRONMENTS
        for s in DEV_SEEDS
        for new in (True, False)
    ]


def test_dev_check_rule() -> None:
    assert sign([1.0, 2.0, 3.0]) == "unclear" and sign([5.0, 6.0, 7.0, 6.0]) == "above"
    assert devcheck(_dev(lambda c, e: 100.0))["go"]
    # One case clearly below zero stops it, whatever the mean.
    assert not devcheck(_dev(lambda c, e: -50.0 if (c, e) == (DRAWN, "daily_cycle") else 1000.0))["go"]
    # So does a negative mean under one set of conditions.
    assert not devcheck(_dev(lambda c, e: 100.0 if c else -100.0))["go"]


def test_dev_check_refuses_missing_or_mixed_runs() -> None:
    runs = _dev(lambda c, e: 100.0)
    with pytest.raises(ValueError, match="missing"):
        devcheck(runs[1:])
    for change in ({"planner": False}, {"days": 365}, {"site": None}, {"planner_horizon_h": 48.0}):
        with pytest.raises(ValueError, match=next(iter(change))):
            devcheck([replace(runs[0], **change), *runs[1:]])
    with pytest.raises(ValueError, match="twice"):
        devcheck([*runs, runs[0]])
    with pytest.raises(ValueError, match="not a run"):
        devcheck([*runs, _twin("constant", 3001, 0.0, None, True)])


def _rule_runs(gain=lambda c, e, s: 1000.0 + s % 3) -> list[PolicyResult]:
    """Exactly the planned runs of the last check; the new rule earns ``gain`` more."""

    runs = []
    for job in plan_rule():
        stress, new = job["stress"] or None, bool(job["twin_flags"])
        for policy in job["policies"].split():
            for s in range(job["first_seed"], job["first_seed"] + job["seeds"]):
                e = job["environment"]
                if policy == "twin":
                    more = gain(stress, e, s) if new and e != "daily_cycle" else 0.0
                    runs.append(_twin(e, s, more, stress, new))
                else:
                    runs.append(_calendar(policy, e, s, stress))
    return runs


def test_rule_check() -> None:
    runs = _rule_runs()
    assert sum(r.policy == "twin" for r in runs) == 192 and len(runs) == 192 + 480
    assert {r.seed for r in runs} == set(RULE_SEEDS)
    assert rulecheck(runs)["go"] is True
    # Nominal conditions: a positive mean is not enough, it has to be clear.
    assert not rulecheck(_rule_runs(lambda c, e, s: 1000.0 if c or s == 411 else 0.0))["go"]
    # Drawn conditions: the mean has to be positive.
    assert not rulecheck(_rule_runs(lambda c, e, s: -1000.0 * (s % 2) if c else 1000.0 + s % 3))["go"]
    # One pattern clearly below zero stops it, whatever the mean.
    assert not rulecheck(_rule_runs(lambda c, e, s: 9000.0 if e == "constant" else -100.0 - s % 3))["go"]
    # A cycling plant that washed on another day: the unit was not recognised as cycling.
    i = next(i for i, r in enumerate(runs) if r.environment == "daily_cycle" and r.whole_cycle)
    changed = rulecheck([*runs[:i], replace(runs[i], wash_days=[40]), *runs[i + 1:]])
    assert not changed["cycling_unchanged"] and not changed["go"]
    for bad, match in ((runs[1:], "missing"), ([*runs, runs[0]], "twice"), (runs[:-1], "missing")):
        with pytest.raises(ValueError, match=match):
            rulecheck(bad)


def test_inputs_are_checked_before_the_test_starts() -> None:
    tuning, dev = _tuning(), _rule_runs()
    chosen, decided = choose(tuning), json.loads(json.dumps(rulecheck(dev)))
    assert check_inputs(chosen, tuning, decided, dev) is True
    with pytest.raises(ValueError, match="frozen calendars"):
        check_inputs({**chosen, "constant": chosen["daily_cycle"] | {"robust": {}}}, tuning, decided, dev)
    with pytest.raises(ValueError, match="missing"):
        check_inputs(chosen, tuning[1:], decided, dev)
    for wrong in ({**decided, "go": False}, {**decided, "go": "true"}):
        with pytest.raises(ValueError, match="wash rule decision"):
            check_inputs(chosen, tuning, wrong, dev)


def test_verdict_puts_a_loss_to_the_updated_calendar_first() -> None:
    assert verdict("positive", "positive") == "Supported."
    assert verdict("positive", "unclear").startswith("Partly supported.")
    assert verdict("unclear", "positive") == verdict("unclear", "unclear") == "Inconclusive."
    for a in ("positive", "unclear", "negative"):
        assert verdict(a, "negative").startswith("Refuted. A calendar updated for prices earns more")
    assert "nobody updated" in verdict("negative", "negative")
    assert "nobody updated" not in verdict("positive", "negative")
    assert verdict("negative", "positive") == "Refuted. The calendar nobody updated earns more than the twin."


def test_outcome_over_load_patterns() -> None:
    def rows(*pairs):
        return {str(i): {"against_zero": z, "mean_gain_usd": m} for i, (z, m) in enumerate(pairs)}

    assert outcome(rows(("above", 5), ("above", 5), ("unclear", 1))) == "positive"
    assert outcome(rows(("above", 5), ("above", 5), ("unclear", -1))) == "unclear"
    assert outcome(rows(("above", 5), ("above", 5), ("below", -5))) == "unclear"
    assert outcome(rows(("below", -5), ("below", -5), ("above", 5))) == "negative"


def _expand(jobs: list[dict]) -> list[tuple]:
    return [
        (p, j["environment"], s, j["stress"])
        for j in jobs
        for p in j["policies"].split()
        for s in range(j["first_seed"], j["first_seed"] + j["seeds"])
    ]


def test_plans_cover_exactly_what_is_read_back() -> None:
    tuning = plan_tuning()
    assert sorted(_expand(tuning)) == sorted((r.policy, r.environment, r.seed, r.stress or "") for r in _tuning())
    test = plan_test(choose(_tuning()), new_rule=True)
    assert sorted(_expand(test)) == sorted((r.policy, r.environment, r.seed, r.stress or "") for r in _test_runs())
    for jobs in (tuning, test):
        assert len({j["name"] for j in jobs}) == len(jobs) <= 256  # GitHub's limit for one matrix
        assert all(j["calendar_hour"] == WASH_HOUR[j["environment"]] for j in jobs)
    assert all(("--whole-cycle --planner on" in j["twin_flags"]) == (j["policies"] == "twin") for j in test)
    assert not any(j["twin_flags"] for j in plan_test(choose(_tuning()), new_rule=False))


def _test_runs(gain=lambda environment, seed: 1000.0 + seed % 7, new: bool = True) -> list[PolicyResult]:
    """The twin earns ``gain`` more than calendar B with drawn conditions, and than A with nominal ones."""

    tuning = _tuning()
    nominal_runs, chosen = [r for r in tuning if r.stress is None], choose(tuning)
    runs = []
    for e in ENVIRONMENTS:
        for s in TEST_SEEDS:
            own = {c: _calendar(c, e, s, DRAWN) for c in CANDIDATES}
            b = own[updated_calendar(nominal_runs, e, _prices(s, DRAWN))]
            a = _calendar(chosen[e]["nominal"]["best"], e, s)
            runs += [*own.values(), a]
            runs.append(_twin(e, s, b.score_usd + gain(e, s), DRAWN, new))
            runs.append(_twin(e, s, a.score_usd + gain(e, s), None, new))
    return runs


def test_report_end_to_end(tmp_path) -> None:
    tuning, runs = _tuning(), _test_runs()
    chosen = choose(tuning)
    decision = report(runs, tuning, chosen, new_rule=True)
    assert decision["against_B"] == "positive" and decision["against_A"] == "positive"
    assert decision["verdict"] == "Supported." and decision["patterns_below_zero"] == []
    row = decision["comparisons"]["B_updated_calendar"]["constant"]
    assert row["mean_gain_usd"] == pytest.approx(1003, abs=1) and row["plants_won"] == row["plants"] == 60
    groups = decision["details"]["constant"]["over_B_by_group"]
    assert groups["good wash"]["plants"] == groups["poor wash"]["plants"] == 30
    assert groups["dear gas"]["plants"] + groups["cheap gas"]["plants"] == 60
    # The same through the command line, from files.
    for name, rows in (("runs", runs), ("tuning-runs", tuning)):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(asdict(r)) + "\n" for r in rows))
    (tmp_path / "rulecheck.json").write_text('{"go": true}')
    adaptivity.main(["choose", str(tmp_path / "tuning-runs.jsonl"), "--out", str(tmp_path / "tuning.json")])
    adaptivity.main(["report", str(tmp_path / "runs.jsonl"), "--tuning", str(tmp_path / "tuning.json"),
                     "--tuning-runs", str(tmp_path / "tuning-runs.jsonl"),
                     "--rulecheck", str(tmp_path / "rulecheck.json"), "--out", str(tmp_path / "out")])
    assert json.loads((tmp_path / "out" / "decisions.json").read_text()) == json.loads(json.dumps(decision))
    assert "not an estimate for a real plant" in (tmp_path / "out" / "decisions.txt").read_text()


def test_report_names_a_pattern_below_zero() -> None:
    tuning = _tuning()
    runs = _test_runs(lambda e, s: (-1000.0 if e == "daily_cycle" else 1000.0) + s % 7)
    decision = report(runs, tuning, choose(tuning), new_rule=True)
    assert decision["against_B"] == "unclear"
    assert "daily_cycle against B" in decision["patterns_below_zero"]


def test_report_refuses_anything_but_the_protocol() -> None:
    tuning, runs = _tuning(), _test_runs()
    chosen = choose(tuning)
    twin = next(i for i, r in enumerate(runs) if r.policy == "twin")
    nominal = next(i for i, r in enumerate(runs) if r.stress is None and r.policy != "twin")
    calendar = next(i for i, r in enumerate(runs) if r.stress == DRAWN and r.policy != "twin")

    def changed(i, **change):
        return [*runs[:i], replace(runs[i], **change), *runs[i + 1:]]

    for bad, match in (
        (runs[1:], "missing"),
        ([*runs, runs[0]], "twice"),
        (changed(twin, whole_cycle=False), "whole_cycle"),
        (changed(twin, planner_horizon_h=48.0), "planner_horizon_h"),
        (changed(calendar, calendar_hour=4), "calendar_hour"),
        (changed(calendar, days=365), "days"),
        (changed(calendar, rolling_year_usd=1.0), "prices"),
        (changed(twin, rolling_year_usd=runs[twin].score_usd + 50_000), "prices"),
        (changed(nominal, rolling_year_usd=runs[nominal].score_usd + 50_000), "prices"),
        (changed(calendar, rolling_year_amounts=None), "rolling year"),
    ):
        with pytest.raises(ValueError, match=match):
            report(bad, tuning, chosen, new_rule=True)
    with pytest.raises(ValueError, match="whole_cycle"):  # the check said no-go, the runs used the new rule
        report(runs, tuning, chosen, new_rule=False)
    other = {**chosen, "constant": {**chosen["constant"], "nominal": {**chosen["constant"]["nominal"], "best": "calendar_90d"}}}
    with pytest.raises(ValueError, match="frozen calendars"):
        report(runs, tuning, other, new_rule=True)
