from __future__ import annotations

import pytest

from turbineiq.validation import grid_study as study
from turbineiq.validation.gate5 import STRESS, PolicyResult, plant_rates, run_policy

TUNING = {"constant": {"best": "calendar_45d"}, "daily_cycle": {"best": "calendar_30d"}}


def _run(key: tuple, shift: float = 0.0) -> PolicyResult:
    stress, crews, policy, pattern, seed = key
    twin = policy == "twin"
    energy = 1000.0 + (0.0 if stress == "no_fouling" else -50.0) + (shift + seed % 3 if twin else 0.0)
    return PolicyResult(
        policy=policy, environment=pattern, seed=seed, days=730, net_margin_usd=0.0, energy_mwh=0.0, fuel_gj=0.0,
        washes=0, filter_changes=0, filter_trips=0, direct_cost_usd=0.0, offline_h=0.0, wash_days=[],
        crews=crews, grid="tight_grid", climate="hassi_rmel", stress=stress, planner=twin, whole_cycle=twin,
        calendar_hour=0 if twin else 8, rolling_year_usd=energy,
        rolling_year_amounts={"energy_mwh": energy, "fuel_gj": 11 * energy, "washes": 5.0, "filter_jobs": 1.0},
        energy_by_month_block=[[energy] * 6 for _ in range(12)], online_h_by_month_block=[[100.0] * 6 for _ in range(12)],
    )


def test_the_plan_uses_its_own_seeds_and_never_repeats_a_run() -> None:
    tuning, test = study.expected(study.plan_tuning()), study.expected(study.plan_test(TUNING))
    assert sum(tuning.values()) == 120 and set(tuning.values()) == {1}
    assert set(test.values()) == {1}
    assert {k[-1] for k in tuning} == set(range(5001, 5011))
    assert {k[-1] for k in test} == set(range(6001, 6031))


@pytest.mark.parametrize(("shift", "expected"), [(20.0, "supported"), (-20.0, "refuted"), (-1.0, "inconclusive")])
def test_the_report_applies_the_rule(shift: float, expected: str) -> None:
    runs = [_run(key, shift) for key in study.expected(study.plan_test(TUNING))]
    result = study.report(runs, TUNING)
    assert result["verdict"] == expected
    # Three summer months, two blocks, two years: 3 MWh for each MWh in a cell.
    cost = result["patterns"]["constant"]["fouling_cost"]["tuned"]["peak_mwh"]["mean"]
    assert cost == pytest.approx(-150.0)
    with pytest.raises(ValueError, match="do not match"):
        study.report(runs[:-1], TUNING)


def test_a_peak_gain_paid_with_margin_is_a_trade() -> None:
    assert study.verdict(["above", "above"], ["below", "unclear"]) == "supported, as a trade against margin"
    assert study.verdict(["above", "unclear"], ["above", "above"]) == "inconclusive"


def test_blocks_add_up_and_a_long_stop_takes_a_day() -> None:
    usual = run_policy("calendar_2d", "constant", days=6, seed=7, calendar_hour=8)
    long = run_policy("calendar_2d", "constant", days=6, seed=7, calendar_hour=8, stress=STRESS["long_stop"])
    for run in (usual, long):
        assert sum(map(sum, run.energy_by_month_block)) == pytest.approx(run.energy_mwh, abs=0.1)
        assert sum(map(sum, run.online_h_by_month_block)) == pytest.approx(144 - run.offline_h)
    assert usual.washes == long.washes == 2
    assert (usual.offline_h, long.offline_h) == (16.0, 48.0)
    # Two washes from 08:00 for 8 h: the 08-12 and 12-16 blocks each lose 8 h, all in January.
    assert usual.online_h_by_month_block[0] == [24.0, 24.0, 16.0, 16.0, 24.0, 24.0]


def test_no_fouling_only_removes_the_fouling() -> None:
    clean, usual = plant_rates("constant", 7, stress=STRESS["no_fouling"]), plant_rates("constant", 7)
    assert clean.fouling_flow_asymptote == clean.fouling_efficiency_asymptote == 0.0
    assert clean.filter_loading_mbar_per_h == usual.filter_loading_mbar_per_h
