"""A training session: a trainee at the controls of a scenario, an instructor beside them.

``TrainingSession`` is the session without any transport: it owns the clock
of one ``ScenarioRun``, takes the trainee's unit commands and the
instructor's controls, runs the shadow advisor on the same telemetry the
trainee sees, and at the end builds the debrief. ``play`` drives it headless
with a scripted list of actions (tests, checks). ``serve`` puts it on the bus:

* ``turbineiq/<asset>/telemetry`` and ``.../commands/ack``  as the plant simulator
* ``turbineiq/<asset>/health``     the shadow estimator's estimates, as the health service
* ``turbineiq/<asset>/training``   what the trainee may see: scenario card, simulated
  clock, speed, pause, notices, cost of waiting, advice (only when ``advisor = "shown"``)
* ``turbineiq/<asset>/training/instructor``  the instructor's view: hidden truth, the
  shadow advisor, the trainee's actions, pending events, replies to controls
* ``turbineiq/<asset>/instructor``  controls in: start, pause, resume, speed, inject,
  grid_event, notice, end

The runner only starts for asset ids beginning ``TIQ-TRAIN-``. Unit commands
keep the simulator's own allowlist; nothing here reaches a real control system.

    python -m turbineiq.training.session --asset TIQ-TRAIN-01
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import threading
import time as wallclock
import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path

from turbineiq.plant.bus import (
    TOPIC_ROOT,
    ContractError,
    ack_topic,
    command_topic,
    decode_command,
    encode_telemetry,
    telemetry_topic,
)
from turbineiq.plant.run import follow_connection, wait_for_bus
from turbineiq.twin.advisor import FILTER, WASH
from turbineiq.twin.health_service import health_topic

from .debrief import build_debrief, write_debrief
from .engine import DEFAULT_TRAINING_ASSET, TRAINING_ASSET_PREFIX, ScenarioRun, result_of
from .references import ShadowAdvisor
from .scenario import SCENARIO_DIR, Event, Scenario, load_all

_log = logging.getLogger(__name__)

SESSION_DIR = Path("data/generated/training/sessions")
READY, RUNNING_STATE, PAUSED, ENDED = "ready", "running", "paused", "ended"
INSTRUCTOR_ACTIONS = ("start", "pause", "resume", "speed", "inject", "grid_event", "notice", "end")
GRID_EVENT_FIELDS = ("kind", "duration_h", "offset_hz", "depth_pu", "text")
MAX_SPEED = 100_000.0
MAX_NOTICE_CHARS = 500


def training_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/training"


def instructor_view_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/training/instructor"


def instructor_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/instructor"


class InstructorError(ValueError):
    """An instructor control that cannot be carried out."""


def _check_asset(asset_id: str) -> None:
    if not asset_id.startswith(TRAINING_ASSET_PREFIX):
        raise ValueError(f"training sessions only run on assets named {TRAINING_ASSET_PREFIX}*")


def _dispatch_text(event: Event) -> str:
    until = "" if event.duration_h is None else f" for about {event.duration_h:g} h"
    return f"Dispatcher: please hold {event.mw:g} MW{until}."


def _grid_text(raw: dict) -> str:
    """The notice for an instructor's grid event that came without one: what the unit sees."""

    return {
        "frequency_dip": "Grid frequency is low.",
        "high_frequency": "Grid frequency is high.",
        "voltage_sag": "HV bus voltage has dropped.",
        "line_trip": "The outgoing line has tripped and both breakers are open.",
    }.get(raw.get("kind"), "")


