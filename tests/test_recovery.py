"""The chain after something in it was restarted: database, broker, simulator, or a page left open."""

from __future__ import annotations

import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from turbineiq.api.live import NOT_CONNECTED, Bridge, LiveState, Unavailable, create_router
from turbineiq.api.stream import stream
from turbineiq.plant.bus import (
    ack_topic,
    encode_telemetry,
    is_repeat,
    starts_new_run,
    telemetry_topic,
)
from turbineiq.plant.run import run
from turbineiq.plant.simulator import FILTER_TRIP
from turbineiq.twin.advisor import FILTER, WASH, Recommendation
from turbineiq.twin.estimator import (
    HEALTH_PARAMETERS,
    NO_GAS_PATH_DATA,
    UPDATED,
    HealthEstimate,
)
from turbineiq.twin.health_service import (
    ALREADY_DONE,
    EARLIER_RUN,
    EXPIRED,
    HealthRunner,
    HealthService,
    health_topic,
)
from turbineiq.twin.ingest import Ingestor
from turbineiq.twin.recommendations import decisions_topic, recommendations_topic
from turbineiq.twin.store import Store, StoreError

ASSET = "TIQ-SIM-6B03-001"
START = datetime(2026, 7, 1, tzinfo=timezone.utc)


def _message(hour: float, seq: int, status: str = "running") -> dict:
    return {
        "time": (START + timedelta(hours=hour)).isoformat(),
        "asset_id": ASSET,
        "seq": seq,
        "status": status,
        "tags": {"DWATT": 42.0, "AMB_T": 30.0},
    }


def _json(value: dict) -> bytes:
    return json.dumps(value).encode()


# -- telling a new run from a late message ---------------------------------------------------


def test_new_run_and_repeated_samples() -> None:
    last = _message(10, 41)
    assert not starts_new_run(last, _message(10.25, 42)) and not is_repeat(last, _message(10.25, 42))
    assert is_repeat(last, last)
    assert is_repeat(last, _message(9.75, 40))  # delivered late
    assert starts_new_run(last, _message(0.25, 1))
    assert starts_new_run(last, _message(2, 8))  # its first samples were missed
    assert starts_new_run(_message(0.5, 2), _message(0.25, 1))  # stopped after two samples
    assert starts_new_run(last, _message(500, 1))  # started again with a later start time


# -- the database connection --------------------------------------------------------------------


class _Connection:
    """Enough of psycopg: statements are kept, and it can break or refuse one."""

    def __init__(self, open_rows=()) -> None:
        self.statements: list[tuple[str, object]] = []
        self.open_rows = list(open_rows)  # (id, created_at, kind, justification)
        self.closed = self.lost = False
        self.refuse: Exception | None = None
        self.refuse_next: str | None = None  # refuse one statement that starts with this
        self.rollbacks = 0
        self._result: list[tuple] = []

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None) -> None:
        if self.lost:
            self.closed = True
            raise ConnectionError("server closed the connection")
        if self.refuse is not None:
            raise self.refuse
        if self.refuse_next is not None and sql.startswith(self.refuse_next):
            self.refuse_next = None
            raise ConnectionError("the database is starting up")
        self.statements.append((sql, params))
        if sql.startswith("UPDATE recommendation SET status = 'expired'"):
            _asset, after, _after, kind, _kind, until = params
            gone = [
                r
                for r in self.open_rows
                if (after is None or r[1] > after)
                and (kind is None or (r[2] == kind and r[1] <= until))
            ]
            self.open_rows = [r for r in self.open_rows if r not in gone]
            self._result = [(r[0], r[2]) for r in gone]
        elif sql.startswith("INSERT INTO recommendation"):
            self.open_rows.append((50 + len(self.open_rows), params[0], params[2], params[4]))
            self._result = [(self.open_rows[-1][0],)]
        else:
            self._result = list(self.open_rows)

    executemany = execute

    def fetchall(self):
        return self._result

    def fetchone(self):
        return self._result[0]

    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        self.rollbacks += 1
        if self.closed:
            raise ConnectionError("the connection is closed")

    def close(self) -> None:
        self.closed = True


