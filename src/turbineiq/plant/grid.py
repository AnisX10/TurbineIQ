"""Synthetic switchyard and grid connection: frequency, HV bus, export, breakers.

The simulator's physics stops at the generator terminals. Past them sit the
generator breaker, the step-up transformer, the HV bus and one outgoing line.
This module gives that part of the plant readings and a simple response to
grid events. Like ``plant.auxiliary`` it is *illustrative*: the relations are
stated below, the numbers are plausible for a unit of this class, and every
tag's description says "(synthetic)". Nothing here is taken from a datasheet
or from any grid operator's code.

Tags:

* ``GRID_FREQ``  grid frequency at the HV bus. 50 Hz plus a small bounded
  wander (never more than ``WANDER_LIMIT_HZ``, inside the governor deadband),
  plus the offset of any frequency event.
* ``HV_BUS_KV``  HV bus voltage: nominal, a small wander, less the depth of any
  voltage sag. Zero while the line is open and the generator is off the bus
  (the bus is dead).
* ``EXPORT_MW``  active power into the line: generator net output less the
  step-up transformer's losses (no-load plus load losses with the square of
  the loading). While the unit is offline and the line is in, the transformer
  stays energised from the grid, so its no-load loss shows as a small import.
* ``EXPORT_MVAR``  reactive power into the line: the generator's reactive
  output less the transformer's reactive losses.
* ``XFMR_OIL_T``  transformer top-oil temperature: ambient plus a rise with the
  losses, reached through a first-order lag. The steady rise follows the usual
  top-oil form ``rise * ((1 + R K^2) / (1 + R)) ** n``.
* ``GEN_BKR`` and ``LINE_BKR``  breaker states, 1 closed and 0 open.

Response to grid events (quasi-steady, one value per simulator step):

* **Droop.** Outside the deadband the unit's output target moves by
  ``-(deviation beyond the deadband / 50 Hz) / droop * rated MW``. At base load
  there is no headroom, so only a reduction (high frequency) takes effect.
* **Voltage sag.** The voltage regulator raises the generator's reactive output
  in proportion to the depth, within the generator's MVA rating. The unit
  stays on line.
* **Line trip.** The line breaker opens and, with no other path for the power,
  the generator breaker opens too: the unit is off line until the line is back
  plus ``RESTART_H``.

The grid model draws its noise from a random stream of its own, so with no grid
events every other reading and every seeded result is exactly as before.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

import numpy as np

NOMINAL_HZ = 50.0
# Governor response (assumed). Deviation beyond the deadband sets the change.
DEADBAND_HZ = 0.05
DROOP = 0.04
DROOP_RATED_MW = 45.0
# Normal wander of the grid frequency: a mean-reverting walk, clipped well inside
# the deadband so that without events the unit never responds to it.
WANDER_LIMIT_HZ = 0.02
WANDER_STD_HZ = 0.008
WANDER_TAU_H = 0.5

HV_NOMINAL_KV = 132.0
VOLTAGE_WANDER_PU = 0.004

# Step-up transformer (assumed, for a ~60 MVA unit transformer).
XFMR_RATED_MVA = 60.0
XFMR_NO_LOAD_LOSS_MW = 0.04
XFMR_LOAD_LOSS_MW = 0.30  # at rated MVA
XFMR_REACTANCE_PU = 0.12
XFMR_MAGNETISING_MVAR = 0.18
XFMR_OIL_RISE_K = 50.0  # top oil over ambient at rated load
XFMR_OIL_EXPONENT = 0.8
XFMR_OIL_TAU_H = 3.0

# Generator reactive output (matches plant.auxiliary's 0.9 power factor set point).
GEN_RATED_MVA = 52.0
BASE_POWER_FACTOR = 0.9
# Extra reactive output per unit of voltage sag depth, as a share of the MVA rating.
SAG_MVAR_PER_PU = 2.0

# After the line is back: checks, restart and synchronising (assumed).
RESTART_H = 2.0

# Event limits (also used by the training scenario loader).
MAX_FREQUENCY_OFFSET_HZ = 1.5
MAX_SAG_DEPTH_PU = 0.5

GRID_TAGS = (
    "GRID_FREQ",
    "HV_BUS_KV",
    "EXPORT_MW",
    "EXPORT_MVAR",
    "XFMR_OIL_T",
    "GEN_BKR",
    "LINE_BKR",
)


@dataclass
class GridModel:
    """The grid side of the unit. Event inputs are set by training scenarios."""

    seed: int = 7
    # Event inputs (0, 0 and False = no event).
    frequency_offset_hz: float = 0.0
    voltage_depth_pu: float = 0.0
    line_open: bool = False
    _freq_wander_hz: float = field(default=0.0, init=False)
    _volt_wander_pu: float = field(default=0.0, init=False)
    _oil_c: float | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self._rng = np.random.default_rng([self.seed, 2])

    # -- state --------------------------------------------------------------------------------

    def advance(self, hours: float) -> None:
        """Move the normal wander on by one step (called every step, events or not)."""

        decay = math.exp(-hours / WANDER_TAU_H)
        spread = math.sqrt(1.0 - decay**2)
        freq, volt = self._rng.normal(0.0, 1.0, size=2)
        self._freq_wander_hz = float(
            np.clip(
                self._freq_wander_hz * decay + WANDER_STD_HZ * spread * freq,
                -WANDER_LIMIT_HZ,
                WANDER_LIMIT_HZ,
            )
        )
        self._volt_wander_pu = float(
            np.clip(
                self._volt_wander_pu * decay + 0.5 * VOLTAGE_WANDER_PU * spread * volt,
                -VOLTAGE_WANDER_PU,
                VOLTAGE_WANDER_PU,
            )
        )

    @property
    def frequency_hz(self) -> float:
        return NOMINAL_HZ + self._freq_wander_hz + self.frequency_offset_hz

    @property
    def voltage_pu(self) -> float:
        return 1.0 + self._volt_wander_pu - self.voltage_depth_pu

    @property
    def disturbed(self) -> bool:
        return self.frequency_offset_hz != 0.0 or self.voltage_depth_pu != 0.0 or self.line_open

    # -- unit response ------------------------------------------------------------------------

    def droop_mw(self) -> float:
        """Change in the unit's output target asked by the governor (MW, + = raise)."""

        return droop_mw(self.frequency_hz - NOMINAL_HZ)

    def generator_mvar(self, mw: float) -> float:
        """Generator reactive output at ``mw``: the base power factor plus sag support."""

        base = mw * math.tan(math.acos(BASE_POWER_FACTOR))
        support = SAG_MVAR_PER_PU * max(self.voltage_depth_pu, 0.0) * GEN_RATED_MVA
        ceiling = math.sqrt(max(GEN_RATED_MVA**2 - mw**2, 0.0))
        return min(base + support, ceiling)

    def at_mva_limit(self, mw: float) -> bool:
        """Is the base power factor out of reach at this output (cold-day base load)?"""

        return mw / BASE_POWER_FACTOR > GEN_RATED_MVA

    def power_factor(self, mw: float) -> float:
        mvar = self.generator_mvar(mw)
        return BASE_POWER_FACTOR if mw <= 0 else mw / math.hypot(mw, mvar)

    # -- readings -----------------------------------------------------------------------------

    def tags(self, hours: float, ambient_c: float, gen_mw: float | None) -> dict[str, float]:
        """True values for one step. ``gen_mw`` is None while the generator is off the bus."""

        line_closed = not self.line_open
        gen_closed = gen_mw is not None and line_closed
        energised = line_closed or gen_closed

        if gen_closed:
            mw = max(gen_mw, 0.0)
            mvar = self.generator_mvar(mw)
            loading = math.hypot(mw, mvar) / XFMR_RATED_MVA
            p_loss = XFMR_NO_LOAD_LOSS_MW + XFMR_LOAD_LOSS_MW * loading**2
            q_loss = XFMR_MAGNETISING_MVAR + XFMR_REACTANCE_PU * XFMR_RATED_MVA * loading**2
            export_mw, export_mvar = mw - p_loss, mvar - q_loss
        elif energised:
            loading = 0.0
            export_mw, export_mvar = -XFMR_NO_LOAD_LOSS_MW, -XFMR_MAGNETISING_MVAR
        else:
            loading = 0.0
            export_mw = export_mvar = 0.0

        if energised:
            ratio = XFMR_LOAD_LOSS_MW / XFMR_NO_LOAD_LOSS_MW
            rise = (
                XFMR_OIL_RISE_K
                * ((1.0 + ratio * loading**2) / (1.0 + ratio)) ** XFMR_OIL_EXPONENT
            )
        else:
            rise = 0.0
        target = ambient_c + rise
        if self._oil_c is None:
            self._oil_c = target
        else:
            self._oil_c = target + (self._oil_c - target) * math.exp(-hours / XFMR_OIL_TAU_H)

        values = {
            "HV_BUS_KV": HV_NOMINAL_KV * self.voltage_pu if energised else 0.0,
            "EXPORT_MW": export_mw,
            "EXPORT_MVAR": export_mvar,
            "XFMR_OIL_T": self._oil_c,
            "GEN_BKR": 1.0 if gen_closed else 0.0,
            "LINE_BKR": 1.0 if line_closed else 0.0,
        }
        if energised:
            values["GRID_FREQ"] = self.frequency_hz  # nothing to measure on a dead bus
        return values