class TrainingSession:
    def __init__(
        self,
        scenario: Scenario,
        trainee: str,
        asset_id: str = DEFAULT_TRAINING_ASSET,
        speed: float | None = None,
        session_id: str | None = None,
    ) -> None:
        _check_asset(asset_id)
        trainee = " ".join(str(trainee).split())
        if not trainee or len(trainee) > 120:
            raise ValueError("the trainee's name is required (at most 120 characters)")
        self.scenario = scenario
        self.trainee = trainee
        self.asset_id = asset_id
        self.session_id = session_id or (
            f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{scenario.id}-{uuid.uuid4().hex[:6]}"
        )
        self.speed = float(speed if speed is not None else scenario.speed)
        self.state = READY
        self.run = ScenarioRun(scenario, asset_id=asset_id)
        self.shadow = ShadowAdvisor(scenario)
        self.notices: list[dict] = []
        self.advice: list[dict] = []
        self.instructor_log: list[dict] = []
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.last_telemetry: dict | None = None
        self.debrief: dict | None = None
        self.debrief_error: str | None = None  # why the debrief could not be computed
        self._seq = 0

    # -- inputs -----------------------------------------------------------------------------

    @property
    def standard(self) -> bool:
        """False once the instructor has moved or added an event (references must be rerun)."""

        return not self.run.injected

    def unit_command(self, message: dict) -> dict:
        """The trainee's command (already shape-checked by the bus contract). Returns the ack."""

        if self.state == ENDED:
            ack = {"command": message, "accepted": False, "reason": "session ended"}
        else:
            result = self.run.command(message, source="trainee")
            kind = message.get("command")
            if result.accepted and kind in (WASH, FILTER):
                self.shadow.on_maintenance(kind, self.run.sim.time)
            ack = {"command": result.command, "accepted": result.accepted, "reason": result.reason}
        if message.get("request_id") is not None:
            ack["request_id"] = message["request_id"]
        ack["time"] = self.run.sim.time.isoformat()
        return ack

    def instructor(self, message: dict) -> dict:
        """pause, resume, speed, inject, grid_event, notice or end. Raises InstructorError when refused."""

        if not isinstance(message, dict):
            raise InstructorError("a control must be a JSON object")
        action = message.get("action")
        if action not in INSTRUCTOR_ACTIONS or action == "start":
            raise InstructorError(f"action must be one of {INSTRUCTOR_ACTIONS[1:]}")
        if self.state == ENDED:
            raise InstructorError("the session has ended")
        by = " ".join(str(message.get("by") or "instructor").split())[:120]
        detail: dict = {}
        if action == "pause":
            if self.state == PAUSED:
                raise InstructorError("already paused")
            self.state = PAUSED
        elif action == "resume":
            if self.state == RUNNING_STATE:
                raise InstructorError("already running")
            self.state = RUNNING_STATE
        elif action == "speed":
            speed = message.get("speed")
            if isinstance(speed, bool) or not isinstance(speed, (int, float)):
                raise InstructorError("speed must be a number")
            if not 1 <= speed <= MAX_SPEED:
                raise InstructorError(f"speed must be between 1 and {MAX_SPEED:g}")
            self.speed = float(speed)
            detail["speed"] = self.speed
        elif action == "inject":
            event_id = message.get("event")
            try:
                event = self.run.inject(str(event_id), by=by)
            except ValueError as exc:
                raise InstructorError(str(exc)) from exc
            detail["event"] = event.id
            self._events_changed(*self.run.update_events())  # its notice shows at once
        elif action == "grid_event":
            raw = {k: v for k, v in message.items() if k in GRID_EVENT_FIELDS and v is not None}
            text = " ".join(str(raw.pop("text", "")).split())
            if len(text) > MAX_NOTICE_CHARS:
                raise InstructorError(f"a notice is at most {MAX_NOTICE_CHARS} characters")
            raw["text"] = text or _grid_text(raw)
            try:
                event = self.run.add_grid_event(raw, by=by)
            except ValueError as exc:
                raise InstructorError(str(exc)) from exc
            detail.update(event=event.id, **{k: v for k, v in raw.items() if k != "text"})
            self._events_changed(*self.run.update_events())  # its notice shows at once
        elif action == "notice":
            text = " ".join(str(message.get("text") or "").split())
            if not text:
                raise InstructorError("a notice needs text")
            if len(text) > MAX_NOTICE_CHARS:
                raise InstructorError(f"a notice is at most {MAX_NOTICE_CHARS} characters")
            self._notice(text, source="instructor")
            detail["text"] = text
        elif action == "end":
            self.state = ENDED
        entry = {
            "action": action,
            "by": by,
            "at_h": round(self.run.elapsed_h, 2),
            "time": self.run.sim.time.isoformat(),
            **detail,
        }
        self.instructor_log.append(entry)
        return entry

    def start(self) -> None:
        if self.state != READY:
            raise InstructorError("the session has already started")
        self.state = RUNNING_STATE
        # Notices and events due at hour 0 are shown before the first interval runs.
        self._events_changed(*self.run.update_events())

    # -- time step ----------------------------------------------------------------------------

    def step(self) -> dict:
        """Run one interval. Returns the telemetry message the trainee's twin receives."""

        if self.state != RUNNING_STATE:
            raise RuntimeError(f"cannot step a session that is {self.state}")
        self._events_changed(*self.run.update_events())  # anything brought forward since
        out = self.run.step()
        if out.tripped:
            self._notice(
                "The unit tripped on high inlet filter pressure drop.", source="plant", kind="trip"
            )
        message = out.telemetry.to_message()
        self.last_telemetry = message
        for rec in self.shadow.update(out.telemetry):
            self.advice.append(
                {
                    "at_h": round(self.run.elapsed_h, 2),
                    "time": rec.time.isoformat(),
                    "kind": rec.kind,
                    "text": rec.justification,
                }
            )
        if self.run.done:
            self.state = ENDED
        else:
            # Events due at the start of the next interval are shown now, before the trainee acts.
            self._events_changed(*self.run.update_events())
        return message

    def _events_changed(self, started: Sequence[Event], _ended: Sequence[Event]) -> None:
        hour = round(self.run.elapsed_h, 2)
        for event in started:
            if any(n.get("event") == event.id and n["at_h"] == hour for n in self.notices):
                continue  # already shown for this start (repeating events start again later)
            text = event.text or (_dispatch_text(event) if event.kind == "dispatch" else "")
            if text:
                self._notice(text, source="scenario", kind=event.kind, event=event.id)

    def _notice(self, text: str, source: str, kind: str = "notice", event: str | None = None):
        notice = {
            "at_h": round(self.run.elapsed_h, 2),
            "time": self.run.sim.time.isoformat(),
            "text": text,
            "source": source,
            "kind": kind,
        }
        if event is not None:
            notice["event"] = event
        self.notices.append(notice)

    # -- views ----------------------------------------------------------------------------------

    def trainee_view(self) -> dict:
        s = self.scenario
        view = {
            "type": "state",
            "session_id": self.session_id,
            "asset_id": self.asset_id,
            "scenario": {
                "id": s.id,
                "title": s.title,
                "teaching_point": s.teaching_point,
                "briefing": s.briefing,
                "duration_h": s.duration_h,
                "advisor": s.advisor,
            },
            "trainee": self.trainee,
            "state": self.state,
            "speed": self.speed,
            "clock": self.run.clock(),
            "notices": list(self.notices),
            "dispatch_mw": self.run.dispatch_mw,
            "price_multiplier": round(self.run.price_multiplier, 3),
            "cost_of_waiting": self.shadow.cost_of_waiting(),
            "placeholder_economics": s.economics.placeholder,
            "simulator_only": True,
        }
        if self.state == ENDED and self.debrief is None:
            view["debrief"] = "pending" if self.debrief_error is None else "failed"
        if s.advisor == "shown":
            view["advice"] = list(self.advice)
        return view

    def instructor_view(self) -> dict:
        d = self.run.sim.degradation
        estimate = self.shadow.last_estimate
        measured = (self.last_telemetry or {}).get("tags", {})
        return {
            "type": "instructor",
            "session_id": self.session_id,
            "state": self.state,
            "standard": self.standard,
            "truth": {
                "status": self.run.sim.status,
                "fouling_flow": round(d.fouling_flow, 5),
                "fouling_efficiency": round(d.fouling_efficiency, 5),
                "filter_dp_mbar": round(d.filter_dp_mbar, 2),
                "filter_dp_measured_mbar": measured.get("FILTER_DP"),
                "sensor_faults": list(self.run.sim.sensors.faults),
                "active_events": [e.id for e in self.run.active_events],
            },
            "shadow": {
                "estimate": None if estimate is None else estimate.to_dict(),
                "advice": list(self.advice),
                "cost_of_waiting": self.shadow.cost_of_waiting(),
            },
            "ledger": self.run.ledger.to_dict(),
            "actions": [a.to_dict() for a in self.run.actions if a.source == "trainee"],
            "pending_events": [
                {"id": e.id, "kind": e.kind, "at_h": e.at_h} for e in self.run.pending_events()
            ],
            "injected": list(self.run.injected),
            "instructor_log": list(self.instructor_log),
            "debrief_error": self.debrief_error,
        }

    # -- the end --------------------------------------------------------------------------

    def finish(
        self, cache_dir: Path | None = None, out_dir: Path | None = SESSION_DIR, workers=None
    ) -> dict:
        """Score the session against the references and write the debrief. Idempotent."""

        if self.debrief is not None:
            return self.debrief
        self.state = ENDED
        trainee = result_of(self.run, "trainee", f"Played by {self.trainee}.")
        self.debrief = build_debrief(self, trainee, cache_dir=cache_dir, workers=workers)
        if out_dir is not None:
            write_debrief(self.debrief, out_dir / self.session_id)
        return self.debrief


