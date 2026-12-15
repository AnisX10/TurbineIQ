"""Phase 11: named site climates (Hassi R'Mel) and the shared dust calendar."""

from datetime import datetime, timedelta, timezone

import pytest
from conftest_helpers import same_record

from turbineiq.plant.dust import DustClimate, dust_calendar
from turbineiq.plant.simulator import AmbientProfile, PlantSimulator
from turbineiq.plant.site_climate import SITE_CLIMATES, site_climate

UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
HASSI = site_climate("hassi_rmel")


def test_generic_climate_is_the_simulator_default():
    generic = site_climate("generic")
    assert generic.ambient == AmbientProfile()
    assert generic.dust is None
    assert generic.dust_calendar(101, START, 365) is None
    with pytest.raises(ValueError):
        site_climate("nowhere")


def test_hassi_rmel_ambient_matches_the_station_record():
    ambient = HASSI.ambient
    # Station monthly means of daily max / min, 2015-2024: July 39.7 / 27.3 C,
    # January 15.0 / 2.9 C (docs/physics/SITE_CLIMATE.md).
    july = [ambient.temperature_c(datetime(2026, 7, 20, h, tzinfo=UTC)) for h in range(24)]
    january = [ambient.temperature_c(datetime(2026, 1, 15, h, tzinfo=UTC)) for h in range(24)]
    assert max(july) == pytest.approx(39.7, abs=1.5)
    assert min(july) == pytest.approx(27.3, abs=1.5)
    assert max(january) == pytest.approx(15.0, abs=1.5)
    assert min(january) == pytest.approx(2.9, abs=1.5)
    assert 0.91 < ambient.pressure_bar < 0.93  # 794 m


def test_dust_multiplier_averages_one_over_a_year():
    climate = HASSI.dust
    expected = (
        (1 - climate.mean_fraction) * climate.clear_day_multiplier
        + climate.mean_fraction * climate.clear_day_multiplier * climate.dust_day_factor
    )
    assert expected == pytest.approx(1.0)
    calendar = dust_calendar(climate, 101, START, 365)
    mean = sum(calendar.multiplier(START + timedelta(days=d)) for d in range(365)) / 365
    assert mean == pytest.approx(1.0, abs=0.1)  # one draw of a year, near the expectation


def test_dust_calendar_is_seeded_and_follows_the_dust_months():
    a = dust_calendar(HASSI.dust, 101, START, 3650)
    assert a == dust_calendar(HASSI.dust, 101, START, 3650)
    assert a != dust_calendar(HASSI.dust, 102, START, 3650)
    by_month = [0] * 12
    for day in a.dust_days:
        by_month[(START + timedelta(days=day)).month - 1] += 1
    spring = sum(by_month[2:5])  # March to May
    july = by_month[6]
    assert spring > 6 * july


def test_dust_climate_rejects_bad_input():
    with pytest.raises(ValueError):
        DustClimate("x", (0.1,) * 11)
    with pytest.raises(ValueError):
        DustClimate("x", (1.2,) * 12)
    with pytest.raises(ValueError):
        DustClimate("x", (0.1,) * 12, dust_day_factor=0.5)


def _run(**kwargs) -> list:
    sim = PlantSimulator(start=START, step_minutes=240, seed=7, **kwargs)
    return [sim.step() for _ in range(6)]


def test_no_dust_calendar_changes_nothing():
    for (ta, ra), (tb, rb) in zip(_run(), _run(dust=None), strict=True):
        assert same_record(ra, rb)
        assert ta.tags == pytest.approx(tb.tags, rel=1e-12)


def test_dust_days_load_the_filter_and_foul_the_compressor_together():
    all_dust = DustClimate("all", (1.0,) * 12)  # every day dusty: multiplier exactly 1
    no_dust = DustClimate("none", (0.0,) * 12)  # every day clear: multiplier exactly 1
    for climate in (all_dust, no_dust):
        assert dust_calendar(climate, 7, START, 2).multiplier(START) == pytest.approx(1.0)
    half = DustClimate("half", (0.5,) * 12)
    calendar = dust_calendar(half, 7, START, 30)
    dusty = next(d for d in range(30) if d in calendar.dust_days)
    clear = next(d for d in range(30) if d not in calendar.dust_days)
    rate = {}
    for name, day in (("dusty", dusty), ("clear", clear)):
        sim = PlantSimulator(start=START + timedelta(days=day), step_minutes=240, seed=7, dust=calendar)
        before = sim.degradation
        sim.step()
        after = sim.degradation
        rate[name] = (
            after.filter_dp_mbar - before.filter_dp_mbar,
            before.fouling_flow - after.fouling_flow,
        )
    assert rate["dusty"][0] > 3 * rate["clear"][0]  # factor 4
    assert rate["dusty"][1] > 3 * rate["clear"][1]


def test_hassi_rmel_is_hotter_and_thinner_air_lowers_output():
    july = datetime(2026, 7, 20, 10, tzinfo=UTC)
    out = {}
    for name in ("generic", "hassi_rmel"):
        sim = PlantSimulator(start=july, step_minutes=240, seed=7, ambient=SITE_CLIMATES[name].ambient)
        telemetry, _ = sim.step()
        out[name] = telemetry.tags
    assert out["hassi_rmel"]["AMB_P"] < out["generic"]["AMB_P"] - 0.05
    assert out["hassi_rmel"]["DWATT"] < out["generic"]["DWATT"] - 1.0
