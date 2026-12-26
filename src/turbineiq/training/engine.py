"""One run of a training scenario: the simulated unit, its events and the money.

``ScenarioRun`` wraps the plant simulator. Before each step it works out
which scenario events are in force and applies them (dust storms, heat waves,
sensor faults, price windows, dispatcher requests); after it, it adds the
step to the ledger: true net margin at the current power price, the direct
cost of each accepted action, trips and time offline.

The session runner (a trainee at the controls), the reference policies and
the debrief all use this class, so every run is counted the same way.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from datetime import timedelta

from turbineiq.plant.sensors import SensorModel
from turbineiq.plant.simulator import (
    COMMANDS,
    FILTER_TRIP,
    GRID_TRIP,
    RUNNING,
    PlantSimulator,
    Telemetry,
    TruthRecord,
)
from turbineiq.twin.advisor import FILTER, WASH, AdvisorConfig

from .scenario import GRID_EVENT_KINDS, Event, Scenario, grid_event

TRAINING_ASSET_PREFIX = "TIQ-TRAIN-"
DEFAULT_TRAINING_ASSET = "TIQ-TRAIN-01"
# Tail: the common rule every run follows after the session (see DebriefSpec).
TAIL_STEP_MINUTES = 240.0
TAIL_FILTER_LIMIT_MBAR = AdvisorConfig().filter_dp_limit_mbar
# A dispatcher request counts as met while the output is within this of it.
DISPATCH_TOLERANCE_MW = 2.0


def _grid_group(kind: str) -> str | None:
    """What a grid event acts on: two events of one group cannot run at the same time."""

    if kind not in GRID_EVENT_KINDS:
        return None
    return "frequency" if kind in ("frequency_dip", "high_frequency") else kind


@dataclass
class Ledger:
    """Money and energy for one run. Margin uses the simulator's *true* output and fuel."""

    margin_usd: float = 0.0
    direct_usd: float = 0.0
    energy_mwh: float = 0.0
    fuel_gj: float = 0.0
    offline_h: float = 0.0
    trips: int = 0
    washes: int = 0
    filter_changes: int = 0

    @property
    def net_usd(self) -> float:
        return self.margin_usd - self.direct_usd

    def to_dict(self) -> dict:
        return {
            "net_usd": round(self.net_usd, 0),
            "margin_usd": round(self.margin_usd, 0),
            "direct_usd": round(self.direct_usd, 0),
            "energy_mwh": round(self.energy_mwh, 1),
            "fuel_gj": round(self.fuel_gj, 0),
            "offline_h": round(self.offline_h, 2),
            "trips": self.trips,
            "washes": self.washes,
            "filter_changes": self.filter_changes,
        }


@dataclass(frozen=True)
class Action:
    at_h: float
    time: str
    command: str
    mw: float | None
    accepted: bool
    reason: str
    source: str  # trainee, policy, dispatch or tail

    def to_dict(self) -> dict:
        return {
            "at_h": round(self.at_h, 2),
            "time": self.time,
            "command": self.command,
            "mw": self.mw,
            "accepted": self.accepted,
            "reason": self.reason,
            "source": self.source,
        }


@dataclass(frozen=True)
class StepResult:
    telemetry: Telemetry
    truth: TruthRecord
    started: tuple[Event, ...]
    ended: tuple[Event, ...]
    price_multiplier: float
    tripped: bool


@dataclass
class DispatchRecord:
    met_h: float = 0.0
    requested_h: float = 0.0