def droop_mw(deviation_hz: float) -> float:
    """Proportional droop on the deviation beyond the deadband (no step at its edge)."""

    beyond = abs(deviation_hz) - DEADBAND_HZ
    if beyond <= 0:
        return 0.0
    return -math.copysign(beyond, deviation_hz) / NOMINAL_HZ / DROOP * DROOP_RATED_MW


# -- grid calendar (Phase 10) ------------------------------------------------------------------
#
# When the grid lets the unit go off line for maintenance, and when the line is out anyway.
# Synthetic, like the rest of this module: the rates and notice periods below are assumptions
# chosen to make the constraint bite, not any grid operator's rules.

# The line is out (planned work on it, or an unplanned trip): the unit is off line anyway, so
# a wash in this window forgoes no margin.
LINE_OUTAGE = "line_outage"
# During an unplanned trip a planner assumes the line stays out this much longer.
TRIP_OUTLOOK_H = 4.0
# The grid operator refuses a planned outage of the unit (a tight system day).
NO_OUTAGE = "no_outage"


@dataclass(frozen=True)
class GridWindow:
    kind: str
    start: datetime
    end: datetime
    # Hours before ``start`` from which the window is known (0 = not known before it starts).
    notice_h: float = 0.0
    planned: bool = True

    def known_at(self, time: datetime) -> bool:
        return time >= self.start - timedelta(hours=self.notice_h)

    def overlaps(self, start: datetime, end: datetime) -> bool:
        return self.start < end and start < self.end


