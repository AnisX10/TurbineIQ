"""Named site climates: ambient temperature, pressure and dust days for a real place.

``generic`` is the simulator's original illustrative inland North African site (no dust
calendar), so choosing it changes nothing. ``hassi_rmel`` is fitted to ten years
(2015-2024) of station reports from Hassi R'Mel, Algeria (NOAA Integrated Surface
Database station 604591, 32.92 N 3.30 E, 794 m). How the numbers were derived, and what
they leave out, is in ``docs/physics/SITE_CLIMATE.md``; ``python -m turbineiq.validation.derive_site_climate``
rebuilds them from the public data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .dust import DustCalendar, DustClimate, dust_calendar
from .simulator import AmbientProfile


@dataclass(frozen=True)
class SiteClimate:
    name: str
    description: str
    ambient: AmbientProfile
    dust: DustClimate | None = None

    def dust_calendar(self, seed: int, start: datetime, days: int) -> DustCalendar | None:
        return None if self.dust is None else dust_calendar(self.dust, seed, start, days)


SITE_CLIMATES: dict[str, SiteClimate] = {
    "generic": SiteClimate(
        "generic",
        "illustrative inland North African site at about sea level, no dust days",
        AmbientProfile(),
    ),
    "hassi_rmel": SiteClimate(
        "hassi_rmel",
        "Hassi R'Mel, Algeria: 794 m, station temperatures 2015-2024, reported dust days",
        AmbientProfile(
            # Fitted to the monthly means of daily max and min (reports are mostly by day).
            annual_mean_c=20.6,
            seasonal_amplitude_k=12.0,
            hottest_day_of_year=200,
            diurnal_amplitude_k=6.0,
            hottest_hour=14.8,  # UTC, from the hourly fit; the simulator clock is UTC
            # Standard atmosphere at 794 m. The station's sea-level pressure is
            # missing in most reports, so weather swings in pressure are left out.
            pressure_bar=0.921,
        ),
        DustClimate(
            "hassi_rmel",
            dust_day_fraction=(
                0.15, 0.23, 0.29, 0.31, 0.28, 0.28, 0.08, 0.16, 0.14, 0.11, 0.13, 0.14,
            ),
        ),
    ),
}


def site_climate(name: str) -> SiteClimate:
    if name not in SITE_CLIMATES:
        raise ValueError(f"unknown site climate {name!r}; known: {', '.join(SITE_CLIMATES)}")
    return SITE_CLIMATES[name]