class ScenarioRun:
    def __init__(
        self,
        scenario: Scenario,
        events: tuple[Event, ...] | None = None,
        asset_id: str = DEFAULT_TRAINING_ASSET,
    ) -> None:
        if not asset_id.startswith(TRAINING_ASSET_PREFIX):
            raise ValueError(f"training runs only on assets named {TRAINING_ASSET_PREFIX}*")
        self.scenario = scenario
        self.events: list[Event] = list(scenario.events if events is None else events)
        self.sim = PlantSimulator(
            asset_id=asset_id,
            start=scenario.start,
            step_minutes=scenario.step_minutes,
            seed=scenario.seed,
            rates=scenario.rates,
            sensors=SensorModel(seed=scenario.seed),
            degradation=scenario.initial,
        )
        self.economics = scenario.economics
        self.elapsed_h = 0.0
        self.ledger = Ledger()
        self.tail_ledger: Ledger | None = None
        self.actions: list[Action] = []
        self.timeline: list[dict] = []
        self.dispatch = DispatchRecord()
        self.injected: list[dict] = []
        self.session_end_state: dict | None = None
        self._active: dict[str, Event] = {}
        self._events_hour: float | None = None
        self._changes: tuple[tuple[Event, ...], tuple[Event, ...]] = ((), ())
        self._was_tripped = False
        self._was_grid_trip = False

    # -- state ----------------------------------------------------------------------------------

    @property
    def done(self) -> bool:
        return self.elapsed_h >= self.scenario.duration_h - 1e-9

    @property
    def active_events(self) -> tuple[Event, ...]:
        return tuple(self._active.values())

    @property
    def dispatch_mw(self) -> float | None:
        requests = [e.mw for e in self._active.values() if e.kind == "dispatch"]
        return requests[-1] if requests else None

    @property
    def price_multiplier(self) -> float:
        return math.prod(e.multiplier for e in self._active.values() if e.kind == "price_window")

    def pending_events(self) -> tuple[Event, ...]:
        """Events that have not started yet (an instructor may bring one forward)."""

        return tuple(e for e in self.events if e.at_h > self.elapsed_h + 1e-9 and e.every_h is None)

    # -- inputs -----------------------------------------------------------------------------

    def command(self, command: dict, source: str = "trainee"):
        """Pass one unit command to the simulator (its own allowlist applies) and record it."""

        result = self.sim.handle_command(command)
        name = command.get("command") if isinstance(command, dict) else None
        mw = command.get("mw") if isinstance(command, dict) else None
        self.actions.append(
            Action(
                at_h=self.elapsed_h,
                time=self.sim.time.isoformat(),
                command=str(name),
                mw=mw if isinstance(mw, (int, float)) and not isinstance(mw, bool) else None,
                accepted=result.accepted,
                reason=result.reason,
                source=source,
            )
        )
        if result.accepted and name == WASH:
            self.ledger.washes += 1
            self.ledger.direct_usd += self.economics.wash_direct_cost
        elif result.accepted and name == FILTER:
            self.ledger.filter_changes += 1
            self.ledger.direct_usd += self.economics.filter_direct_cost
        return result

    def inject(self, event_id: str, by: str = "instructor") -> Event:
        """Start one of the scenario's own events now instead of at its time."""

        for i, event in enumerate(self.events):
            if event.id == event_id:
                if event not in self.pending_events():
                    raise ValueError(f"event {event_id!r} has already started")
                moved = replace(event, at_h=self.elapsed_h)
                self.events[i] = moved
                self.injected.append(
                    {"event": event_id, "at_h": round(self.elapsed_h, 2), "by": by}
                )
                self._events_hour = None  # take it into account before the next interval
                return moved
        raise ValueError(f"no event {event_id!r} in this scenario")

    def add_grid_event(self, raw: dict, by: str = "instructor") -> Event:
        """Start a grid event the scenario does not have, now. ``raw`` is as in a scenario file."""

        taken = {e.id for e in self.events}
        n = 1
        while (event_id := f"instructor-{n}") in taken:
            n += 1
        event = grid_event({**raw, "id": event_id}, self.scenario, self.elapsed_h)
        end = event.at_h + event.duration_h
        group = _grid_group(event.kind)
        for other in self.events:
            # Two of the same group at once would add up (frequency) or hide each other.
            if (
                _grid_group(other.kind) == group
                and other.at_h < end - 1e-9
                and event.at_h < other.at_h + other.duration_h - 1e-9
            ):
                raise ValueError(
                    f"it would overlap {other.id!r} "
                    f"({other.at_h:g} to {other.at_h + other.duration_h:g} h)"
                )
        self.events.append(event)
        self.injected.append({"event": event.id, "at_h": round(self.elapsed_h, 2), "by": by})
        self._events_hour = None  # take it into account before the next interval
        return event

    # -- time step ----------------------------------------------------------------------------

    def update_events(self) -> tuple[tuple[Event, ...], tuple[Event, ...]]:
        """Bring the events in force up to date for the interval that starts now.

        ``step`` calls it; call it first yourself to act on an event before the
        interval runs (a dispatcher request, say). Returns the events that started
        and ended since the last step.
        """

        hour = self.elapsed_h
        if self._events_hour is None or abs(self._events_hour - hour) > 1e-9:
            self._events_hour = hour
            now = {e.id: e for e in self.events if e.active_at(hour)}
            started = tuple(e for k, e in now.items() if k not in self._active)
            ended = tuple(e for k, e in self._active.items() if k not in now)
            self._active = now
            self._apply(started, ended)
            for event, what in [(e, "start") for e in started] + [(e, "end") for e in ended]:
                self.timeline.append(
                    {"at_h": round(hour, 2), "event": event.id, "kind": event.kind, "what": what}
                )
            self._changes = (self._changes[0] + started, self._changes[1] + ended)
        return self._changes

    def step(self) -> StepResult:
        hour = self.elapsed_h
        started, ended = self.update_events()
        self._changes = ((), ())

        multiplier = self.price_multiplier
        telemetry, truth = self.sim.step()
        step_h = self.sim.step_minutes / 60.0
        tripped = self._account(self.ledger, truth, step_h, multiplier)
        if tripped:
            self.timeline.append({"at_h": round(hour, 2), "event": "filter_trip", "what": "trip"})
        grid_trip = truth.status == GRID_TRIP
        if grid_trip and not self._was_grid_trip:
            self.timeline.append({"at_h": round(hour, 2), "event": "grid_trip", "what": "trip"})
            self._was_grid_trip = True
        elif self._was_grid_trip and truth.status == RUNNING:
            # Back on the grid, not a wash started while the line is out.
            self.timeline.append({"at_h": round(hour, 2), "event": "grid_trip", "what": "restart"})
            self._was_grid_trip = False
        requested = self.dispatch_mw
        if requested is not None:
            self.dispatch.requested_h += step_h
            if truth.status == RUNNING and abs(truth.true_tags["DWATT"] - requested) <= (
                DISPATCH_TOLERANCE_MW
            ):
                self.dispatch.met_h += step_h
        self.elapsed_h = hour + step_h
        return StepResult(telemetry, truth, started, ended, multiplier, tripped)

    def _apply(self, started: tuple[Event, ...], ended: tuple[Event, ...]) -> None:
        active = self._active.values()
        self.sim.environment_multiplier = math.prod(
            e.multiplier for e in active if e.kind == "dust_storm"
        )
        self.sim.ambient_offset_k = sum(e.offset_k for e in active if e.kind == "heat_wave")
        grid = self.sim.grid
        grid.frequency_offset_hz = sum(
            e.offset_hz for e in active if e.kind in ("frequency_dip", "high_frequency")
        )
        grid.voltage_depth_pu = max(
            (e.depth_pu for e in active if e.kind == "voltage_sag"), default=0.0
        )
        grid.line_open = any(e.kind == "line_trip" for e in active)
        for event in ended:
            if event.kind == "sensor_fault":
                self.sim.sensors.clear_fault(event.tag)
        for event in started:
            if event.kind == "sensor_fault":
                self.sim.sensors.set_fault(event.tag, event.mode, event.rate_per_h)

    def _account(self, ledger: Ledger, truth: TruthRecord, step_h: float, price: float) -> bool:
        e = self.economics
        tripped = truth.status == FILTER_TRIP and not self._was_tripped
        self._was_tripped = truth.status == FILTER_TRIP
        if tripped:
            ledger.trips += 1
            ledger.direct_usd += e.filter_direct_cost
        if truth.status == RUNNING:
            mw = truth.true_tags["DWATT"]
            kg_s = truth.true_tags["FUEL_FLOW"]
            power = mw * e.power_price_per_mwh * price
            fuel = kg_s * 3600 * e.fuel_price_per_kg
            online_h = step_h * truth.online_fraction
            ledger.offline_h += step_h - online_h
            ledger.margin_usd += (power - fuel) * online_h
            ledger.energy_mwh += mw * online_h
            ledger.fuel_gj += kg_s * 3600 * online_h * e.fuel_lhv_mj_per_kg / 1000
        else:
            ledger.offline_h += step_h
        return tripped

    # -- after the session ----------------------------------------------------------------------

    def run_tail(self) -> Ledger:
        """Continue under the common rule so every run is judged over the same horizon.

        Events end, faulty instruments are repaired, the unit runs at base load
        with no wash, and the filter is changed when its *true* pressure drop
        reaches the advisor's limit. Prices are the scenario's base prices.
        """

        ledger = Ledger()
        days = self.scenario.debrief.tail_days
        self.session_end_state = self.end_state()
        self._active = {}
        self.sim.environment_multiplier, self.sim.ambient_offset_k = 1.0, 0.0
        grid = self.sim.grid
        grid.frequency_offset_hz, grid.voltage_depth_pu, grid.line_open = 0.0, 0.0, False
        for tag in self.sim.sensors.faults:
            self.sim.sensors.clear_fault(tag)
        self.sim.handle_command({"command": "base_load"})
        self.sim.step_minutes = TAIL_STEP_MINUTES
        step_h = TAIL_STEP_MINUTES / 60.0
        for _ in range(round(days * 24 / step_h)):
            if self.sim.degradation.filter_dp_mbar >= TAIL_FILTER_LIMIT_MBAR:
                if self.sim.handle_command({"command": FILTER}).accepted:
                    ledger.filter_changes += 1
                    ledger.direct_usd += self.economics.filter_direct_cost
            _telemetry, truth = self.sim.step()
            self._account(ledger, truth, step_h, 1.0)
        self.tail_ledger = ledger
        return ledger

    def end_state(self) -> dict:
        d = self.sim.degradation
        return {
            "fouling_flow": round(d.fouling_flow, 5),
            "fouling_efficiency": round(d.fouling_efficiency, 5),
            "filter_dp_mbar": round(d.filter_dp_mbar, 2),
            "status": self.sim.status,
        }

    def clock(self) -> dict:
        return {
            "time": self.sim.time.isoformat(),
            "elapsed_h": round(self.elapsed_h, 2),
            "remaining_h": round(max(self.scenario.duration_h - self.elapsed_h, 0.0), 2),
            "end": (self.scenario.start + timedelta(hours=self.scenario.duration_h)).isoformat(),
        }


