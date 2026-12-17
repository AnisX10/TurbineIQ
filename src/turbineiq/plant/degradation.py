"""Hidden degradation of the simulated unit.

Rates are illustrative assumptions chosen to give visible effects within a
simulated season (recoverable compressor fouling of a few percent output over
weeks, slow non-recoverable wear, a steadily loading inlet filter). They are
not 6B.03 field data.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from turbineiq.engineering.offdesign import HealthState


@dataclass(frozen=True)
class DegradationRates:
    # Recoverable compressor fouling approaches these asymptotes exponentially.
    fouling_flow_asymptote: float = -0.035
    fouling_efficiency_asymptote: float = -0.025
    fouling_time_constant_h: float = 1200.0
    # Fraction of fouling left after an offline wash.
    wash_residual_fraction: float = 0.15
    # Non-recoverable wear, linear per 1000 fired hours.
    compressor_efficiency_wear_per_kh: float = -0.0004
    turbine_efficiency_wear_per_kh: float = -0.0006
    # Inlet filter loading (desert dust loads filters quickly). Pressure drop
    # against dust held, in clean-equivalent fired hours m:
    #     dP = clean + s * m_c * (exp(m / m_c) - 1)
    # Depth loading first (slope s), then a dust cake that makes dP climb
    # faster and faster. With these values the filter reaches the common
    # 20 mbar alarm after about 2500 h, as the earlier linear model did, but
    # 30 mbar about 800 h later instead of 1700 h. Shape and values are
    # assumptions, not a vendor curve.
    filter_clean_dp_mbar: float = 5.0
    filter_loading_mbar_per_h: float = 0.003
    filter_cake_h: float = 2000.0
    # Protection: at this pressure drop the unit trips and the filter must be
    # changed (an unplanned outage; see the simulator).
    filter_dp_trip_mbar: float = 35.0
    # Optional dust season: (first day of year, last day of year, multiplier
    # on fouling and filter loading rates). None = the same all year.
    dust_season: tuple[int, int, float] | None = None
    # Optional coupling of the filter to the compressor (see docs/physics/FILTER_PENETRATION.md).
    # The same dust (environment multiplier, including plant.dust dust days) feeds both: the
    # filter catches a fraction (its efficiency), the rest reaches the compressor and fouls
    # it. A filter catches more as its dust cake builds:
    #     eff(m) = caked - (caked - clean) * exp(-m / filter_cake_h)
    # and the fouling rate scales with (1 - eff(m)) / (1 - reference). With both
    # efficiencies at 0 the coupling is off and fouling is independent of the filter, as
    # before. Values are assumptions for a static filter house, not a vendor curve.
    filter_efficiency_clean: float = 0.0
    filter_efficiency_caked: float = 0.0
    filter_efficiency_reference: float = 0.99

    def __post_init__(self) -> None:
        if self.filter_coupling:
            clean, caked = self.filter_efficiency_clean, self.filter_efficiency_caked
            if not 0.0 < clean <= caked < 1.0:
                raise ValueError("filter efficiencies need 0 < clean <= caked < 1")
        if not 0.0 < self.filter_efficiency_reference < 1.0:
            raise ValueError("filter_efficiency_reference must be between 0 and 1")

    @property
    def filter_coupling(self) -> bool:
        return self.filter_efficiency_clean > 0.0 or self.filter_efficiency_caked > 0.0

    def filter_efficiency(self, loading_h: float) -> float:
        """Fraction of the incoming dust the filter catches at a given loading."""

        if not self.filter_coupling:
            return self.filter_efficiency_reference
        clean, caked = self.filter_efficiency_clean, self.filter_efficiency_caked
        return caked - (caked - clean) * math.exp(-max(loading_h, 0.0) / self.filter_cake_h)

    def penetration_factor(self, loading_h: float) -> float:
        """Dust reaching the compressor, relative to a filter at the reference efficiency."""

        if not self.filter_coupling:
            return 1.0
        return (1.0 - self.filter_efficiency(loading_h)) / (1.0 - self.filter_efficiency_reference)

    def filter_dp(self, loading_h: float) -> float:
        s, m_c = self.filter_loading_mbar_per_h, self.filter_cake_h
        return self.filter_clean_dp_mbar + s * m_c * math.expm1(max(loading_h, 0.0) / m_c)

    def filter_loading(self, dp_mbar: float) -> float:
        """Dust held (clean-equivalent hours) for a pressure drop; inverse of filter_dp."""

        s, m_c = self.filter_loading_mbar_per_h, self.filter_cake_h
        rise = max(dp_mbar - self.filter_clean_dp_mbar, 0.0)
        return m_c * math.log1p(rise / (s * m_c))

    def season_multiplier(self, day_of_year: int) -> float:
        if self.dust_season is None:
            return 1.0
        first, last, multiplier = self.dust_season
        return multiplier if first <= day_of_year <= last else 1.0


DEFAULT_RATES = DegradationRates()


@dataclass(frozen=True)
class DegradationState:
    fouling_flow: float = 0.0
    fouling_efficiency: float = 0.0
    compressor_wear: float = 0.0
    turbine_wear: float = 0.0
    filter_dp_mbar: float = 5.0
    fired_hours: float = 0.0

    def health(self) -> HealthState:
        return HealthState(
            compressor_flow_delta=self.fouling_flow,
            compressor_efficiency_delta=self.fouling_efficiency + self.compressor_wear,
            turbine_efficiency_delta=self.turbine_wear,
            inlet_pressure_loss_mbar=self.filter_dp_mbar,
        )


def advance(
    state: DegradationState,
    fired_hours: float,
    rates: DegradationRates = DEFAULT_RATES,
    environment_multiplier: float = 1.0,
) -> DegradationState:
    """Evolve degradation over ``fired_hours`` of operation.

    ``environment_multiplier`` speeds up fouling and filter loading (dusty
    periods); wear is unaffected. With the filter coupling on, the fouling rate
    also follows the dust the filter lets through, taken at the start of the
    interval (steps are short against the filter's time scale).
    """

    if fired_hours < 0:
        raise ValueError("fired_hours must be non-negative")
    if fired_hours == 0:
        return state
    loading = rates.filter_loading(state.filter_dp_mbar)
    fouling_dust = environment_multiplier * rates.penetration_factor(loading)
    decay = math.exp(-fired_hours * fouling_dust / rates.fouling_time_constant_h)
    flow = (
        rates.fouling_flow_asymptote + (state.fouling_flow - rates.fouling_flow_asymptote) * decay
    )
    eff = (
        rates.fouling_efficiency_asymptote
        + (state.fouling_efficiency - rates.fouling_efficiency_asymptote) * decay
    )
    return DegradationState(
        fouling_flow=flow,
        fouling_efficiency=eff,
        compressor_wear=state.compressor_wear
        + rates.compressor_efficiency_wear_per_kh * fired_hours / 1000.0,
        turbine_wear=state.turbine_wear
        + rates.turbine_efficiency_wear_per_kh * fired_hours / 1000.0,
        # The pressure drop is the state: recover the dust held, add, convert back.
        filter_dp_mbar=rates.filter_dp(loading + fired_hours * environment_multiplier),
        fired_hours=state.fired_hours + fired_hours,
    )


def offline_wash(
    state: DegradationState, rates: DegradationRates = DEFAULT_RATES
) -> DegradationState:
    """Remove most recoverable fouling. Wear is not recovered."""

    return replace(
        state,
        fouling_flow=state.fouling_flow * rates.wash_residual_fraction,
        fouling_efficiency=state.fouling_efficiency * rates.wash_residual_fraction,
    )


def filter_change(
    state: DegradationState, rates: DegradationRates = DEFAULT_RATES
) -> DegradationState:
    return replace(state, filter_dp_mbar=rates.filter_clean_dp_mbar)
