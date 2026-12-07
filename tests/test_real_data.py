import numpy as np
import pandas as pd
import pytest

from turbineiq.validation.real_data import (
    LOAD_FRACTIONS,
    ModelTables,
    calibrate,
    compressor_inlet_c,
    filter_changes,
    level_shifts,
    loading_rates,
    predict_base,
    predict_part_load_cdp,
    wet_bulb_c,
)


def _tables() -> ModelTables:
    """A linear stand-in for the off-design model: 45 MW at 15 C, -0.3 MW/K."""

    ambient = np.arange(-10.0, 42.0, 2.0)
    pressure = np.array([0.98, 1.01325, 1.04])
    base = np.empty((3, len(ambient), 3))
    for i, p in enumerate(pressure):
        base[i, :, 0] = (45.0 - 0.3 * (ambient - 15.0)) * p / 1.01325
        base[i, :, 1] = 561.0 + 0.5 * (ambient - 15.0)
        base[i, :, 2] = (12.8 - 0.04 * (ambient - 15.0)) * p / 1.01325
    fractions = np.array(LOAD_FRACTIONS)
    part_ambient = np.arange(-8.0, 41.0, 3.0)
    ratio = np.tile(0.5 + 0.5 * fractions, (len(part_ambient), 1))
    return ModelTables(ambient, pressure, base, part_ambient, fractions, ratio)


def _frame(ambient, humidity=60.0) -> pd.DataFrame:
    ambient = np.asarray(ambient, float)
    return pd.DataFrame({"AT": ambient, "AP": 1013.25, "AH": humidity})


def test_wet_bulb_matches_psychrometric_reference() -> None:
    # 20 C and 50 % RH: wet bulb 13.7 C (Stull 2011 gives 13.7).
    assert wet_bulb_c(20.0, 50.0) == pytest.approx(13.7, abs=0.2)
    assert wet_bulb_c(30.0, 100.0) == pytest.approx(30.0, abs=0.5)


def test_cooler_only_acts_above_its_switch_on_ambient() -> None:
    cold, hot = compressor_inlet_c([10.0, 30.0], [40.0, 40.0], 0.9, 17.0)
    assert cold == 10.0
    assert hot < 30.0 - 0.8 * (30.0 - wet_bulb_c(30.0, 40.0))


def test_calibration_recovers_a_larger_machine() -> None:
    tables = _tables()
    train = _frame(np.linspace(0, 30, 50))
    raw = tables.base_load(train["AT"], train["AP"] / 1000)
    train["TEY"], train["TAT"], train["CDP"] = 3.5 * raw[:, 0], raw[:, 1] - 25, 1.06 * raw[:, 2]
    cal = calibrate(train, tables)
    assert cal.power_scale == pytest.approx(3.5)
    assert cal.cdp_scale == pytest.approx(1.06)
    assert cal.exhaust_offset_k == pytest.approx(-25)
    pred = predict_base(train, tables, cal)
    assert np.allclose(pred["TEY"], train["TEY"])


def test_part_load_cdp_follows_the_load_fraction() -> None:
    tables = _tables()
    frame = _frame([15.0, 15.0])
    cal = calibrate(frame.assign(TEY=45.0, TAT=561.0, CDP=12.8), tables)
    cdp = predict_part_load_cdp(frame.assign(TEY=[45.0, 36.0]), tables, cal)
    assert cdp.iloc[0] == pytest.approx(12.8)
    assert cdp.iloc[1] == pytest.approx(12.8 * (0.5 + 0.5 * 0.8))


def _sawtooth(changes=(3000, 7000), hours=10_000) -> pd.DataFrame:
    hour = np.arange(hours)
    since = hour.copy()
    for change in changes:
        since = np.where(hour >= change, hour - change, since)
    return pd.DataFrame({"hour": hour, "AFDP": 4.0 + 0.4 * since / 1000})


def test_filter_changes_are_found_and_loading_rate_measured() -> None:
    base = _sawtooth()
    events = filter_changes(base)
    assert [round(e["hour"], -3) for e in events] == [3000, 7000]
    assert all(e["before_mbar"] > e["after_mbar"] for e in events)
    rates = loading_rates(base, events)
    assert rates and all(r == pytest.approx(0.4, abs=0.05) for r in rates)


def test_level_shift_reports_one_lasting_step() -> None:
    hours = pd.Series(np.arange(12_000))
    residual = pd.Series(np.where(hours >= 6000, 6.0, 0.0)) + np.random.default_rng(1).normal(
        0, 0.5, len(hours)
    )
    shifts = level_shifts(residual, hours)
    assert len(shifts) == 1
    assert abs(shifts[0]["hour"] - 6000) <= 1000
    assert shifts[0]["after"] - shifts[0]["before"] == pytest.approx(6.0, abs=1.5)
