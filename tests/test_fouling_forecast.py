import numpy as np
import pytest

from turbineiq.twin.fouling_forecast import forecast

FUEL = np.array([-20.0, -78.0])


def test_forecast_follows_the_rate_and_slows_down():
    mean, cov = np.array([-0.01, -0.007, -3e-5, -2e-5]), np.diag([1e-6, 1e-6, 1e-11, 1e-11])
    week, month = (forecast(mean, cov, h, FUEL) for h in (168.0, 720.0))
    assert -0.01 - 3e-5 * 168 < week.flow_delta < -0.01
    assert -0.01 - 3e-5 * 720 < month.flow_delta < week.flow_delta
    assert month.fuel_rise_pct > week.fuel_rise_pct > FUEL @ mean[:2]
    assert month.fuel_half_width_pct > week.fuel_half_width_pct > 0


def test_range_uses_the_covariance_of_loss_and_rate():
    mean, cov = np.zeros(4), np.diag([1e-6, 1e-6, 1e-10, 1e-10])
    linked = cov.copy()
    linked[0, 2] = linked[2, 0] = -5e-9
    args = (720.0, FUEL, (1.0, 1.0), 600.0)
    assert forecast(mean, linked, *args).flow_half_width < forecast(mean, cov, *args).flow_half_width


def test_an_unchecked_horizon_needs_its_own_settings():
    with pytest.raises(ValueError, match="no settings"):
        forecast(np.zeros(4), np.eye(4), 100.0, FUEL)
