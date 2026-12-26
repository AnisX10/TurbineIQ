"""Training scenarios: one TOML file each, read and checked here.

A scenario is data, not code. It sets where the simulated unit starts (date,
degradation, plant rates, economics), how long the session runs, and a
timeline of events from a closed list (``EVENT_KINDS``). Anything else in a
file is refused when it is loaded.

    id = "sandstorm-warning"
    title = "Sandstorm warning"
    teaching_point = "..."
    briefing = "..."
    start = 2026-04-14T06:00:00Z
    seed = 11
    step_minutes = 30
    duration_h = 72
    speed = 240            # simulated seconds per wall-clock second
    advisor = "hidden"     # or "shown": the trainee sees the twin's advice

    [initial]              # DegradationState fields, plus the advisor's history
    filter_dp_mbar = 26.0
    hours_since_filter_change = 2600

    [rates]                # DegradationRates overrides (optional)
    [economics]            # Economics overrides (optional)
    [debrief]              # hindsight search and tail (optional)
    search = "filter_change"

    [[events]]
    kind = "notice"
    at_h = 1
    text = "..."
"""

from __future__ import annotations

import hashlib
import json
import math
import tomllib
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import datetime
from pathlib import Path

from turbineiq.plant.degradation import DegradationRates, DegradationState
from turbineiq.plant.grid import MAX_FREQUENCY_OFFSET_HZ, MAX_SAG_DEPTH_PU
from turbineiq.plant.sensors import FAULT_MODES, TAGS
from turbineiq.plant.simulator import MIN_SETPOINT_MW
from turbineiq.twin.advisor import FILTER, WASH, Economics

SCENARIO_DIR = Path(__file__).resolve().parents[3] / "scenarios"

EVENT_KINDS = (
    "notice",
    "dust_storm",
    "heat_wave",
    "price_window",
    "dispatch",
    "sensor_fault",
    # Grid events (plant.grid, synthetic).
    "frequency_dip",
    "high_frequency",
    "voltage_sag",
    "line_trip",
)
GRID_EVENT_KINDS = ("frequency_dip", "high_frequency", "voltage_sag", "line_trip")
ADVISOR_MODES = ("hidden", "shown")
MAX_SETPOINT_MW = 60.0

# Fields each event kind may set, besides id, kind, at_h and text. Required ones first.
_EVENT_FIELDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "notice": (("text",), ()),
    "dust_storm": (("duration_h", "multiplier"), ()),
    "heat_wave": (("duration_h", "offset_k"), ()),
    "price_window": (("duration_h", "multiplier"), ("every_h",)),
    "dispatch": (("duration_h", "mw"), ()),
    "sensor_fault": (("tag", "mode"), ("rate_per_h", "duration_h")),
    "frequency_dip": (("duration_h", "offset_hz"), ()),
    "high_frequency": (("duration_h", "offset_hz"), ()),
    "voltage_sag": (("duration_h", "depth_pu"), ()),
    "line_trip": (("duration_h",), ()),  # how long the line stays out
}

_INITIAL_EXTRA = ("hours_since_wash", "hours_since_filter_change")
_TOP_LEVEL = (
    "id",
    "title",
    "teaching_point",
    "briefing",
    "start",
    "seed",
    "step_minutes",
    "duration_h",
    "speed",
    "advisor",
    "initial",
    "rates",
    "economics",
    "debrief",
    "events",
)


class ScenarioError(ValueError):
    """A scenario file that does not follow the format."""


@dataclass(frozen=True)
class Event:
    id: str
    kind: str
    at_h: float
    text: str = ""
    duration_h: float | None = None  # None: until the end of the session
    every_h: float | None = None  # repeat period (price windows)
    multiplier: float = 1.0  # dust_storm (loading), price_window (power price)
    offset_k: float = 0.0  # heat_wave
    mw: float | None = None  # dispatch: the load the unit should hold
    tag: str | None = None  # sensor_fault
    mode: str | None = None  # sensor_fault: drift or stuck
    rate_per_h: float = 0.0  # sensor_fault drift, in the tag's unit per hour
    # Grid events. None when unused, so older events (and their cache keys) are unchanged.
    offset_hz: float | None = None  # frequency_dip (negative), high_frequency (positive)
    depth_pu: float | None = None  # voltage_sag: drop of the HV bus voltage, per unit

    def active_at(self, hour: float) -> bool:
        """Whether the event is in force over the interval that starts at ``hour``."""

        if hour < self.at_h - 1e-9:
            return False
        since = hour - self.at_h
        if self.every_h is not None:
            since = math.fmod(since, self.every_h)
        return self.duration_h is None or since < self.duration_h - 1e-9

    def to_dict(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v not in (None, "")}


