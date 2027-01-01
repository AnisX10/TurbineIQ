import numpy as np
import pytest

from turbineiq.twin.hybrid import Forecaster, recent_level


def _site(n=6000, seed=0):
    rng = np.random.default_rng(seed)
    hours = np.arange(n, dtype=float)
    weather = np.c_[15 + 10 * np.sin(hours / 900), rng.normal(1013, 5, n)]
    physics = 150 - 0.5 * weather[:, 0]
    measured = physics + 2 - 0.1 * weather[:, 0] + rng.normal(0, 1, n)
    return hours, weather, measured, physics


def test_the_correction_learns_a_site_error_that_depends_on_the_weather():
    hours, weather, measured, physics = _site()
    model = Forecaster(168).fit(hours[:3000], weather[:3000], measured[:3000], physics[:3000])
    error = measured - model.predict(hours, weather, measured, physics)
    assert abs(error[3000:].mean()) < 0.1
    assert error[3000:].std() < 1.1  # the noise alone is 1
    assert 0.87 < np.mean(np.abs(error[3000:]) <= model.half_width) < 0.93


def test_a_forecast_never_uses_what_was_not_known_yet():
    hours, weather, measured, physics = _site()
    model = Forecaster(168).fit(hours[:3000], weather[:3000], measured[:3000], physics[:3000])
    before = model.predict(hours, weather, measured, physics)
    changed = measured.copy()
    changed[4000:] += 50.0
    after = model.predict(hours, weather, changed, physics)
    assert np.allclose(before[:4168], after[:4168])
    assert after[4168] != before[4168]
    width = model.recalibrate(hours, measured - before)
    errors = (measured - before).copy()
    errors[4000:] += 50.0
    later = model.recalibrate(hours, errors)
    assert np.array_equal(width[:4152], later[:4152])


def test_recent_level_follows_a_shift_and_refuses_shuffled_time():
    hours = np.arange(3000.0)
    errors = np.where(hours >= 1000, 5.0, 0.0)
    level = recent_level(hours, errors, 24, 240, 20)
    assert level[1000] == 0.0
    assert level[2000] == pytest.approx(5.0)
    assert np.all(recent_level(hours[:30], errors[:30], 24, 240, 20) == 0.0)
    with pytest.raises(ValueError):
        recent_level(hours[::-1], errors, 24, 240, 20)
