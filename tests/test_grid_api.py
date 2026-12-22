"""Phase 8b: grid status from the telemetry, and an instructor's own grid events."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from turbineiq.api.grid import GridWatch
from turbineiq.api.live import LiveState, create_router
from turbineiq.api.training import TrainingState, create_training_router
from turbineiq.plant.bus import encode_telemetry
from turbineiq.plant.grid import GRID_TAGS
from turbineiq.plant.simulator import PlantSimulator
from turbineiq.training.engine import ScenarioRun
from turbineiq.training.scenario import load_all
from turbineiq.training.session import InstructorError, TrainingSession

ASSET = "TIQ-SIM-6B03-001"
NORMAL = {
    "GRID_FREQ": 50.01,
    "HV_BUS_KV": 132.2,
    "EXPORT_MW": 41.0,
    "EXPORT_MVAR": 17.0,
    "XFMR_OIL_T": 61.0,
    "GEN_BKR": 1.0,
    "LINE_BKR": 1.0,
}


def _message(hour: int, seq: int | None = None, **tags: float) -> dict:
    return {
        "time": f"2026-07-01T{hour:02d}:00:00+00:00",
        "asset_id": ASSET,
        "seq": hour if seq is None else seq,
        "status": "running",
        "tags": {**NORMAL, **tags},
    }


def test_status_without_grid_tags_is_unavailable() -> None:
    watch = GridWatch()
    assert watch.update({**_message(1), "tags": {"DWATT": 42.0}}) is False
    status = watch.status()
    assert status["available"] is False and status["events"] == []
    assert status["breakers"] == {"generator": None, "line": None}


def test_events_start_and_end_with_the_readings() -> None:
    watch = GridWatch()
    watch.update(_message(1))
    assert watch.status()["events"] == []
    watch.update(_message(2, GRID_FREQ=49.6))
    watch.update(_message(3, GRID_FREQ=49.7, HV_BUS_KV=116.0))
    sag, dip = watch.status()["events"]
    assert (sag["kind"], dip["kind"]) == ("voltage_sag", "frequency_dip")
    assert dip["started_at"].startswith("2026-07-01T02") and "49.70 Hz" in dip["detail"]
    watch.update(_message(4))
    events = watch.status()["events"]
    assert [e["active"] for e in events] == [False, False]
    assert {e["id"] for e in events} == {sag["id"], dip["id"]}
    assert all(e["ended_at"].startswith("2026-07-01T04") for e in events)


def test_a_dead_bus_is_one_line_event_not_a_sag() -> None:
    watch = GridWatch()
    tags = {k: v for k, v in NORMAL.items() if k != "GRID_FREQ"}
    tags.update(HV_BUS_KV=0.0, LINE_BKR=0.0, GEN_BKR=0.0, EXPORT_MW=0.0)
    watch.update({**_message(1), "status": "grid_trip", "tags": tags})
    status = watch.status()
    assert [e["kind"] for e in status["events"]] == ["line_trip"]
    assert status["breakers"] == {"generator": "open", "line": "open"}
    assert status["frequency_hz"] is None and status["unit_status"] == "grid_trip"


def test_a_restarted_simulator_clears_old_events() -> None:
    watch = GridWatch()
    watch.update(_message(5, GRID_FREQ=50.4))
    assert watch.update(_message(5, GRID_FREQ=50.4)) is False  # a repeat
    watch.update(_message(1))
    assert watch.status()["events"] == []


def test_the_normal_wander_never_shows_as_an_event() -> None:
    watch = GridWatch()
    sim = PlantSimulator(seed=5)
    for _ in range(96):
        telemetry, _truth = sim.step()
        watch.update(telemetry.to_message())
    assert watch.status()["available"] and watch.status()["events"] == []


def test_route_snapshot_and_stream_carry_the_same_status() -> None:
    state = LiveState(ASSET)
    app = FastAPI()
    app.include_router(create_router(state, None))
    client = TestClient(app)
    assert client.get("/api/live/grid").json()["available"] is False
    with client.websocket_connect("/api/live/stream") as ws:
        assert ws.receive_json()["data"]["grid"]["available"] is False
        state.on_telemetry(encode_telemetry(_message(1, GRID_FREQ=50.3)))
        assert ws.receive_json()["type"] == "telemetry"
        pushed = ws.receive_json()
    assert pushed["type"] == "grid"
    assert pushed["data"] == client.get("/api/live/grid").json() == state.snapshot()["grid"]
    assert pushed["data"]["synthetic"] is True
    assert pushed["data"]["events"][0]["kind"] == "high_frequency"


# -- the instructor's own events --------------------------------------------------------------


def _session(scenario: str = "leave-it-alone") -> TrainingSession:
    session = TrainingSession(load_all()[scenario], "Ana")
    session.start()
    return session


def test_instructor_starts_a_grid_event_the_scenario_does_not_have() -> None:
    session = _session()
    session.step()
    entry = session.instructor(
        {"action": "grid_event", "kind": "line_trip", "duration_h": 1.0, "by": "Mo"}
    )
    assert entry["event"] == "instructor-1" and entry["kind"] == "line_trip"
    assert "line has tripped" in session.notices[-1]["text"]
    assert not session.standard and session.run.injected[0]["event"] == "instructor-1"
    message = session.step()
    assert message["status"] == "grid_trip" and message["tags"]["LINE_BKR"] == 0

    watch = GridWatch()
    watch.update(message)
    assert watch.status()["events"][0]["kind"] == "line_trip"


def test_a_rerun_with_the_added_event_sees_the_same_plant() -> None:
    """The references are rerun with the session's events, so they must reproduce it."""

    session = _session()
    session.step()
    session.instructor(
        {"action": "grid_event", "kind": "high_frequency", "offset_hz": 0.3, "duration_h": 1}
    )
    seen = [session.step()["tags"] for _ in range(4)]
    rerun = ScenarioRun(session.scenario, tuple(session.run.events))
    rerun.step()
    for tags in seen:
        again = rerun.step().telemetry.tags
        for tag in GRID_TAGS:
            assert again[tag] == pytest.approx(tags[tag], abs=1e-6)
    assert session.scenario.fingerprint(tuple(session.run.events)) != session.scenario.fingerprint()