@dataclass(frozen=True)
class DebriefSpec:
    # The action kind searched for the hindsight-best reference (None: no search).
    search: str | None = None
    # Candidate action times for that search, every grid_h hours.
    grid_h: float = 3.0
    # After the session, every run continues for this long under one common rule
    # (base load, no wash, filter change at the advisor's limit), so an action
    # gets credit for what it saves after the session ends.
    tail_days: float = 30.0


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    teaching_point: str
    briefing: str
    start: datetime
    seed: int
    step_minutes: float
    duration_h: float
    speed: float
    advisor: str
    initial: DegradationState
    hours_since_wash: float | None
    hours_since_filter_change: float | None
    rates: DegradationRates
    economics: Economics
    events: tuple[Event, ...] = ()
    debrief: DebriefSpec = field(default_factory=DebriefSpec)

    def event(self, event_id: str) -> Event:
        for event in self.events:
            if event.id == event_id:
                return event
        raise KeyError(event_id)

    def card(self) -> dict:
        """What a trainee or an instructor is shown before the start."""

        return {
            "id": self.id,
            "title": self.title,
            "teaching_point": self.teaching_point,
            "briefing": self.briefing,
            "start": self.start.isoformat(),
            "duration_h": self.duration_h,
            "step_minutes": self.step_minutes,
            "speed": self.speed,
            "advisor": self.advisor,
            "events": [
                {"id": e.id, "kind": e.kind, "at_h": e.at_h, "text": e.text} for e in self.events
            ],
            "placeholder_economics": self.economics.placeholder,
        }

    def fingerprint(self, events: tuple[Event, ...] | None = None) -> str:
        """Identifies everything a reference run depends on (to cache it)."""

        payload = {
            "scenario": _plain(asdict(replace(self, events=()))),
            "events": [e.to_dict() for e in (self.events if events is None else events)],
        }
        text = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(text.encode()).hexdigest()[:16]


def _plain(value):
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    return value


# -- loading ----------------------------------------------------------------------------------


def load_scenario(path: Path | str) -> Scenario:
    path = Path(path)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ScenarioError(f"{path.name}: not valid TOML ({exc})") from exc
    try:
        scenario = parse_scenario(data)
    except ScenarioError as exc:
        raise ScenarioError(f"{path.name}: {exc}") from exc
    if scenario.id != path.stem:
        raise ScenarioError(f"{path.name}: id {scenario.id!r} must match the file name")
    return scenario


def load_all(directory: Path | str = SCENARIO_DIR) -> dict[str, Scenario]:
    scenarios = {}
    for path in sorted(Path(directory).glob("*.toml")):
        scenario = load_scenario(path)
        scenarios[scenario.id] = scenario
    return scenarios


def parse_scenario(data: dict) -> Scenario:
    _only(data, _TOP_LEVEL, "scenario")
    scenario_id = _text(data, "id")
    if not scenario_id.replace("-", "").isalnum() or scenario_id != scenario_id.lower():
        raise ScenarioError("id must be lower-case letters, digits and hyphens")
    start = data.get("start")
    if not isinstance(start, datetime) or start.tzinfo is None:
        raise ScenarioError(
            "start must be a date and time with a time zone, e.g. 2026-04-14T06:00Z"
        )
    step = _number(data, "step_minutes", 5, 240)
    duration = _number(data, "duration_h", step / 60, 24 * 31)
    advisor = data.get("advisor", "hidden")
    if advisor not in ADVISOR_MODES:
        raise ScenarioError(f"advisor must be one of {ADVISOR_MODES}")
    seed = data.get("seed")
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise ScenarioError("seed must be a non-negative integer")

    rates = _override(DegradationRates(), data.get("rates", {}), "rates", exclude=("dust_season",))
    economics = _override(Economics(), data.get("economics", {}), "economics")
    initial, since_wash, since_filter = _initial(data.get("initial", {}), rates)
    debrief = _override(DebriefSpec(), data.get("debrief", {}), "debrief")
    if debrief.search not in (None, WASH, FILTER):
        raise ScenarioError(f"debrief.search must be {WASH!r} or {FILTER!r}")
    if not 0.5 <= debrief.grid_h <= duration:
        raise ScenarioError("debrief.grid_h must be between 0.5 h and the duration")
    if not 0 <= debrief.tail_days <= 120:
        raise ScenarioError("debrief.tail_days must be between 0 and 120")

    raw_events = data.get("events", [])
    if not isinstance(raw_events, list):
        raise ScenarioError("events must be an array of tables ([[events]])")
    events = tuple(_event(raw, i, duration) for i, raw in enumerate(raw_events))
    for e in events:
        first = math.ceil(round(e.at_h * 60 / step, 6)) * step / 60
        if not e.active_at(first):
            raise ScenarioError(f"{e.id}: falls between two steps, so it would never happen; "
                                f"make it cover a multiple of {step:g} minutes")
    ids = [e.id for e in events]
    if len(set(ids)) != len(ids):
        raise ScenarioError("event ids must be unique")

    return Scenario(
        id=scenario_id,
        title=_text(data, "title"),
        teaching_point=_text(data, "teaching_point"),
        briefing=_text(data, "briefing"),
        start=start,
        seed=seed,
        step_minutes=step,
        duration_h=duration,
        speed=_number(data, "speed", 1, 100_000),
        advisor=advisor,
        initial=initial,
        hours_since_wash=since_wash,
        hours_since_filter_change=since_filter,
        rates=rates,
        economics=economics,
        events=events,
        debrief=debrief,
    )


