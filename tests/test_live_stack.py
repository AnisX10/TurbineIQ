"""The live twin as it is run: separate processes on a real MQTT broker and TimescaleDB.

    docker compose up -d --wait mosquitto timescaledb
    TURBINEIQ_INTEGRATION=1 pytest tests/test_live_stack.py

The other tests use stand-ins for the broker and the database. This one starts the simulator,
ingest, the health service and the API, and works through the API as a page does, on an asset id
of its own. One recommendation is put in by hand: the advisor needs weeks of simulated fouling.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from turbineiq.twin.advisor import FILTER, WASH, Recommendation
from turbineiq.twin.health_service import ALREADY_DONE
from turbineiq.twin.recommendations import insert, recommendations_topic

pytestmark = pytest.mark.skipif(
    os.environ.get("TURBINEIQ_INTEGRATION") != "1",
    reason="set TURBINEIQ_INTEGRATION=1 with the compose stack running",
)

MQTT_PORT = int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))
API_PORT = 8121
BY = {"decided_by": "Stack Test"}


class Stack:
    def __init__(self, folder: Path, connection) -> None:
        self.folder, self.connection = folder, connection
        self.asset = f"TIQ-STACK-{uuid.uuid4().hex[:8]}"
        self.processes: dict[str, subprocess.Popen] = {}
        self.sql("INSERT INTO asset (asset_id, model) VALUES (%s, 'stack test')", self.asset)

    def start(self, name: str, module: str, *args: str) -> None:
        env = {
            **os.environ,
            "PYTHONPATH": str(Path(__file__).parents[1] / "src"),
            "PYTHONUNBUFFERED": "1",  # the logs are read while the processes run
            "TURBINEIQ_LIVE": "1",
            "TURBINEIQ_ASSET_ID": self.asset,
            "TURBINEIQ_WORK_ORDER_DIR": str(self.folder / "orders"),
        }
        with (self.folder / f"{name}.log").open("a") as log:
            self.processes[name] = subprocess.Popen(
                [sys.executable, "-m", module, *args],
                cwd=self.folder,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )

    def stop(self, name: str) -> None:
        process = self.processes.pop(name)
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()

    def start_api(self) -> None:
        port = str(API_PORT)
        self.start("api", "uvicorn", "turbineiq.api.main:app", "--port", port)
        self.wait_for(lambda: self.get("state")["connected"], "the API to reach the broker")

    def start_plant(self) -> None:
        # An hour of simulated time a second. An early start leaves the first morning slot ahead.
        args = ["--asset", self.asset, "--steps", "100000", "--speed", "3600"]
        args += ["--start", "2031-01-06T06:00:00+00:00"]
        self.start("plant", "turbineiq.plant.run", *args, "--truth-dir", str(self.folder))

    # -- the API and the database ------------------------------------------------------------

    def call(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        request = urllib.request.Request(
            f"http://127.0.0.1:{API_PORT}/api/live/{path}",
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as answer:
                return answer.status, json.load(answer)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def get(self, path: str) -> dict:
        return self.call(path)[1]

    def post(self, path: str, **body) -> dict:
        status, answer = self.call(path, {**BY, **body})
        assert status == 200, answer
        return answer

    def sql(self, statement: str, *params) -> list[tuple]:
        with self.connection.cursor() as cursor:
            cursor.execute(statement, params)
            rows = cursor.fetchall() if cursor.description else []
        self.connection.commit()
        return rows

    def wait_for(self, check, what: str, seconds: float = 120):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            for name, process in self.processes.items():
                assert process.poll() is None, f"{name} stopped: {self.log(name)}"
            try:
                if found := check():
                    return found
            except (urllib.error.URLError, ConnectionError):
                pass  # the API is still starting
            time.sleep(0.2)
        raise AssertionError(f"waited {seconds} s for {what}; health log: {self.log('health')}")

    def log(self, name: str) -> str:
        path = self.folder / f"{name}.log"
        return path.read_text()[-1500:] if path.exists() else "none"

    # -- what the test looks at --------------------------------------------------------------

    def order(self, order_id: str, state: str) -> dict:
        def check():
            orders = self.get("work-orders")["orders"]
            order = next(o for o in orders if o["id"] == order_id)
            return order if order["state"] == state else None

        return self.wait_for(check, f"{order_id} to be {state}")

    def unit_is(self, status: str) -> None:
        self.wait_for(
            lambda: self.get("state")["telemetry"][-1]["status"] == status, f"status {status}"
        )

    def recommend(self, kind: str) -> tuple[int, str]:
        """Store and publish a recommendation as the health service does. Returns its id and
        that of the job it became."""

        from turbineiq.plant.run import connect

        now = datetime.fromisoformat(self.get("work-orders")["now"])
        rec = Recommendation(now, kind, {"command": kind}, f"Stack test {uuid.uuid4().hex}", {})
        rec_id = insert(self.connection, self.asset, rec)
        body = {"id": rec_id, "kind": kind, "justification": rec.justification}
        client = connect("127.0.0.1", MQTT_PORT, f"tiq-test-{rec_id}")
        client.publish(recommendations_topic(self.asset), json.dumps(body), qos=1)
        order = self.wait_for(
            lambda: next(
                (
                    o
                    for o in self.get("work-orders")["orders"]
                    if o["recommendation_id"] == rec_id
                ),
                None,
            ),
            "a draft from the recommendation",
        )
        client.disconnect()
        return rec_id, order["id"]

    def recommendation(self, rec_id: int) -> tuple:
        return self.sql("SELECT status, decided_by FROM recommendation WHERE id = %s", rec_id)[0]


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    import psycopg

    from turbineiq.twin.ingest import database_dsn

    with psycopg.connect(database_dsn()) as connection:
        stack = Stack(tmp_path_factory.mktemp("stack"), connection)
        try:
            stack.start("ingest", "turbineiq.twin.ingest", "--asset", stack.asset)
            # It never finishes this baseline, which keeps each sample cheap.
            health = ["--asset", stack.asset, "--baseline-samples", "1000000"]
            stack.start("health", "turbineiq.twin.health_service", *health)
            stack.start_api()
            stack.wait_for(lambda: "learning a baseline" in stack.log("health"), "health service")
            time.sleep(1)
            stack.start_plant()
            stack.wait_for(lambda: stack.get("work-orders")["now"], "the first sample")
            yield stack
        finally:
            for name in list(stack.processes):
                stack.stop(name)


def test_a_recommendation_becomes_a_finished_and_logged_job(stack) -> None:
    rec_id, order_id = stack.recommend(WASH)
    stack.post(f"work-orders/{order_id}/plan")
    stack.post(f"work-orders/{order_id}/approve")
    stack.order(order_id, "in_progress")
    order = stack.order(order_id, "done")

    times = {k: datetime.fromisoformat(order[f"{k}_at"]) for k in ("started", "finished")}
    late = times["started"] - datetime.fromisoformat(order["planned_start"])
    assert timedelta(0) <= late <= timedelta(minutes=30)
    assert times["finished"] - times["started"] >= timedelta(hours=8)
    assert stack.recommendation(rec_id) == ("approved", "Stack Test")
    commands = stack.sql(
        "SELECT recommendation_id, command->>'command', command->>'request_id' "
        "FROM command_log WHERE asset_id = %s",
        stack.asset,
    )
    assert commands == [(rec_id, WASH, f"rec-{rec_id}")]
    entry = stack.get("work-orders")["log"][0]
    assert entry["work_order"] == order_id and entry["before"] and entry["after"]


def test_an_approved_job_survives_a_restart_of_the_api(stack) -> None:
    order_id = stack.post("work-orders", kind=FILTER)["id"]
    # A day ahead: the API's restart takes hours of simulated time.
    now = datetime.fromisoformat(stack.get("work-orders")["now"])
    slot = (now + timedelta(days=1)).replace(hour=10, minute=0)
    stack.post(f"work-orders/{order_id}/plan", start=slot.isoformat())
    stack.post(f"work-orders/{order_id}/approve")

    stack.stop("api")
    stack.start_api()
    order = stack.order(order_id, "done")
    assert datetime.fromisoformat(order["started_at"]) - slot <= timedelta(minutes=30)
    assert order["request_id"].startswith("op-")


def test_cancelling_a_job_rejects_its_recommendation(stack) -> None:
    rec_id, order_id = stack.recommend(WASH)
    stack.post(f"work-orders/{order_id}/cancel", reason="Not now")
    assert stack.recommendation(rec_id) == ("rejected", "Stack Test")


def test_work_on_a_persons_own_call_closes_the_advice_and_its_job(stack) -> None:
    stack.unit_is("running")
    rec_id, order_id = stack.recommend(WASH)
    stack.post("unit/offline-wash")
    assert "direct command" in stack.order(order_id, "cancelled")["reason"]
    stack.wait_for(lambda: stack.recommendation(rec_id)[0] == "expired", "the advice to close")

    def on_the_page():
        recommendations = stack.get("state")["recommendations"]
        return next(r for r in recommendations if r["id"] == rec_id).get("reason")

    assert stack.wait_for(on_the_page, "the page to hear of it") == ALREADY_DONE
    status, _ = stack.call(f"recommendations/{rec_id}/approve", BY)
    assert status == 409  # no second wash

    # One job at a time: the plant refuses the filter change until the wash is over.
    stack.post("unit/filter-change")
    stack.wait_for(lambda: not stack.get("state")["acks"][-1]["accepted"], "the plant to refuse")
    stack.unit_is("running")
    stack.post("unit/filter-change")
    stack.unit_is("filter_change")
    stack.unit_is("running")
    log = stack.get("work-orders")["log"][:2]
    assert [entry["kind"] for entry in log] == [FILTER, WASH]
    assert all(entry["finished_at"] for entry in log)


def test_a_restarted_plant_closes_the_open_job_and_its_advice(stack) -> None:
    rec_id, order_id = stack.recommend(WASH)
    stack.stop("plant")
    stack.start_plant()
    assert "restarted" in stack.order(order_id, "cancelled")["reason"]
    stack.wait_for(lambda: stack.recommendation(rec_id)[0] == "expired", "the advice to close")
