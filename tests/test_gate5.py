from dataclasses import replace
from types import SimpleNamespace

import pytest

from turbineiq.engineering.offdesign import HealthState
from turbineiq.plant.degradation import DegradationRates
from turbineiq.twin.site import SiteProfile
from turbineiq.validation.gate5 import PolicyResult, plant_rates, summarise


def test_each_seed_draws_its_own_plant_and_policies_share_it() -> None:
    a, b = plant_rates("constant", 101), plant_rates("constant", 102)
    assert a == plant_rates("constant", 101)  # paired comparison: same plant per seed
    assert a != b
    assert a.dust_season is None
    dusty = plant_rates("dust_season", 101)
    first, last, multiplier = dusty.dust_season
    assert last - first == 90 and 2.0 <= multiplier <= 4.0
    # Apart from the season, a seed's plant is the same in every environment.
    assert dusty.fouling_time_constant_h == a.fouling_time_constant_h
    assert 0.08 <= a.wash_residual_fraction <= 0.25
    assert a.filter_dp_trip_mbar == DegradationRates().filter_dp_trip_mbar


def _result(policy, seed, margin, environment="constant"):
    return PolicyResult(policy, environment, seed, 365, margin, 0, 0, 0, 0, 0, 0, 0, [])


def test_summary_pairs_seeds_and_passes_on_the_mean() -> None:
    results = [
        _result("twin", 1, 100.0),
        _result("calendar_30d", 1, 90.0),
        _result("calendar_60d", 1, 120.0),
        _result("twin", 2, 100.0),
        _result("calendar_30d", 2, 105.0),
        _result("calendar_60d", 2, 95.0),
    ]
    summary = summarise(results)["constant"]
    assert summary["calendar_30d"]["gains_usd"] == [10.0, -5.0]
    assert summary["calendar_30d"]["seeds_won"] == 1
    assert summary["calendar_30d"]["mean_gain_usd"] == 2.0
    assert summary["calendar_60d"]["min_gain_usd"] == -20.0
    assert summary["verdict"] == "pass"


def test_site_profile_sets_the_plant_filter_and_the_calendar_limit() -> None:
    from turbineiq.twin.site import SiteProfile
    from turbineiq.validation.gate5 import run_policy

    site = SiteProfile(
        filter_clean_dp_mbar=4.0, filter_change_dp_mbar=4.2, filter_loading_mbar_per_1000h=2.0
    )
    rates = plant_rates("constant", 101, site)
    assert rates.filter_clean_dp_mbar == 4.0
    assert rates.filter_dp(1000) < rates.filter_clean_dp_mbar + 5  # linear, no cake
    # The filter reaches the site's 4.2 mbar limit within ~100-200 h, so the
    # calendar policy changes it at least once in 20 days.
    result = run_policy("calendar_30d", "constant", days=20, seed=101, site=site)
    assert result.filter_changes >= 1 and result.filter_trips == 0


def test_stress_keeps_the_seed_plant_and_moves_one_assumption() -> None:
    from turbineiq.validation.gate5 import STRESS

    base = plant_rates("constant", 7)
    fast = plant_rates("constant", 7, stress=STRESS["fast_fouling"])
    poor = plant_rates("constant", 7, stress=STRESS["poor_wash"])
    assert fast.fouling_time_constant_h == base.fouling_time_constant_h / 2
    assert fast.fouling_flow_asymptote == base.fouling_flow_asymptote * 1.5
    assert fast.filter_loading_mbar_per_h == base.filter_loading_mbar_per_h
    assert 0.30 <= poor.wash_residual_fraction <= 0.50
    assert poor.fouling_time_constant_h == base.fouling_time_constant_h
    assert plant_rates("constant", 7, stress=STRESS["base"]) == base


