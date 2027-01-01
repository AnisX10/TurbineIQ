"""Forecast of compressor fouling and the extra fuel it costs, if nobody washes.

    loss(h) = loss now + rate now * T * (1 - exp(-h / T))

Fouling slows down as it builds up, and the rate itself is uncertain, so a straight line from
today's rate overshoots. ``T`` damps the line. It is a fixed setting per horizon, chosen on
development plants (``SETTINGS``), and not fitted to the plant at hand.

The range is the filter's own standard deviation carried forward, times a factor per horizon
set on development plants to hold the truth 90 % of the time. It held it less often in a dust
season at 30 days (``docs/validation/fouling-forecast/README.md``).

A wash or a change of dust in the air within the horizon is not foreseen.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

# Horizon in hours: damping time in hours, range factors for flow and for fuel. From
# docs/validation/fouling-forecast/summary.json.
SETTINGS = {168.0: (150.0, (1.157, 1.150)), 720.0: (600.0, (1.268, 1.262))}


@dataclass(frozen=True)
class FoulingForecast:
    horizon_h: float
    flow_delta: float  # relative change of compressor flow capacity against clean
    efficiency_delta: float
    fuel_rise_pct: float  # fuel per MWh against clean, from compressor fouling only
    fuel_half_width_pct: float  # 90 % range
    flow_half_width: float


def forecast(
    mean: np.ndarray,
    covariance: np.ndarray,
    horizon_h: float,
    fuel_sensitivity: np.ndarray,
    range_factors: tuple[float, float] | None = None,
    damping_h: float | None = None,
) -> FoulingForecast:
    """``mean`` and ``covariance`` come from ``HealthEstimator.fouling_state``.

    ``fuel_sensitivity`` is the percent rise of fuel per MWh for a unit change of flow and of
    efficiency (negative numbers). ``range_factors`` multiply the standard deviation of flow
    and of fuel. Both settings come from ``SETTINGS``; give both for any other horizon.
    """

    if damping_h is None or range_factors is None:
        if horizon_h not in SETTINGS:
            raise ValueError(f"no settings for {horizon_h} h: give damping_h and range_factors")
        default_damping, default_factors = SETTINGS[horizon_h]
        damping_h = default_damping if damping_h is None else damping_h
        range_factors = default_factors if range_factors is None else range_factors

    reach = damping_h * (1.0 - np.exp(-horizon_h / damping_h))
    step = np.hstack([np.eye(2), np.eye(2) * reach])
    health, spread = step @ mean, step @ covariance @ step.T
    return FoulingForecast(
        horizon_h=float(horizon_h),
        flow_delta=float(health[0]),
        efficiency_delta=float(health[1]),
        fuel_rise_pct=float(fuel_sensitivity @ health),
        fuel_half_width_pct=float(
            range_factors[1] * np.sqrt(fuel_sensitivity @ spread @ fuel_sensitivity)
        ),
        flow_half_width=float(range_factors[0] * np.sqrt(spread[0, 0])),
    )
