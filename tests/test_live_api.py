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


def _client(state: LiveState, approver) -> TestClient:
    app = FastAPI()
    app.include_router(create_router(state, approver))
    return TestClient(app)


def test_decisions_need_a_name_and_go_through_the_approver() -> None:
    approver = _Approver()
    client = _client(LiveState(ASSET), approver)

    ok = client.post("/api/live/recommendations/12/approve", json={"decided_by": "Anis"})
    no = client.post("/api/live/recommendations/13/reject", json={"decided_by": "Anis"})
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
    assert approver.calls == [(12, True, "Anis"), (13, False, "Anis")]


def test_closed_recommendation_is_a_conflict_and_disabled_twin_refuses() -> None:
    closed = _client(LiveState(ASSET), _Approver(fail="recommendation 3 is not open"))
    response = closed.post("/api/live/recommendations/3/approve", json={"decided_by": "Anis"})
    assert response.status_code == 409 and "not open" in response.json()["detail"]

    disabled = _client(LiveState(ASSET), None)
    response = disabled.post("/api/live/recommendations/3/approve", json={"decided_by": "Anis"})
    assert response.status_code == 503
    assert disabled.get("/api/live/state").status_code == 200


def test_router_has_no_arbitrary_command_endpoint() -> None:
    router = create_router(LiveState(ASSET), _Approver())
    writes = sorted(
        route.path
        for route in router.routes
        if getattr(route, "methods", None) and route.methods & {"POST", "PUT", "PATCH", "DELETE"}
    )
    assert writes == [
        "/api/live/recommendations/{rec_id}/approve",
        "/api/live/recommendations/{rec_id}/reject",
    ]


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