def test_store_reconnects_once_and_reports_what_it_cannot_do() -> None:
    first, second = _Connection(), _Connection()
    spare = [second]
    store = Store(first, lambda: spare.pop())
    first.lost = True
    store.run(lambda c: c.execute("x"))
    assert store.connection is second and second.statements == [("x", None)]

    # Refused (a row that breaks a rule): rolled back, same connection, no second try.
    second.refuse = ValueError("violates foreign key constraint")
    with pytest.raises(StoreError, match="foreign key"):
        store.run(lambda c: c.execute("y"))
    assert store.connection is second and second.rollbacks == 1

    # Still down: an error each time, and the next call tries to connect again.
    second.refuse, second.lost = None, True
    with pytest.raises(StoreError):
        store.run(lambda c: c.execute("z"))
    spare.append(_Connection())
    store.run(lambda c: c.execute("z"))


def test_ingest_carries_on_after_the_database_restarts() -> None:
    first, second = _Connection(), _Connection()
    ingestor = Ingestor(first, ASSET, reconnect=lambda: second)
    ingestor.on_telemetry(encode_telemetry(_message(1, 1)))
    first.lost = True
    ingestor.on_telemetry(encode_telemetry(_message(2, 2)))
    assert ingestor.ingested == 2 and len(second.statements) == 1

    # A command linked to a recommendation this database does not have.
    second.refuse = ValueError("violates foreign key constraint")
    ack = {"accepted": True, "command": {"command": WASH, "request_id": "rec-999"}, "time": "t"}
    ingestor.on_ack(_json(ack))
    assert ingestor.lost == 1
    second.refuse = None
    ingestor.on_telemetry(encode_telemetry(_message(3, 3)))
    assert ingestor.ingested == 3


# -- the health service ------------------------------------------------------------------------


class _Estimator:
    baseline = None

    def __init__(self) -> None:
        self.restarts, self.fail = 0, False

    def update(self, message: dict) -> HealthEstimate:
        if self.fail:
            raise RuntimeError("the model did not converge")
        status = UPDATED if message["status"] == "running" else NO_GAS_PATH_DATA
        zero = dict.fromkeys(HEALTH_PARAMETERS, 0.0)
        return HealthEstimate(datetime.fromisoformat(message["time"]), status, zero, zero)

    def restart(self) -> None:
        self.restarts += 1

    def on_maintenance(self, kind: str) -> None:
        pass


class _Advisor:
    """Wants a wash at every update, as the real one does until one is waiting for a person."""

    loss_model = config = None

    def __init__(self, *_args) -> None:
        self.pending: set[str] = set()

    def update(self, estimate, _tags) -> list[Recommendation]:
        if estimate.status != UPDATED or WASH in self.pending:
            return []
        self.pending.add(WASH)
        return [Recommendation(estimate.time, WASH, {"command": WASH}, "wash is due", {})]

    def hold(self, kind: str) -> None:
        self.pending.add(kind)

    def on_decision(self, kind: str, approved: bool) -> None:
        if not approved:
            self.pending.discard(kind)

    def on_maintenance(self, kind: str, _time) -> None:
        self.pending.discard(kind)


@pytest.fixture
def make_runner(monkeypatch):
    monkeypatch.setattr("turbineiq.twin.health_service.MaintenanceAdvisor", _Advisor)

    def make(connection):
        sent: list[tuple[str, dict]] = []
        service = HealthService(_Estimator(), ASSET, advisor=_Advisor())
        runner = HealthRunner(
            service, Store(connection), lambda topic, body: sent.append((topic, body))
        )
        return runner, sent

    return make


def _on(sent, topic) -> list[dict]:
    return [body for t, body in sent if t == topic]


def _feed(runner, message: dict) -> None:
    runner.handle(telemetry_topic(ASSET), encode_telemetry(message))


