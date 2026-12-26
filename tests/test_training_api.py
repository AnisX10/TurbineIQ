"""Training API routes (phase 4b): controls, refusals, views and the stream."""

from __future__ import annotations

import json
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from turbineiq.api.live import LiveState
from turbineiq.api.training import (
    TrainingBridge,
    TrainingState,
    build_training,
    create_training_router,
)

ASSET = "TIQ-TRAIN-01"


def _json(value: dict) -> bytes:
    return json.dumps(value).encode()


class RecordingController:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error

    def __call__(self, control: dict) -> dict:
        self.calls.append(control)
        if self.error is not None:
            raise self.error
        return {"action": control["action"]}


def _client(controller=None, state: TrainingState | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(create_training_router(state or TrainingState(ASSET), controller))
    return TestClient(app)


def test_scenario_cards_are_listed() -> None:
    cards = _client().get("/api/training/scenarios").json()
    assert {c["id"] for c in cards} >= {"sandstorm-warning", "leave-it-alone"}
    assert all("teaching_point" in c for c in cards)


def test_controls_are_refused_when_training_is_off() -> None:
    response = _client().post("/api/training/pause", json={"by": "Mo"})
    assert response.status_code == 503


@pytest.mark.parametrize(
    "path, body, expected",
    [
        (
            "/start",
            {"by": "Mo", "scenario": "leave-it-alone", "trainee": "Ana"},
            {"action": "start", "scenario": "leave-it-alone", "trainee": "Ana", "by": "Mo"},
        ),
        (
            "/start",
            {"by": "Mo", "scenario": "leave-it-alone", "trainee": " Ana ", "speed": 960},
            {
                "action": "start",
                "scenario": "leave-it-alone",
                "trainee": "Ana",
                "by": "Mo",
                "speed": 960,
            },
        ),
        ("/pause", {"by": " Mo "}, {"action": "pause", "by": "Mo"}),
        ("/resume", {"by": "Mo"}, {"action": "resume", "by": "Mo"}),
        ("/end", {"by": "Mo"}, {"action": "end", "by": "Mo"}),
        ("/speed", {"by": "Mo", "speed": 480}, {"action": "speed", "speed": 480, "by": "Mo"}),
        (
            "/inject",
            {"by": "Mo", "event": "storm"},
            {"action": "inject", "event": "storm", "by": "Mo"},
        ),
        (
            "/notice",
            {"by": "Mo", "text": " Radio check "},
            {"action": "notice", "text": "Radio check", "by": "Mo"},
        ),
    ],
)
def test_each_control_is_forwarded(path, body, expected) -> None:
    controller = RecordingController()
    response = _client(controller).post(f"/api/training{path}", json=body)
    assert response.status_code == 200, response.text
    assert controller.calls == [expected]


@pytest.mark.parametrize(
    "path, body",
    [
        ("/pause", {}),
        ("/pause", {"by": "   "}),
        ("/start", {"by": "Mo", "scenario": "x", "trainee": "  "}),
        ("/start", {"by": "Mo", "scenario": "x"}),
        ("/speed", {"by": "Mo", "speed": 0}),
        ("/speed", {"by": "Mo", "speed": 1e9}),
        ("/notice", {"by": "Mo", "text": "x" * 501}),
        ("/notice", {"by": "Mo", "text": "   "}),
        ("/inject", {"by": "Mo"}),
    ],
)
def test_bad_controls_are_refused_before_the_bus(path, body) -> None:
    controller = RecordingController()
    response = _client(controller).post(f"/api/training{path}", json=body)
    assert response.status_code == 422
    assert controller.calls == []


def test_a_refusal_from_the_runner_is_a_conflict_and_a_timeout_a_504() -> None:
    refused = _client(RecordingController(ValueError("already paused")))
    response = refused.post("/api/training/pause", json={"by": "Mo"})
    assert response.status_code == 409 and response.json()["detail"] == "already paused"
    silent = _client(RecordingController(TimeoutError("no answer")))
    assert silent.post("/api/training/end", json={"by": "Mo"}).status_code == 504


def test_views_debrief_and_the_live_stream() -> None:
    live = LiveState(ASSET)
    state = TrainingState(ASSET)
    state.forward = live.on_training
    client = _client(state=state)
    assert client.get("/api/training/debrief").status_code == 404

    state.on_training(_json({"type": "state", "state": "running", "trainee": "Ana"}))
    state.on_instructor(_json({"type": "instructor", "truth": {"filter_dp_mbar": 26.1}}))
    state.on_instructor(b"not json")
    assert client.get("/api/training/state").json()["trainee"]["trainee"] == "Ana"
    assert "instructor" not in client.get("/api/training/state").json()
    inst = client.get("/api/training/instructor").json()
    assert inst["instructor"]["truth"]["filter_dp_mbar"] == 26.1
    assert live.snapshot()["training"]["trainee"] == "Ana"

    state.on_training(_json({"type": "debrief", "debrief": {"verdict": "ok"}}))
    assert client.get("/api/training/debrief").json() == {"verdict": "ok"}

    with client.websocket_connect("/api/training/stream") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot" and first["data"]["instructor"] is not None
        state.on_instructor(_json({"type": "instructor", "truth": {}}))
        assert ws.receive_json()["type"] == "instructor"


def test_a_new_session_clears_the_last_debrief_and_pages_hear_of_a_lost_bus() -> None:
    state = TrainingState(ASSET)
    state.on_training(_json({"type": "state", "session_id": "one", "state": "ended"}))
    state.on_training(_json({"type": "debrief", "session_id": "one", "debrief": {"verdict": "Ok."}}))
    state.on_training(_json({"type": "state", "session_id": "one", "state": "ended"}))
    assert state.snapshot()["debrief"] == {"verdict": "Ok."}

    state.on_training(_json({"type": "state", "session_id": "two", "state": "running"}))
    assert state.snapshot()["debrief"] is None

    with _client(state=state).websocket_connect("/api/training/stream") as socket:
        assert socket.receive_json()["data"]["connected"] is False
        state.set_connected(True)
        assert socket.receive_json() == {"type": "connection", "data": {"connected": True}}


class FakeMqtt:
    def __init__(self, state: TrainingState, reply: dict | None) -> None:
        self.state, self.reply, self.published = state, reply, []

    def publish(self, topic, payload, qos=0):
        body = json.loads(payload)
        self.published.append((topic, body))
        if self.reply is not None:
            answer = {"type": "reply", "request_id": body["request_id"], **self.reply}
            threading.Timer(0.01, self.state.on_instructor, args=(_json(answer),)).start()


def test_bridge_waits_for_the_runners_answer(monkeypatch) -> None:
    state = TrainingState(ASSET)
    state.connected = True
    bridge = TrainingBridge(state, "localhost", 1883)
    bridge.client = FakeMqtt(state, {"ok": True, "result": {"action": "pause"}})
    assert bridge.control({"action": "pause", "by": "Mo"}) == {"action": "pause"}
    assert bridge.client.published[0][0] == f"turbineiq/{ASSET}/instructor"

    bridge.client = FakeMqtt(state, {"ok": False, "error": "already paused"})
    with pytest.raises(ValueError, match="already paused"):
        bridge.control({"action": "pause", "by": "Mo"})

    monkeypatch.setattr("turbineiq.api.training.REPLY_TIMEOUT_S", 0.05)
    bridge.client = FakeMqtt(state, None)
    with pytest.raises(TimeoutError):
        bridge.control({"action": "pause", "by": "Mo"})

    state.connected = False
    with pytest.raises(ValueError, match="not connected"):
        bridge.control({"action": "pause", "by": "Mo"})


def test_training_never_starts_on_the_live_asset(monkeypatch) -> None:
    monkeypatch.setenv("TURBINEIQ_TRAINING", "1")
    monkeypatch.setenv("TURBINEIQ_ASSET_ID", "TIQ-SIM-6B03-001")
    with pytest.raises(RuntimeError, match="TIQ-TRAIN-"):
        build_training()
    monkeypatch.setenv("TURBINEIQ_TRAINING", "0")
    _state, bridge = build_training()
    assert bridge is None
