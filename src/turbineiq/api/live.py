"""Live twin API: what the twin currently believes, streamed to the browser.

The bridge subscribes to the bus (telemetry, health estimates, sensor
alarms, recommendations, command acks) and keeps a short in-memory history.
The browser gets it over REST (``/api/live/state``) and a WebSocket
(``/api/live/stream``).

Writes are a person's decisions, always with their name:

* A decision on a recommendation. Approving publishes the recommended
  command to the plant *simulator's* command topic, exactly as
  ``python -m turbineiq.twin.recommendations approve`` does.
* A unit command from the control room, the gas turbine package or the
  inlet filter house: base load, a load set point in MW, an offline
  compressor wash, or an inlet filter change (``UNIT_COMMANDS``). The
  simulator refuses set points below its turndown, and a wash or filter
  change while the unit is already offline.

There is no endpoint for an arbitrary command, and no path to a real control
system. Recorded-data sources (``twin.replay``) never produce
recommendations that can be approved.

Enable with ``TURBINEIQ_LIVE=1`` (it needs the compose stack running).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import uuid
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Protocol

from fastapi import APIRouter, HTTPException, WebSocket
from pydantic import BaseModel, Field

from turbineiq.api.grid import GridWatch
from turbineiq.api.stream import stream as stream_events
from turbineiq.plant.bus import (
    ContractError,
    ack_topic,
    decode_telemetry,
    is_repeat,
    starts_new_run,
    telemetry_topic,
)
from turbineiq.plant.simulator import ASSET_ID
from turbineiq.twin.health_service import EXPIRED, health_topic
from turbineiq.twin.recommendations import decisions_topic, recommendations_topic

_log = logging.getLogger(__name__)

HISTORY = 500
LOGS = ("telemetry", "health", "acks", "operations")  # the snapshot's append-only lists

# The only commands a person can send to the unit directly: load from the control room, an offline
# compressor wash from the compressor section of the package, and a filter change from the inlet filter house.
UNIT_COMMANDS = ("base_load", "load_setpoint", "offline_wash", "filter_change")
# A sanity cap for typed set points; the simulator decides the floor (its turndown) and what it can carry.
MAX_SETPOINT_MW = 60.0
NOT_CONNECTED = "the twin is not connected to the plant simulator"


class LiveState:
    """Thread-safe latest state plus a bounded history. No I/O."""

    def __init__(self, asset_id: str = ASSET_ID, history: int = HISTORY) -> None:
        self.asset_id = asset_id
        self.telemetry: deque[dict] = deque(maxlen=history)
        self.health: deque[dict] = deque(maxlen=history)
        self.recommendations: dict[int, dict] = {}
        self.acks: deque[dict] = deque(maxlen=50)
        self.operations: deque[dict] = deque(maxlen=50)
        self.training: dict | None = None  # a training session's trainee view (training API only)
        self.connected = False
        self._grid = GridWatch()  # switchyard and grid events, read from the telemetry
        self._lock = threading.Lock()
        self._listeners: list[asyncio.Queue] = []
        # Extensions (the work order board): more snapshot keys, and a look at every event.
        self.views: dict[str, Callable[[], Any]] = {}
        self.observers: list[Callable[[str, Any], None]] = []
        self._loop: asyncio.AbstractEventLoop | None = None

    # -- inputs (bus thread) ----------------------------------------------------

    def on_telemetry(self, payload: bytes) -> None:
        try:
            message = decode_telemetry(payload)
        except ContractError:
            return
        if message["asset_id"] != self.asset_id:
            return
        with self._lock:
            last = self.telemetry[-1] if self.telemetry else None
            restarted = last is not None and starts_new_run(last, message)
            if last is not None and not restarted and is_repeat(last, message):
                return
            if restarted:
                # The simulator was started again: charts must not join the two runs.
                for log in (self.telemetry, self.health, self.acks, self.operations):
                    log.clear()
                self._grid = GridWatch()
        if restarted:
            self._publish("snapshot", self.snapshot())
        with self._lock:
            self.telemetry.append(message)
            grid = self._grid.status() if self._grid.update(message) else None
        self._publish("telemetry", message)
        if grid is not None:
            self._publish("grid", grid)

    def on_health(self, payload: bytes) -> None:
        estimate = _json_object(payload)
        if estimate is None or "mean" not in estimate:
            return
        with self._lock:
            if self.telemetry and _later(estimate.get("time"), self.telemetry[-1]["time"]):
                return  # about an earlier run: the estimator was behind when the simulator restarted
            self.health.append(estimate)
        self._publish("health", estimate)

    def on_recommendation(self, payload: bytes) -> None:
        rec = _json_object(payload)
        if rec is None or not isinstance(rec.get("id"), int):
            return
        rec = {**rec, "status": "open"}
        with self._lock:
            self.recommendations[rec["id"]] = rec
        self._publish("recommendation", rec)

    def load_open(self, rows: list[tuple]) -> None:
        """Recommendations still open in the database (id, created_at, kind, text)."""

        with self._lock:
            for rec_id, created_at, kind, justification in rows:
                self.recommendations.setdefault(
                    rec_id,
                    {
                        "id": rec_id,
                        "time": created_at.isoformat(),
                        "kind": kind,
                        "justification": justification,
                        "status": "open",
                    },
                )

    def on_decision(self, payload: bytes) -> None:
        decision = _json_object(payload)
        if decision is None or not isinstance(decision.get("id"), int):
            return
        status = "approved" if decision.get("approved") else "rejected"
        change = {"status": status}
        if decision.get("status") == EXPIRED:  # it no longer applies; the reason says why
            change = {"status": EXPIRED, "reason": decision.get("reason")}
        with self._lock:
            rec = self.recommendations.get(decision["id"])
            if rec is not None:
                rec.update(change)
        self._publish("decision", {"id": decision["id"], **change})

    def on_ack(self, payload: bytes) -> None:
        ack = _json_object(payload)
        if ack is None:
            return
        with self._lock:
            self.acks.append(ack)
        self._publish("ack", ack)

    def on_operation(self, operation: dict) -> None:
        """A unit command a person sent from the control room (the simulator's ack follows)."""

        with self._lock:
            self.operations.append(operation)
        self._publish("operation", operation)

    def on_training(self, view: dict) -> None:
        """A training session's state or debrief, as the trainee may see it."""

        if view.get("type") == "state":
            with self._lock:
                self.training = view
        self._publish("training", view)

    def set_connected(self, connected: bool) -> None:
        """Whether the bus is up. An open page is told, or it would go on showing "live"."""

        with self._lock:
            changed, self.connected = self.connected != connected, connected
        if changed:
            self._publish("connection", {"connected": connected})

    # -- outputs ------------------------------------------------------------------

    def snapshot(self) -> dict[str, Any]:
        extra = {name: view() for name, view in self.views.items()}  # they take their own locks
        with self._lock:
            return {
                "asset_id": self.asset_id,
                "connected": self.connected,
                "telemetry": list(self.telemetry),
                "health": list(self.health),
                "recommendations": sorted(
                    self.recommendations.values(), key=lambda r: r["id"], reverse=True
                ),
                "acks": list(self.acks),
                "operations": list(self.operations),
                "training": self.training,
                "grid": self._grid.status(),
                "simulator_only": True,
                **extra,
            }

    def grid_status(self) -> dict[str, Any]:
        with self._lock:
            return self._grid.status()

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        with self._lock:
            self._loop = loop
            self._listeners.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            if queue in self._listeners:
                self._listeners.remove(queue)

    def publish(self, kind: str, data: Any) -> None:
        """Send one event to everyone on the stream."""

        self._publish(kind, data)

    def _publish(self, kind: str, data: Any) -> None:
        for observer in self.observers:
            try:
                observer(kind, data)
            except Exception:  # noqa: BLE001 - an extension's fault must not stop the stream
                _log.exception("a live observer failed on a %s event", kind)
        with self._lock:
            loop, listeners = self._loop, list(self._listeners)
        if loop is None:
            return
        event = {"type": kind, "data": data}
        for queue in listeners:
            loop.call_soon_threadsafe(_offer, queue, event)


def _offer(queue: asyncio.Queue, event: dict) -> None:
    if queue.full():
        queue.get_nowait()  # drop the oldest rather than block the bus
    queue.put_nowait(event)


def _later(time: object, than: str) -> bool:
    try:
        return datetime.fromisoformat(str(time)) > datetime.fromisoformat(than)
    except (TypeError, ValueError):
        return False


def _json_object(payload: bytes) -> dict | None:
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


class Unavailable(RuntimeError):
    """Something the request needs is down. Trying again later can work."""


class Approver(Protocol):
    def __call__(self, rec_id: int, approved: bool, decided_by: str) -> dict: ...


class Operator(Protocol):
    def __call__(self, command: str, mw: float | None, decided_by: str) -> dict: ...


class Bridge:
    """MQTT subscription feeding a LiveState, and the approval publisher."""

    def __init__(self, state: LiveState, host: str, port: int) -> None:
        self.state, self.host, self.port = state, host, port
        self.client = None

    def start(self) -> None:
        import paho.mqtt.client as mqtt

        self._load_open()

        asset = self.state.asset_id
        routes = {
            telemetry_topic(asset): self.state.on_telemetry,
            health_topic(asset): self.state.on_health,
            recommendations_topic(asset): self.state.on_recommendation,
            decisions_topic(asset): self.state.on_decision,
            ack_topic(asset): self.state.on_ack,
        }
        # A client id of its own per process: the broker drops the older of two connections that share one, so a
        # second API (a test instance beside the live one) would otherwise knock the first off the bus.
        client_id = f"turbineiq-ui-{asset}-{uuid.uuid4().hex[:8]}"
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)

        def on_connect(c, *_):
            self.state.set_connected(True)
            c.subscribe([(topic, 1) for topic in routes])

        def on_disconnect(*_):
            self.state.set_connected(False)

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = lambda _c, _u, msg: routes.get(msg.topic, lambda _p: None)(msg.payload)
        client.connect_async(self.host, self.port, keepalive=30)
        client.loop_start()
        self.client = client

    def _load_open(self) -> None:
        try:
            import psycopg

            from turbineiq.twin.ingest import database_dsn
            from turbineiq.twin.recommendations import list_open

            with psycopg.connect(database_dsn(), connect_timeout=3) as connection:
                self.state.load_open(list_open(connection, self.state.asset_id))
        except Exception:  # noqa: BLE001 - the stream still works without history
            _log.warning("could not load open recommendations", exc_info=True)

    def stop(self) -> None:
        if self.client is not None:
            self.client.loop_stop()
            self.client.disconnect()

    def decide(self, rec_id: int, approved: bool, decided_by: str) -> dict:
        import psycopg

        from turbineiq.plant.bus import command_topic
        from turbineiq.twin.ingest import database_dsn
        from turbineiq.twin.recommendations import command_for, decide

        # Check first: a decision that is recorded but never sent could not be made again.
        if self.client is None or not self.state.connected:
            raise ValueError(NOT_CONNECTED)
        try:
            with psycopg.connect(database_dsn(), connect_timeout=5) as connection:
                decision = decide(
                    connection, rec_id, approved, decided_by, asset_id=self.state.asset_id
                )
        except psycopg.OperationalError as exc:
            _log.warning("decision on recommendation %s not recorded: %s", rec_id, exc)
            raise Unavailable("the twin's database can't be reached; nothing was decided") from exc
        if approved:
            self.client.publish(command_topic(decision["asset_id"]), command_for(decision), qos=1)
        self.client.publish(
            decisions_topic(decision["asset_id"]),
            json.dumps({"id": rec_id, "kind": decision["kind"], "approved": approved}),
            qos=1,
        )
        return decision

    def operate(self, command: str, mw: float | None, decided_by: str) -> dict:
        """Sends one unit command (``UNIT_COMMANDS`` only) to the plant simulator's command topic."""

        from turbineiq.plant.bus import command_topic, encode_command

        if command not in UNIT_COMMANDS:
            raise ValueError(f"{command!r} is not a unit command")
        if self.client is None or not self.state.connected:
            raise ValueError(NOT_CONNECTED)
        request_id = f"op-{uuid.uuid4().hex[:12]}"
        payload = encode_command(command, mw=mw, request_id=request_id)
        self.client.publish(command_topic(self.state.asset_id), payload, qos=1)
        operation = {
            "request_id": request_id,
            "command": command,
            "mw": mw,
            "decided_by": decided_by,
            "time": datetime.now(timezone.utc).isoformat(),
            "target": "simulator",
        }
        _log.info("unit command %s (mw=%s) by %s, %s", command, mw, decided_by, request_id)
        self.state.on_operation(operation)
        return operation