@dataclass(frozen=True)
class GridCalendar:
    """Line outages and no-outage periods, each known from its own notice time."""

    windows: tuple[GridWindow, ...] = ()
    name: str = "custom"

    def line_out(self, start: datetime, end: datetime) -> bool:
        """Is the line out at any time in ``[start, end)``?"""

        return any(w.kind == LINE_OUTAGE and w.overlaps(start, end) for w in self.windows)

    def outage_allowed(self, start: datetime, hours: float, known_at: datetime | None = None) -> bool:
        """May the unit be taken off line for ``hours`` from ``start``?

        With ``known_at``, only what a planner can see by then counts (see ``known``).
        A job that starts inside a line outage is always allowed: the unit is off line anyway,
        so the grid loses nothing, even on a day it has asked to keep units on.
        """

        end = start + timedelta(hours=hours)
        windows = self.windows if known_at is None else self.known(known_at)
        if any(w.kind == LINE_OUTAGE and w.start <= start < w.end for w in windows):
            return True
        return not any(w.kind == NO_OUTAGE and w.overlaps(start, end) for w in windows)

    def known(self, time: datetime) -> tuple[GridWindow, ...]:
        """The windows as seen at ``time``.

        Nobody knows how long an unplanned trip will last, so while one is on its end is
        given as ``TRIP_OUTLOOK_H`` from now, whatever its real end. One that starts at this
        very moment has not been seen yet.
        """

        seen = []
        for w in self.windows:
            if w.planned or w.kind != LINE_OUTAGE:
                if w.known_at(time):
                    seen.append(w)
            elif w.start < time:
                ongoing = time < w.end
                seen.append(replace(w, end=time + timedelta(hours=TRIP_OUTLOOK_H)) if ongoing else w)
        return tuple(seen)