def test_paired_intervals_are_95_percent_and_reproducible() -> None:
    from turbineiq.validation.gate5 import paired_intervals

    gains = [10.0, -5.0, 20.0, 3.0, 8.0]
    out = paired_intervals(gains)
    low, high = out["mean_gain_ci95_usd"]
    # mean 7.2, sd 9.20, t(0.975, 4) = 2.776: half-width 11.4
    assert (low, high) == (-4.0, 19.0)
    b_low, b_high = out["mean_gain_boot95_usd"]
    assert low <= b_low < 7.2 < b_high <= high  # bootstrap is narrower here
    assert out == paired_intervals(gains)  # fixed seed
    assert out["median_gain_usd"] == 8.0
    assert paired_intervals([1.0])["mean_gain_ci95_usd"] is None


def test_climate_option_runs_and_is_recorded() -> None:
    from turbineiq.validation.gate5 import run_policy

    result = run_policy("calendar_30d", "constant", days=3, seed=101, climate="hassi_rmel")
    assert result.climate == "hassi_rmel"
    assert result.energy_mwh > 0
    plain = run_policy("calendar_30d", "constant", days=3, seed=101)
    assert plain.climate is None
    assert result.energy_mwh < plain.energy_mwh  # thinner air at 794 m


def test_summary_ranks_calendars_and_compares_with_hindsight() -> None:
    results = [
        _result("twin", 1, 100.0),
        _result("calendar_20d", 1, 80.0),
        _result("calendar_45d", 1, 95.0),
        _result("calendar_120d", 1, 70.0),
        _result("twin", 2, 100.0),
        _result("calendar_20d", 2, 104.0),
        _result("calendar_45d", 2, 90.0),
        _result("calendar_120d", 2, 60.0),
    ]
    summary = summarise(results)["constant"]
    assert summary["calendar_45d"]["gains_usd"] == [5.0, 10.0]
    # Means: 20 d 92, 45 d 92.5, 120 d 65 -> 45 d is the tuned choice.
    assert summary["best_calendar"] == "calendar_45d"
    assert summary["calendar_seeds"] == 2
    hindsight = summary["hindsight"]
    assert hindsight["interval_by_seed"] == {"1": "calendar_45d", "2": "calendar_20d"}
    assert hindsight["gains_usd"] == [5.0, -4.0]
    assert summary["verdict"] == "FAIL"  # no 30-day calendar: the gate has no reference


def test_tie_between_calendars_picks_the_shorter_interval() -> None:
    results = [_result("calendar_90d", 1, 50.0), _result("calendar_30d", 1, 50.0)]
    assert summarise(results)["constant"]["best_calendar"] == "calendar_30d"


def test_policies_option_knows_every_candidate_interval() -> None:
    from turbineiq.validation.gate5 import CALENDAR_INTERVALS_D, KNOWN_POLICIES, POLICIES

    assert CALENDAR_INTERVALS_D == (20, 30, 45, 60, 90, 120)
    assert set(POLICIES) <= set(KNOWN_POLICIES)
    assert "calendar_120d" in KNOWN_POLICIES


def test_tuning_picks_calendar_per_constraint_and_planner_horizon() -> None:
    from dataclasses import replace

    from turbineiq.validation.tuning import choose

    def r(policy, seed, margin, crews=None, horizon=None):
        base = _result(policy, seed, margin, "daily_cycle")
        planner = policy == "twin" and horizon is not None
        return replace(base, crews=crews, planner=planner, planner_horizon_h=horizon)

    results = [
        r("calendar_30d", 1, 10.0), r("calendar_45d", 1, 12.0),
        r("calendar_30d", 2, 10.0), r("calendar_45d", 2, 9.0),
        r("calendar_30d", 1, 5.0, "day_crew"), r("calendar_60d", 1, 7.0, "day_crew"),
        r("twin", 1, 20.0, "day_crew", 48.0), r("twin", 1, 20.0, "day_crew", 96.0),
        r("twin", 1, 19.0, "day_crew", 168.0),
    ]
    chosen = choose(results)["daily_cycle"]
    assert chosen["calendar_tuned"]["C0"]["best"] == "calendar_45d"  # 10.5 vs 10.0
    assert chosen["calendar_tuned"]["C1"]["best"] == "calendar_60d"
    assert chosen["calendar_tuned"]["C2"]["best"] == "calendar_60d"
    assert chosen["planner_horizon_h"]["best"] == 96.0  # tie with 48 h goes to the default


