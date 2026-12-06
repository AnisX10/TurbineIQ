"""Synthetic fuel gas skid and generator readings (plant.auxiliary)."""

from __future__ import annotations

import math

import pytest

from turbineiq.plant.auxiliary import (
    HEATER_SETPOINT_C,
    LUBE_COOLER_APPROACH_K,
    LUBE_OIL_SETPOINT_C,
    PIPELINE_BARG,
    POWER_FACTOR,
    AuxiliaryModel,
)
from turbineiq.plant.sensors import AUX_TAGS, TAGS, SensorModel


def test_running_values_follow_the_operating_point():
    model = AuxiliaryModel()
    low = model.step(1.0, 30.0, 1.4, 22.0)
    high = AuxiliaryModel().step(1.0, 30.0, 2.6, 42.0)
    assert high["FUEL_P"] < low["FUEL_P"] < PIPELINE_BARG
    assert 0 < low["FUEL_VALVE"] < high["FUEL_VALVE"] <= 100
    assert high["GEN_AMPS"] > low["GEN_AMPS"]
    assert high["GEN_PF"] == POWER_FACTOR
    kv, amps = high["GEN_KV"], high["GEN_AMPS"]
    assert math.sqrt(3) * kv * amps * POWER_FACTOR / 1000 == pytest.approx(42.0)
    assert high["GEN_WINDING_T"] > low["GEN_WINDING_T"] > 30.0
    assert high["FUEL_T"] == pytest.approx(HEATER_SETPOINT_C)


def test_temperatures_lag_and_cool_while_offline():
    model = AuxiliaryModel()
    hot = model.step(1.0, 25.0, 2.6, 42.0)
    off = model.step(1.0, 25.0, None, None)
    assert "GEN_AMPS" not in off and "FUEL_VALVE" not in off and "GEN_KV" not in off
    assert 25.0 < off["GEN_WINDING_T"] < hot["GEN_WINDING_T"]
    later = model.step(10.0, 25.0, None, None)
    assert later["GEN_WINDING_T"] == pytest.approx(25.0, abs=0.1)
    assert later["FUEL_P"] == pytest.approx(PIPELINE_BARG)


def test_adding_auxiliary_tags_leaves_the_other_readings_unchanged():
    main = {tag: 10.0 for tag in TAGS if tag not in AUX_TAGS}
    everything = {tag: 10.0 for tag in TAGS}
    plain, extended = SensorModel(seed=9), SensorModel(seed=9)
    for _ in range(5):
        a = plain.measure_subset(main)
        b = extended.measure_subset(everything)
        assert {k: b[k] for k in a} == a
        plain.tick(1.0)
        extended.tick(1.0)


def test_auxiliary_tags_are_labelled_synthetic():
    for tag in AUX_TAGS:
        assert "(synthetic)" in TAGS[tag].description


def test_lube_oil_holds_its_set_point_until_the_ambient_is_too_hot():
    mild = AuxiliaryModel().step(1.0, 25.0, 2.4, 38.0)
    hot = AuxiliaryModel().step(1.0, 50.0, 2.4, 38.0)
    assert mild["LUBE_OIL_T"] == pytest.approx(LUBE_OIL_SETPOINT_C)
    assert hot["LUBE_OIL_T"] == pytest.approx(50.0 + LUBE_COOLER_APPROACH_K)
    model = AuxiliaryModel()
    model.step(1.0, 25.0, 2.4, 38.0)
    cooling = model.step(1.0, 25.0, None, None)["LUBE_OIL_T"]
    assert 25.0 < cooling < LUBE_OIL_SETPOINT_C
