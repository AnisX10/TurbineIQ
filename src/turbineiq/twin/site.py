"""Site profile: the settings that differ from one installed unit to another.

The real-data check (``validation/real_data.py``) showed three places where
generic assumptions miss a real unit:

* **Inlet filter.** The simulator loads its filter about ten times faster
  than the UCI 551 unit's, and the advisor's 30 mbar change limit would never
  act there: that site changed filters at 5.4 to 6.3 mbar. Both depend on the
  filter house design and the local dust, so they come from the site's own
  filter pressure-drop history (``SiteProfile.from_filter_history``).
* **Inlet cooling.** An evaporative cooler or fogger lowers the compressor
  inlet temperature below ambient on warm, dry days.
* **Part-load exhaust temperature.** Many units hold a fixed exhaust
  "isotherm" while the IGVs close, instead of the base-load exhaust
  temperature. On the UCI 551 unit this cut the part-load pressure error
  from 3.1 % to 1.3 %.

A profile is a small JSON file::

    {
      "name": "SITE-GT1",
      "filter_clean_dp_mbar": 4.2,
      "filter_change_dp_mbar": 5.8,
      "filter_loading_mbar_per_1000h": 0.25,
      "inlet_cooler_effectiveness": 0.85,
      "inlet_cooler_on_above_c": 15.0,
      "part_load_exhaust_c": 579.0,
      "notes": "Filter values fitted from 2011-2015 history."
    }

Temperatures are in the twin's model terms: for a unit that is not a 6B.03,
shift the site's own reading by the calibrated exhaust offset first.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from turbineiq.engineering.offdesign import ControlLimits
from turbineiq.plant.degradation import DegradationRates

from .advisor import AdvisorConfig

# Inlet cooling ----------------------------------------------------------------


def wet_bulb_c(dry_bulb_c, relative_humidity_pct):
    """Stull (2011) wet-bulb approximation, good to about 0.3 K at sea level."""

    t = np.asarray(dry_bulb_c, float)
    rh = np.clip(np.asarray(relative_humidity_pct, float), 5.0, 100.0)
    return (
        t * np.arctan(0.151977 * np.sqrt(rh + 8.313659))
        + np.arctan(t + rh)
        - np.arctan(rh - 1.676331)
        + 0.00391838 * rh**1.5 * np.arctan(0.023101 * rh)
        - 4.686035
    )


def compressor_inlet_c(ambient_c, humidity_pct, effectiveness: float, on_above_c: float):
    """Inlet temperature after an evaporative cooler that runs above a set ambient."""

    t = np.asarray(ambient_c, float)
    cooled = t - effectiveness * (t - wet_bulb_c(t, humidity_pct))
    return np.where(t > on_above_c, cooled, t)


# Filter history ---------------------------------------------------------------


def block_medians(values: pd.Series, hours: pd.Series, block_h: int, min_rows: int) -> pd.Series:
    """Medians over fixed blocks of running hours, indexed by each block's middle hour."""

    block = (np.asarray(hours) // block_h).astype(int)
    grouped = pd.Series(np.asarray(values, float)).groupby(block)
    medians = grouped.median()[grouped.size() >= min_rows]
    medians.index = medians.index * block_h + block_h // 2
    return medians


def filter_changes(
    hours: pd.Series,
    dp_mbar: pd.Series,
    block_h: int = 250,
    min_rows: int = 10,
    min_drop_mbar: float = 0.4,
) -> list[dict]:
    """Lasting steps down in filter pressure drop between neighbouring blocks.

    A filter only loads up in service, so a drop that holds for the next block
    too marks a change (or a cleaning). Use readings at one load, ideally base
    load, because pressure drop scales with air flow squared.
    """

    dp = block_medians(dp_mbar, hours, block_h, min_rows)
    values, mid = dp.to_numpy(), dp.index.to_numpy()
    events = []
    for i in range(1, len(values) - 1):
        if (
            values[i - 1] - values[i] >= min_drop_mbar
            and values[i - 1] - values[i + 1] >= min_drop_mbar
        ):
            events.append(
                {
                    "hour": int(mid[i]),
                    "before_mbar": round(float(values[i - 1]), 2),
                    "after_mbar": round(float(values[i]), 2),
                }
            )
    return events


def loading_rates(
    hours: pd.Series, dp_mbar: pd.Series, events: list[dict], block_h: int = 250
) -> list[float]:
    """Rise in pressure drop per 1000 running hours, for each long enough service period."""

    dp = block_medians(dp_mbar, hours, block_h, 10)
    edges = [int(dp.index[0]) - 1] + [e["hour"] for e in events] + [int(dp.index[-1]) + 1]
    rates = []
    for start, stop in zip(edges[:-1], edges[1:], strict=True):
        segment = dp[(dp.index >= start) & (dp.index < stop)]
        if len(segment) >= 4 and segment.index[-1] - segment.index[0] >= 1500:
            slope = np.polyfit(segment.index.to_numpy(float), segment.to_numpy(), 1)[0]
            rates.append(round(float(slope * 1000), 3))
    return rates


# Profile ----------------------------------------------------------------------


@dataclass(frozen=True)
class SiteProfile:
    name: str = "generic"
    filter_clean_dp_mbar: float = AdvisorConfig.clean_filter_dp_mbar
    filter_change_dp_mbar: float = AdvisorConfig.filter_dp_limit_mbar
    filter_loading_mbar_per_1000h: float = DegradationRates.filter_loading_mbar_per_h * 1000
    inlet_cooler_effectiveness: float = 0.0
    inlet_cooler_on_above_c: float | None = None
    part_load_exhaust_c: float | None = None
    # Hours of filter readings averaged before the change-limit check (see AdvisorConfig).
    filter_dp_smoothing_h: float = 0.0
    notes: str = ""

    def __post_init__(self) -> None:
        if not 0 < self.filter_clean_dp_mbar < self.filter_change_dp_mbar:
            raise ValueError("need 0 < filter_clean_dp_mbar < filter_change_dp_mbar")
        if self.filter_loading_mbar_per_1000h <= 0:
            raise ValueError("filter_loading_mbar_per_1000h must be positive")
        if not 0 <= self.inlet_cooler_effectiveness <= 1:
            raise ValueError("inlet_cooler_effectiveness must be in [0, 1]")

    @property
    def has_inlet_cooler(self) -> bool:
        return self.inlet_cooler_effectiveness > 0 and self.inlet_cooler_on_above_c is not None

    @classmethod
    def from_filter_history(
        cls, hours: pd.Series, dp_mbar: pd.Series, name: str = "site", **settings
    ) -> SiteProfile:
        """Filter settings from a site's own history: the median service period.

        The clean value is what a change brings the pressure drop back to, the
        change limit is where the site has actually changed filters, and the
        loading rate is the median rise between changes.
        """

        events = filter_changes(hours, dp_mbar)
        rates = loading_rates(hours, dp_mbar, events)
        if not events or not rates:
            raise ValueError("no filter change or service period found in the history")
        return cls(
            name=name,
            filter_clean_dp_mbar=round(float(np.median([e["after_mbar"] for e in events])), 2),
            filter_change_dp_mbar=round(float(np.median([e["before_mbar"] for e in events])), 2),
            filter_loading_mbar_per_1000h=round(float(np.median(rates)), 3),
            # A real band is narrow next to sensor noise: check the limit on a week's average.
            filter_dp_smoothing_h=168.0,
            notes=(
                f"Filter values fitted from {len(events)} changes and {len(rates)} service periods."
            ),
            **settings,
        )

    # -- applying it -----------------------------------------------------------

    def compressor_inlet_c(self, ambient_c, humidity_pct):
        """Inlet temperature after the cooler, for sites that do not measure it."""

        if not self.has_inlet_cooler:
            return np.asarray(ambient_c, float)
        return compressor_inlet_c(
            ambient_c, humidity_pct, self.inlet_cooler_effectiveness, self.inlet_cooler_on_above_c
        )

    def advisor_config(self, base: AdvisorConfig | None = None) -> AdvisorConfig:
        return dataclasses.replace(
            base or AdvisorConfig(),
            clean_filter_dp_mbar=self.filter_clean_dp_mbar,
            filter_dp_limit_mbar=self.filter_change_dp_mbar,
            price_at_compressor_inlet=self.has_inlet_cooler,
            filter_dp_smoothing_h=self.filter_dp_smoothing_h,
        )

    def degradation_rates(self, base: DegradationRates | None = None) -> DegradationRates:
        """Simulator filter loading for this site: linear, as seen in real histories."""

        base = base or DegradationRates()
        return dataclasses.replace(
            base,
            filter_clean_dp_mbar=self.filter_clean_dp_mbar,
            filter_loading_mbar_per_h=self.filter_loading_mbar_per_1000h / 1000.0,
            # A very long cake time makes the curve linear over a service life.
            filter_cake_h=1e7,
            filter_dp_trip_mbar=max(base.filter_dp_trip_mbar, self.filter_change_dp_mbar * 1.5),
        )

    def control_limits(self, base: ControlLimits) -> ControlLimits:
        return dataclasses.replace(base, part_load_exhaust_c=self.part_load_exhaust_c)

    # -- files -----------------------------------------------------------------

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict) -> SiteProfile:
        unknown = set(payload) - {f.name for f in dataclasses.fields(cls)}
        if unknown:
            raise ValueError(f"unknown site settings: {sorted(unknown)}")
        return cls(**payload)

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> SiteProfile:
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))
