"""The advisor prices the compressor fouling a filter change brings (Phase 11b, step 1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from turbineiq.plant.degradation import DegradationRates
from turbineiq.twin.advisor import (
    FILTER,
    WASH,
    AdvisorConfig,
    Economics,
    MaintenanceAdvisor,
    Sensitivity,
)
from turbineiq.twin.estimator import UPDATED, HealthEstimate

pytestmark = pytest.mark.filterwarnings("ignore::FutureWarning")

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
GRADIENT = np.array([1000.0, 2000.0, 4000.0])
COUPLED = DegradationRates(filter_efficiency_clean=0.97, filter_efficiency_caked=0.995)
SLOPE = 0.01 / 500  # fouling per hour, flow and eta_c


class StubLossModel:
    def __init__(self, margin_per_h=800.0, per_mbar=2.0):
        self.economics = Economics()
        self._sens = Sensitivity(margin_per_h, GRADIENT, per_mbar)

    def sensitivity(self, ambient_c, ambient_bar, load_mw=None):
        return self._sens

    def downtime_cost(self, hours, ambient_c, ambient_bar, load_mw=None):
        return self._sens.margin_per_h * hours


def _estimate(hour, fouling):
    return HealthEstimate(
        time=START + timedelta(hours=hour),
        status=UPDATED,
        mean={
            "compressor_flow_delta": fouling,
            "compressor_efficiency_delta": fouling,
            "turbine_efficiency_delta": 0.0,
        },
        std=dict.fromkeys(("a", "b", "c"), 0.001),
    )


def _tags(dp):
    return {"AMB_T": 25.0, "AMB_P": 0.995, "FILTER_DP": dp, "IGV": 0.0, "DWATT": 42.0}


def _advisor(penetration=None, limit=30.0):
    config = AdvisorConfig(
        loss_smoothing_h=1, filter_penetration=penetration, filter_dp_limit_mbar=limit
    )
    return MaintenanceAdvisor(StubLossModel(), config)


def _run(advisor, hours, dp_per_h=0.006, stop_at_first_filter=False):
    """Fouling and filter pressure drop both grow; washes are approved at once."""

    kinds, washed_at = [], 0
    for hour in range(0, hours, 4):
        fouling = -SLOPE * (hour - washed_at)
        recs = advisor.update(_estimate(hour, fouling), _tags(5.0 + dp_per_h * hour))
        for rec in recs:
            kinds.append((hour, rec.kind))
            if rec.kind == WASH:
                advisor.on_maintenance(WASH, START + timedelta(hours=hour))
                washed_at = hour
            elif stop_at_first_filter:
                return kinds
            else:
                advisor.on_decision(FILTER, approved=False)
    return kinds


def test_off_by_default_changes_nothing():
    plain, off = _advisor(), _advisor(DegradationRates())
    assert _run(plain, 6000) == _run(off, 6000)
    assert "filter_compressor_cost_usd" not in plain.last_figures
    assert "filter_compressor_cost_usd" not in off.last_figures


def test_cost_is_positive_mid_cycle_and_shrinks_towards_the_wash():
    advisor = _advisor(COUPLED)
    costs = {}
    # With these numbers the wash falls due after about 890 h. The filter's pressure drop is
    # held, so only the time to the next wash changes.
    for hour in range(0, 920, 4):
        advisor.update(_estimate(hour, -SLOPE * hour), _tags(20.0))
        if hour in (100, 400, 800, 916):
            costs[hour] = advisor.last_figures["filter_compressor_cost_usd"]
    assert costs[100] > costs[400] > costs[800] > 0
    assert costs[916] == 0  # the wash is due: a change now costs the compressor nothing


def test_cost_is_zero_on_a_clean_compressor():
    advisor = _advisor(COUPLED)
    for hour in range(0, 200, 4):
        advisor.update(_estimate(hour, 0.0), _tags(5.0 + 0.006 * hour))
    assert advisor.last_figures["filter_compressor_cost_usd"] == 0


def test_a_fresher_filter_costs_less_to_change():
    """Little dust held: the new filter lets through nearly what the old one does."""

    fresh, old = _advisor(COUPLED), _advisor(COUPLED)
    for hour in range(0, 300, 4):
        fresh.update(_estimate(hour, -SLOPE * hour), _tags(5.2))
        old.update(_estimate(hour, -SLOPE * hour), _tags(25.0))
    assert (
        fresh.last_figures["filter_compressor_cost_usd"]
        < old.last_figures["filter_compressor_cost_usd"]
    )


def test_pricing_holds_back_a_cost_rule_filter_change():
    def first_filter(advisor):
        return next(h for h, k in _run(advisor, 20000, stop_at_first_filter=True) if k == FILTER)

    priced = first_filter(_advisor(COUPLED, limit=1000.0))
    plain = first_filter(_advisor(None, limit=1000.0))
    assert priced > plain


def test_the_pressure_limit_still_forces_a_change():
    advisor = _advisor(COUPLED, limit=12.0)
    kinds = _run(advisor, 3000, stop_at_first_filter=True)
    hour, kind = kinds[-1]
    assert kind == FILTER
    assert 5.0 + 0.006 * hour >= 12.0
