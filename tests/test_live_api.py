import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from turbineiq.api.live import LiveState, create_router
from turbineiq.plant.bus import encode_telemetry

ASSET = "TIQ-SIM-6B03-001"


def _telemetry(seq: int, asset: str = ASSET) -> bytes:
    return encode_telemetry(
        {
            "time": f"2026-07-01T{seq:02d}:00:00+00:00",
            "asset_id": asset,
            "seq": seq,
            "status": "running",
            "tags": {"DWATT": 42.0, "TTXM": 545.0},
        }
    )


def _json(value: dict) -> bytes:
    return json.dumps(value).encode()


def test_state_keeps_bounded_history_for_its_own_asset_only() -> None:
    state = LiveState(ASSET, history=3)
    for seq in range(1, 6):
        state.on_telemetry(_telemetry(seq))
    state.on_telemetry(_telemetry(9, asset="OTHER"))
    state.on_telemetry(b"{not json")
    state.on_telemetry(_json({"asset_id": ASSET, "tags": {"SECRET_TRUTH": 1}}))

    snap = state.snapshot()
    assert [m["seq"] for m in snap["telemetry"]] == [3, 4, 5]
    assert snap["simulator_only"] is True and snap["connected"] is False


def test_recommendation_status_follows_decisions() -> None:
    state = LiveState(ASSET)
    state.on_recommendation(_json({"id": 4, "kind": "offline_wash", "justification": "x"}))
    state.on_recommendation(_json({"id": 7, "kind": "filter_change", "justification": "y"}))
    state.on_recommendation(_json({"id": "8"}))  # ignored: id must be an integer
    state.on_decision(_json({"id": 4, "approved": True}))
    state.on_decision(_json({"id": 7, "approved": False}))
    state.on_health(_json({"time": "t", "mean": {"compressor_flow_delta": -0.01}}))
    state.on_health(_json({"time": "t"}))  # ignored: no estimate

    snap = state.snapshot()
    assert [(r["id"], r["status"]) for r in snap["recommendations"]] == [
        (7, "rejected"),
        (4, "approved"),
    ]
    assert len(snap["health"]) == 1


def test_open_recommendations_from_the_database_survive_a_restart() -> None:
    from datetime import datetime, timezone

    state = LiveState(ASSET)
    created = datetime(2026, 7, 1, 8, tzinfo=timezone.utc)
    state.load_open([(3, created, "offline_wash", "loss area reached cost")])
    state.on_recommendation(_json({"id": 3, "kind": "offline_wash", "justification": "new"}))
    (rec,) = state.snapshot()["recommendations"]
    assert rec["status"] == "open" and rec["justification"] == "new"
    state.load_open([(3, created, "offline_wash", "old")])  # never overwrites newer data
    assert state.snapshot()["recommendations"][0]["justification"] == "new"


class _Approver:
    def __init__(self, fail: str | None = None) -> None:
        self.calls: list[tuple[int, bool, str]] = []
        self.fail = fail

    def __call__(self, rec_id: int, approved: bool, decided_by: str) -> dict:
        if self.fail:
            raise ValueError(self.fail)
        self.calls.append((rec_id, approved, decided_by))
        return {"id": rec_id, "kind": "offline_wash", "asset_id": ASSET}


class _Operator:
    def __init__(self, fail: str | None = None) -> None:
        self.calls: list[tuple[str, float | None, str]] = []
        self.fail = fail

    def __call__(self, command: str, mw: float | None, decided_by: str) -> dict:
        if self.fail:
            raise ValueError(self.fail)
        self.calls.append((command, mw, decided_by))
        return {"request_id": "op-1", "command": command, "mw": mw, "decided_by": decided_by, "target": "simulator"}


def _client(state: LiveState, approver, operator=None) -> TestClient:
    app = FastAPI()
    app.include_router(create_router(state, approver, operator))
    return TestClient(app)


def test_decisions_need_a_name_and_go_through_the_approver() -> None:
    approver = _Approver()
    client = _client(LiveState(ASSET), approver)

    ok = client.post("/api/live/recommendations/12/approve", json={"decided_by": "Field operator"})
    no = client.post("/api/live/recommendations/13/reject", json={"decided_by": "Field operator"})
    blank = client.post("/api/live/recommendations/14/approve", json={"decided_by": "   "})
    missing = client.post("/api/live/recommendations/15/approve", json={})

    assert ok.status_code == 200
    assert ok.json() == {
        "id": 12,
        "status": "approved",
        "kind": "offline_wash",
        "target": "simulator",
    }
    assert no.json()["status"] == "rejected"
    assert blank.status_code == 422 and missing.status_code == 422
    assert approver.calls == [(12, True, "Field operator"), (13, False, "Field operator")]


def test_closed_recommendation_is_a_conflict_and_disabled_twin_refuses() -> None:
    closed = _client(LiveState(ASSET), _Approver(fail="recommendation 3 is not open"))
    response = closed.post("/api/live/recommendations/3/approve", json={"decided_by": "Field operator"})
    assert response.status_code == 409 and "not open" in response.json()["detail"]

    disabled = _client(LiveState(ASSET), None)
    response = disabled.post("/api/live/recommendations/3/approve", json={"decided_by": "Field operator"})
    assert response.status_code == 503
    assert disabled.get("/api/live/state").status_code == 200