def _sawtooth(interval_d: int, days: int, cost: float = 600.0, growth: float = 1.0) -> list[float]:
    """Cumulative net margin of a calendar: 100 a day, less a loss that grows until each wash."""

    total, out = 0.0, []
    for day in range(days):
        age = day % interval_d
        if day and age == 0:
            total -= cost
        total += 100.0 - growth * age
        out.append(total)
    return out


def test_rolling_year_removes_the_day_360_penalty() -> None:
    """Every candidate interval divides 360, so a 365-day score ends just after a paid wash."""

    from turbineiq.validation.gate5 import CALENDAR_INTERVALS_D, rolling_year_margin

    fixed, rolling = {}, {}
    for interval in CALENDAR_INTERVALS_D:
        steady = 365 * (100.0 - (interval - 1) / 2 - 600.0 / interval)  # whole cycles
        fixed[interval] = _sawtooth(interval, 365)[-1] - steady
        rolling[interval] = rolling_year_margin(_sawtooth(interval, 730)) - steady
    assert max(abs(e) for e in rolling.values()) < 0.1 * 600.0  # a tenth of one wash
    assert max(abs(e) for e in fixed.values()) > 0.4 * 600.0
    with pytest.raises(ValueError):
        rolling_year_margin([1.0] * 364)


def test_rolling_year_of_a_single_year_is_its_net_margin() -> None:
    from turbineiq.validation.gate5 import rolling_year_margin

    daily = _sawtooth(30, 365)
    assert rolling_year_margin(daily) == pytest.approx(daily[-1])
    stored = _result("twin", 1, 5.0)
    assert stored.score_usd == 5.0
    assert replace(stored, rolling_year_usd=7.0).score_usd == 7.0


def test_resume_never_mixes_settings() -> None:
    from argparse import Namespace

    from turbineiq.validation.gate5 import _same_settings, site_key

    args = Namespace(crews=None, grid=None, climate=None, stress=None, rolling_year=False,
                     planner="auto", planner_horizon_h=None, calendar_hour=0, whole_cycle=False)
    site = SiteProfile(name="a site")
    stored = _result("twin", 1, 0.0)
    assert _same_settings(stored, args, None)
    assert not _same_settings(stored, args, site)
    assert _same_settings(replace(stored, site=site_key(site)), args, site)
    assert site_key(site) != site_key(SiteProfile(name="a site", filter_change_dp_mbar=site.filter_change_dp_mbar + 1))
    assert not _same_settings(stored, Namespace(**{**vars(args), "stress": "fast_fouling"}), None)
    assert not _same_settings(stored, Namespace(**{**vars(args), "rolling_year": True}), None)
    # A crew-limited twin run without its planner is not the default (auto) run.
    crewed = Namespace(**{**vars(args), "crews": "day_crew"})
    assert not _same_settings(replace(stored, crews="day_crew", planner=False), crewed, None)
    assert _same_settings(replace(stored, crews="day_crew", planner=True, planner_horizon_h=96.0), crewed, None)
    # The wash hour matters to calendars only, the wash rule to the twin only.
    at_eight = Namespace(**{**vars(args), "calendar_hour": 8, "whole_cycle": True})
    calendar = _result("calendar_30d", 1, 0.0)
    assert not _same_settings(calendar, at_eight, None)
    assert _same_settings(replace(calendar, calendar_hour=8), at_eight, None)
    assert not _same_settings(stored, at_eight, None)
    assert _same_settings(replace(stored, whole_cycle=True), at_eight, None)


