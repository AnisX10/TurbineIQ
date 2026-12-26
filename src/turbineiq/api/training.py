"""Training API: the instructor's controls and the session's views (phase 4b).

Runs beside a training session runner (``python -m turbineiq.training.session``)
in an API instance of its own, for a training asset only::

    TURBINEIQ_LIVE=1 TURBINEIQ_TRAINING=1 TURBINEIQ_ASSET_ID=TIQ-TRAIN-01 \
        uvicorn turbineiq.api.main:app --port 8003

The live twin's API (port 8001, its own asset) is not touched. Routes:

* ``GET  /api/training/scenarios``  scenario cards
* ``GET  /api/training/state``      what the trainee sees (and the last debrief)
* ``GET  /api/training/instructor`` the instructor's view: hidden truth, shadow advisor
* ``POST /api/training/start|pause|resume|speed|inject|grid-event|notice|end``  instructor controls,
  each with the instructor's name, answered by the runner
* ``GET  /api/training/debrief``    the last debrief
* ``WS   /api/training/stream``     trainee view and instructor view as they change

The trainee's view also goes on the live stream (``type: "training"``), so the
Unity player needs only its usual connection. Unit commands keep going through
``/api/live/unit/*`` with the operator's name.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import threading
import uuid
from typing import Any, Literal, Protocol

from fastapi import APIRouter, HTTPException, WebSocket
from pydantic import BaseModel, Field

from turbineiq.api.stream import stream as stream_events
from turbineiq.plant.grid import MAX_FREQUENCY_OFFSET_HZ, MAX_SAG_DEPTH_PU
from turbineiq.training.engine import TRAINING_ASSET_PREFIX
from turbineiq.training.scenario import SCENARIO_DIR, ScenarioError, load_all
from turbineiq.training.session import (
    MAX_NOTICE_CHARS,
    MAX_SPEED,
    instructor_topic,
    instructor_view_topic,
    training_topic,
)

_log = logging.getLogger(__name__)
REPLY_TIMEOUT_S = 30.0
# Starting builds the plant model, and a control that lands mid-step waits for the step
# (the advisor makes one take about a second on a laptop, longer at full CPU).
START_TIMEOUT_S = 120.0
MAX_GRID_EVENT_H = 72.0


class TrainingState:
    """Latest views from the runner, and waiters for replies to controls. No I/O."""

    def __init__(self, asset_id: str) -> None:
        self.asset_id = asset_id
        self.trainee: dict | None = None
        self.instructor: dict | None = None
        self.debrief: dict | None = None
        self.connected = False
        self._lock = threading.Lock()
        self._waiters: dict[str, tuple[threading.Event, list]] = {}
        self._listeners: list[asyncio.Queue] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self.forward = None  # callable(view): the trainee's view onto the live stream

    def on_training(self, payload: bytes) -> None:
        body = _json_object(payload)
        if body is None:
            return
        with self._lock:
            if body.get("type") == "debrief":
                self.debrief = body.get("debrief")
            elif body.get("type") == "state":
                last = self.trainee
                if last is not None and last.get("session_id") != body.get("session_id"):
                    self.debrief = None  # the last session's; a new one has started
                self.trainee = body
        if self.forward is not None:
            self.forward(body)
        self._publish("trainee", body)

    def set_connected(self, connected: bool) -> None:
        with self._lock:
            changed, self.connected = self.connected != connected, connected
        if changed:
            self._publish("connection", {"connected": connected})

    def on_instructor(self, payload: bytes) -> None:
        body = _json_object(payload)
        if body is None:
            return
        kind = body.get("type")
        if kind == "reply":
            with self._lock:
                waiter = self._waiters.get(str(body.get("request_id")))
            if waiter is not None:
                waiter[1].append(body)
                waiter[0].set()
            return
        with self._lock:
            if kind == "instructor":
                self.instructor = body
            elif kind == "debrief":
                self.debrief = body.get("debrief")
        self._publish("instructor", body)

    def expect(self, request_id: str) -> threading.Event:
        event = threading.Event()
        with self._lock:
            self._waiters[request_id] = (event, [])
        return event

    def reply(self, request_id: str) -> dict | None:
        with self._lock:
            event, box = self._waiters.pop(request_id, (None, []))
        return box[0] if box else None

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot()

    def instructor_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {**self._snapshot(), "instructor": self.instructor}

    def _snapshot(self) -> dict[str, Any]:
        return {
            "asset_id": self.asset_id,
            "connected": self.connected,
            "trainee": self.trainee,
            "debrief": self.debrief,
            "simulator_only": True,
        }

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

    def _publish(self, kind: str, data: dict) -> None:
        with self._lock:
            loop, listeners = self._loop, list(self._listeners)
        if loop is None:
            return
        event = {"type": kind, "data": data}
        for queue in listeners:
            loop.call_soon_threadsafe(_offer, queue, event)


def _offer(queue: asyncio.Queue, event: dict) -> None:
    if queue.full():
        queue.get_nowait()
    queue.put_nowait(event)


def _json_object(payload: bytes) -> dict | None:
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


class Controller(Protocol):
    def __call__(self, control: dict) -> dict: ...


class TrainingBridge:
    """MQTT: the runner's views in, the instructor's controls out (answered by the runner)."""

    def __init__(self, state: TrainingState, host: str, port: int) -> None:
        self.state, self.host, self.port = state, host, port
        self.client = None

    def start(self) -> None:
        import paho.mqtt.client as mqtt

        asset = self.state.asset_id
        routes = {
            training_topic(asset): self.state.on_training,
            instructor_view_topic(asset): self.state.on_instructor,
        }
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"turbineiq-training-api-{asset}-{uuid.uuid4().hex[:8]}",
        )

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

    def stop(self) -> None:
        if self.client is not None:
            self.client.loop_stop()
            self.client.disconnect()

    def control(self, control: dict) -> dict:
        if self.client is None or not self.state.connected:
            raise ValueError("the training API is not connected to the bus")
        request_id = f"ctl-{uuid.uuid4().hex[:12]}"
        done = self.state.expect(request_id)
        self.client.publish(
            instructor_topic(self.state.asset_id),
            json.dumps({**control, "request_id": request_id}),
            qos=1,
        )
        _log.info("instructor %s by %s", control.get("action"), control.get("by"))
        timeout = START_TIMEOUT_S if control.get("action") == "start" else REPLY_TIMEOUT_S
        if not done.wait(timeout):
            self.state.reply(request_id)
            raise TimeoutError("no answer from the training runner; is it running?")
        reply = self.state.reply(request_id) or {}
        if not reply.get("ok"):
            raise ValueError(str(reply.get("error") or "refused"))
        return reply.get("result") or {}


class Instructor(BaseModel):
    by: str = Field(min_length=1, max_length=120)


class Start(Instructor):
    scenario: str = Field(min_length=1, max_length=80)
    trainee: str = Field(min_length=1, max_length=120)
    speed: float | None = Field(default=None, ge=1, le=MAX_SPEED, allow_inf_nan=False)


class Speed(Instructor):
    speed: float = Field(ge=1, le=MAX_SPEED, allow_inf_nan=False)


class Inject(Instructor):
    event: str = Field(min_length=1, max_length=80)


class GridEvent(Instructor):
    """A grid event of the instructor's own, starting now (synthetic, simulator only)."""

    kind: Literal["frequency_dip", "high_frequency", "voltage_sag", "line_trip"]
    duration_h: float = Field(gt=0, le=MAX_GRID_EVENT_H, allow_inf_nan=False)
    offset_hz: float | None = Field(
        default=None, ge=-MAX_FREQUENCY_OFFSET_HZ, le=MAX_FREQUENCY_OFFSET_HZ, allow_inf_nan=False
    )
    depth_pu: float | None = Field(default=None, gt=0, le=MAX_SAG_DEPTH_PU, allow_inf_nan=False)
    text: str | None = Field(default=None, max_length=MAX_NOTICE_CHARS)


