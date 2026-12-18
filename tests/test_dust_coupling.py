"""Filter penetration: the filter decides how much dust fouls the compressor (docs/physics/FILTER_PENETRATION.md)."""

from __future__ import annotations

import math

import pytest

from turbineiq.plant.degradation import (
    DegradationRates,
    DegradationState,
    advance,
    filter_change,
)

COUPLED = DegradationRates(filter_efficiency_clean=0.97, filter_efficiency_caked=0.995)


def _run(
    state: DegradationState, rates: DegradationRates, hours: float, step: float = 0.5, multiplier: float = 1.0
) -> DegradationState:
    for _ in range(round(hours / step)):
        state = advance(state, step, rates, multiplier)
    return state


def test_off_by_default_and_unchanged():
    rates = DegradationRates()
    assert not rates.filter_coupling
    assert rates.penetration_factor(0.0) == 1.0
    # The fouling update is exactly the one before the coupling existed.
    state = DegradationState(fouling_flow=-0.01, filter_dp_mbar=12.0)
    out = advance(state, 0.5, rates, 3.0)
    decay = math.exp(-0.5 * 3.0 / rates.fouling_time_constant_h)
    expected = rates.fouling_flow_asymptote + (-0.01 - rates.fouling_flow_asymptote) * decay
    assert out.fouling_flow == expected
    assert out.filter_dp_mbar == rates.filter_dp(rates.filter_loading(12.0) + 1.5)


def test_efficiency_rises_as_the_cake_builds():
    assert COUPLED.filter_efficiency(0.0) == pytest.approx(0.97)
    assert COUPLED.filter_efficiency(1e6) == pytest.approx(0.995)
    effs = [COUPLED.filter_efficiency(m) for m in (0, 500, 1000, 2000, 4000)]
    assert effs == sorted(effs)
    # A clean filter lets 3 % through, three times the reference 1 %.
    assert COUPLED.penetration_factor(0.0) == pytest.approx(3.0)


def test_fresh_filter_fouls_the_compressor_faster():
    clean = DegradationState(filter_dp_mbar=COUPLED.filter_clean_dp_mbar)
    caked = DegradationState(filter_dp_mbar=COUPLED.filter_dp(2500.0))
    assert _run(clean, COUPLED, 200).fouling_flow < _run(caked, COUPLED, 200).fouling_flow


def test_early_filter_change_costs_compressor_fouling():
    start = DegradationState()
    half = _run(start, COUPLED, 1000)
    kept = _run(half, COUPLED, 500)
    changed = _run(filter_change(half, COUPLED), COUPLED, 500)
    # Lower pressure drop after the change, but more dust reached the compressor.
    assert changed.filter_dp_mbar < kept.filter_dp_mbar
    assert changed.fouling_flow < kept.fouling_flow


def test_dust_storm_scales_both():
    calm = _run(DegradationState(), COUPLED, 100)
    storm = _run(DegradationState(), COUPLED, 100, multiplier=4.0)
    assert storm.fouling_flow < calm.fouling_flow
    assert storm.filter_dp_mbar > calm.filter_dp_mbar


def test_penetration_multiplies_the_dust_day_multiplier():
    from datetime import datetime

    from turbineiq.plant.dust import DustCalendar, DustClimate

    climate = DustClimate("test", (0.2,) * 12, dust_day_factor=4.0)
    origin = datetime(2026, 1, 1)
    calendar = DustCalendar(climate, origin, frozenset({1}))
    clear, dusty = calendar.multiplier(origin), calendar.multiplier(datetime(2026, 1, 2))
    assert dusty == pytest.approx(4.0 * clear)

    state = DegradationState(fouling_flow=-0.01, filter_dp_mbar=COUPLED.filter_clean_dp_mbar)
    penetration = COUPLED.penetration_factor(COUPLED.filter_loading(state.filter_dp_mbar))
    for multiplier in (clear, dusty):
        out = advance(state, 0.5, COUPLED, multiplier)
        # Fouling: dust-day multiplier x penetration. Filter loading: the dust-day multiplier alone.
        decay = math.exp(-0.5 * multiplier * penetration / COUPLED.fouling_time_constant_h)
        expected = COUPLED.fouling_flow_asymptote + (-0.01 - COUPLED.fouling_flow_asymptote) * decay
        assert out.fouling_flow == pytest.approx(expected, rel=1e-12)
        assert out.filter_dp_mbar == pytest.approx(
            COUPLED.filter_dp(COUPLED.filter_loading(state.filter_dp_mbar) + 0.5 * multiplier)
        )
    # Off by default: a dust day behaves exactly as plant.dust alone makes it.
    plain = DegradationRates()
    out = advance(state, 0.5, plain, dusty)
    decay = math.exp(-0.5 * dusty / plain.fouling_time_constant_h)
    assert out.fouling_flow == plain.fouling_flow_asymptote + (-0.01 - plain.fouling_flow_asymptote) * decay


@pytest.mark.parametrize(
    "kwargs",
    [
        {"filter_efficiency_clean": 0.99, "filter_efficiency_caked": 0.97},
        {"filter_efficiency_clean": 0.9, "filter_efficiency_caked": 1.0},
        {"filter_efficiency_reference": 1.0},
    ],
)
def test_rejects_bad_efficiencies(kwargs):
    with pytest.raises(ValueError):
        DegradationRates(**kwargs)
