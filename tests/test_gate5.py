from turbineiq.plant.degradation import DegradationRates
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
