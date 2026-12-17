"""Thin field service (synthetic): crew availability, a maintenance log and draft work orders.

This is the minimum the wash planning study (research roadmap, RQ3) needs, not a
work-management system:

* ``CrewRoster``: maintenance crews with shifts. An offline wash or filter change
  can only start when a crew is on shift, not absent and not already booked, for
  the whole job. Absences are drawn from a random stream of the roster's own, one
  draw per crew and day, so the answer does not depend on the order of questions
  and nothing else in the simulation moves.
* ``MaintenanceLog``: one entry per wash or filter change, with who did it, when
  it was asked for, when it started and finished, and the measured readings just
  before and just after. The advisor reads it back (``MaintenanceAdvisor.load_history``)
  to know when the unit was last washed and how well washes have worked.
* ``WorkOrder``: a recommendation turned into a draft job with a few states.

Everything here is illustrative: shift times, absence rates and crew names are
assumptions, not taken from any operator or service company. Every log entry is
marked ``synthetic``.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np

# Measured tags kept as the before and after readings of a job.
LOG_TAGS = ("AMB_T", "DWATT", "FUEL_FLOW", "CPD", "CTD", "TTXM", "IGV", "FILTER_DP")
FUEL_LHV_MJ_PER_KG = 50.0  # methane, as in the off-design model and the advisor
# How far ahead ``next_start`` looks for a free crew, and in what steps.
SEARCH_HORIZON_H = 14 * 24
SEARCH_STEP_MIN = 15


# -- crews ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Shift:
    """A daily shift: start hour, length, and the weekdays it is worked (0 = Monday)."""

    start_hour: float = 7.0
    length_h: float = 12.0
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)

    def windows(self, day: date, tz) -> list[tuple[datetime, datetime]]:
        """Shift windows that may cover ``day`` (the one starting that day and the day before's)."""

        out = []
        for d in (day - timedelta(days=1), day):
            if d.weekday() in self.weekdays:
                start = datetime(d.year, d.month, d.day, tzinfo=tz) + timedelta(hours=self.start_hour)
                out.append((start, start + timedelta(hours=self.length_h)))
        return out


@dataclass(frozen=True)
class Crew:
    name: str
    shift: Shift = field(default_factory=Shift)
    # Chance that the crew is away for a whole day (leave, training, another unit's job).
    absence_probability: float = 0.0


@dataclass(frozen=True)
class Booking:
    crew: str
    start: datetime
    end: datetime
    kind: str


@dataclass
class CrewRoster:
    """Who can do offline work, and when. ``crews=None`` means unlimited (always free)."""

    crews: tuple[Crew, ...] | None = None
    seed: int = 7
    bookings: list[Booking] = field(default_factory=list)

    @classmethod
    def unlimited(cls) -> CrewRoster:
        return cls(crews=None)

    @property
    def is_unlimited(self) -> bool:
        return self.crews is None

    def absent(self, crew_index: int, day: date) -> bool:
        crew = self.crews[crew_index]
        if crew.absence_probability <= 0:
            return False
        # Own stream (seed, 3) per crew and day: independent of query order and of
        # every other random stream in the plant.
        rng = np.random.default_rng([self.seed, 3, crew_index, day.toordinal()])
        return bool(rng.random() < crew.absence_probability)

    def free_crew(self, start: datetime, hours: float) -> str | None:
        """A crew that can do a job of ``hours`` starting at ``start``, or None."""

        if self.crews is None:
            return "unlimited"
        end = start + timedelta(hours=hours)
        for index, crew in enumerate(self.crews):
            shift_days = [
                begin.date()
                for begin, finish in crew.shift.windows(start.date(), start.tzinfo)
                if begin <= start and end <= finish
            ]
            if not shift_days or self.absent(index, shift_days[0]):
                continue
            if any(b.crew == crew.name and b.start < end and start < b.end for b in self.bookings):
                continue
            return crew.name
        return None

    def next_start(self, after: datetime, hours: float) -> datetime | None:
        """The earliest start at or after ``after`` (15 min steps, 14 days ahead) with a free crew."""

        t = after
        limit = after + timedelta(hours=SEARCH_HORIZON_H)
        while t <= limit:
            if self.free_crew(t, hours) is not None:
                return t
            t += timedelta(minutes=SEARCH_STEP_MIN)
        return None

    def book(self, crew: str, start: datetime, hours: float, kind: str) -> Booking:
        booking = Booking(crew, start, start + timedelta(hours=hours), kind)
        if self.crews is not None:
            self.bookings.append(booking)
        return booking


# Named rosters for studies (assumptions). The weekdays are Monday to Friday; a site
# with a different weekend sets its own.
ROSTERS: dict[str, tuple[Crew, ...] | None] = {
    "unlimited": None,
    # One crew on day shift, away about one working day in ten.
    "day_crew": (Crew("crew A", Shift(7.0, 12.0), absence_probability=0.1),),
    # One day crew shared with other units: free on about half of its working days.
    "shared_crew": (Crew("crew A", Shift(7.0, 12.0), absence_probability=0.5),),
    # Phase 10 sensitivity: the day crew plus a night crew (19:00 to 07:00, Monday to
    # Friday nights), each away about one working day in ten. Night washes become possible,
    # so the planner can use the daily cycle's night-time part load.
    "day_and_night_crew": (
        Crew("crew A", Shift(7.0, 12.0), absence_probability=0.1),
        Crew("crew B", Shift(19.0, 12.0), absence_probability=0.1),
    ),
}


def roster(name: str, seed: int = 7) -> CrewRoster:
    if name not in ROSTERS:
        raise ValueError(f"unknown crew roster {name!r}; known: {', '.join(ROSTERS)}")
    return CrewRoster(crews=ROSTERS[name], seed=seed)


# -- maintenance log ------------------------------------------------------------------------


def readings(tags: dict[str, float]) -> dict[str, float]:
    """The logged subset of a telemetry sample, plus the heat rate when the unit is on line."""

    out = {tag: round(float(tags[tag]), 3) for tag in LOG_TAGS if tag in tags}
    mw, fuel = tags.get("DWATT"), tags.get("FUEL_FLOW")
    if mw and fuel and mw > 0:
        out["heat_rate_kj_kwh"] = round(fuel * FUEL_LHV_MJ_PER_KG * 3600 / mw, 1)
    return out


@dataclass
class LogEntry:
    """One wash or filter change. Readings are measured telemetry, not simulator truth."""

    kind: str  # "offline_wash" or "filter_change"
    started_at: datetime
    crew: str
    cause: str = "planned"  # "planned" or "trip" (filter changed after a protection trip)
    requested_at: datetime | None = None  # first time it was asked for (None = not known)
    work_order: str | None = None
    finished_at: datetime | None = None  # first sample back on line
    before: dict[str, float] = field(default_factory=dict)
    after: dict[str, float] = field(default_factory=dict)
    # Share of the recoverable fouling the wash removed, as the advisor saw it once the
    # wash had settled (None until then, and always for filter changes).
    effectiveness: float | None = None
    synthetic: bool = True

    @property
    def waited_h(self) -> float:
        if self.requested_at is None:
            return 0.0
        return (self.started_at - self.requested_at).total_seconds() / 3600

    def to_dict(self) -> dict:
        payload = asdict(self)
        for key in ("started_at", "requested_at", "finished_at"):
            if payload[key] is not None:
                payload[key] = payload[key].isoformat()
        payload["waited_h"] = round(self.waited_h, 2)
        return payload

    @classmethod
    def from_dict(cls, payload: dict) -> LogEntry:
        data = {k: v for k, v in payload.items() if k != "waited_h"}
        for key in ("started_at", "requested_at", "finished_at"):
            if data.get(key) is not None:
                data[key] = datetime.fromisoformat(data[key])
        return cls(**data)


@dataclass
class MaintenanceLog:
    entries: list[LogEntry] = field(default_factory=list)

    def open(self, entry: LogEntry) -> LogEntry:
        self.entries.append(entry)
        return entry

    def observe(self, time: datetime, status: str, tags: dict[str, float]) -> None:
        """Close open entries with the first sample back on line."""

        if status != "running":
            return
        for entry in self.entries:
            if entry.finished_at is None:
                entry.finished_at = time
                entry.after = readings(tags)

    def record_effectiveness(self, effectiveness: float) -> None:
        """The advisor's settled view of the latest wash."""

        for entry in reversed(self.entries):
            if entry.kind == "offline_wash":
                entry.effectiveness = round(float(effectiveness), 4)
                return

    def last(self, kind: str) -> LogEntry | None:
        for entry in reversed(self.entries):
            if entry.kind == kind:
                return entry
        return None

    def save(self, path: Path) -> None:
        path.write_text("".join(json.dumps(e.to_dict()) + "\n" for e in self.entries), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> MaintenanceLog:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return cls([LogEntry.from_dict(json.loads(line)) for line in lines])


# -- work orders ----------------------------------------------------------------------------

DRAFT, APPROVED, IN_PROGRESS, DONE, CANCELLED = "draft", "approved", "in_progress", "done", "cancelled"
_NEXT = {
    DRAFT: (APPROVED, CANCELLED),
    APPROVED: (IN_PROGRESS, CANCELLED),
    IN_PROGRESS: (DONE,),
    DONE: (),
    CANCELLED: (),
}


@dataclass(frozen=True)
class WorkOrder:
    """A draft job made from an advisor recommendation. Only a person approves it."""

    id: str
    kind: str
    created_at: datetime
    justification: str
    state: str = DRAFT
    crew: str | None = None

    @classmethod
    def from_recommendation(cls, rec, number: int) -> WorkOrder:
        return cls(
            id=f"WO-{number:04d}",
            kind=rec.kind,
            created_at=rec.time,
            justification=rec.justification,
        )

    def move(self, state: str, crew: str | None = None) -> WorkOrder:
        if state not in _NEXT[self.state]:
            raise ValueError(f"work order {self.id}: {self.state} cannot become {state}")
        return replace(self, state=state, crew=crew or self.crew)

    def command(self) -> dict:
        """The plant command for an approved order (the order id travels as request_id)."""

        if self.state != APPROVED:
            raise ValueError(f"work order {self.id} is {self.state}, not approved")
        return {"command": self.kind, "request_id": self.id}
