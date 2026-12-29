"""Work order board (Phase 9b, synthetic): plan, crew, approve and follow a wash or filter change.

This sits on top of the thin field service module (Phase 9a). It reuses its crew
shifts, absences and maintenance log, and adds a board of jobs for the live twin:

    draft -> planned -> assigned -> in_progress -> done        (or cancelled before the start)

* A **draft** comes from an advisor recommendation, or from a person.
* **Planned** has a start time, **assigned** also has a crew that is free for the whole job.
* A person **approves** the job for that slot. Nothing goes to the plant without a name. The
  board sends the command when simulated time reaches the slot (at 900x a shift lasts under a
  minute, too short to click in).
* **In progress** and **done** follow what the plant simulator reports, not a click: its
  acknowledgement starts the job and the first sample after the work ends it. The maintenance
  log records when the unit is back on line, which is later if the line is out.

The board does no bus or database I/O: it is fed messages and calls ``dispatch`` and
``reject``, never while it holds its lock, so a slow database cannot stall the telemetry. Crews
are made up. The crew calendar binds this board only: the live simulator has no roster, so a
direct unit command still works at any hour. Studies (gate 5, Phase 10) do not use this module.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from pathlib import Path

from .bus import starts_new_run
from .field_service import (
    SEARCH_HORIZON_H,
    SEARCH_STEP_MIN,
    Crew,
    CrewRoster,
    LogEntry,
    MaintenanceLog,
    Shift,
    readings,
)
from .simulator import COMMANDS, FILTER_CHANGE, FILTER_TRIP, OFFLINE_WASH

_log = logging.getLogger(__name__)

DRAFT, PLANNED, ASSIGNED = "draft", "planned", "assigned"
IN_PROGRESS, DONE, CANCELLED = "in_progress", "done", "cancelled"
WAITING = (DRAFT, PLANNED, ASSIGNED)  # not started: can still be planned or cancelled
JOB_KINDS = (OFFLINE_WASH, FILTER_CHANGE)

# How late after its slot an approved job may still be sent, and how long the plant has to answer.
SLOT_GRACE = timedelta(hours=1)
ACK_TIMEOUT = timedelta(hours=1)
CALENDAR_DAYS = 14

# The board's crews (assumptions): one on days and one on nights, Monday to Friday.
BOARD_CREWS = (
    Crew("Crew A", Shift(7.0, 12.0), absence_probability=0.1),
    Crew("Crew B", Shift(19.0, 12.0), absence_probability=0.1),
)


class BoardError(ValueError):
    """A step the board refuses, with a reason a person can read."""


@dataclass
class Order:
    id: str
    kind: str
    justification: str
    state: str = DRAFT
    created_at: datetime | None = None  # None: made before the first telemetry
    recommendation_id: int | None = None
    planned_start: datetime | None = None
    crew: str | None = None
    approved: bool = False
    decided_by: str | None = None  # who approved or cancelled it
    request_id: str | None = None  # the command's id on the bus, once sent
    sent_at: datetime | None = None  # sent and not answered yet
    started_at: datetime | None = None
    finished_at: datetime | None = None
    reason: str | None = None  # the last refusal, or why it was cancelled
    history: list[dict] = field(default_factory=list)

    @property
    def duration(self) -> timedelta:
        return timedelta(hours=COMMANDS[self.kind].duration_h)

    @property
    def window(self) -> tuple[datetime, datetime] | None:
        """When the unit is booked for this job (None: no slot, or no longer booked)."""

        start = self.started_at or self.planned_start
        if start is None or self.state not in (PLANNED, ASSIGNED, IN_PROGRESS):
            return None
        return start, start + self.duration

    def to_dict(self) -> dict:
        out = {}
        for f in fields(self):
            value = getattr(self, f.name)
            out[f.name] = value.isoformat() if isinstance(value, datetime) else value
        out["history"] = [dict(h) for h in self.history]
        start = self.started_at or self.planned_start
        out["planned_end"] = None if start is None else (start + self.duration).isoformat()
        out["duration_h"] = COMMANDS[self.kind].duration_h
        out["synthetic"] = True
        return out

    @classmethod
    def from_dict(cls, payload: dict) -> Order:
        data = {f.name: payload[f.name] for f in fields(cls) if f.name in payload}
        for key in ("created_at", "planned_start", "sent_at", "started_at", "finished_at"):
            if data.get(key) is not None:
                data[key] = datetime.fromisoformat(data[key])
        return cls(**data)


def _no_dispatch(_order: Order) -> str:
    raise BoardError("the twin is not connected to the plant simulator")


class WorkOrderBoard:
    """The jobs, the crews and the maintenance log of one live unit. Thread-safe."""

    def __init__(
        self,
        crews: tuple[Crew, ...] = BOARD_CREWS,
        seed: int = 7,
        path: Path | None = None,
        dispatch: Callable[[Order], str] = _no_dispatch,
        reject: Callable[[int, str], None] = lambda _rec_id, _by: None,
        notify: Callable[[str, object], None] = lambda _kind, _data: None,
        background: Callable[[Callable[[], None]], None] = lambda job: job(),
    ) -> None:
        self.roster = CrewRoster(crews=crews, seed=seed)
        self.path = path
        # dispatch(order) sends the job's command and returns its request id; reject(id, by)
        # turns an open recommendation down; notify(kind, data) tells the live stream.
        # background(job) runs a send that telemetry triggered (the API uses a thread).
        self.dispatch, self.reject, self.notify = dispatch, reject, notify
        self.background = background
        self.orders: list[Order] = []
        self.log = MaintenanceLog()
        self.now: datetime | None = None
        self._status: str | None = None
        self._tags: dict[str, float] = {}
        self._absences: dict[tuple[int, date], bool] = {}
        self._crews_sent: list[dict] | None = None
        # Orders with a dispatch or reject call running, and the events held until it returns.
        self._busy: dict[str, list[Callable[[], None]]] = {}
        self._lock = threading.RLock()
        if path is not None and path.exists():
            self._load(path)

    # -- crews and slots ----------------------------------------------------------------------

    def _absent(self, index: int, day: date) -> bool:
        key = (index, day)
        if key not in self._absences:
            self._absences[key] = self.roster.absent(index, day)
        return self._absences[key]

    def _crew_free(self, index: int, start: datetime, end: datetime) -> bool:
        """On shift and not absent for the whole of ``[start, end]``."""

        for begin, finish in self.roster.crews[index].shift.windows(start.date(), start.tzinfo):
            if begin <= start and end <= finish:
                return not self._absent(index, begin.date())
        return False

    def _unit_booked(self, start: datetime, end: datetime, skip: Order | None) -> Order | None:
        """Another job in that time: the unit can only be down for one, whoever does it."""

        for other in self.orders:
            window = other.window
            if other is not skip and window and window[0] < end and start < window[1]:
                return other
        return None

    def _free_crews(self, start: datetime, hours: timedelta, skip: Order | None = None) -> list[str]:
        end = start + hours
        if self._unit_booked(start, end, skip) is not None:
            return []
        return [c.name for i, c in enumerate(self.roster.crews) if self._crew_free(i, start, end)]

    def _next_slot(
        self, after: datetime, hours: timedelta, crew: str | None = None, skip: Order | None = None
    ) -> tuple[datetime, str] | None:
        """The first start at or after ``after`` with a free crew (or with ``crew`` free)."""

        t, limit = after, after + timedelta(hours=SEARCH_HORIZON_H)
        while t <= limit:
            free = self._free_crews(t, hours, skip)
            if crew in free or (crew is None and free):
                return t, crew or free[0]
            t += timedelta(minutes=SEARCH_STEP_MIN)
        return None

    # -- a person's steps -----------------------------------------------------------------------

    def create(self, kind: str, by: str) -> dict:
        """A job a person asks for without a recommendation."""

        with self._lock:
            if kind not in JOB_KINDS:
                raise BoardError(f"kind must be one of {JOB_KINDS}")
            existing = self._open(kind)
            if existing is not None:
                raise BoardError(f"{existing.id} is already open for this kind of job")
            order = self._add(kind, "Requested by a person, without a recommendation.", None)
            return self._changed(order, "created", by)

    def plan(
        self, order_id: str, by: str, start: datetime | None = None, crew: str | None = None
    ) -> dict:
        """Give the job a start (the next free slot if none is named), and a crew if named."""

        with self._lock:
            order, now = self._waiting(order_id), self._clock()
            self._check_crew(crew)
            if start is None:
                slot = self._next_slot(now, order.duration, crew, order)
                if slot is None:
                    raise BoardError(f"no free slot in the next {SEARCH_HORIZON_H // 24} days")
                start = slot[0]
            elif start.tzinfo is None:
                raise BoardError("start needs a time zone")
            elif start < now:
                raise BoardError(f"start is in the past (it is now {_text(now)})")
            elif start > now + timedelta(hours=SEARCH_HORIZON_H):
                raise BoardError(f"start is more than {SEARCH_HORIZON_H // 24} days ahead")
            else:
                start = start.astimezone(now.tzinfo)
                self._check_slot(order, start, crew)
            # Approval was for the old slot, so a new one needs a new approval.
            order.planned_start, order.crew, order.approved = start, crew, False
            order.decided_by = order.reason = None
            order.state = PLANNED if crew is None else ASSIGNED
            return self._changed(order, f"planned for {_text(start)}" + (f", {crew}" if crew else ""), by)

    def assign(self, order_id: str, by: str, crew: str) -> dict:
        with self._lock:
            order, now = self._waiting(order_id), self._clock()
            if order.planned_start is None:
                raise BoardError(f"{order_id} has no planned start yet")
            self._check_crew(crew)
            self._check_slot(order, max(order.planned_start, now), crew)
            order.crew, order.state = crew, ASSIGNED
            order.approved, order.decided_by, order.reason = False, None, None
            return self._changed(order, f"assigned to {crew}", by)

    def approve(self, order_id: str, by: str) -> dict:
        """Approve the job for its slot; a missing slot or crew is filled with the next free one."""

        with self._lock:
            order, now = self._waiting(order_id), self._clock()
            if order.approved:
                raise BoardError(f"{order_id} is already approved")
            if order.planned_start is not None and now > order.planned_start + SLOT_GRACE:
                raise BoardError(
                    f"the slot at {_text(order.planned_start)} has passed; plan a new one"
                )
            if order.planned_start is None:
                slot = self._next_slot(now, order.duration, None, order)
                if slot is None:
                    raise BoardError(f"no free slot in the next {SEARCH_HORIZON_H // 24} days")
                order.planned_start, order.crew = slot
            else:
                # A late start has to fit the crew's shift as well.
                start = max(order.planned_start, now)
                self._check_slot(order, start, order.crew)
                order.crew = order.crew or self._free_crews(start, order.duration, order)[0]
            order.state, order.approved = ASSIGNED, True
            order.decided_by, order.reason = by, None
            self._note(order, f"approved for {_text(order.planned_start)}, {order.crew}", by)
            due = order.planned_start <= now
            if due:
                self._claim(order)
            view = self._changed(order)
        return self._deliver(order) if due else view

    def cancel(self, order_id: str, by: str, reason: str = "") -> dict:
        with self._lock:
            order = self._waiting(order_id)
            self._busy[order.id] = []
        try:
            if order.recommendation_id is not None:
                self.reject(order.recommendation_id, by)
            with self._lock:
                if order.state == CANCELLED:  # closed meanwhile, by a trip or a new run
                    return order.to_dict()
                if order.state not in WAITING:
                    raise BoardError(f"{order_id} is {order.state.replace('_', ' ')}")
                order.decided_by = by
                return self._close(order, reason.strip() or f"Cancelled by {by}.", by)
        finally:
            self._release(order)

    # -- what the plant and the twin report ------------------------------------------------------

    def on_recommendation(self, rec: dict) -> None:
        kind, rec_id = rec.get("kind"), rec.get("id")
        if kind not in JOB_KINDS or rec.get("status", "open") != "open":
            return
        with self._lock:
            text = str(rec.get("justification") or "")
            # Ids can start again with a new database, so the text has to match as well.
            if any(o.recommendation_id == rec_id and o.justification == text for o in self.orders):
                return
            order = self._open(kind)
            if order is not None and order.id in self._busy:
                self._busy[order.id].append(lambda: self.on_recommendation(rec))
            elif order is None:
                order = self._add(kind, text, rec_id, rec.get("time"))
                self._changed(order, f"draft from recommendation {rec_id}")
            elif order.state in WAITING and order.sent_at is None:
                order.recommendation_id, order.justification = rec_id, text
                self._changed(order, f"linked to recommendation {rec_id}")

    def on_decision(self, decision: dict) -> None:
        """A recommendation turned down elsewhere, or expired, cancels its job. An approval
        needs nothing here: the command's acknowledgement follows."""

        reason = {
            "rejected": "The recommendation was rejected.",
            "expired": decision.get("reason") or "The recommendation no longer applies.",
        }.get(decision.get("status"))
        if reason is None:
            return
        with self._lock:
            for order in self.orders:
                if (
                    order.recommendation_id == decision.get("id")
                    and order.state in WAITING
                    and order.sent_at is None
                    and order.id not in self._busy
                ):
                    self._close(order, reason)

    def on_ack(self, ack: dict, tags: dict[str, float] | None = None) -> None:
        """``tags``: the readings when the ack came, if it was held back (default: the latest)."""

        command = ack.get("command")
        if not isinstance(command, dict) or command.get("command") not in JOB_KINDS:
            return
        kind, request_id = command["command"], command.get("request_id")
        with self._lock:
            tags = self._tags if tags is None else tags
            order = self._open(kind)
            if (
                order is not None
                and order.id in self._busy
                and request_id != f"rec-{order.recommendation_id}"
            ):
                # It can be the answer to the command being sent, whose id is not known yet.
                self._busy[order.id].append(lambda: self.on_ack(ack, tags))
                return
            if order is not None and (
                order.state not in WAITING
                or request_id is None
                or request_id not in (order.request_id, f"rec-{order.recommendation_id}")
            ):
                order = None
            if not ack.get("accepted"):
                if order is not None:
                    order.sent_at, order.approved = None, False
                    order.reason = f"Refused by the plant simulator: {ack.get('reason')}."
                    self._changed(order, "refused by the plant simulator")
                return
            time = _time(ack.get("time")) or self.now
            if time is None:
                return
            if order is None:
                self._supersede(kind, f"Already done by a direct command ({request_id or 'no id'}).")
            self.log.open(
                LogEntry(
                    kind=kind,
                    started_at=time,
                    crew=(order.crew if order else None) or "not assigned",
                    requested_at=order.created_at if order else time,
                    work_order=order.id if order else request_id,
                    before=readings(tags),
                )
            )
            if order is not None:
                order.state, order.started_at, order.sent_at = IN_PROGRESS, time, None
                order.request_id, order.reason = request_id, None
                self._changed(order, "started")
            else:
                self._save()

    def on_telemetry(self, message: dict) -> None:
        time, status = _time(message.get("time")), message.get("status")
        tags = message.get("tags") or {}
        if time is None or status is None:
            return
        with self._lock:
            if self.now is not None and starts_new_run(
                {"time": self.now.isoformat()},
                {"time": time.isoformat(), "seq": message.get("seq", 2)},  # 2: not a first sample
            ):
                self._new_run()
            if self.now is not None and time <= self.now:
                return
            self.now = time
            previous = self._status
            if status == FILTER_TRIP and previous not in (None, FILTER_TRIP):
                self._supersede(FILTER_CHANGE, "The filter was changed on a call-out after a trip.")
                self.log.open(
                    LogEntry(
                        kind=FILTER_CHANGE,
                        started_at=time,
                        crew="call-out",
                        cause="trip",
                        before=readings(self._tags),
                    )
                )
                self._save()
            if status == "running" and any(e.finished_at is None for e in self.log.entries):
                self.log.observe(time, status, tags)
                self._save()
            self._status, self._tags = status, tags
            for order in self.orders:
                # The plant's status is the job's kind while the work lasts. The work can end with
                # the unit still down (a line trip): the crew is free then, the log entry stays open.
                if order.state == IN_PROGRESS and status != order.kind:
                    order.state, order.finished_at = DONE, time
                    self._changed(order, "done")
            due = [order for order in self.orders if self._follow_slot(order, time)]
            self._crews_changed()
        for order in due:
            self.background(lambda order=order: self._deliver(order))

    def _follow_slot(self, order: Order, now: datetime) -> bool:
        """True when the job has to be sent now (the caller does it, without the lock)."""

        if order.state not in WAITING or order.planned_start is None or order.id in self._busy:
            return False
        if order.sent_at is not None:
            if now - order.sent_at > ACK_TIMEOUT:
                order.sent_at, order.approved = None, False
                order.reason = "The plant simulator did not answer."
                self._changed(order, "no answer from the plant simulator")
        elif now > order.planned_start + SLOT_GRACE:
            what = "could be sent" if order.approved else "was approved"
            order.reason = f"The slot at {_text(order.planned_start)} passed before the job {what}."
            order.state, order.planned_start, order.crew = DRAFT, None, None
            order.approved, order.decided_by = False, None
            self._changed(order, "slot missed, back to draft")
        elif order.approved and now >= order.planned_start:
            self._claim(order)
            self._changed(order)
            return True
        return False

    # -- views ----------------------------------------------------------------------------------

    def orders_view(self) -> list[dict]:
        """Newest first."""

        with self._lock:
            return [o.to_dict() for o in reversed(self.orders)]

    def crews_view(self) -> list[dict]:
        with self._lock:
            now, out = self.now, []
            wash = timedelta(hours=COMMANDS[OFFLINE_WASH].duration_h)
            for index, crew in enumerate(self.roster.crews):
                job = next(
                    (o for o in self.orders if o.state == IN_PROGRESS and o.crew == crew.name), None
                )
                state, slot = "off_shift", None
                if now is not None:
                    for begin, end in crew.shift.windows(now.date(), now.tzinfo):
                        if begin <= now < end:
                            state = "absent" if self._absent(index, begin.date()) else "available"
                    slot = self._next_slot(now, wash, crew.name)
                out.append(
                    {
                        "name": crew.name,
                        "state": "working" if job else state,
                        "work_order": job.id if job else None,
                        "next_start": slot[0].isoformat() if slot else None,
                        "synthetic": True,
                    }
                )
            return out

    def calendar(self, days: int = CALENDAR_DAYS) -> list[dict]:
        """Each crew's shifts from today on, absences included. Jobs are in ``orders_view``.

        After midnight it starts a day earlier while last night's shift is still on.
        """

        with self._lock:
            if self.now is None:
                return []
            out, now, first = [], self.now, self.now.date()
            for crew in self.roster.crews:
                for begin, end in crew.shift.windows(now.date(), now.tzinfo):
                    if begin <= now < end:
                        first = min(first, begin.date())
            for offset in range(days):
                day = first + timedelta(days=offset)
                for index, crew in enumerate(self.roster.crews):
                    shift = [
                        w for w in crew.shift.windows(day, now.tzinfo) if w[0].date() == day
                    ]
                    status = "off"
                    if shift:
                        status = "absent" if self._absent(index, day) else "on_shift"
                    out.append(
                        {
                            "date": day.isoformat(),
                            "crew": crew.name,
                            "status": status,
                            "start": shift[0][0].isoformat() if shift else None,
                            "end": shift[0][1].isoformat() if shift else None,
                        }
                    )
            return out

    def view(self) -> dict:
        with self._lock:
            return {
                "now": self.now.isoformat() if self.now else None,
                "orders": self.orders_view(),
                "crews": self.crews_view(),
                "calendar": self.calendar(),
                "log": [e.to_dict() for e in reversed(self.log.entries)],
                "synthetic": True,
                "simulator_only": True,
            }

    # -- inside -----------------------------------------------------------------------------------

    def _clock(self) -> datetime:
        if self.now is None:
            raise BoardError("no telemetry yet, so the simulated time is not known")
        return self.now

    def _find(self, order_id: str) -> Order:
        for order in self.orders:
            if order.id == order_id:
                return order
        raise KeyError(order_id)

    def _waiting(self, order_id: str) -> Order:
        order = self._find(order_id)
        if order.state not in WAITING:
            raise BoardError(f"{order_id} is {order.state.replace('_', ' ')}")
        if order.sent_at is not None:
            raise BoardError(f"{order_id} has been sent to the plant simulator")
        if order.id in self._busy:
            raise BoardError(f"{order_id} is being sent or cancelled")
        return order

    def _open(self, kind: str) -> Order | None:
        """The one open job of a kind (the board never holds two)."""

        for order in self.orders:
            if order.kind == kind and order.state not in (DONE, CANCELLED):
                return order
        return None

    def _check_crew(self, crew: str | None) -> None:
        if crew is not None and crew not in {c.name for c in self.roster.crews}:
            raise BoardError(f"there is no crew {crew!r}")

    def _check_slot(self, order: Order, start: datetime, crew: str | None) -> None:
        booked = self._unit_booked(start, start + order.duration, order)
        if booked is not None:
            raise BoardError(f"the unit is booked for {booked.id} at that time")
        free = self._free_crews(start, order.duration, order)
        if not free or (crew is not None and crew not in free):
            slot = self._next_slot(start, order.duration, crew, order)
            when = f"next free: {_text(slot[0])}" if slot else "none in the next 14 days"
            raise BoardError(
                f"{crew or 'no crew'} is {'not ' if crew else ''}free for "
                f"{COMMANDS[order.kind].duration_h:g} h from {_text(start)} ({when})"
            )

    def _add(self, kind: str, text: str, rec_id: int | None, time: str | None = None) -> Order:
        order = Order(
            id=f"WO-{len(self.orders) + 1:04d}",
            kind=kind,
            justification=text,
            created_at=_time(time) or self.now,
            recommendation_id=rec_id,
        )
        self.orders.append(order)
        return order

    def _claim(self, order: Order) -> None:
        """Mark the job as sent before the call, so that nothing can send or change it twice."""

        order.sent_at = self.now
        self._busy[order.id] = []
        self._note(order, "sending to the plant simulator")

    def _deliver(self, order: Order) -> dict:
        """Send a claimed job. Call it without the lock: it can wait for the database."""

        request_id = error = None
        try:
            request_id = self.dispatch(order)
        except BoardError as exc:
            error = str(exc)
        except Exception as exc:  # noqa: BLE001 - the job must not stay marked as sent
            _log.exception("could not send %s", order.id)
            error = type(exc).__name__
        with self._lock:
            # The plant's answer can come first; then the order has already moved on.
            if order.state in WAITING:
                if error is None:
                    order.request_id = request_id
                    if order.sent_at is not None:
                        order.sent_at = self.now  # the wait for an answer starts here
                    self._changed(order)
                elif order.sent_at is not None:
                    order.sent_at, order.approved = None, False
                    order.reason = f"Not sent: {error}."
                    self._changed(order, "could not be sent")
            self._release(order)
            return order.to_dict()

    def _release(self, order: Order) -> None:
        """The call is over: take the events that came in meanwhile."""

        with self._lock:
            for event in self._busy.pop(order.id, []):
                event()

    def _supersede(self, kind: str, reason: str) -> None:
        order = self._open(kind)
        if order is not None and order.state in WAITING:
            self._close(order, reason)

    def _close(self, order: Order, reason: str, by: str | None = None) -> dict:
        order.state, order.reason = CANCELLED, reason
        order.approved, order.sent_at = False, None
        return self._changed(order, "cancelled", by)

    def _new_run(self) -> None:
        """The simulator was started again: the open jobs belong to a run that no longer exists."""

        for order in self.orders:
            if order.state not in (DONE, CANCELLED):
                self._close(order, "The plant simulator was restarted.")
        self.log.entries = [e for e in self.log.entries if e.finished_at is not None]
        self.now, self._status, self._tags = None, None, {}

    def _note(self, order: Order, what: str, by: str | None = None) -> None:
        at = self.now.isoformat() if self.now else None
        order.history.append({"at": at, "what": what, "by": by})

    def _changed(self, order: Order, what: str | None = None, by: str | None = None) -> dict:
        if what is not None:
            self._note(order, what, by)
        self._save()
        view = order.to_dict()
        self.notify("work_order", view)
        self._crews_changed()
        return view

    def _crews_changed(self) -> None:
        crews = self.crews_view()
        if crews != self._crews_sent:
            self._crews_sent = crews
            self.notify("crews", crews)

    def _save(self) -> None:
        if self.path is None:
            return
        body = {
            "now": self.now.isoformat() if self.now else None,
            "orders": [o.to_dict() for o in self.orders],
            "log": [e.to_dict() for e in self.log.entries],
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_suffix(".part")
            part.write_text(json.dumps(body, indent=1), encoding="utf-8")
            os.replace(part, self.path)
        except OSError:
            _log.warning("could not save the work order board", exc_info=True)

    def _load(self, path: Path) -> None:
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
            orders = [Order.from_dict(o) for o in body["orders"]]
            entries = [LogEntry.from_dict(e) for e in body["log"]]
            now = _time(body["now"])
        except (OSError, ValueError, KeyError, TypeError):
            # Keep the unreadable file for a person to look at; start with an empty board.
            _log.warning("could not read %s; starting an empty board", path, exc_info=True)
            os.replace(path, path.with_suffix(".unreadable"))
            return
        self.orders, self.log.entries, self.now = orders, entries, now


def _time(value: object) -> datetime | None:
    """An ISO time with a zone, or None."""

    try:
        time = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    return None if time is None or time.tzinfo is None else time


def _text(time: datetime) -> str:
    return f"{time:%Y-%m-%d %H:%M}"