class Notice(Instructor):
    text: str = Field(min_length=1, max_length=MAX_NOTICE_CHARS)


def _blank(*values: str) -> bool:
    return any(not v.strip() for v in values)


def create_training_router(
    state: TrainingState, controller: Controller | None, scenario_dir=SCENARIO_DIR
) -> APIRouter:
    router = APIRouter(prefix="/api/training", tags=["training"])

    def _control(body: dict) -> dict[str, Any]:
        if controller is None:
            raise HTTPException(status_code=503, detail="training is not enabled on this API")
        try:
            return controller(body)
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("/scenarios")
    def scenarios() -> list[dict[str, Any]]:
        try:
            return [s.card() for s in load_all(scenario_dir).values()]
        except ScenarioError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc

    @router.get("/state")
    def trainee_state() -> dict[str, Any]:
        return state.snapshot()

    @router.get("/instructor")
    def instructor_state() -> dict[str, Any]:
        return state.instructor_snapshot()

    @router.get("/debrief")
    def debrief() -> dict[str, Any]:
        snap = state.snapshot()
        if snap["debrief"] is None:
            raise HTTPException(status_code=404, detail="no debrief yet")
        return snap["debrief"]

    @router.post("/start")
    def start(body: Start) -> dict[str, Any]:
        if _blank(body.by, body.trainee):
            raise HTTPException(status_code=422, detail="names must not be blank")
        control = {
            "action": "start",
            "scenario": body.scenario,
            "trainee": body.trainee.strip(),
            "by": body.by.strip(),
        }
        if body.speed is not None:
            control["speed"] = body.speed
        return _control(control)

    def _simple(action: str):
        def route(body: Instructor) -> dict[str, Any]:
            if _blank(body.by):
                raise HTTPException(status_code=422, detail="by must not be blank")
            return _control({"action": action, "by": body.by.strip()})

        route.__name__ = action
        return route

    for action in ("pause", "resume", "end"):
        router.post(f"/{action}")(_simple(action))

    @router.post("/speed")
    def speed(body: Speed) -> dict[str, Any]:
        if _blank(body.by):
            raise HTTPException(status_code=422, detail="by must not be blank")
        return _control({"action": "speed", "speed": body.speed, "by": body.by.strip()})

    @router.post("/inject")
    def inject(body: Inject) -> dict[str, Any]:
        if _blank(body.by):
            raise HTTPException(status_code=422, detail="by must not be blank")
        return _control({"action": "inject", "event": body.event, "by": body.by.strip()})

    @router.post("/grid-event")
    def grid_event(body: GridEvent) -> dict[str, Any]:
        if _blank(body.by):
            raise HTTPException(status_code=422, detail="by must not be blank")
        control = body.model_dump(exclude_none=True)
        return _control({"action": "grid_event", **control, "by": body.by.strip()})

    @router.post("/notice")
    def notice(body: Notice) -> dict[str, Any]:
        if _blank(body.by, body.text):
            raise HTTPException(status_code=422, detail="by and text must not be blank")
        return _control({"action": "notice", "text": body.text.strip(), "by": body.by.strip()})

    @router.websocket("/stream")
    async def stream(websocket: WebSocket) -> None:
        await stream_events(websocket, state, state.instructor_snapshot)

    return router


def training_enabled() -> bool:
    return os.environ.get("TURBINEIQ_TRAINING") == "1"


def build_training(live_state=None) -> tuple[TrainingState, TrainingBridge | None]:
    """The training bridge, only with TURBINEIQ_TRAINING=1 and a training asset id."""

    asset = os.environ.get("TURBINEIQ_ASSET_ID", "")
    state = TrainingState(asset)
    if not training_enabled():
        return state, None
    if not asset.startswith(TRAINING_ASSET_PREFIX):
        raise RuntimeError(
            "TURBINEIQ_TRAINING=1 needs TURBINEIQ_ASSET_ID set to a "
            f"{TRAINING_ASSET_PREFIX}* asset; training never runs on the live twin's asset"
        )
    if live_state is not None:
        state.forward = live_state.on_training
    bridge = TrainingBridge(
        state,
        os.environ.get("TURBINEIQ_MQTT_HOST", "127.0.0.1"),
        int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883)),
    )
    bridge.start()
    _log.info("training bridge started for %s", asset)
    return state, bridge