def _initial(
    raw: dict, rates: DegradationRates
) -> tuple[DegradationState, float | None, float | None]:
    if not isinstance(raw, dict):
        raise ScenarioError("initial must be a table")
    state_fields = tuple(f.name for f in fields(DegradationState))
    _only(raw, state_fields + _INITIAL_EXTRA, "initial")
    values = {k: _as_float(v, f"initial.{k}") for k, v in raw.items()}
    for name in ("fouling_flow", "fouling_efficiency", "compressor_wear", "turbine_wear"):
        if not -0.10 <= values.get(name, 0.0) <= 0.0:
            raise ScenarioError(f"initial.{name} must be between -0.10 and 0")
    dp = values.get("filter_dp_mbar", rates.filter_clean_dp_mbar)
    if not rates.filter_clean_dp_mbar <= dp < rates.filter_dp_trip_mbar:
        raise ScenarioError("initial.filter_dp_mbar must be between clean and the trip level")
    for name in ("fired_hours",) + _INITIAL_EXTRA:
        if values.get(name, 0.0) < 0:
            raise ScenarioError(f"initial.{name} must not be negative")
    since = [values.pop(name, None) for name in _INITIAL_EXTRA]
    state = DegradationState(**{**values, "filter_dp_mbar": dp})
    return state, since[0], since[1]


