import numpy as np
import pandas as pd
import pytest

from turbineiq.engineering.offdesign import ControlLimits
from turbineiq.plant.degradation import DegradationRates
from turbineiq.twin.advisor import AdvisorConfig
from turbineiq.twin.site import SiteProfile, compressor_inlet_c, wet_bulb_c


def _history(changes=(3000, 7000, 11000), hours=14_000, clean=4.0, rate=0.4):
    hour = np.arange(hours)
    since = hour.copy()
    for change in changes:
        since = np.where(hour >= change, hour - change, since)
    return pd.Series(hour), pd.Series(clean + rate * since / 1000)


def test_generic_profile_changes_nothing() -> None:
    generic = SiteProfile()
    assert generic.advisor_config() == AdvisorConfig()
    assert not generic.has_inlet_cooler
    assert generic.control_limits(ControlLimits(1100.0)).part_load_exhaust_c is None


def test_profile_from_filter_history() -> None:
    hours, dp = _history()
    profile = SiteProfile.from_filter_history(hours, dp, name="test")
    assert profile.filter_clean_dp_mbar == pytest.approx(4.05, abs=0.1)
    assert profile.filter_change_dp_mbar == pytest.approx(5.55, abs=0.15)
    assert profile.filter_loading_mbar_per_1000h == pytest.approx(0.4, abs=0.05)
    config = profile.advisor_config()
    assert config.filter_dp_limit_mbar == profile.filter_change_dp_mbar
    assert config.clean_filter_dp_mbar == profile.filter_clean_dp_mbar


def test_history_without_changes_is_refused() -> None:
    hours = pd.Series(np.arange(5000))
    with pytest.raises(ValueError, match="no filter change"):
        SiteProfile.from_filter_history(hours, pd.Series(4.0 + hours / 10_000))


def test_simulator_rates_follow_the_site_and_stay_linear() -> None:
    profile = SiteProfile(
        filter_clean_dp_mbar=4.0, filter_change_dp_mbar=6.0, filter_loading_mbar_per_1000h=0.3
    )
    rates = profile.degradation_rates()
    assert rates.filter_dp(0) == pytest.approx(4.0)
    assert rates.filter_dp(5000) == pytest.approx(5.5, abs=0.01)
    assert rates.filter_dp_trip_mbar >= DegradationRates().filter_dp_trip_mbar
    assert rates.filter_loading(rates.filter_dp(4321)) == pytest.approx(4321, rel=1e-6)


def test_inlet_cooler_and_isotherm_settings() -> None:
    profile = SiteProfile(
        inlet_cooler_effectiveness=0.85, inlet_cooler_on_above_c=15.0, part_load_exhaust_c=579.0
    )
    assert profile.advisor_config().price_at_compressor_inlet
    cold, hot = profile.compressor_inlet_c([10.0, 32.0], [40.0, 40.0])
    assert cold == 10.0
    assert hot == pytest.approx(32.0 - 0.85 * (32.0 - wet_bulb_c(32.0, 40.0)))
    assert hot == pytest.approx(compressor_inlet_c(32.0, 40.0, 0.85, 15.0))
    assert profile.control_limits(ControlLimits(1100.0)).part_load_exhaust_c == 579.0


def test_profile_round_trips_and_rejects_bad_values(tmp_path) -> None:
    profile = SiteProfile(name="x", filter_clean_dp_mbar=3.0, filter_change_dp_mbar=6.0)
    path = tmp_path / "site.json"
    profile.save(path)
    assert SiteProfile.load(path) == profile
    with pytest.raises(ValueError):
        SiteProfile(filter_clean_dp_mbar=7.0, filter_change_dp_mbar=6.0)
    with pytest.raises(ValueError, match="unknown"):
        SiteProfile.from_dict({"filter_limit": 5})


def test_part_load_holds_the_site_isotherm() -> None:
    import dataclasses

    from turbineiq.engineering.offdesign import Ge6b03OffDesign

    model = Ge6b03OffDesign()
    generic = model.dispatch(36.0, 15.0)
    model.limits = dataclasses.replace(model.limits, part_load_exhaust_c=575.0)
    site = model.dispatch(36.0, 15.0)
    assert site.point.exhaust_temperature_c == pytest.approx(575.0, abs=0.5)
    # A hotter exhaust at the same output needs less air: IGVs close further.
    assert site.igv_closure_deg > generic.igv_closure_deg
    assert (
        site.point.compressor_discharge_pressure_bar
        < generic.point.compressor_discharge_pressure_bar
    )


def test_filter_limit_on_a_week_average_ignores_single_noisy_readings() -> None:
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace

    from turbineiq.twin.advisor import FILTER, Economics, MaintenanceAdvisor

    rng = np.random.default_rng(3)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def first_limit_hour(smoothing_h: float) -> int | None:
        config = AdvisorConfig(filter_dp_limit_mbar=5.57, filter_dp_smoothing_h=smoothing_h)
        advisor = MaintenanceAdvisor(SimpleNamespace(economics=Economics()), config)
        for hour in range(0, 9000, 4):
            true_dp = 4.02 + 0.207 * hour / 1000
            reading = true_dp + rng.normal(0, 0.3)
            time = start + timedelta(hours=hour)
            if advisor._filter_dp_for_limit(time, reading) >= 5.57:
                return hour
        return None

    # The true pressure drop reaches 5.57 mbar at about 7,500 h.
    assert first_limit_hour(0.0) < 6000
    assert 6800 <= first_limit_hour(168.0) <= 7900
    assert FILTER == "filter_change"
