"""Run the health estimator on live bus telemetry.

    python -m turbineiq.twin.health_service

Subscribes to telemetry and command acks, updates the UKF on every running
sample, writes estimates to ``health_estimate`` and publishes them on
``turbineiq/<asset>/health`` for the UI. On first start it learns a baseline
from the first 48 running samples and saves it under
``data/generated/baseline/``; ``--rebaseline`` starts over (after an
overhaul, for example).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from turbineiq.plant.bus import (
    TOPIC_ROOT,
    ContractError,
    ack_topic,
    decode_telemetry,
    is_repeat,
    starts_new_run,
    telemetry_topic,
)
from turbineiq.plant.simulator import ASSET_ID, FILTER_TRIP

from .advisor import FILTER, WASH, Economics, LossModel, MaintenanceAdvisor, Recommendation
from .baseline import BaselineModel
from .estimator import UPDATED, EstimatorConfig, HealthEstimate, HealthEstimator
from .ingest import CONNECT_TIMEOUT_S, database_dsn
from .recommendations import (
    decisions_topic,
    expire_open,
    insert,
    list_open,
    recommendation_id,
    recommendations_topic,
)
from .store import Store, StoreError

_log = logging.getLogger(__name__)
EXPIRED = "expired"
EARLIER_RUN = "The recommendation was from an earlier run of the simulator."
ALREADY_DONE = "The work was done without this recommendation."


def health_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/health"


class HealthService:
    """Glue between the bus and the estimator; no I/O of its own (``HealthRunner`` does it)."""

    def __init__(
        self,
        estimator: HealthEstimator,
        asset_id: str = ASSET_ID,
        baseline_path: Path | None = None,
        advisor: MaintenanceAdvisor | None = None,
    ) -> None:
        self.estimator = estimator
        self.advisor = advisor
        self.recommendations: list[Recommendation] = []
        self.asset_id = asset_id
        self.baseline_path = baseline_path
        self.latest: HealthEstimate | None = None
        self.runs = 0  # simulator runs seen: 1 from the first sample, more after a restart
        # Washes and filter changes the plant has done, (kind, simulated time), until the runner
        # has closed the advice they make out of date.
        self.done: list[tuple[str, datetime]] = []
        self._last: dict | None = None  # the last telemetry message
        self._lock = threading.Lock()

    def start(self, baseline_samples: int = 48, rebaseline: bool = False) -> str:
        """Load a saved baseline, or start learning one. Returns what it did."""

        path = self.baseline_path
        if path is not None and path.exists() and not rebaseline:
            self.estimator.baseline = BaselineModel.load(path)
            return f"loaded {self.estimator.baseline.label}"
        self.estimator.begin_baseline(baseline_samples)
        return f"learning a baseline from the next {baseline_samples} running samples"

    def _new_run(self) -> None:
        """The simulator was started again: a different unit history, on the same baseline."""

        self.runs += 1
        self.done.clear()  # the advice of an earlier run is closed as a whole
        if self.runs == 1:
            return
        _log.info("the plant simulator was restarted; starting the estimate again")
        self.estimator.restart()
        if self.advisor is not None:
            self.advisor = MaintenanceAdvisor(self.advisor.loss_model, self.advisor.config)

    def on_telemetry(self, payload: bytes) -> HealthEstimate | None:
        try:
            message = decode_telemetry(payload)
        except ContractError:
            return None
        if message["asset_id"] != self.asset_id:
            return None
        with self._lock:
            last = self._last
            if last is None or starts_new_run(last, message):
                self._new_run()
                last = None
            elif is_repeat(last, message):
                return None
            self._last = message
            tripped = message["status"] == FILTER_TRIP and (
                last is None or last["status"] != FILTER_TRIP
            )
            if tripped:
                # A protection trip changes the filter without any command.
                when = datetime.fromisoformat(message["time"])
                self.done.append((FILTER, when))
                if self.advisor is not None:
                    self.advisor.on_maintenance(FILTER, when)
            had_baseline = self.estimator.baseline
            self.latest = self.estimator.update(message)
            fitted = self.estimator.baseline
            if self.baseline_path is not None and fitted is not None and fitted is not had_baseline:
                fitted.save(self.baseline_path)
                _log.info("saved %s to %s", fitted.label, self.baseline_path)
            self.recommendations = (
                [] if self.advisor is None else self.advisor.update(self.latest, message["tags"])
            )
        return self.latest

    def on_ack(self, payload: bytes) -> None:
        try:
            ack = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        command = ack.get("command") if isinstance(ack, dict) else None
        if not isinstance(command, dict):
            return
        kind = str(command.get("command"))
        if not ack.get("accepted"):
            # The plant refused an approved recommendation. Nothing was done, so the advisor
            # may raise it again; otherwise it would wait for ever for that wash.
            if recommendation_id(command.get("request_id")) is not None:
                self.release(kind)
        else:
            with self._lock:
                self.estimator.on_maintenance(kind)
                try:
                    when = datetime.fromisoformat(ack["time"])
                except (KeyError, TypeError, ValueError):
                    when = self.latest.time if self.latest else datetime.now(timezone.utc)
                if kind in (WASH, FILTER):
                    self.done.append((kind, when))
                if self.advisor is not None:
                    self.advisor.on_maintenance(kind, when)

    def on_decision(self, payload: bytes) -> None:
        """A person rejected (or approved) a recommendation."""

        try:
            decision = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        # An expired one is this service's own message.
        if isinstance(decision, dict) and decision.get("status") != EXPIRED:
            if not decision.get("approved"):
                self.release(str(decision.get("kind")))

    def release(self, kind: str) -> None:
        """The last recommendation of this kind came to nothing: the advisor may make it again."""

        if self.advisor is not None:
            with self._lock:
                self.advisor.on_decision(kind, approved=False)

    def hold(self, kind: str) -> None:
        """A recommendation of this kind is already waiting for a person."""

        if self.advisor is not None and kind in (WASH, FILTER):
            with self._lock:
                self.advisor.hold(kind)


class HealthRunner:
    """What the running process does with each message: update, store, publish.

    It runs on the MQTT client's network thread, so nothing may escape ``handle``: an
    exception there ends the thread and leaves a process that looks alive and does nothing.
    """

    def __init__(
        self, service: HealthService, store: Store, publish: Callable[[str, dict], object]
    ) -> None:
        self.service, self.store, self.publish = service, store, publish
        self.asset_id = service.asset_id
        self.topics = {
            telemetry_topic(self.asset_id): self._on_telemetry,
            ack_topic(self.asset_id): self._on_ack,
            decisions_topic(self.asset_id): service.on_decision,
        }
        self._settled_run = 0  # the run whose open recommendations have been sorted out
        self._alarm_logged = False

    def handle(self, topic: str, payload: bytes) -> None:
        try:
            self.topics.get(topic, lambda _payload: None)(payload)
        except Exception:  # noqa: BLE001 - see the class docstring
            _log.exception("could not process a message on %s", topic)

    def _on_ack(self, payload: bytes) -> None:
        self.service.on_ack(payload)
        self._close_done()

    def _on_telemetry(self, payload: bytes) -> None:
        estimate = self.service.on_telemetry(payload)
        if estimate is None:
            return
        self._close_done()
        advice = self.service.recommendations
        if self._settled_run != self.service.runs:
            waiting = self._settle_open(estimate.time)
            if waiting is None:
                # Stored now, it would be taken for an earlier run's when this is tried again.
                for rec in advice:
                    self.service.release(rec.kind)
                advice = []
            else:
                advice = [rec for rec in advice if rec.kind not in waiting]
        if estimate.status != UPDATED:
            return
        try:
            self.store.run(lambda connection: _insert_estimate(connection, self.asset_id, estimate))
        except StoreError as exc:
            _log.warning("estimate for %s not stored: %s", estimate.time, exc)
        self.publish(health_topic(self.asset_id), estimate.to_dict())
        # An alarm stays on every estimate after it; the log needs it once.
        if estimate.alarm is not None and not self._alarm_logged:
            _log.warning("sensor alarm: %s", estimate.alarm.to_dict())
        self._alarm_logged = estimate.alarm is not None
        for rec in advice:
            self._recommend(rec)

    def _recommend(self, rec: Recommendation) -> None:
        try:
            rec_id = self.store.run(lambda connection: insert(connection, self.asset_id, rec))
        except StoreError as exc:
            # Without a row nobody can approve it: let the advisor raise it again.
            _log.warning("recommendation not stored, it will be made again: %s", exc)
            self.service.release(rec.kind)
            return
        body = {"id": rec_id, "kind": rec.kind, "justification": rec.justification}
        self.publish(recommendations_topic(self.asset_id), body)
        _log.info("recommendation #%s: %s", rec_id, rec.justification)

    def _close_done(self) -> None:
        """Close the advice that work done some other way has made out of date.

        A person can wash or change the filter on their own call, and a trip changes the filter.
        Left open, the recommendation would still offer the same job. Tried again with the next
        sample when the database can't be reached.
        """

        while self.service.done:
            try:
                closed = self.store.run(
                    lambda c: expire_open(c, self.asset_id, done=self.service.done[0])
                )
            except StoreError as exc:
                _log.warning("could not close the advice for work already done: %s", exc)
                return
            self.service.done.pop(0)
            for rec_id, kind in closed:
                self._expired(rec_id, kind, ALREADY_DONE)

    def _expired(self, rec_id: int, kind: str, reason: str) -> None:
        _log.info("recommendation #%s expired: %s", rec_id, reason)
        body = {"id": rec_id, "kind": kind, "approved": False, "status": EXPIRED, "reason": reason}
        self.publish(decisions_topic(self.asset_id), body)

    def _settle_open(self, time: datetime) -> set[str] | None:
        """Sort out the recommendations still open in the database, once per run. Returns the
        kinds that still wait for a person, or None if the database could not be asked.

        Those of an earlier run no longer apply. Those of this run (this service was
        restarted) still wait for a person, so the advisor must not raise a second one.
        """

        # The first run seen can have started before this service, or be a new one.
        after = time if self.service.runs == 1 else None
        try:
            for rec_id, kind in self.store.run(lambda c: expire_open(c, self.asset_id, after)):
                self._expired(rec_id, kind, EARLIER_RUN)
            waiting = self.store.run(lambda c: list_open(c, self.asset_id))
        except StoreError as exc:
            _log.warning("could not sort out the open recommendations: %s", exc)
            return None
        self._settled_run = self.service.runs
        kinds = {kind for _id, _created, kind, _text in waiting}
        for kind in kinds:
            self.service.hold(kind)
        return kinds


def _insert_estimate(connection, asset_id: str, estimate: HealthEstimate) -> None:
    with connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO health_estimate (time, asset_id, parameter, value, std_dev, model_rev) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            estimate.rows(asset_id),
        )
    connection.commit()


def main(argv: list[str] | None = None) -> None:
    import paho.mqtt.client as mqtt
    import psycopg

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("TURBINEIQ_MQTT_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))
    )
    parser.add_argument("--asset", default=ASSET_ID)
    parser.add_argument("--baseline-dir", type=Path, default=Path("data/generated/baseline"))
    parser.add_argument("--baseline-samples", type=int, default=48)
    parser.add_argument(
        "--rebaseline", action="store_true", help="discard the saved baseline and learn a new one"
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("TESPyLogger").setLevel(logging.WARNING)

    estimator = HealthEstimator(config=EstimatorConfig(parity_counts_baseline_error=True))
    service = HealthService(
        estimator,
        args.asset,
        baseline_path=args.baseline_dir / f"{args.asset}.json",
        advisor=MaintenanceAdvisor(LossModel(estimator.model, Economics())),
    )
    print(service.start(args.baseline_samples, args.rebaseline))
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    def connect():
        return psycopg.connect(database_dsn(), connect_timeout=CONNECT_TIMEOUT_S)

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=f"turbineiq-health-{args.asset}"
    )
    runner = HealthRunner(
        service,
        Store(connect(), connect),
        lambda topic, body: client.publish(topic, json.dumps(body), qos=1),
    )
    client.on_message = lambda _c, _u, msg: runner.handle(msg.topic, msg.payload)
    client.on_connect = lambda c, *_: c.subscribe([(topic, 1) for topic in runner.topics])
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()
    stop.wait()
    client.loop_stop()
    client.disconnect()
    runner.store.close()


if __name__ == "__main__":
    main()