def _event(raw: dict, index: int, duration_h: float) -> Event:
    if not isinstance(raw, dict):
        raise ScenarioError(f"event {index + 1} must be a table")
    kind = raw.get("kind")
    if kind not in EVENT_KINDS:
        raise ScenarioError(f"event {index + 1}: kind must be one of {EVENT_KINDS}")
    required, optional = _EVENT_FIELDS[kind]
    _only(raw, ("id", "kind", "at_h", "text") + required + optional, f"{kind} event")
    for name in required:
        if name not in raw:
            raise ScenarioError(f"{kind} event {index + 1}: {name} is required")
    event_id = raw.get("id", f"{kind}-{index + 1}")
    if not isinstance(event_id, str) or not event_id:
        raise ScenarioError(f"event {index + 1}: id must be text")
    at_h = _as_float(raw.get("at_h"), f"{event_id}.at_h")
    if not 0 <= at_h < duration_h:
        raise ScenarioError(f"{event_id}: at_h must be within the session")
    values: dict = {"id": event_id, "kind": kind, "at_h": at_h}
    if "text" in raw:
        if not isinstance(raw["text"], str):
            raise ScenarioError(f"{event_id}: text must be text")
        values["text"] = raw["text"].strip()
    for name in (
        "duration_h",
        "every_h",
        "multiplier",
        "offset_k",
        "mw",
        "rate_per_h",
        "offset_hz",
        "depth_pu",
    ):
        if name in raw:
            values[name] = _as_float(raw[name], f"{event_id}.{name}")
    for name in ("duration_h", "every_h"):
        if name in values and values[name] <= 0:
            raise ScenarioError(f"{event_id}: {name} must be positive")
    if "every_h" in values and values["every_h"] < values["duration_h"]:
        raise ScenarioError(f"{event_id}: every_h must not be shorter than duration_h")
    if kind == "dust_storm" and not 1.0 < values["multiplier"] <= 50.0:
        raise ScenarioError(f"{event_id}: a dust storm multiplier must be above 1 and at most 50")
    if kind == "price_window" and not 0.0 < values["multiplier"] <= 10.0:
        raise ScenarioError(f"{event_id}: a price multiplier must be above 0 and at most 10")
    if kind == "heat_wave" and not -15.0 <= values["offset_k"] <= 15.0:
        raise ScenarioError(f"{event_id}: offset_k must be between -15 and 15 K")
    if kind == "dispatch" and not MIN_SETPOINT_MW <= values["mw"] <= MAX_SETPOINT_MW:
        raise ScenarioError(
            f"{event_id}: mw must be between {MIN_SETPOINT_MW:g} and {MAX_SETPOINT_MW:g}"
        )
    if kind == "sensor_fault":
        if raw["tag"] not in TAGS:
            raise ScenarioError(f"{event_id}: unknown tag {raw['tag']!r}")
        if raw["mode"] not in FAULT_MODES:
            raise ScenarioError(f"{event_id}: mode must be one of {FAULT_MODES}")
        values["tag"], values["mode"] = raw["tag"], raw["mode"]
        if values["mode"] == "drift" and values.get("rate_per_h", 0.0) == 0.0:
            raise ScenarioError(f"{event_id}: a drift needs a non-zero rate_per_h")
    if kind == "frequency_dip" and not -MAX_FREQUENCY_OFFSET_HZ <= values["offset_hz"] < 0.0:
        raise ScenarioError(
            f"{event_id}: a frequency dip offset_hz must be below 0 and at least "
            f"-{MAX_FREQUENCY_OFFSET_HZ:g} Hz"
        )
    if kind == "high_frequency" and not 0.0 < values["offset_hz"] <= MAX_FREQUENCY_OFFSET_HZ:
        raise ScenarioError(
            f"{event_id}: a high frequency offset_hz must be above 0 and at most "
            f"{MAX_FREQUENCY_OFFSET_HZ:g} Hz"
        )
    if kind == "voltage_sag" and not 0.0 < values["depth_pu"] <= MAX_SAG_DEPTH_PU:
        raise ScenarioError(
            f"{event_id}: depth_pu must be above 0 and at most {MAX_SAG_DEPTH_PU:g}"
        )
    if kind == "notice" and not values.get("text"):
        raise ScenarioError(f"{event_id}: a notice needs text")
    return Event(**values)


def grid_event(raw: dict, scenario: Scenario, at_h: float) -> Event:
    """An instructor's own grid event, checked by the same rules as one in a file.

    As there, only the start has to be within the session. An event still in force at the end
    stops with the session (``ScenarioRun.run_tail`` starts on a healthy grid).
    """

    if raw.get("kind") not in GRID_EVENT_KINDS:
        raise ScenarioError(f"kind must be one of {GRID_EVENT_KINDS}")
    return _event({**raw, "at_h": at_h}, len(scenario.events), scenario.duration_h)


def _override(base, raw: dict, label: str, exclude: tuple[str, ...] = ()):
    if not isinstance(raw, dict):
        raise ScenarioError(f"{label} must be a table")
    names = tuple(f.name for f in fields(base) if f.name not in exclude)
    _only(raw, names, label)
    values = {}
    for name, value in raw.items():
        current = getattr(base, name)
        if isinstance(current, bool):
            if not isinstance(value, bool):
                raise ScenarioError(f"{label}.{name} must be true or false")
            values[name] = value
        elif current is None or isinstance(current, str):
            if not isinstance(value, str):
                raise ScenarioError(f"{label}.{name} must be text")
            values[name] = value
        else:
            values[name] = _as_float(value, f"{label}.{name}")
            if values[name] < 0:
                raise ScenarioError(f"{label}.{name} must not be negative")
    return replace(base, **values)


def _only(data: dict, allowed: tuple[str, ...], label: str) -> None:
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise ScenarioError(f"unknown {label} field(s): {', '.join(unknown)}")


def _text(data: dict, name: str) -> str:
    value = data.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ScenarioError(f"{name} is required text")
    return " ".join(value.split())


def _number(data: dict, name: str, low: float, high: float) -> float:
    value = _as_float(data.get(name), name)
    if not low <= value <= high:
        raise ScenarioError(f"{name} must be between {low:g} and {high:g}")
    return value


def _as_float(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ScenarioError(f"{label} must be a number")
    return float(value)
