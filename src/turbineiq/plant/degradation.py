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
    # Inlet filter loading (desert dust loads filters quickly).
    filter_clean_dp_mbar: float = 5.0
    filter_loading_mbar_per_h: float = 0.006
    filter_dp_max_mbar: float = 25.0
    # Optional dust season: (first day of year, last day of year, multiplier
    # on fouling and filter loading rates). None = the same all year.
    dust_season: tuple[int, int, float] | None = None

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
    periods); wear is unaffected.
    """

    if fired_hours < 0:
        raise ValueError("fired_hours must be non-negative")
    if fired_hours == 0:
        return state
    decay = math.exp(-fired_hours * environment_multiplier / rates.fouling_time_constant_h)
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
        filter_dp_mbar=min(
            rates.filter_dp_max_mbar,
            state.filter_dp_mbar
            + rates.filter_loading_mbar_per_h * fired_hours * environment_multiplier,
        ),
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
