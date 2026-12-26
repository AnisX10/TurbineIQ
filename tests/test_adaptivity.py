from dataclasses import replace

import pytest

from turbineiq.twin.advisor import Economics
from turbineiq.validation.adaptivity import CANDIDATE_DAYS, DEV_SEEDS, devcheck, sign, updated_calendar
from turbineiq.validation.gate5 import DRAWN, ENVIRONMENTS, PolicyResult


def _run(policy: str, environment: str, seed: int, score: float = 0.0, **extra) -> PolicyResult:
    return PolicyResult(policy, environment, seed, 730, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0.0, [],
                        rolling_year_usd=score, **extra)


def _calendars() -> list[PolicyResult]:
    # Energy lost to fouling grows with the interval; washes fall with it.
    return [
        _run(f"calendar_{d}d", "constant", s,
             rolling_year_amounts={"energy_mwh": 300_000 - 100.0 * d, "fuel_gj": 3e6, "washes": 365 / d, "filter_jobs": 1})
        for d in CANDIDATE_DAYS
        for s in (1, 2)
    ]


def test_updated_calendar_follows_prices() -> None:
    # Cost per year = 5000 USD/day x interval + 365 x 15k / interval: best near 33 days.
    assert updated_calendar(_calendars(), "constant", Economics()) == "calendar_30d"
    assert updated_calendar(_calendars(), "constant", Economics(wash_direct_cost=60_000.0)) == "calendar_60d"
    assert updated_calendar(_calendars(), "constant", Economics(power_price_per_mwh=200.0)) == "calendar_20d"


def test_updated_calendar_needs_every_candidate_on_the_same_plants() -> None:
    with pytest.raises(ValueError, match="same tuning plants"):
        updated_calendar(_calendars()[1:], "constant", Economics())
    with pytest.raises(ValueError, match="same tuning plants"):
        updated_calendar(_calendars(), "daily_cycle", Economics())


def _dev(gain) -> list[PolicyResult]:
    return [
        _run("twin", e, s, (gain(c, e) + s % 3) if new else 0.0, stress=c, whole_cycle=new, planner=new)
        for c in (None, DRAWN)
        for e in ENVIRONMENTS
        for s in DEV_SEEDS
        for new in (True, False)
    ]


def test_dev_check_rule() -> None:
    assert sign([1.0, 2.0, 3.0]) == "unclear" and sign([5.0, 6.0, 7.0, 6.0]) == "above"
    assert devcheck(_dev(lambda c, e: 100.0))["go"]
    # One case clearly below zero stops it, whatever the mean.
    assert not devcheck(_dev(lambda c, e: -50.0 if (c, e) == (DRAWN, "daily_cycle") else 1000.0))["go"]
    # So does a negative mean under one set of conditions.
    assert not devcheck(_dev(lambda c, e: 100.0 if c else -100.0))["go"]


def test_dev_check_refuses_missing_or_mixed_runs() -> None:
    runs = _dev(lambda c, e: 100.0)
    with pytest.raises(ValueError, match="missing"):
        devcheck(runs[1:])
    with pytest.raises(ValueError, match="planner"):
        devcheck([replace(runs[0], planner=False), *runs[1:]])