def test_router_has_no_arbitrary_command_endpoint() -> None:
    router = create_router(LiveState(ASSET), _Approver(), _Operator())
    writes = sorted(
        route.path
        for route in router.routes
        if getattr(route, "methods", None) and route.methods & {"POST", "PUT", "PATCH", "DELETE"}
    )
    assert writes == [
        "/api/live/recommendations/{rec_id}/approve",
        "/api/live/recommendations/{rec_id}/reject",
        "/api/live/unit/base-load",
        "/api/live/unit/filter-change",
        "/api/live/unit/load-setpoint",
        "/api/live/unit/offline-wash",
    ]


def test_unit_commands_need_a_name_and_a_sane_set_point() -> None:
    operator = _Operator()
    client = _client(LiveState(ASSET), _Approver(), operator)

    base = client.post("/api/live/unit/base-load", json={"decided_by": " Field operator "})
    setpoint = client.post("/api/live/unit/load-setpoint", json={"decided_by": "Field operator", "mw": 35.5})
    blank = client.post("/api/live/unit/base-load", json={"decided_by": "  "})
    no_mw = client.post("/api/live/unit/load-setpoint", json={"decided_by": "Field operator"})
    negative = client.post("/api/live/unit/load-setpoint", json={"decided_by": "Field operator", "mw": -5})
    huge = client.post("/api/live/unit/load-setpoint", json={"decided_by": "Field operator", "mw": 900})
    wash = client.post("/api/live/unit/offline-wash", json={"decided_by": "Field operator"})
    wash_blank = client.post("/api/live/unit/offline-wash", json={"decided_by": " "})
    wash_extra = client.post("/api/live/unit/offline-wash", json={"decided_by": "Field operator", "mw": 30})
    filters = client.post("/api/live/unit/filter-change", json={"decided_by": "Field operator"})
    filters_blank = client.post("/api/live/unit/filter-change", json={"decided_by": ""})

    assert base.status_code == 200 and base.json()["target"] == "simulator"
    assert setpoint.status_code == 200 and setpoint.json()["mw"] == 35.5
    assert wash.status_code == 200 and wash.json()["target"] == "simulator"
    assert filters.status_code == 200 and filters.json()["target"] == "simulator"
    assert [r.status_code for r in (blank, no_mw, negative, huge, wash_blank, filters_blank)] == [422] * 6
    assert operator.calls == [
        ("base_load", None, "Field operator"),
        ("load_setpoint", 35.5, "Field operator"),
        ("offline_wash", None, "Field operator"),
        # A stray mw on a wash is ignored, never passed on.
        ("offline_wash", None, "Field operator"),
        ("filter_change", None, "Field operator"),
    ]
    assert wash_extra.status_code == 200


def test_unit_commands_refused_when_the_twin_is_off_or_disconnected() -> None:
    off = _client(LiveState(ASSET), None, None)
    assert off.post("/api/live/unit/base-load", json={"decided_by": "Field operator"}).status_code == 503

    down = _client(LiveState(ASSET), _Approver(), _Operator(fail="the twin is not connected to the plant simulator"))
    response = down.post("/api/live/unit/base-load", json={"decided_by": "Field operator"})
    assert response.status_code == 409 and "not connected" in response.json()["detail"]


class _FakeMqtt:
    def __init__(self) -> None:
        self.published: list[tuple[str, bytes]] = []

    def publish(self, topic: str, payload: bytes, qos: int = 0) -> None:
        self.published.append((topic, payload))


def test_bridge_sends_only_unit_commands_to_the_simulator_topic() -> None:
    from turbineiq.api.live import Bridge

    state = LiveState(ASSET)
    bridge = Bridge(state, "127.0.0.1", 1883)
    bridge.client = _FakeMqtt()

    with pytest.raises(ValueError, match="not connected"):
        bridge.operate("base_load", None, "Field operator")
    state.connected = True
    with pytest.raises(ValueError, match="not a unit command"):
        bridge.operate("trip", None, "Field operator")

    operation = bridge.operate("load_setpoint", 30.0, "Field operator")
    ((topic, payload),) = bridge.client.published
    assert topic == f"turbineiq/{ASSET}/commands"
    message = json.loads(payload)
    assert message == {"command": "load_setpoint", "mw": 30.0, "request_id": operation["request_id"]}
    assert operation["request_id"].startswith("op-") and operation["decided_by"] == "Field operator"
    assert state.snapshot()["operations"] == [operation]

    wash = bridge.operate("offline_wash", None, "Field operator")
    assert json.loads(bridge.client.published[-1][1]) == {"command": "offline_wash", "request_id": wash["request_id"]}
    filters = bridge.operate("filter_change", None, "Field operator")
    assert json.loads(bridge.client.published[-1][1]) == {"command": "filter_change", "request_id": filters["request_id"]}


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_stream_sends_a_snapshot_then_live_events() -> None:
    state = LiveState(ASSET)
    state.on_telemetry(_telemetry(1))
    client = _client(state, None)
    with client.websocket_connect("/api/live/stream") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot"
        assert [m["seq"] for m in first["data"]["telemetry"]] == [1]

        state.on_telemetry(_telemetry(2))
        state.on_recommendation(_json({"id": 5, "kind": "offline_wash"}))
        events = [ws.receive_json(), ws.receive_json()]
    assert events[0] == {"type": "telemetry", "data": json.loads(_telemetry(2))}
    assert events[1]["type"] == "recommendation" and events[1]["data"]["status"] == "open"
