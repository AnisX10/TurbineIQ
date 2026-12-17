"""Dust days: one dust record drives both the inlet filters and compressor fouling.

The same windblown dust that loads the inlet filters also gets past them and fouls the
compressor. The simulator already speeds both up with one multiplier
(``degradation.advance``). A dust calendar sets that multiplier day by day from a site's
real dust climate. It changes *when* the dust arrives, not how much arrives in a year:
the multipliers are scaled so that their expected value over the year is 1. Dust days get
``dust_day_factor`` times the loading of a clear day.

The dust-day frequencies of ``SITE_CLIMATES`` come from station weather reports (see
``docs/physics/SITE_CLIMATE.md`` and ``python -m turbineiq.validation.derive_site_climate``). The factor is an
assumption: no public record links a dust report to a filter's pressure rise.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np


@dataclass(frozen=True)
class DustClimate:
    """How often dust is reported, month by month, at one site."""

    name: str
    # Share of days with dust or sand reported (WMO present-weather codes 06-09, 30-35),
    # January to December.
    dust_day_fraction: tuple[float, ...]
    # A dust day loads filters and fouls the compressor this many times faster than a
    # clear day (assumption).
    dust_day_factor: float = 4.0

    def __post_init__(self) -> None:
        if len(self.dust_day_fraction) != 12:
            raise ValueError("dust_day_fraction needs 12 monthly values")
        if not all(0.0 <= p <= 1.0 for p in self.dust_day_fraction):
            raise ValueError("dust_day_fraction values must be between 0 and 1")
        if self.dust_day_factor < 1.0:
            raise ValueError("dust_day_factor must be at least 1")

    @property
    def mean_fraction(self) -> float:
        return sum(self.dust_day_fraction) / 12.0

    @property
    def clear_day_multiplier(self) -> float:
        """Multiplier on a clear day, chosen so the expected multiplier over a year is 1."""

        return 1.0 / (1.0 + self.mean_fraction * (self.dust_day_factor - 1.0))


@dataclass(frozen=True)
class DustCalendar:
    """Which days of a run are dust days (drawn once, then fixed)."""

    climate: DustClimate
    origin: datetime
    dust_days: frozenset[int]  # day indices from origin

    def is_dust_day(self, when: datetime) -> bool:
        return (when - self.origin).days in self.dust_days

    def multiplier(self, when: datetime) -> float:
        clear = self.climate.clear_day_multiplier
        return clear * self.climate.dust_day_factor if self.is_dust_day(when) else clear


def dust_calendar(climate: DustClimate, seed: int, start: datetime, days: int) -> DustCalendar:
    """Draw dust days for ``days`` from ``start``, each with its month's frequency.

    Its own random stream (seed, 5): drawing it moves no other random number in the plant.
    """

    rng = np.random.default_rng([seed, 5])
    origin = start.replace(hour=0, minute=0, second=0, microsecond=0)
    draws = rng.random(days + 1)  # one extra so a run ending mid-day is covered
    chosen = frozenset(
        index
        for index in range(days + 1)
        if draws[index] < climate.dust_day_fraction[(origin + timedelta(days=index)).month - 1]
    )
    return DustCalendar(climate, origin, chosen)