@dataclass(frozen=True)
class GridCalendarProfile:
    """How a synthetic grid calendar is drawn (all values assumed)."""

    planned_line_outages_per_year: int = 0
    planned_outage_h: float = 12.0
    planned_outage_start_hour: int = 8
    planned_outage_notice_h: float = 14 * 24
    # Chance that a day is a no-outage day, in the summer months (June to August) and otherwise.
    no_outage_probability_summer: float = 0.0
    no_outage_probability_other: float = 0.0
    no_outage_notice_h: float = 24.0
    unplanned_trips_per_year: int = 0
    unplanned_trip_h: tuple[float, float] = (4.0, 12.0)


GRID_CALENDARS: dict[str, GridCalendarProfile | None] = {
    "none": None,
    # Two planned line outages a year (known two weeks ahead), tight days mostly in summer
    # (announced the day before), and two short unplanned line trips a year.
    "tight_grid": GridCalendarProfile(
        planned_line_outages_per_year=2,
        no_outage_probability_summer=0.25,
        no_outage_probability_other=0.05,
        unplanned_trips_per_year=2,
    ),
}


def grid_calendar(name: str, seed: int, start: datetime, days: int) -> GridCalendar | None:
    """Draw a named grid calendar for ``days`` from ``start`` (None for ``none``).

    Its own random stream (seed, 4): drawing it moves no other random number in the plant.
    """

    if name not in GRID_CALENDARS:
        raise ValueError(f"unknown grid calendar {name!r}; known: {', '.join(GRID_CALENDARS)}")
    profile = GRID_CALENDARS[name]
    if profile is None:
        return None
    rng = np.random.default_rng([seed, 4])
    origin = start.replace(hour=0, minute=0, second=0, microsecond=0)
    windows: list[GridWindow] = []
    years = days / 365.0
    for _ in range(round(profile.planned_line_outages_per_year * years)):
        day = origin + timedelta(days=int(rng.integers(0, days)))
        while day.weekday() >= 5:  # line work is planned on weekdays
            day += timedelta(days=1)
        begin = day + timedelta(hours=profile.planned_outage_start_hour)
        windows.append(
            GridWindow(
                LINE_OUTAGE,
                begin,
                begin + timedelta(hours=profile.planned_outage_h),
                profile.planned_outage_notice_h,
            )
        )
    draws = rng.random(days)
    for index in range(days):
        day = origin + timedelta(days=index)
        p = (
            profile.no_outage_probability_summer
            if day.month in (6, 7, 8)
            else profile.no_outage_probability_other
        )
        if draws[index] < p:
            windows.append(
                GridWindow(NO_OUTAGE, day, day + timedelta(days=1), profile.no_outage_notice_h)
            )
    low, high = profile.unplanned_trip_h
    for _ in range(round(profile.unplanned_trips_per_year * years)):
        begin = origin + timedelta(hours=int(rng.integers(0, days * 24)))
        length = float(rng.uniform(low, high))
        windows.append(
            GridWindow(LINE_OUTAGE, begin, begin + timedelta(hours=length), 0.0, planned=False)
        )
    windows.sort(key=lambda w: w.start)
    return GridCalendar(tuple(windows), name)
