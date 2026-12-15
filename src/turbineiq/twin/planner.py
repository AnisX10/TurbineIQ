"""Wash planner: once a wash is due, book the cheapest slot the crews and the grid allow.

The maintenance advisor decides *that* a wash is due (its average-cost rule). Under
constraints the wash cannot always start at once: a crew must be on shift for the
whole job (``plant.field_service.CrewRoster``) and the grid operator must allow the
unit off line (``plant.grid.GridCalendar``). The planner lists the candidate starts
over the next few days, drops the ones that are not allowed, prices the rest and
books the cheapest.

Each slot s, Δ hours from now, is priced as

    cost(s) = L Δ + D(s) + C

with L the advisor's current (smoothed) fouling loss rate, so L Δ is the fouling loss
until the slot; D(s) the margin forgone while the unit is down from s; and C the wash's
direct cost. A slot in a known line outage forgoes no margin, since the unit is off line
anyway. The cheapest allowed slot is booked; on a tie, the earliest.

The difference between two slots, L (Δ1 - Δ2) + D(s1) - D(s2), does not depend on when
it is computed, so planning again at the next step keeps the same slot unless something
new is learnt. (Pricing slots by the cycle's average cost rate instead, the advisor's
own objective, was tried first: on development seed 101 with the day crew it never
washed in 90 days. See docs/physics/WASH_PLANNER.md.)

D(s) needs the load and ambient at the slot. The planner forecasts them by
persistence: what it measured at the same hour of day on its last running sample,
from telemetry only. A daily cycle is caught this way, and nothing is taken from the
simulator's truth.

The planner only knows grid windows once they are announced (``GridWindow.known_at``);
it plans again at every step, so a slot that becomes blocked, or a line trip that
opens a free window, changes the plan.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from turbineiq.plant.field_service import SEARCH_HORIZON_H, CrewRoster
from turbineiq.plant.grid import LINE_OUTAGE, GridCalendar

from .advisor import LossModel


@dataclass(frozen=True)
class PlannerConfig:
    # How far ahead slots are compared. If none is allowed in this window, the first
    # allowed slot within 14 days is booked.
    horizon_h: float = 96.0
    # Spacing of candidate starts; the gate 5 harness acts every 4 h.
    slot_step_h: float = 4.0
    # As AdvisorConfig: part load is recognised from the IGVs, and losses priced at
    # the compressor inlet when the unit has inlet cooling.
    part_load_igv_deg: float = 0.5
    price_at_compressor_inlet: bool = False


@dataclass(frozen=True)
class WashPlan:
    start: datetime
    cost_usd: float  # fouling loss until the slot + margin forgone + direct cost
    downtime_cost_usd: float
    waiting_cost_usd: float
    in_line_outage: bool  # the slot overlaps a line outage (forgoes less margin)
    slots_allowed: int  # allowed slots within the horizon
    slots_checked: int
    beyond_horizon: bool = False  # nothing allowed within the horizon; first allowed slot

    @property
    def note(self) -> str:
        return (
            f"wash booked for {self.start.isoformat()}: {self.cost_usd:,.0f} USD in all, "
            f"{self.downtime_cost_usd:,.0f} USD margin forgone, {self.waiting_cost_usd:,.0f} USD fouling "
            f"loss until then ({self.slots_allowed} of {self.slots_checked} slots allowed)"
        )


class WashPlanner:
    def __init__(
        self,
        loss_model: LossModel,
        config: PlannerConfig | None = None,
        crews: CrewRoster | None = None,
        grid: GridCalendar | None = None,
    ) -> None:
        self.loss_model = loss_model
        self.economics = loss_model.economics
        self.config = config or PlannerConfig()
        self.crews = crews
        self.grid = grid
        # Hour of day (minutes) -> (inlet temperature, pressure, part-load MW or None).
        self._by_hour: dict[int, tuple[float, float, float | None]] = {}
        self._latest: tuple[float, float, float | None] | None = None

    # -- forecast ------------------------------------------------------------------------------

    def observe(self, time: datetime, status: str, tags: dict[str, float]) -> None:
        """Keep the operating point of each running sample, by hour of day."""

        if status != "running" or "DWATT" not in tags:
            return
        inlet = tags["CTIM"] if self.config.price_at_compressor_inlet else tags["AMB_T"]
        igv = tags.get("IGV")
        load = tags["DWATT"] if igv is not None and igv > self.config.part_load_igv_deg else None
        point = (float(inlet), float(tags["AMB_P"]), None if load is None else float(load))
        self._by_hour[time.hour * 60 + time.minute] = point
        self._latest = point

    def forecast(self, time: datetime) -> tuple[float, float, float | None] | None:
        return self._by_hour.get(time.hour * 60 + time.minute, self._latest)

    def margin_per_h(self, time: datetime) -> float:
        """Forecast margin per hour (never negative) for the interval ending at ``time``."""

        point = self.forecast(time)
        if point is None:
            return 0.0
        inlet, bar, load = point
        return max(self.loss_model.sensitivity(inlet, bar, load).margin_per_h, 0.0)

    # -- slots ---------------------------------------------------------------------------------

    def allowed(self, start: datetime, now: datetime, in_grid_trip: bool = False) -> bool:
        hours = self.economics.wash_downtime_h
        if self.grid is not None and not (in_grid_trip and start == now):
            if not self.grid.outage_allowed(start, hours, known_at=now):
                return False
        if self.crews is not None and self.crews.free_crew(start, hours) is None:
            return False
        return True

    def downtime_cost(
        self, start: datetime, now: datetime, in_grid_trip: bool = False
    ) -> tuple[float, bool]:
        """Margin forgone by a wash from ``start``, and whether it overlaps a line outage."""

        step = self.config.slot_step_h
        hours = self.economics.wash_downtime_h
        known = () if self.grid is None else self.grid.known(now)
        outages = [w for w in known if w.kind == LINE_OUTAGE]
        total, overlap = 0.0, False
        for k in range(math.ceil(hours / step)):
            a = start + timedelta(hours=k * step)
            b = min(a + timedelta(hours=step), start + timedelta(hours=hours))
            length = (b - a).total_seconds() / 3600
            free = 0.0
            for w in outages:
                lo, hi = max(a, w.start), min(b, w.end)
                if lo < hi:
                    free += (hi - lo).total_seconds() / 3600
            if in_grid_trip and a == now:
                free = length  # the line is out now: assume this step at least
            free = min(free, length)
            overlap = overlap or free > 0
            total += self.margin_per_h(a + timedelta(hours=step)) * (length - free)
        return total, overlap

    def plan(
        self,
        now: datetime,
        loss_rate: float,
        hours_since: float = 0.0,
        loss_since: float = 0.0,
        in_grid_trip: bool = False,
    ) -> WashPlan | None:
        """The cheapest allowed start from ``now`` on, or None if nothing is allowed in 14 days.

        ``hours_since`` and ``loss_since`` (as ``MaintenanceAdvisor.wash_state`` gives them)
        do not change the choice; they are accepted so the plan can be reported with them.
        """

        step = self.config.slot_step_h
        direct = self.economics.wash_direct_cost
        best: WashPlan | None = None
        allowed = checked = 0
        for k in range(int(self.config.horizon_h // step) + 1):
            start = now + timedelta(hours=k * step)
            checked += 1
            if not self.allowed(start, now, in_grid_trip):
                continue
            allowed += 1
            waiting = max(loss_rate, 0.0) * k * step
            downtime, overlap = self.downtime_cost(start, now, in_grid_trip)
            cost = waiting + downtime + direct
            if best is None or cost < best.cost_usd - 1e-9:
                best = WashPlan(start, cost, downtime, waiting, overlap, 0, 0)
        if best is not None:
            return WashPlan(
                best.start,
                best.cost_usd,
                best.downtime_cost_usd,
                best.waiting_cost_usd,
                best.in_line_outage,
                allowed,
                checked,
            )
        # Nothing allowed in the horizon: the first allowed slot within the crew search horizon.
        k = int(self.config.horizon_h // step) + 1
        while k * step <= SEARCH_HORIZON_H:
            start = now + timedelta(hours=k * step)
            if self.allowed(start, now, in_grid_trip):
                waiting = max(loss_rate, 0.0) * k * step
                downtime, overlap = self.downtime_cost(start, now, in_grid_trip)
                return WashPlan(
                    start, waiting + downtime + direct, downtime, waiting, overlap, 0, checked, True
                )
            k += 1
        return None
