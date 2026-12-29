"""Phase 9b: the work order board, driven by the real plant simulator over a stand-in for the bus."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from turbineiq.api.live import LiveState, create_router
from turbineiq.api.work_orders import attach_board, create_work_order_router
from turbineiq.plant.bus import encode_telemetry
from turbineiq.plant.field_service import Crew, Shift
from turbineiq.plant.simulator import PlantSimulator
from turbineiq.plant.work_orders import BoardError, WorkOrderBoard

UTC = timezone.utc
MONDAY = datetime(2026, 1, 5, tzinfo=UTC)
DAY = (Crew("Crew A", Shift(7.0, 12.0)),)
DAY_NIGHT = (Crew("Crew A", Shift(7.0, 12.0)), Crew("Crew B", Shift(19.0, 12.0)))


def _json(value: dict) -> bytes:
    return json.dumps(value).encode()


class Plant:
    """The simulator, the live state and the board, wired as in the API but in one thread."""

    def __init__(self, crews=DAY, path=None, start=MONDAY, step=60.0) -> None:
        self.sim = PlantSimulator(start=start, step_minutes=step, seed=3)
        self.state = LiveState(self.sim.asset_id)
        self.state.connected = True
        self.decisions: list[tuple[int, bool, str]] = []
        self.commands: list[dict] = []
        self.inbox: list[dict] = []
        self.answering = True
        self.board = attach_board(self.state, self.approve, self.operate, path, lambda job: job())
        self.board.roster.crews = crews

    def approve(self, rec_id: int, approved: bool, by: str) -> dict:
        rec = self.state.recommendations[rec_id]
        self.decisions.append((rec_id, approved, by))
        if approved:
            self.inbox.append({"command": rec["kind"], "request_id": f"rec-{rec_id}"})
        self.state.on_decision(_json({"id": rec_id, "kind": rec["kind"], "approved": approved}))
        return rec

    def operate(self, command: str, mw, by: str) -> dict:
        message = {"command": command, "request_id": f"op-{len(self.commands)}"}
        self.inbox.append(message)
        self.commands.append({**message, "by": by})
        return message

    def recommend(self, rec_id: int = 1, kind: str = "offline_wash", text: str = "Due.") -> dict:
        self.state.on_recommendation(_json({"id": rec_id, "kind": kind, "justification": text}))
        return self.order()

    def order(self, index: int = 0) -> dict:
        return self.board.orders_view()[index]

    def step(self, hours: int = 1) -> None:
        for _ in range(hours):
            while self.inbox and self.answering:
                result = self.sim.handle_command(self.inbox.pop(0))
                ack = {"command": result.command, "accepted": result.accepted, "reason": result.reason}
                self.state.on_ack(_json({**ack, "time": self.sim.time.isoformat()}))
            telemetry, _truth = self.sim.step()
            self.state.on_telemetry(encode_telemetry(telemetry.to_message()))


def test_a_recommendation_becomes_a_draft_and_runs_through_every_state() -> None:
    plant = Plant()
    plant.step(2)  # Monday 02:00
    draft = plant.recommend(text="Recoverable loss has reached the wash cost.")
    assert (draft["id"], draft["state"], draft["recommendation_id"]) == ("WO-0001", "draft", 1)
    assert draft["justification"].startswith("Recoverable") and draft["synthetic"] is True

    planned = plant.board.plan("WO-0001", "Mo")
    assert planned["state"] == "planned" and planned["crew"] is None
    assert planned["planned_start"] == "2026-01-05T07:00:00+00:00"
    assert planned["planned_end"] == "2026-01-05T15:00:00+00:00"
    assert plant.board.assign("WO-0001", "Mo", "Crew A")["state"] == "assigned"
    approved = plant.board.approve("WO-0001", "Ana")
    assert approved["approved"] and approved["decided_by"] == "Ana"
    assert plant.decisions == [] and plant.sim.status == "running"  # nothing sent before the slot

    plant.step(5)  # 07:00: the board sends it
    assert plant.decisions == [(1, True, "Ana")] and plant.order()["request_id"] == "rec-1"
    plant.step(1)
    order = plant.order()
    assert order["state"] == "in_progress" and order["started_at"] == "2026-01-05T07:00:00+00:00"
    assert plant.board.crews_view()[0]["state"] == "working"
    assert plant.sim.status == "offline_wash"
    plant.step(8)
    order = plant.order()
    assert order["state"] == "done" and order["finished_at"] == "2026-01-05T16:00:00+00:00"

    # The board's log agrees with the simulator's own.
    (entry,), (truth,) = plant.board.log.entries, plant.sim.maintenance_log.entries
    assert (entry.started_at, entry.finished_at) == (truth.started_at, truth.finished_at)
    assert (entry.before, entry.after) == (truth.before, truth.after)
    assert entry.crew == "Crew A" and entry.work_order == "WO-0001"
    assert [h["by"] for h in order["history"][:5]] == [None, "Mo", "Mo", "Ana", None]


def test_approve_alone_fills_the_next_free_slot_and_sends_at_once_when_a_crew_is_free() -> None:
    plant = Plant(crews=DAY_NIGHT)
    plant.step(9)
    plant.board.create("filter_change", "Mo")
    order = plant.board.approve("WO-0001", "Mo")
    assert order["crew"] == "Crew A" and order["planned_start"] == "2026-01-05T09:00:00+00:00"
    assert plant.commands == [{"command": "filter_change", "request_id": "op-0", "by": "Mo"}]
    plant.step()
    assert plant.order()["state"] == "in_progress"


def test_slots_respect_shifts_and_other_jobs() -> None:
    plant = Plant(crews=DAY_NIGHT)
    with pytest.raises(BoardError, match="no telemetry"):
        plant.board.create("offline_wash", "Mo")
        plant.board.plan("WO-0001", "Mo")
    plant.step(1)
    board = plant.board
    with pytest.raises(BoardError, match="Crew A is not free .*next free: 2026-01-06 07:00"):
        board.plan("WO-0001", "Mo", MONDAY + timedelta(hours=12), "Crew A")
    with pytest.raises(BoardError, match="in the past"):
        board.plan("WO-0001", "Mo", MONDAY)
    with pytest.raises(BoardError, match="days ahead"):
        board.plan("WO-0001", "Mo", MONDAY + timedelta(days=40))
    with pytest.raises(BoardError, match="no crew 'Crew Z'"):
        board.plan("WO-0001", "Mo", None, "Crew Z")
    assert board.plan("WO-0001", "Mo", MONDAY + timedelta(hours=7), "Crew A")["state"] == "assigned"

    # One unit: another crew cannot take it down at the same time either.
    board.create("filter_change", "Mo")
    with pytest.raises(BoardError, match="booked for WO-0001"):
        board.plan("WO-0002", "Mo", MONDAY + timedelta(hours=14))
    assert board.plan("WO-0002", "Mo")["planned_start"] == "2026-01-05T15:00:00+00:00"
    # A new slot needs a new approval.
    board.approve("WO-0001", "Mo")
    assert board.plan("WO-0001", "Mo", MONDAY + timedelta(days=1, hours=8))["approved"] is False


def test_absent_crews_are_not_offered() -> None:
    board = WorkOrderBoard(crews=(Crew("Crew A", Shift(7.0, 12.0), absence_probability=1.0),))
    board.on_telemetry({"time": (MONDAY + timedelta(hours=8)).isoformat(), "status": "running", "tags": {}})
    assert board.crews_view()[0]["state"] == "absent" and board.crews_view()[0]["next_start"] is None
    board.create("offline_wash", "Mo")
    with pytest.raises(BoardError, match="no free slot"):
        board.approve("WO-0001", "Mo")
    assert {s["status"] for s in board.calendar(7)} == {"absent", "off"}


def test_a_wash_that_ends_in_a_line_outage_frees_the_crew_at_once() -> None:
    plant = Plant()
    plant.step(7)
    plant.sim.grid.line_open = True
    plant.board.create("offline_wash", "Mo")
    plant.board.approve("WO-0001", "Mo")  # starts at 07:00
    plant.step(9)
    order = plant.order()
    assert plant.sim.status == "grid_trip"
    assert (order["state"], order["finished_at"]) == ("done", "2026-01-05T16:00:00+00:00")
    assert plant.board.crews_view()[0]["state"] == "available"
    assert plant.board.log.entries[0].finished_at is None  # not back on line yet
    plant.sim.grid.line_open = False
    plant.step(4)
    (entry,), (truth,) = plant.board.log.entries, plant.sim.maintenance_log.entries
    assert entry.finished_at == truth.finished_at and entry.after == truth.after


def test_the_calendar_keeps_last_nights_shift_until_it_ends() -> None:
    board = WorkOrderBoard(crews=DAY_NIGHT)
    for hours, first in ((26, "2026-01-05"), (32, "2026-01-06")):  # Tuesday 02:00, then 08:00
        time = (MONDAY + timedelta(hours=hours)).isoformat()
        board.on_telemetry({"time": time, "status": "running", "tags": {}})
        assert board.calendar()[0]["date"] == first and len(board.calendar()) == 28


def test_a_refused_job_can_be_approved_again_and_goes_as_a_unit_command() -> None:
    plant = Plant()
    plant.step(8)
    plant.recommend(4)
    plant.sim.status = "filter_change"  # someone else has the unit down
    plant.sim.offline_until = plant.sim.time + timedelta(minutes=30)
    plant.board.approve("WO-0001", "Mo")
    plant.step()
    order = plant.order()
    assert order["state"] == "assigned" and order["approved"] is False
    assert "already offline" in order["reason"]
    plant.board.approve("WO-0001", "Mo")
    assert plant.decisions == [(4, True, "Mo")] and plant.commands[0]["command"] == "offline_wash"
    plant.step()
    assert plant.order()["state"] == "in_progress" and plant.order()["reason"] is None


def test_a_missed_slot_and_a_silent_plant_need_a_person_again() -> None:
    plant = Plant()
    plant.step(1)
    plant.board.create("offline_wash", "Mo")
    plant.board.plan("WO-0001", "Mo", None, "Crew A")  # 07:00, never approved
    plant.step(8)
    order = plant.order()
    assert (order["state"], order["planned_start"], order["crew"]) == ("draft", None, None)
    assert "passed before the job was approved" in order["reason"]

    plant.answering = False
    plant.board.approve("WO-0001", "Mo")
    with pytest.raises(BoardError, match="has been sent"):
        plant.board.cancel("WO-0001", "Mo")
    plant.step(2)
    assert "did not answer" in plant.order()["reason"] and not plant.order()["approved"]


def test_not_connected_is_reported_and_nothing_is_sent() -> None:
    plant = Plant()
    plant.step(8)
    plant.recommend()
    plant.state.connected = False
    order = plant.board.approve("WO-0001", "Mo")
    assert not order["approved"] and "not connected" in order["reason"]
    assert plant.decisions == [] and plant.commands == []


def test_cancel_and_reject_follow_each_other() -> None:
    plant = Plant()
    plant.step(1)
    plant.recommend(1)
    plant.board.cancel("WO-0001", "Mo", "Not this week")
    assert plant.decisions == [(1, False, "Mo")]
    assert plant.order()["state"] == "cancelled" and plant.order()["reason"] == "Not this week"
    plant.recommend(1)  # the same one again, as after an API restart
    assert len(plant.board.orders) == 1

    plant.recommend(2)
    plant.approve(2, False, "Mo")  # rejected on the live page
    assert plant.order()["state"] == "cancelled" and "rejected" in plant.order()["reason"]
    with pytest.raises(BoardError, match="is cancelled"):
        plant.board.approve("WO-0002", "Mo")


def test_advice_that_expires_closes_its_job() -> None:
    plant = Plant()
    plant.step(1)
    plant.recommend(1)

    plant.state.on_decision(
        _json(
            {"id": 1, "kind": "offline_wash", "approved": False, "status": "expired"}
            | {"reason": "From an earlier run."}
        )
    )

    assert plant.order()["state"] == "cancelled" and plant.order()["reason"] == "From an earlier run."


def test_direct_commands_are_logged_and_close_the_open_job() -> None:
    plant = Plant()
    plant.step(1)
    plant.board.create("offline_wash", "Mo")
    plant.operate("offline_wash", None, "Ana")  # from the live page, at 01:00
    plant.step(10)
    assert plant.order()["state"] == "cancelled" and "op-0" in plant.order()["reason"]
    (entry,) = plant.board.log.entries
    assert (entry.crew, entry.work_order) == ("not assigned", "op-0") and entry.after

    # Approving the recommendation on the live page starts its own job.
    plant.recommend(9)
    plant.approve(9, True, "Ana")
    plant.step()
    assert plant.order()["state"] == "in_progress" and plant.order()["request_id"] == "rec-9"


def test_a_filter_trip_is_logged_as_a_call_out() -> None:
    plant = Plant()
    plant.step(1)
    plant.board.create("filter_change", "Mo")
    plant.sim.degradation = type(plant.sim.degradation)(filter_dp_mbar=99.0)
    plant.step(14)
    assert "call-out" in plant.order()["reason"]
    (entry,), (truth,) = plant.board.log.entries, plant.sim.maintenance_log.entries
    assert (entry.cause, entry.crew) == ("trip", "call-out")
    assert (entry.started_at, entry.finished_at) == (truth.started_at, truth.finished_at)


def test_the_board_survives_an_api_restart_but_not_a_new_run(tmp_path) -> None:
    path = tmp_path / "board.json"
    plant = Plant(path=path)
    plant.step(1)
    plant.recommend(1)
    plant.board.approve("WO-0001", "Mo")  # for 07:00
    before = plant.board.view()

    again = WorkOrderBoard(crews=DAY, path=path)
    assert again.view() == before
    sent = []
    again.dispatch = lambda order: sent.append(order.id) or "rec-1"
    again.on_telemetry({"time": (MONDAY + timedelta(hours=7)).isoformat(), "status": "running", "tags": {}})
    assert sent == ["WO-0001"]

    again.on_telemetry({"time": (MONDAY - timedelta(days=4)).isoformat(), "status": "running", "tags": {}})
    assert again.orders_view()[0]["state"] == "cancelled"
    assert "restarted" in again.orders_view()[0]["reason"]

    path.write_text("{", encoding="utf-8")
    assert WorkOrderBoard(crews=DAY, path=path).orders == []
    assert path.with_suffix(".unreadable").exists()


def test_a_run_that_starts_at_a_later_date_closes_the_last_runs_jobs() -> None:
    plant = Plant()
    plant.step(2)
    plant.board.create("offline_wash", "Mo")

    plant.sim = PlantSimulator(start=MONDAY + timedelta(days=30), step_minutes=60.0, seed=3)
    plant.step(1)

    assert plant.order()["state"] == "cancelled" and "restarted" in plant.order()["reason"]
    assert plant.board.now == MONDAY + timedelta(days=30, hours=1)


def test_a_slow_send_does_not_stall_telemetry_or_lose_the_answer() -> None:
    plant = Plant()
    entered, release, threads = threading.Event(), threading.Event(), []

    def slow(command: str, mw, by: str) -> dict:
        entered.set()
        assert release.wait(10)
        return {"request_id": "op-slow"}

    def background(job) -> None:
        threads.append(threading.Thread(target=job, daemon=True))
        threads[-1].start()

    board = attach_board(plant.state, plant.approve, slow, background=background)
    board.roster.crews = DAY
    plant.step(1)
    board.create("offline_wash", "Mo")
    board.approve("WO-0001", "Mo")  # for 07:00
    plant.step(6)
    assert entered.wait(10)
    plant.step(3)  # telemetry goes on, longer than the time allowed for an answer
    order = board.orders_view()[0]
    assert board.now == MONDAY + timedelta(hours=10) and order["approved"] and order["reason"] is None
    with pytest.raises(BoardError, match="has been sent"):
        board.approve("WO-0001", "Mo")

    # The answer comes before the call returns the command's id.
    command = {"command": "offline_wash", "request_id": "op-slow"}
    board.on_ack({"command": command, "accepted": True, "time": board.now.isoformat()})
    assert board.orders_view()[0]["state"] == "assigned"
    release.set()
    threads[0].join(10)
    order = board.orders_view()[0]
    assert (order["state"], order["request_id"]) == ("in_progress", "op-slow")
    assert len(threads) == 1 and board.log.entries[0].work_order == "WO-0001"


def test_a_slow_cancel_does_not_hold_the_board() -> None:
    plant = Plant()
    plant.step(1)
    plant.recommend(1)
    seen = []

    def reject(_rec_id: int, _by: str) -> None:
        # Another thread can use the board while the decision is being recorded.
        other = threading.Thread(target=lambda: seen.append(plant.board.view()), daemon=True)
        other.start()
        other.join(5)
        with pytest.raises(BoardError, match="being sent or cancelled"):
            plant.board.approve("WO-0001", "Ana")
        plant.board.on_recommendation({"id": 2, "kind": "offline_wash", "justification": "New."})

    plant.board.reject = reject
    assert plant.board.cancel("WO-0001", "Mo", "Not now")["reason"] == "Not now"
    assert len(seen) == 1
    # The recommendation that came in meanwhile gets a job of its own.
    assert (plant.order()["id"], plant.order()["recommendation_id"]) == ("WO-0002", 2)


def test_a_late_approval_has_to_fit_the_slot_and_the_shift() -> None:
    plant = Plant()
    plant.step(8)
    board = plant.board
    board.create("offline_wash", "Mo")
    board.plan("WO-0001", "Mo", MONDAY + timedelta(hours=11), "Crew A")  # ends with the shift
    plant.step(4)  # 12:00, an hour late: the crew would have to stay until 20:00
    with pytest.raises(BoardError, match="Crew A is not free"):
        board.approve("WO-0001", "Mo")
    board.orders[0].planned_start = MONDAY + timedelta(hours=9)
    with pytest.raises(BoardError, match="has passed; plan a new one"):
        board.approve("WO-0001", "Mo")
    assert plant.commands == [] and not plant.order()["approved"]


def test_a_failing_observer_does_not_stop_the_stream(caplog) -> None:
    plant = Plant()
    plant.state.observers.insert(0, lambda _kind, _data: 1 / 0)
    client = _client(plant)
    with client.websocket_connect("/api/live/stream") as ws:
        ws.receive_json()
        plant.step(1)
        assert ws.receive_json()["type"] in ("telemetry", "crews")
    assert plant.board.now is not None and "observer failed" in caplog.text
    plant.board.on_telemetry({"time": (MONDAY + timedelta(hours=5)).isoformat()})  # no status
    assert plant.board.now == MONDAY + timedelta(hours=1)


# -- routes -------------------------------------------------------------------------------------


def _client(plant: Plant | None) -> TestClient:
    app = FastAPI()
    if plant is not None:
        app.include_router(create_router(plant.state, plant.approve, plant.operate))
    app.include_router(create_work_order_router(plant.board if plant else None))
    return TestClient(app)


def test_routes_need_a_name_and_report_refusals() -> None:
    plant = Plant()
    plant.step(1)
    client = _client(plant)
    root, by = "/api/live/work-orders", {"decided_by": "Mo"}
    assert client.post(root, json={**by, "kind": "offline_wash"}).json()["id"] == "WO-0001"
    assert client.post(root, json={**by, "kind": "offline_wash"}).status_code == 409
    for bad in ({"kind": "base_load"}, {"kind": "filter_change", "decided_by": " "}):
        assert client.post(root, json={**by, **bad}).status_code == 422
    assert client.post(f"{root}/WO-0099/approve", json=by).status_code == 404
    naive = client.post(f"{root}/WO-0001/plan", json={**by, "start": "2026-01-05T08:00:00"})
    assert naive.status_code == 422
    plan = client.post(f"{root}/WO-0001/plan", json={**by, "start": "2026-01-05T08:00:00Z"})
    assert plan.json()["state"] == "planned"
    late = client.post(f"{root}/WO-0001/plan", json={**by, "start": "2026-01-05T20:00:00Z"})
    assert late.status_code == 409 and "next free" in late.json()["detail"]
    assert client.post(f"{root}/WO-0001/assign", json={**by, "crew": "Crew A"}).json()["crew"] == "Crew A"
    view = client.get(root).json()
    assert view["synthetic"] and len(view["calendar"]) == 14 and view["log"] == []
    assert client.post(f"{root}/WO-0001/cancel", json=by).json()["state"] == "cancelled"
    assert plant.commands == []

    off = _client(None)
    assert off.get(root).status_code == 503
    assert off.post(f"{root}/WO-0001/approve", json=by).status_code == 503


def test_snapshot_and_stream_carry_orders_and_crews() -> None:
    plant = Plant()
    plant.step(1)
    client = _client(plant)
    with client.websocket_connect("/api/live/stream") as ws:
        first = ws.receive_json()["data"]
        assert first["work_orders"] == [] and first["crews"][0]["name"] == "Crew A"
        plant.recommend(3)
        seen = {m["type"]: m["data"] for m in (ws.receive_json(), ws.receive_json())}
    assert seen["work_order"] == client.get("/api/live/state").json()["work_orders"][0]
    assert seen["work_order"]["recommendation_id"] == 3


def test_a_database_failure_is_a_refusal_not_a_crash() -> None:
    plant = Plant()

    def broken(*_args):
        raise ConnectionError("database is down")

    board = attach_board(plant.state, broken, plant.operate)
    board.roster.crews = DAY
    plant.step(8)
    plant.recommend(1)
    with pytest.raises(BoardError, match="could not be recorded"):
        board.cancel("WO-0001", "Mo")
    order = board.approve("WO-0001", "Mo")
    assert not order["approved"] and "ConnectionError" in order["reason"]
