"""Run the plant simulator against the local MQTT broker.

    python -m turbineiq.plant.run --steps 96 --speed 900

``--speed`` is simulated seconds per wall-clock second (900 = one 15-minute
step per second; 0 = as fast as possible). Hidden truth is written to
``data/generated/plant_truth/<asset>.jsonl`` and never published.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

from .bus import (
    ContractError,
    ack_topic,
    command_topic,
    decode_command,
    encode_telemetry,
    telemetry_topic,
)
from .simulator import ASSET_ID, PlantSimulator

_log = logging.getLogger(__name__)
DEFAULT_TRUTH_DIR = Path("data/generated/plant_truth")


def connect(host: str, port: int, client_id: str):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.connect(host, port, keepalive=30)
    return client


def follow_connection(client, topics: list[str]) -> threading.Event:
    """Subscribe now and after every reconnection. The event is set while the bus is up.

    A broker that restarts forgets its subscriptions, so subscribing once would leave the
    plant deaf to commands afterwards. Call it before ``loop_start``.
    """

    up = threading.Event()

    def on_connect(c, *_) -> None:
        c.subscribe([(topic, 1) for topic in topics])
        up.set()

    def on_disconnect(*_) -> None:
        up.clear()

    client.on_connect, client.on_disconnect = on_connect, on_disconnect
    if client.is_connected():
        on_connect(client)
    return up


def wait_for_bus(up: threading.Event, stop: threading.Event | None = None) -> None:
    """Hold simulated time while the broker is away, so that nothing is simulated unheard."""

    if up.wait(5.0):
        return
    _log.warning("no connection to the MQTT broker; waiting for it")
    while not up.wait(0.5):
        if stop is not None and stop.is_set():
            return
    _log.info("connected to the MQTT broker again")


def run(
    simulator: PlantSimulator,
    client,
    steps: int,
    speed: float,
    truth_path: Path | None,
) -> int:
    """Publish ``steps`` telemetry messages; returns the number published."""

    inbox: queue.Queue[bytes] = queue.Queue()
    client.on_message = lambda _c, _u, msg: inbox.put(msg.payload)
    up = follow_connection(client, [command_topic(simulator.asset_id)])
    client.loop_start()
    truth_file = None
    if truth_path is not None:
        truth_path.parent.mkdir(parents=True, exist_ok=True)
        truth_file = truth_path.open("a", encoding="utf-8")
    published = 0
    try:
        for _ in range(steps):
            wait_for_bus(up)
            while not inbox.empty():
                payload = inbox.get_nowait()
                try:
                    result = simulator.handle_command(decode_command(payload))
                    ack = {
                        "command": result.command,
                        "accepted": result.accepted,
                        "reason": result.reason,
                    }
                except ContractError as exc:
                    ack = {"command": None, "accepted": False, "reason": str(exc)}
                ack["time"] = simulator.time.isoformat()
                client.publish(ack_topic(simulator.asset_id), json.dumps(ack), qos=1)
            telemetry, truth = simulator.step()
            info = client.publish(
                telemetry_topic(simulator.asset_id), encode_telemetry(telemetry.to_message()), qos=1
            )
            try:
                info.wait_for_publish(timeout=10)
            except RuntimeError:
                pass  # the broker went away: the client keeps the message and sends it later
            published += 1
            if truth_file is not None:
                truth_file.write(json.dumps(truth.to_dict()) + "\n")
                truth_file.flush()
            if speed > 0:
                time.sleep(simulator.step_minutes * 60.0 / speed)
    finally:
        if truth_file is not None:
            truth_file.close()
        client.loop_stop()
    return published


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default=os.environ.get("TURBINEIQ_MQTT_HOST", "127.0.0.1"))
    parser.add_argument(
        "--port", type=int, default=int(os.environ.get("TURBINEIQ_MQTT_PORT", 1883))
    )
    parser.add_argument("--asset", default=ASSET_ID)
    parser.add_argument("--steps", type=int, default=96)
    parser.add_argument("--step-minutes", type=float, default=15.0)
    parser.add_argument("--speed", type=float, default=900.0)
    parser.add_argument("--start", default="2026-01-01T00:00:00+00:00")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--truth-dir", type=Path, default=DEFAULT_TRUTH_DIR)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("TESPyLogger").setLevel(logging.WARNING)  # it logs every solve otherwise

    simulator = PlantSimulator(
        asset_id=args.asset,
        start=datetime.fromisoformat(args.start),
        step_minutes=args.step_minutes,
        seed=args.seed,
    )
    client = connect(args.host, args.port, f"turbineiq-plant-{args.asset}")
    count = run(simulator, client, args.steps, args.speed, args.truth_dir / f"{args.asset}.jsonl")
    client.disconnect()
    print(f"published {count} telemetry messages for {args.asset}")


if __name__ == "__main__":
    main()
