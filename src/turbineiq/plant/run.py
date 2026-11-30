"""Run the plant simulator against the local MQTT broker.

    python -m turbineiq.plant.run --steps 96 --speed 900

``--speed`` is simulated seconds per wall-clock second (900 = one 15-minute
step per second; 0 = as fast as possible). Hidden truth is written to
``data/generated/plant_truth/<asset>.jsonl`` and never published.
"""

from __future__ import annotations

import argparse
import json
import os
import queue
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

DEFAULT_TRUTH_DIR = Path("data/generated/plant_truth")


def connect(host: str, port: int, client_id: str):
    import paho.mqtt.client as mqtt

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.connect(host, port, keepalive=30)
    return client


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
    client.subscribe(command_topic(simulator.asset_id), qos=1)
    client.loop_start()
    truth_file = None
    if truth_path is not None:
        truth_path.parent.mkdir(parents=True, exist_ok=True)
        truth_file = truth_path.open("a", encoding="utf-8")
    published = 0
    try:
        for _ in range(steps):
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
            info.wait_for_publish(timeout=10)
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