@pytest.mark.parametrize(
    "event, match",
    [
        ({"kind": "dust_storm", "duration_h": 1}, "kind must be"),
        ({"kind": "frequency_dip", "duration_h": 1}, "offset_hz is required"),
        ({"kind": "frequency_dip", "duration_h": 1, "offset_hz": 0.4}, "below 0"),
        ({"kind": "voltage_sag", "duration_h": 1, "depth_pu": 0.9}, "at most 0.5"),
        ({"kind": "voltage_sag", "duration_h": 1, "depth_pu": 0}, "above 0"),
        ({"kind": "frequency_dip", "duration_h": 1, "offset_hz": -1.6}, "at least -1.5"),
        ({"kind": "high_frequency", "duration_h": 1, "offset_hz": 1.6}, "at most 1.5"),
        ({"kind": "line_trip", "duration_h": 0}, "must be positive"),
        ({"kind": "line_trip", "duration_h": 1, "depth_pu": 0.1}, "unknown"),
        # The scenario's own line trip starts at 24 h.
        ({"kind": "line_trip", "duration_h": 30}, "overlap 'line-trip'"),
    ],
)
def test_bad_grid_events_are_refused_and_leave_the_session_standard(event, match) -> None:
    session = _session("grid-disturbance")
    with pytest.raises(InstructorError, match=match):
        session.instructor({"action": "grid_event", **event})
    assert session.standard and len(session.run.events) == len(session.scenario.events)


def test_an_event_past_the_end_stops_with_the_session() -> None:
    scenario = load_all()["leave-it-alone"]
    scenario = replace(
        scenario, duration_h=scenario.step_minutes / 30, debrief=replace(scenario.debrief, tail_days=1)
    )
    session = TrainingSession(scenario, "Ana")
    session.start()
    session.step()
    session.instructor({"action": "grid_event", "kind": "line_trip", "duration_h": 48})
    session.step()
    assert session.state == "ended" and session.run.sim.grid.line_open
    tail = session.run.run_tail()
    assert not session.run.sim.grid.disturbed
    assert session.run.sim.status == "running" and tail.offline_h <= 4  # restart, one 4 h step


def test_two_frequency_events_cannot_run_at_once() -> None:
    session = _session()
    dip = {"action": "grid_event", "kind": "frequency_dip", "offset_hz": -1.0, "duration_h": 2}
    session.instructor(dip)
    with pytest.raises(InstructorError, match="overlap 'instructor-1'"):
        session.instructor({**dip, "kind": "high_frequency", "offset_hz": 1.0})
    session.instructor(
        {"action": "grid_event", "kind": "voltage_sag", "depth_pu": 0.1, "duration_h": 1}
    )
    assert [e.id for e in session.run.active_events][-2:] == ["instructor-1", "instructor-2"]


def test_grid_event_route_forwards_only_what_was_given() -> None:
    calls: list[dict] = []

    def controller(control: dict) -> dict:
        calls.append(control)
        return control

    app = FastAPI()
    app.include_router(create_training_router(TrainingState("TIQ-TRAIN-01"), controller))
    client = TestClient(app)
    body = {"by": " Mo ", "kind": "frequency_dip", "duration_h": 1, "offset_hz": -0.4}
    assert client.post("/api/training/grid-event", json=body).status_code == 200
    assert calls == [{**body, "by": "Mo", "action": "grid_event"}]
    for bad in ({"kind": "dust_storm"}, {"duration_h": 0}, {"duration_h": 100}, {"by": " "},
                {"offset_hz": -1.6}, {"offset_hz": 1.6}, {"depth_pu": 0}, {"depth_pu": 0.6}):
        assert client.post("/api/training/grid-event", json={**body, **bad}).status_code == 422
    assert len(calls) == 1