def test_health_service_survives_a_simulator_restart_and_expires_its_advice(make_runner) -> None:
    connection = _Connection()
    runner, sent = make_runner(connection)
    _feed(runner, _message(100, 400))
    _feed(runner, _message(100.25, 401))
    assert len(_on(sent, recommendations_topic(ASSET))) == 1

    _feed(runner, _message(0.25, 1))
    assert runner.service.estimator.restarts == 1
    assert _on(sent, decisions_topic(ASSET)) == [
        {"id": 50, "kind": WASH, "approved": False, "status": EXPIRED, "reason": EARLIER_RUN}
    ]
    # The new run gets its own recommendation, and only one.
    _feed(runner, _message(0.5, 2))
    assert len(_on(sent, recommendations_topic(ASSET))) == 2
    assert len(connection.open_rows) == 1 and len(_on(sent, health_topic(ASSET))) == 4

    # Its own message about the old one must not free the new one.
    runner.handle(decisions_topic(ASSET), _json(_on(sent, decisions_topic(ASSET))[0]))
    _feed(runner, _message(0.75, 3))
    assert len(connection.open_rows) == 1


@pytest.mark.parametrize("refused", ["UPDATE recommendation", "SELECT"])
def test_new_runs_own_advice_is_not_expired_when_the_database_answers_late(
    make_runner, refused
) -> None:
    connection = _Connection()
    runner, sent = make_runner(connection)
    _feed(runner, _message(100, 400))
    connection.refuse_next = refused

    _feed(runner, _message(0.25, 1))
    assert connection.refuse_next is None
    assert len(_on(sent, recommendations_topic(ASSET))) == 1  # not stored before the old one is closed
    _feed(runner, _message(0.5, 2))
    _feed(runner, _message(0.75, 3))

    assert len(_on(sent, decisions_topic(ASSET))) == 1  # only the earlier run's
    assert len(_on(sent, recommendations_topic(ASSET))) == 2
    ((_id, created, kind, _text),) = connection.open_rows
    assert (kind, created) == (WASH, datetime.fromisoformat(_message(0.5, 2)["time"]))


def _ack(runner, command: str, hours: float, request_id="op-1", accepted=True) -> None:
    ack = {
        "accepted": accepted,
        "command": {"command": command, "request_id": request_id},
        "time": _message(hours, 1)["time"],
    }
    runner.handle(ack_topic(ASSET), _json(ack))


def test_a_wash_on_a_persons_own_call_closes_the_advice_for_it(make_runner) -> None:
    connection = _Connection()
    runner, sent = make_runner(connection)
    _feed(runner, _message(100, 400))
    filter_advice = (9, START + timedelta(hours=99), FILTER, "the filter is dirty")
    connection.open_rows.append(filter_advice)

    _ack(runner, WASH, 100, accepted=False)  # refused by the plant: nothing was done
    assert len(connection.open_rows) == 2 and _on(sent, decisions_topic(ASSET)) == []

    _ack(runner, WASH, 100)
    assert connection.open_rows == [filter_advice]
    assert _on(sent, decisions_topic(ASSET)) == [
        {"id": 50, "kind": WASH, "approved": False, "status": EXPIRED, "reason": ALREADY_DONE}
    ]
    _feed(runner, _message(110, 440))  # the advisor is free to ask for the next one
    assert len(_on(sent, recommendations_topic(ASSET))) == 2


def test_advice_is_closed_later_when_the_database_is_away_during_the_wash(make_runner) -> None:
    connection = _Connection()
    runner, sent = make_runner(connection)
    _feed(runner, _message(100, 400))
    connection.refuse_next = "UPDATE recommendation"
    _ack(runner, WASH, 100)
    assert len(connection.open_rows) == 1 and _on(sent, decisions_topic(ASSET)) == []

    _feed(runner, _message(110, 440))  # raises the next one, which stays open
    assert [d["id"] for d in _on(sent, decisions_topic(ASSET))] == [50]
    ((_id, created, kind, _text),) = connection.open_rows
    assert (kind, created) == (WASH, datetime.fromisoformat(_message(110, 440)["time"]))


def test_a_filter_trip_closes_the_advice_to_change_the_filter(make_runner) -> None:
    waiting = (7, START + timedelta(hours=5), FILTER, "the filter is dirty")
    connection = _Connection([waiting])
    runner, sent = make_runner(connection)
    _feed(runner, _message(10, 40))
    assert waiting in connection.open_rows
    _feed(runner, {**_message(11, 44), "status": FILTER_TRIP})
    assert waiting not in connection.open_rows
    assert [d["id"] for d in _on(sent, decisions_topic(ASSET))] == [7]