@dataclass
class RunResult:
    """One run of a scenario, scored. ``total_usd`` is what runs are compared on."""

    label: str
    session: dict
    tail: dict | None
    total_usd: float
    actions: list[dict] = field(default_factory=list)
    timeline: list[dict] = field(default_factory=list)
    dispatch_met: float | None = None
    end_state: dict = field(default_factory=dict)
    injected: list[dict] = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "label": self.label,
            "session": self.session,
            "tail": self.tail,
            "total_usd": self.total_usd,
            "actions": self.actions,
            "timeline": self.timeline,
            "dispatch_met": self.dispatch_met,
            "end_state": self.end_state,
            "injected": self.injected,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict) -> RunResult:
        return cls(**data)


def result_of(run: ScenarioRun, label: str, note: str = "") -> RunResult:
    """Score a finished run (the tail is run here if it has not been)."""

    end_state = run.session_end_state or run.end_state()
    if run.tail_ledger is None and run.scenario.debrief.tail_days > 0:
        run.run_tail()
    tail = None if run.tail_ledger is None else run.tail_ledger.to_dict()
    total = run.ledger.net_usd + (0.0 if run.tail_ledger is None else run.tail_ledger.net_usd)
    requested = run.dispatch.requested_h
    return RunResult(
        label=label,
        session=run.ledger.to_dict(),
        tail=tail,
        total_usd=round(total, 0),
        actions=[a.to_dict() for a in run.actions if a.source != "dispatch"],
        timeline=list(run.timeline),
        dispatch_met=None if requested == 0 else round(run.dispatch.met_h / requested, 3),
        end_state=end_state,
        injected=list(run.injected),
        note=note,
    )


def offline_hours(command: str) -> float:
    return COMMANDS[command].duration_h