class Decision(BaseModel):
    decided_by: str = Field(min_length=1, max_length=120)


class SetPoint(Decision):
    mw: float = Field(gt=0, le=MAX_SETPOINT_MW, allow_inf_nan=False)


def create_router(
    state: LiveState, approver: Approver | None, operator: Operator | None = None
) -> APIRouter:
    router = APIRouter(prefix="/api/live", tags=["live"])

    @router.get("/state")
    def live_state() -> dict[str, Any]:
        return state.snapshot()

    @router.get("/grid")
    def grid_status() -> dict[str, Any]:
        """Breakers, frequency and grid events (synthetic), from the latest telemetry."""

        return state.grid_status()

    def _decide(rec_id: int, approved: bool, body: Decision) -> dict[str, Any]:
        if approver is None:
            raise HTTPException(status_code=503, detail="live twin is not enabled")
        if not body.decided_by.strip():
            raise HTTPException(status_code=422, detail="decided_by must not be blank")
        try:
            decision = approver(rec_id, approved, body.decided_by)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Unavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {
            "id": rec_id,
            "status": "approved" if approved else "rejected",
            "kind": decision.get("kind"),
            "target": "simulator",
        }

    @router.post("/recommendations/{rec_id}/approve")
    def approve(rec_id: int, body: Decision) -> dict[str, Any]:
        return _decide(rec_id, True, body)

    @router.post("/recommendations/{rec_id}/reject")
    def reject(rec_id: int, body: Decision) -> dict[str, Any]:
        return _decide(rec_id, False, body)

    def _operate(command: str, mw: float | None, decided_by: str) -> dict[str, Any]:
        if operator is None:
            raise HTTPException(status_code=503, detail="live twin is not enabled")
        if not decided_by.strip():
            raise HTTPException(status_code=422, detail="decided_by must not be blank")
        try:
            return operator(command, mw, decided_by.strip())
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.post("/unit/base-load")
    def base_load(body: Decision) -> dict[str, Any]:
        return _operate("base_load", None, body.decided_by)

    @router.post("/unit/load-setpoint")
    def load_setpoint(body: SetPoint) -> dict[str, Any]:
        return _operate("load_setpoint", body.mw, body.decided_by)

    @router.post("/unit/offline-wash")
    def offline_wash(body: Decision) -> dict[str, Any]:
        return _operate("offline_wash", None, body.decided_by)

    @router.post("/unit/filter-change")
    def filter_change(body: Decision) -> dict[str, Any]:
        return _operate("filter_change", None, body.decided_by)

    @router.websocket("/stream")
    async def stream(websocket: WebSocket) -> None:
        await stream_events(websocket, state, state.snapshot, LOGS)

    return router


def live_enabled() -> bool:
    return os.environ.get("TURBINEIQ_LIVE") == "1"


def build_live() -> tuple[LiveState, Bridge | None]:
    state = LiveState(os.environ.get("TURBINEIQ_ASSET_ID", ASSET_ID))
    if not live_enabled():
        return state, None
    bridge = Bridge(
        state,
        os.environ.get("TURBINEIQ_MQTT_HOST", "127.0.0.1"),
        int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883)),
    )
    bridge.start()
    _log.info("live twin bridge started for %s", state.asset_id)
    return state, bridge