def test_restarted_health_service_holds_what_is_already_waiting(make_runner) -> None:
    waiting = (7, START + timedelta(hours=5), WASH, "wash is due")
    old_run = (3, START + timedelta(hours=900), FILTER, "from a longer run before")
    connection = _Connection([old_run, waiting])
    runner, sent = make_runner(connection)
    _feed(runner, _message(10, 40))
    _feed(runner, _message(11, 44))
    assert _on(sent, recommendations_topic(ASSET)) == []
    assert connection.open_rows == [waiting]
    assert [d["id"] for d in _on(sent, decisions_topic(ASSET))] == [3]


def test_refused_wash_can_be_recommended_again(make_runner) -> None:
    runner, sent = make_runner(_Connection())
    _feed(runner, _message(1, 4))
    refused = {"accepted": False, "command": {"command": WASH, "request_id": "op-1"}}
    runner.handle(ack_topic(ASSET), _json(refused))  # someone's own command: advice still open
    _feed(runner, _message(2, 8))
    assert len(_on(sent, recommendations_topic(ASSET))) == 1
    refused["command"]["request_id"] = "rec-50"
    runner.handle(ack_topic(ASSET), _json(refused))
    _feed(runner, _message(3, 12))
    assert len(_on(sent, recommendations_topic(ASSET))) == 2


def test_health_service_keeps_going_without_its_database_or_after_a_failed_update(
    make_runner,
) -> None:
    connection = _Connection()
    runner, sent = make_runner(connection)
    connection.refuse = ConnectionError("the database is starting up")
    _feed(runner, _message(1, 4))
    assert len(_on(sent, health_topic(ASSET))) == 1  # the pages still get the estimate
    assert _on(sent, recommendations_topic(ASSET)) == []  # nobody could approve it yet
    connection.refuse = None
    runner.service.estimator.fail = True
    _feed(runner, _message(2, 8))
    runner.service.estimator.fail = False
    _feed(runner, _message(3, 12))
    assert len(_on(sent, recommendations_topic(ASSET))) == 1


# -- the plant simulator and the broker ----------------------------------------------------------


class _Broker:
    """A client whose broker goes away during the second message and comes back later."""

    def __init__(self) -> None:
        self.on_connect = self.on_disconnect = self.on_message = None
        self.subscribed, self.published, self.up = 0, [], False

    def is_connected(self) -> bool:
        return self.up

    def _connect(self) -> None:
        self.up = True
        self.on_connect(self)

    def loop_start(self) -> None:
        threading.Timer(0.02, self._connect).start()

    def loop_stop(self) -> None:
        pass

    def subscribe(self, _topics) -> None:
        self.subscribed += 1

    def publish(self, topic, payload, qos=0, retain=False):
        assert self.up, "nothing is simulated while the broker is away"
        self.published.append(json.loads(payload))

        def wait_for_publish(timeout=None):
            if len(self.published) == 2:
                self.up = False
                self.on_disconnect(self)
                threading.Timer(0.05, self._connect).start()
                raise RuntimeError("Message publish failed: The client is not currently connected.")

        return SimpleNamespace(wait_for_publish=wait_for_publish)


class _Simulator:
    asset_id, step_minutes = ASSET, 15.0

    def __init__(self) -> None:
        self.seq = 0

    def step(self):
        self.seq += 1
        message = _message(self.seq / 4, self.seq)
        return SimpleNamespace(to_message=lambda: message), None


def test_simulator_waits_for_a_restarted_broker_and_subscribes_again() -> None:
    broker = _Broker()
    assert run(_Simulator(), broker, steps=4, speed=0, truth_path=None) == 4
    assert [m["seq"] for m in broker.published] == [1, 2, 3, 4]
    assert broker.subscribed == 2


# -- the live API ----------------------------------------------------------------------------------


def _events(state: LiveState) -> list[tuple[str, object]]:
    seen: list[tuple[str, object]] = []
    state.observers.append(lambda kind, data: seen.append((kind, data)))
    return seen


