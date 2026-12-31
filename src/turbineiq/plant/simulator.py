"""The simulated 6B.03 unit: hidden degradation, simple control, sensors.

Each ``step()`` advances simulated time, evolves the hidden degradation,
solves the off-design physics with that degradation applied, and returns two
records:

* ``Telemetry``: noisy sensor readings, the only thing that leaves the plant
  on the bus;
* ``TruthRecord``: the hidden state, written to a separate file for scoring
  the twin later. The twin must never read it.

Commands come from a fixed allowlist and act on this simulator only.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone

from turbineiq.engineering.offdesign import Ge6b03OffDesign, OffDesignPoint

from .auxiliary import AuxiliaryModel
from .degradation import (
    DegradationRates,
    DegradationState,
    advance,
    filter_change,
    offline_wash,
)
from .dust import DustCalendar
from .field_service import CrewRoster, LogEntry, MaintenanceLog, readings
from .grid import RESTART_H, GridCalendar, GridModel
from .sensors import TAGS, SensorModel

ASSET_ID = "TIQ-SIM-6B03-001"

RUNNING = "running"
OFFLINE_WASH = "offline_wash"
FILTER_CHANGE = "filter_change"
SOLVER_FAULT = "solver_fault"
# Protection trip on high inlet filter pressure drop: the unit stops, the
# filter is changed, and the restart takes longer than a planned change.
FILTER_TRIP = "filter_trip"
TRIP_EXTRA_OUTAGE_H = 8.0
# The outgoing line tripped: both breakers open and the unit is off line until
# the line is back, plus a restart (plant.grid.RESTART_H).
GRID_TRIP = "grid_trip"
# A wash or filter change is refused while one of these is under way. During a
# grid trip it is allowed: the unit is down anyway, and it comes back at the
# later of the work's end and the line's return plus restart.
BUSY_STATES = (OFFLINE_WASH, FILTER_CHANGE, FILTER_TRIP)

# Ambient-only tags are still published while the unit is offline (and the grid
# side's tags, see plant.grid).
AMBIENT_TAGS = ("AMB_T", "AMB_P", "FILTER_DP")


@dataclass(frozen=True)
class AmbientProfile:
    """Deterministic hot-desert ambient: seasonal plus diurnal sine waves.

    Defaults are illustrative for an inland North African site, not measured
    data for any specific location.
    """

    annual_mean_c: float = 22.0
    seasonal_amplitude_k: float = 11.0
    hottest_day_of_year: int = 200
    diurnal_amplitude_k: float = 7.0
    hottest_hour: float = 15.0
    pressure_bar: float = 0.995

    def temperature_c(self, when: datetime) -> float:
        day = when.timetuple().tm_yday + when.hour / 24.0
        hour = when.hour + when.minute / 60.0
        seasonal = math.cos(2 * math.pi * (day - self.hottest_day_of_year) / 365.25)
        diurnal = math.cos(2 * math.pi * (hour - self.hottest_hour) / 24.0)
        return (
            self.annual_mean_c
            + self.seasonal_amplitude_k * seasonal
            + self.diurnal_amplitude_k * diurnal
        )


@dataclass(frozen=True)
class CommandSpec:
    duration_h: float = 0.0
    needs_mw: bool = False


# The complete list of things anyone can ask the simulated unit to do.
COMMANDS: dict[str, CommandSpec] = {
    "offline_wash": CommandSpec(duration_h=8.0),
    "filter_change": CommandSpec(duration_h=4.0),
    "load_setpoint": CommandSpec(needs_mw=True),
    "base_load": CommandSpec(),
}

# Load set points below this are refused: the modelled turndown is about 40 %
# of rating at ISO and rises on hot days.
MIN_SETPOINT_MW = 22.0


@dataclass(frozen=True)
class CommandResult:
    command: dict
    accepted: bool
    reason: str


@dataclass(frozen=True)
class Telemetry:
    time: datetime
    asset_id: str
    seq: int
    status: str
    tags: dict[str, float]

    def to_message(self) -> dict:
        return {
            "time": self.time.isoformat(),
            "asset_id": self.asset_id,
            "seq": self.seq,
            "status": self.status,
            "tags": dict(self.tags),
        }


@dataclass(frozen=True)
class TruthRecord:
    time: datetime
    seq: int
    status: str
    degradation: dict[str, float]
    true_tags: dict[str, float]
    firing_temperature_c: float | None = None
    net_efficiency_lhv: float | None = None
    mode: str | None = None
    # Share of the interval the unit was on line, for a ``running`` sample whose interval
    # began in a restart after a line outage (coarse steps only). Otherwise 1.
    online_fraction: float = 1.0

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["time"] = self.time.isoformat()
        return payload


@dataclass
class PlantSimulator:
    asset_id: str = ASSET_ID
    start: datetime = field(default_factory=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
    step_minutes: float = 15.0
    seed: int = 7
    rates: DegradationRates = field(default_factory=DegradationRates)
    ambient: AmbientProfile = field(default_factory=AmbientProfile)
    offdesign: Ge6b03OffDesign | None = None
    sensors: SensorModel | None = None
    degradation: DegradationState | None = None
    # Set by training scenarios while an event lasts (1.0 and 0.0 = no event): a
    # multiplier on fouling and filter loading (a dust storm) and an offset on
    # ambient temperature (a heat wave).
    environment_multiplier: float = 1.0
    ambient_offset_k: float = 0.0
    # Switchyard and grid (synthetic). Training scenarios set its event inputs.
    grid: GridModel | None = None
    # Maintenance crews (synthetic). None = a crew is always free, as before Phase 9a.
    crews: CrewRoster | None = None
    # When the grid lets the unit off and when the line is out (synthetic, Phase 10).
    # None = no grid calendar: the line only opens when a training scenario opens it.
    grid_calendar: GridCalendar | None = None
    # Dust days from a site's dust climate (Phase 11, plant.dust). They set when filters
    # load and the compressor fouls; None = the same rate every day, as before.
    dust: DustCalendar | None = None
    # Hours off line for a wash. None = the usual length in ``COMMANDS``.
    wash_stop_h: float | None = None

    def __post_init__(self) -> None:
        if self.step_minutes <= 0:
            raise ValueError("step_minutes must be greater than zero")
        if self.start.tzinfo is None:
            raise ValueError("start must be timezone-aware")
        self.offdesign = self.offdesign or Ge6b03OffDesign()
        self.sensors = self.sensors or SensorModel(seed=self.seed)
        self.degradation = self.degradation or DegradationState(
            filter_dp_mbar=self.rates.filter_clean_dp_mbar
        )
        self.time = self.start
        self.seq = 0
        self.status = RUNNING
        self.offline_until: datetime | None = None
        self.load_setpoint_mw: float | None = None  # None = base load
        self.auxiliary = AuxiliaryModel()  # synthetic fuel gas and generator readings
        self.grid = self.grid or GridModel(seed=self.seed)
        # Every wash and filter change, with before and after readings (see plant.field_service).
        self.maintenance_log = MaintenanceLog()
        self._last_readings: dict[str, float] = {}
        # First refused request of each kind since the last job of that kind started.
        self._requested: dict[str, datetime] = {}
        # After a line outage: when the restart is done (None: no restart to do). Kept
        # whatever the unit's status, so work that outlasts the outage cannot skip it.
        self._restart_until: datetime | None = None
        self._line_was_open = False

    @property
    def open_requests(self) -> dict[str, datetime]:
        """Kinds asked for and refused that have not started yet, with the first request time."""

        return dict(self._requested)

    # -- commands -------------------------------------------------------------

    def handle_command(self, command: dict) -> CommandResult:
        """Apply one allowlisted command. Anything else is refused."""

        name = command.get("command") if isinstance(command, dict) else None
        spec = COMMANDS.get(name) if isinstance(name, str) else None
        if spec is None:
            return CommandResult(command, False, f"unknown command {name!r}")
        if set(command) - {"command", "mw", "request_id"}:
            return CommandResult(command, False, "unexpected fields in command")
        if name == OFFLINE_WASH and self.wash_stop_h is not None:
            spec = replace(spec, duration_h=self.wash_stop_h)

        if name in (OFFLINE_WASH, FILTER_CHANGE):
            if self.status in BUSY_STATES:
                self._requested.setdefault(name, self.time)
                return CommandResult(command, False, f"unit already offline ({self.status})")
            calendar = self.grid_calendar
            if (
                # Inside a line outage the calendar allows it; a restart after one does not count.
                calendar is not None
                and not calendar.outage_allowed(self.time, spec.duration_h)
            ):
                self._requested.setdefault(name, self.time)
                return CommandResult(command, False, "grid operator refuses an outage now")
            crew = "unlimited"
            if self.crews is not None:
                crew = self.crews.free_crew(self.time, spec.duration_h)
                if crew is None:
                    self._requested.setdefault(name, self.time)
                    slot = self.crews.next_start(self.time, spec.duration_h)
                    when = "none in the next 14 days" if slot is None else f"next {slot.isoformat()}"
                    return CommandResult(command, False, f"no crew free for {spec.duration_h:g} h ({when})")
                self.crews.book(crew, self.time, spec.duration_h, name)
            self.maintenance_log.open(
                LogEntry(
                    kind=name,
                    started_at=self.time,
                    crew=crew,
                    requested_at=self._requested.pop(name, self.time),
                    work_order=command.get("request_id"),
                    before=readings(self._last_readings),
                )
            )
            if name == OFFLINE_WASH:
                self.degradation = offline_wash(self.degradation, self.rates)
            else:
                self.degradation = filter_change(self.degradation, self.rates)
            self.status = name
            self.offline_until = self.time + timedelta(hours=spec.duration_h)
            return CommandResult(command, True, f"offline for {spec.duration_h:g} h")

        if name == "load_setpoint":
            mw = command.get("mw")
            if isinstance(mw, bool) or not isinstance(mw, (int, float)) or not math.isfinite(mw):
                return CommandResult(command, False, "mw must be a number")
            if mw < MIN_SETPOINT_MW:
                return CommandResult(
                    command, False, f"set point below {MIN_SETPOINT_MW:g} MW is refused"
                )
            self.load_setpoint_mw = float(mw)
            return CommandResult(command, True, f"load set point {mw:g} MW")

        self.load_setpoint_mw = None
        return CommandResult(command, True, "base load")

    # -- time step ------------------------------------------------------------

    def step(self) -> tuple[Telemetry, TruthRecord]:
        hours = self.step_minutes / 60.0
        self.time = self.time + timedelta(minutes=self.step_minutes)
        self.seq += 1
        self.sensors.tick(hours)
        self.grid.advance(hours)
        interval_start = self.time - timedelta(minutes=self.step_minutes)
        if self.grid_calendar is not None:
            self.grid.line_open = self.grid_calendar.line_out(interval_start, self.time)

        # The restart clock starts once the line is back, also while a wash is still running.
        if self.grid.line_open:
            self._restart_until = None
        elif self._line_was_open:
            self._restart_until = interval_start + timedelta(hours=RESTART_H)
        self._line_was_open = self.grid.line_open
        if self.status == GRID_TRIP:
            self.offline_until = self._restart_until

        # A sample stands for the interval that ends at it, so the unit is
        # offline up to and including the sample at offline_until.
        if self.offline_until is not None and self.time > self.offline_until:
            self.status = RUNNING
            self.offline_until = None
        online = 1.0
        if self.status == RUNNING and self.grid.line_open:
            # The line trips during this interval: both breakers open (nothing is fired).
            self.status = GRID_TRIP
            self.offline_until = None
        elif self.status == RUNNING and self._restart_until is not None:
            if self.time <= self._restart_until:
                # The work is done but the restart is not.
                self.status = GRID_TRIP
                self.offline_until = self._restart_until
            else:
                late = (self._restart_until - interval_start).total_seconds() / 3600
                online = 1.0 - max(late, 0.0) / hours
                self._restart_until = None

        ambient_c = self.ambient.temperature_c(self.time) + self.ambient_offset_k
        ambient_bar = self.ambient.pressure_bar
        point: OffDesignPoint | None = None
        status = self.status
        if status == RUNNING:
            multiplier = (
                self.rates.season_multiplier(self.time.timetuple().tm_yday)
                * self.environment_multiplier
            )
            if self.dust is not None:
                multiplier *= self.dust.multiplier(interval_start)
            self.degradation = advance(self.degradation, hours * online, self.rates, multiplier)
            if self.degradation.filter_dp_mbar >= self.rates.filter_dp_trip_mbar:
                self._trip()
                status = self.status
        if status == RUNNING:
            self.offdesign.apply_health(self.degradation.health())
            try:
                point = self._operating_point(ambient_c, ambient_bar)
            except (RuntimeError, ValueError):
                status = SOLVER_FAULT

        truth_tags = self._true_tags(ambient_c, ambient_bar, point)
        output_mw = truth_tags.get("DWATT")
        power_factor = None
        if output_mw is not None and (
            self.grid.voltage_depth_pu != 0.0 or self.grid.at_mva_limit(output_mw)
        ):
            # Voltage support during a sag, or the MVA rating in cold weather.
            power_factor = self.grid.power_factor(output_mw)
        truth_tags.update(
            self.auxiliary.step(
                hours, ambient_c, truth_tags.get("FUEL_FLOW"), output_mw, power_factor
            )
        )
        truth_tags.update(self.grid.tags(hours, ambient_c, output_mw))
        measured = self.sensors.measure_subset(truth_tags)
        telemetry = Telemetry(self.time, self.asset_id, self.seq, status, measured)
        self.maintenance_log.observe(self.time, status, measured)
        self._last_readings = measured
        truth = TruthRecord(
            time=self.time,
            seq=self.seq,
            status=status,
            degradation=asdict(self.degradation),
            true_tags=truth_tags,
            firing_temperature_c=None if point is None else point.point.firing_temperature_c,
            net_efficiency_lhv=None if point is None else point.point.net_efficiency_lhv,
            mode=None if point is None else point.mode,
            online_fraction=online,
        )
        return telemetry, truth

    def _operating_point(self, ambient_c: float, ambient_bar: float) -> OffDesignPoint:
        """Base load or the set point, moved by the governor's droop response.

        With the grid frequency inside the deadband (always, without grid
        events) this is exactly the base load or set point solve.
        """

        droop = self.grid.droop_mw()
        if self.load_setpoint_mw is None:
            base = self.offdesign.base_load(ambient_c, ambient_bar)
            if droop >= 0.0:
                return base  # no headroom above base load
            target = base.point.net_output_mw + droop
        else:
            if droop == 0.0:
                return self.offdesign.dispatch(self.load_setpoint_mw, ambient_c, ambient_bar)
            target = self.load_setpoint_mw + droop
            if droop < 0.0:
                # A set point above what the unit can make today: droop acts on the real output.
                base = self.offdesign.base_load(ambient_c, ambient_bar)
                target = min(self.load_setpoint_mw, base.point.net_output_mw) + droop
        # The governor does not take the unit below its turndown floor.
        return self.offdesign.dispatch(max(target, MIN_SETPOINT_MW), ambient_c, ambient_bar)

    def _trip(self) -> None:
        """High filter pressure drop: unplanned stop, filter change, restart."""

        self.degradation = filter_change(self.degradation, self.rates)
        # A protection trip does not wait for a rostered crew: the change is a call-out.
        self.maintenance_log.open(
            LogEntry(
                kind=FILTER_CHANGE,
                started_at=self.time,
                crew="call-out",
                cause="trip",
                requested_at=self._requested.pop(FILTER_CHANGE, None),
                before=readings(self._last_readings),
            )
        )
        self.status = FILTER_TRIP
        hours = COMMANDS[FILTER_CHANGE].duration_h + TRIP_EXTRA_OUTAGE_H
        # The trip happens during this sample's interval, so this sample is
        # already offline and the outage counts from the interval's start.
        interval_start = self.time - timedelta(minutes=self.step_minutes)
        self.offline_until = interval_start + timedelta(hours=hours)

    def _true_tags(
        self, ambient_c: float, ambient_bar: float, state: OffDesignPoint | None
    ) -> dict[str, float]:
        values = {
            "AMB_T": ambient_c,
            "AMB_P": ambient_bar,
            "FILTER_DP": self.degradation.filter_dp_mbar,
        }
        if state is None:
            return values
        p = state.point
        values.update(
            {
                "CTIM": p.compressor_inlet_temperature_c,
                "CTD": p.compressor_discharge_temperature_c,
                "CPD": p.compressor_discharge_pressure_bar,
                "IGV": state.igv_closure_deg,
                "FUEL_FLOW": p.fuel_mass_flow_kg_s,
                "TTXM": p.exhaust_temperature_c,
                "DWATT": p.net_output_mw,
            }
        )
        assert set(values) <= set(TAGS)
        return values
