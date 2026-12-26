"""Twin-side ingest: MQTT telemetry and command acks into TimescaleDB.

    python -m turbineiq.twin.ingest

This process only sees the bus contract (sensor tags). It writes telemetry in
long format and logs accepted simulator commands to ``command_log``.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import threading
from collections.abc import Callable

from turbineiq.plant.bus import ContractError, ack_topic, decode_telemetry, telemetry_topic
from turbineiq.plant.simulator import ASSET_ID

from .recommendations import recommendation_id
from .store import Store, StoreError

_log = logging.getLogger(__name__)
GOOD = 192
# While the database is down, each message waits at most this long for it.
CONNECT_TIMEOUT_S = 3


def telemetry_rows(message: dict) -> list[tuple]:
    """Long-format rows (time, asset_id, tag, value, quality) for one message."""

    return [
        (message["time"], message["asset_id"], tag, float(value), GOOD)
        for tag, value in sorted(message["tags"].items())
    ]


def database_dsn() -> str:
    return (
        f"host={os.environ.get('TURBINEIQ_DB_HOST', '127.0.0.1')} "
        f"port={os.environ.get('TURBINEIQ_DB_PORT', '5432')} "
        f"dbname={os.environ.get('TURBINEIQ_DB_NAME', 'turbineiq')} "
        f"user={os.environ.get('TURBINEIQ_DB_USER', 'turbineiq')} "
        f"password={os.environ.get('TURBINEIQ_DB_PASSWORD', 'turbineiq-local')}"
    )


class Ingestor:
    def __init__(
        self, connection, asset_id: str = ASSET_ID, reconnect: Callable[[], object] | None = None
    ) -> None:
        self.store = Store(connection, reconnect)
        self.asset_id = asset_id
        self.rejected = 0
        self.ingested = 0
        self.lost = 0  # valid messages the database could not take
        self._lock = threading.Lock()

    def on_telemetry(self, payload: bytes) -> None:
        try:
            message = decode_telemetry(payload)
        except ContractError:
            self.rejected += 1
            return
        if message["asset_id"] != self.asset_id:
            self.rejected += 1
            return

        def write(connection) -> None:
            with connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO telemetry (time, asset_id, tag, value, quality) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    telemetry_rows(message),
                )
            connection.commit()

        if self._write(write, "telemetry"):
            self.ingested += 1

    def _write(self, work: Callable[[object], None], what: str) -> bool:
        with self._lock:
            try:
                self.store.run(work)
            except StoreError as exc:
                self.lost += 1
                _log.warning("%s message not stored (%d so far): %s", what, self.lost, exc)
                return False
        return True

    def on_ack(self, payload: bytes) -> None:
        try:
            ack = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.rejected += 1
            return
        if (
            not isinstance(ack, dict)
            or not ack.get("accepted")
            or not isinstance(ack.get("command"), dict)
        ):
            return

        def write(connection) -> None:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO command_log (sent_at, asset_id, recommendation_id, command) "
                    "VALUES (%s, %s, %s, %s)",
                    (
                        ack.get("time"),
                        self.asset_id,
                        recommendation_id(ack["command"].get("request_id")),
                        json.dumps(ack["command"]),
                    ),
                )
            connection.commit()

        self._write(write, "command")


def attach(client, ingestor: Ingestor) -> None:
    telemetry = telemetry_topic(ingestor.asset_id)
    acks = ack_topic(ingestor.asset_id)

    def on_message(_client, _userdata, msg) -> None:
        if msg.topic == telemetry:
            ingestor.on_telemetry(msg.payload)
        elif msg.topic == acks:
            ingestor.on_ack(msg.payload)

    client.on_message = on_message
    client.subscribe([(telemetry, 1), (acks, 1)])


def main(argv: list[str] | None = None) -> None:
    import paho.mqtt.client as mqtt
    import psycopg

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("TURBINEIQ_MQTT_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))
    )
    parser.add_argument("--asset", default=ASSET_ID)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    def connect():
        return psycopg.connect(database_dsn(), connect_timeout=CONNECT_TIMEOUT_S)

    ingestor = Ingestor(connect(), args.asset, connect)
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2, client_id=f"turbineiq-ingest-{args.asset}"
    )
    client.on_connect = lambda c, *_: attach(c, ingestor)
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()
    stop.wait()
    client.loop_stop()
    client.disconnect()
    ingestor.store.close()
    print(
        f"ingested {ingestor.ingested} messages, rejected {ingestor.rejected}, "
        f"not stored {ingestor.lost}"
    )


if __name__ == "__main__":
    main()