def test_live_state_starts_clean_when_the_simulator_is_restarted() -> None:
    state = LiveState(ASSET)
    for seq in (1, 2, 3):
        state.on_telemetry(encode_telemetry(_message(seq, seq)))
    state.on_telemetry(encode_telemetry(_message(3, 3)))  # delivered twice
    assert len(state.telemetry) == 3
    state.on_health(_json({"time": "t", "mean": {}}))
    state.on_recommendation(_json({"id": 4, "kind": WASH, "justification": "x"}))

    seen = _events(state)
    state.on_telemetry(encode_telemetry(_message(1, 1)))
    assert [kind for kind, _ in seen] == ["snapshot", "telemetry"]
    assert seen[0][1]["telemetry"] == [] and seen[0][1]["health"] == []
    assert [m["seq"] for m in state.snapshot()["telemetry"]] == [1]
    # The estimator was behind: its last estimates of the old run come in now.
    state.on_health(_json({"time": _message(3, 3)["time"], "mean": {}}))
    assert state.snapshot()["health"] == []
    state.on_health(_json({"time": _message(1, 1)["time"], "mean": {}}))
    assert len(state.snapshot()["health"]) == 1

    gone = {"id": 4, "kind": WASH, "approved": False, "status": EXPIRED, "reason": EARLIER_RUN}
    state.on_decision(_json(gone))
    (rec,) = state.snapshot()["recommendations"]
    assert (rec["status"], rec["reason"]) == ("expired", EARLIER_RUN)
    assert seen[-1] == ("decision", {"id": 4, "status": "expired", "reason": EARLIER_RUN})


def test_pages_are_told_when_the_bus_goes_down() -> None:
    state = LiveState(ASSET)
    seen = _events(state)
    for up in (True, True, False):
        state.set_connected(up)
    assert seen == [("connection", {"connected": True}), ("connection", {"connected": False})]


def test_a_decision_is_not_recorded_when_it_cannot_be_sent(monkeypatch) -> None:
    psycopg = pytest.importorskip("psycopg")
    calls = []

    def refuse(*_args, **_kwargs):
        calls.append(1)
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(psycopg, "connect", refuse)
    bridge = Bridge(LiveState(ASSET), "localhost", 1883)
    bridge.client = object()
    with pytest.raises(ValueError, match=NOT_CONNECTED):
        bridge.decide(1, True, "Ana")
    assert calls == []  # the database was not touched
    bridge.state.set_connected(True)
    with pytest.raises(Unavailable, match="nothing was decided"):
        bridge.decide(1, True, "Ana")

    app = FastAPI()
    app.include_router(create_router(bridge.state, bridge.decide))
    answer = TestClient(app).post(
        "/api/live/recommendations/1/approve", json={"decided_by": "Ana"}
    )
    assert answer.status_code == 503 and "database" in answer.json()["detail"]


class _Socket:
    """A WebSocket whose page leaves, or whose server shuts down, when ``leave`` is set."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.leave = asyncio.Event()

    async def accept(self) -> None:
        pass

    async def receive(self) -> dict:
        await self.leave.wait()
        return {"type": "websocket.disconnect", "code": 1012}

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)


def test_stream_ends_with_the_page_even_when_nothing_happens() -> None:
    async def scenario() -> tuple[_Socket, LiveState]:
        state, socket = LiveState(ASSET), _Socket()
        state.on_telemetry(encode_telemetry(_message(1, 1)))
        task = asyncio.create_task(stream(socket, state, state.snapshot, ("telemetry",)))
        await asyncio.sleep(0.01)
        state.publish("telemetry", state.telemetry[0])  # already in the snapshot
        state.on_telemetry(encode_telemetry(_message(2, 2)))
        await asyncio.sleep(0.01)
        socket.leave.set()
        await asyncio.wait_for(task, timeout=1.0)
        return socket, state

    socket, state = asyncio.run(scenario())
    assert [m["type"] for m in socket.sent] == ["snapshot", "telemetry"]
    assert socket.sent[1]["data"]["seq"] == 2
    assert state._listeners == []