# -- headless -------------------------------------------------------------------------------


def play(
    scenario: Scenario,
    actions: Sequence[tuple[float, dict]] = (),
    trainee: str = "scripted trainee",
    cache_dir: Path | None = None,
    out_dir: Path | None = None,
    workers=None,
) -> dict:
    """Run a whole session with no clock and no bus; each command goes at its hour."""

    session = TrainingSession(scenario, trainee, session_id=f"headless-{scenario.id}")
    session.start()
    pending = sorted(actions, key=lambda item: item[0])
    while session.state == RUNNING_STATE:
        while pending and pending[0][0] <= session.run.elapsed_h + 1e-9:
            session.unit_command(dict(pending.pop(0)[1]))
        session.step()
    return session.finish(cache_dir=cache_dir, out_dir=out_dir, workers=workers)


# -- on the bus -------------------------------------------------------------------------------


class SessionServer:
    """Waits for an instructor's start, runs one session at a time on the bus."""

    def __init__(
        self,
        client,
        asset_id: str = DEFAULT_TRAINING_ASSET,
        scenario_dir: Path = SCENARIO_DIR,
        out_dir: Path = SESSION_DIR,
    ) -> None:
        _check_asset(asset_id)
        self.client = client
        self.asset_id = asset_id
        self.scenario_dir = scenario_dir
        self.out_dir = out_dir
        self.session: TrainingSession | None = None
        self.inbox: queue.Queue[tuple[str, bytes]] = queue.Queue()
        self.stop = threading.Event()

    def publish(self, topic: str, body: dict, retain: bool = False) -> None:
        self.client.publish(topic, json.dumps(body, default=str), qos=1, retain=retain)

    def _views(self) -> None:
        s = self.session
        if s is None:
            return
        self.publish(training_topic(self.asset_id), s.trainee_view(), retain=True)
        self.publish(instructor_view_topic(self.asset_id), s.instructor_view(), retain=True)

    def _reply(self, request_id, ok: bool, detail) -> None:
        body = {"type": "reply", "request_id": request_id, "ok": ok}
        body["result" if ok else "error"] = detail
        self.publish(instructor_view_topic(self.asset_id), body)

    def handle(self, topic: str, payload: bytes) -> None:
        if topic == command_topic(self.asset_id):
            try:
                message = decode_command(payload)
            except ContractError as exc:
                ack = {"command": None, "accepted": False, "reason": str(exc)}
            else:
                if self.session is None or self.session.state == READY:
                    ack = {
                        "command": message,
                        "accepted": False,
                        "reason": "no training session is running",
                        "time": datetime.now(timezone.utc).isoformat(),
                    }
                else:
                    ack = self.session.unit_command(message)
            self.publish(ack_topic(self.asset_id), ack)
            self._views()
            return
        try:
            message = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        request_id = message.get("request_id") if isinstance(message, dict) else None
        try:
            result = self._control(message)
        except (InstructorError, ValueError, KeyError) as exc:
            self._reply(request_id, False, str(exc))
        else:
            self._reply(request_id, True, result)
        self._views()

    def _control(self, message: dict) -> dict:
        if not isinstance(message, dict):
            raise InstructorError("a control must be a JSON object")
        if message.get("action") == "start":
            if self.session is not None and self.session.state not in (ENDED,):
                raise InstructorError("a session is already running; end it first")
            scenarios = load_all(self.scenario_dir)
            scenario_id = message.get("scenario")
            if scenario_id not in scenarios:
                raise InstructorError(f"no scenario {scenario_id!r}")
            scenario = scenarios[scenario_id]
            speed = message.get("speed")
            if speed is not None and (
                isinstance(speed, bool)
                or not isinstance(speed, (int, float))
                or not 1 <= speed <= MAX_SPEED
            ):
                raise InstructorError(f"speed must be between 1 and {MAX_SPEED:g}")
            self.session = TrainingSession(
                scenario, message.get("trainee") or "", self.asset_id, speed=speed
            )
            self.session.start()
            return {"action": "start", "session_id": self.session.session_id}
        if self.session is None:
            raise InstructorError("no training session")
        return self.session.instructor(message)

    def _drain(self) -> None:
        while True:
            try:
                topic, payload = self.inbox.get_nowait()
            except queue.Empty:
                return
            self.handle(topic, payload)

    def _finish(self) -> None:
        s = self.session
        self._views()  # the debrief is pending
        try:
            debrief = s.finish(out_dir=self.out_dir)
        except Exception as exc:  # noqa: BLE001 - report it and wait for the next session
            _log.exception("debrief failed")
            s.debrief_error = f"{type(exc).__name__}: {exc}"
            self._views()
            return
        self.publish(
            training_topic(self.asset_id),
            {"type": "debrief", "session_id": s.session_id, "debrief": debrief},
            retain=True,
        )
        self.publish(
            instructor_view_topic(self.asset_id),
            {"type": "debrief", "session_id": s.session_id, "debrief": debrief},
        )

    def serve_forever(self, poll_s: float = 0.1) -> None:
        self.client.on_message = lambda _c, _u, msg: self.inbox.put((msg.topic, msg.payload))
        up = follow_connection(
            self.client, [command_topic(self.asset_id), instructor_topic(self.asset_id)]
        )
        next_step = wallclock.monotonic()
        while not self.stop.is_set():
            wait_for_bus(up, self.stop)
            self._drain()
            s = self.session
            scored = s is not None and (s.debrief is not None or s.debrief_error is not None)
            if s is None or s.state in (READY, PAUSED) or scored:
                next_step = wallclock.monotonic()
                wallclock.sleep(poll_s)
                continue
            if s.state == ENDED:
                self._finish()
                continue
            now = wallclock.monotonic()
            if now < next_step:
                wallclock.sleep(min(poll_s, next_step - now))
                continue
            message = s.step()
            self.publish(telemetry_topic(self.asset_id), json.loads(encode_telemetry(message)))
            estimate = s.shadow.last_estimate
            if estimate is not None:
                self.publish(health_topic(self.asset_id), estimate.to_dict())
            self._views()
            next_step = now + s.scenario.step_minutes * 60.0 / s.speed


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("TURBINEIQ_MQTT_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))
    )
    parser.add_argument("--asset", default=DEFAULT_TRAINING_ASSET)
    parser.add_argument("--scenarios", type=Path, default=SCENARIO_DIR)
    args = parser.parse_args(argv)
    _check_asset(args.asset)
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("TESPyLogger").setLevel(logging.WARNING)  # it logs every solve otherwise

    import paho.mqtt.client as mqtt

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=f"turbineiq-training-{args.asset}"
    )
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()
    server = SessionServer(client, args.asset, args.scenarios)
    print(f"training runner for {args.asset}: waiting for an instructor's start")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