def test_drawn_conditions_stay_in_range_and_keep_the_seed_plant() -> None:
    from turbineiq.validation.gate5 import drawn_conditions

    drawn = [drawn_conditions(seed) for seed in range(301, 401)]
    assert drawn[0] == drawn_conditions(301) and drawn[0] != drawn[1]
    for seed, d in enumerate(drawn, start=301):
        assert 0.5 <= d.fouling_speed <= 2.0 and 0.5 <= d.fouling_depth <= 1.5
        gas, power = d.economics["fuel_price_per_gj"], d.economics["power_price_per_mwh"]
        assert 2.85 <= gas <= 8.0 and 12.0 <= power - 11 * gas <= 40.0
        assert 10_000 <= d.economics["wash_direct_cost"] <= 30_000
        base, changed = plant_rates("dust_season", seed), plant_rates("dust_season", seed, stress=d)
        assert changed.dust_season == base.dust_season
        assert changed.filter_loading_mbar_per_h == base.filter_loading_mbar_per_h
        assert changed.fouling_time_constant_h == base.fouling_time_constant_h / d.fouling_speed
    assert sum(d.wash_residual == (0.30, 0.50) for d in drawn) == 50


class _LinearTurbine:
    """Straight-line stand-in for the TESPy model, so that a simulated year takes seconds."""

    def __init__(self, *args, **kwargs) -> None:
        self.apply_health(HealthState())

    def apply_health(self, health) -> None:
        self.loss = -health.compressor_flow_delta - health.compressor_efficiency_delta

    def base_load(self, ambient_c, ambient_bar=1.0):
        return self._at(45.0 * (1 - self.loss) - 0.2 * (ambient_c - 15))

    def dispatch(self, load_mw, ambient_c, ambient_bar=1.0):
        return self._at(load_mw)

    def _at(self, mw):
        point = SimpleNamespace(
            net_output_mw=mw,
            fuel_mass_flow_kg_s=0.6 + 0.05 * mw * (1 + self.loss),
            compressor_discharge_pressure_bar=12.0,
            compressor_discharge_temperature_c=350.0,
            exhaust_temperature_c=550.0,
            compressor_inlet_temperature_c=20.0,
            firing_temperature_c=1100.0,
            net_efficiency_lhv=0.3,
        )
        return SimpleNamespace(point=point, igv_closure_deg=0.0, mode="base")


def test_calendar_runs_can_be_repriced(monkeypatch) -> None:
    from turbineiq.twin.advisor import Economics
    from turbineiq.validation.gate5 import Stress, reprice, run_policy

    monkeypatch.setattr("turbineiq.plant.simulator.Ge6b03OffDesign", _LinearTurbine)
    dear = {"fuel_price_per_gj": 8.0, "power_price_per_mwh": 110.0, "wash_direct_cost": 30_000.0}
    runs = [
        run_policy("calendar_90d", "daily_cycle", days=366, seed=7, rolling_year=True, stress=stress)
        for stress in (None, Stress("dear", economics=dear))
    ]
    assert runs[0].wash_days == runs[1].wash_days and runs[0].washes == 4
    assert reprice(runs[0], Economics()) == pytest.approx(runs[0].rolling_year_usd, abs=1.0)
    assert reprice(runs[0], Economics(**dear)) == pytest.approx(runs[1].rolling_year_usd, abs=1.0)
    with pytest.raises(ValueError, match="twin"):
        reprice(replace(runs[0], policy="twin"), Economics())


def test_calendar_hour_sets_when_washes_start() -> None:
    from turbineiq.validation.gate5 import run_policy

    noon = run_policy("calendar_2d", "constant", days=5, seed=7, calendar_hour=12)
    assert noon.calendar_hour == 12
    assert noon.washes == 2 and noon.wash_days == [2, 4]
    assert run_policy("calendar_2d", "constant", days=5, seed=7).wash_days == [2, 4]


def test_policy_names_are_checked() -> None:
    import argparse

    from turbineiq.validation.gate5 import _policy

    for name in ("twin", "calendar_40d", "calendar_45d"):
        assert _policy(name) == name
    for name in ("calendar_0d", "calendar_45", "twins"):
        with pytest.raises(argparse.ArgumentTypeError):
            _policy(name)
