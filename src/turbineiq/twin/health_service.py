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
from datetime import datetime, timezone
from pathlib import Path

from turbineiq.plant.bus import (
    TOPIC_ROOT,
    ContractError,
    ack_topic,
    decode_telemetry,
    telemetry_topic,
)
from turbineiq.plant.simulator import ASSET_ID, FILTER_TRIP

from .advisor import FILTER, Economics, LossModel, MaintenanceAdvisor, Recommendation
from .baseline import BaselineModel
from .estimator import UPDATED, HealthEstimate, HealthEstimator
from .ingest import database_dsn
from .recommendations import decisions_topic, insert, recommendations_topic

_log = logging.getLogger(__name__)


def health_topic(asset_id: str) -> str:
    return f"{TOPIC_ROOT}/{asset_id}/health"


class HealthService:
    """Glue between the bus, the estimator and the store; no I/O of its own."""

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
        self._last_status: str | None = None
        self._lock = threading.Lock()

    def start(self, baseline_samples: int = 48, rebaseline: bool = False) -> str:
        """Load a saved baseline, or start learning one. Returns what it did."""

        path = self.baseline_path
        if path is not None and path.exists() and not rebaseline:
            self.estimator.baseline = BaselineModel.load(path)
            return f"loaded {self.estimator.baseline.label}"
        self.estimator.begin_baseline(baseline_samples)
        return f"learning a baseline from the next {baseline_samples} running samples"

    def on_telemetry(self, payload: bytes) -> HealthEstimate | None:
        try:
            message = decode_telemetry(payload)
        except ContractError:
            return None
        if message["asset_id"] != self.asset_id:
            return None
        with self._lock:
            tripped = message["status"] == FILTER_TRIP and self._last_status != FILTER_TRIP
            self._last_status = message["status"]
            if tripped and self.advisor is not None:
                # A protection trip changes the filter without any command.
                self.advisor.on_maintenance(FILTER, datetime.fromisoformat(message["time"]))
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
        if ack.get("accepted") and isinstance(command, dict):
            kind = str(command.get("command"))
            with self._lock:
                self.estimator.on_maintenance(kind)
                if self.advisor is not None:
                    try:
                        when = datetime.fromisoformat(ack["time"])
                    except (KeyError, TypeError, ValueError):
                        when = self.latest.time if self.latest else datetime.now(timezone.utc)
                    self.advisor.on_maintenance(kind, when)

    def on_decision(self, payload: bytes) -> None:
        """A person rejected (or approved) a recommendation."""

        try:
            decision = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if isinstance(decision, dict) and self.advisor is not None:
            with self._lock:
                self.advisor.on_decision(str(decision.get("kind")), bool(decision.get("approved")))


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

    estimator = HealthEstimator()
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

    with psycopg.connect(database_dsn()) as connection:
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=f"turbineiq-health-{args.asset}"
        )

        def on_message(c, _userdata, msg) -> None:
            if msg.topic == ack_topic(args.asset):
                service.on_ack(msg.payload)
                return
            if msg.topic == decisions_topic(args.asset):
                service.on_decision(msg.payload)
                return
            estimate = service.on_telemetry(msg.payload)
            if estimate is None or estimate.status != UPDATED:
                return
            with connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO health_estimate "
                    "(time, asset_id, parameter, value, std_dev, model_rev) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    estimate.rows(args.asset),
                )
            connection.commit()
            c.publish(health_topic(args.asset), json.dumps(estimate.to_dict()), qos=1)
            if estimate.alarm is not None:
                _log.warning("sensor alarm: %s", estimate.alarm.to_dict())
            for rec in service.recommendations:
                rec_id = insert(connection, args.asset, rec)
                body = {"id": rec_id, "kind": rec.kind, "justification": rec.justification}
                c.publish(recommendations_topic(args.asset), json.dumps(body), qos=1)
                _log.info("recommendation #%s: %s", rec_id, rec.justification)

        client.on_message = on_message
        client.on_connect = lambda c, *_: c.subscribe(
            [
                (telemetry_topic(args.asset), 1),
                (ack_topic(args.asset), 1),
                (decisions_topic(args.asset), 1),
            ]
        )
        client.connect(args.host, args.port, keepalive=30)
        client.loop_start()
        stop.wait()
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
