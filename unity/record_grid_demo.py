"""Record a grid and work order demo for the Unity worksite's replay mode.

Plays ``scenarios/grid-disturbance.toml`` through the simulator and the live API's own state, and writes what the
API would stream (one JSON message per line) to ``StreamingAssets/grid-record.jsonl``. An operator plans an offline
wash for 07:00 on the second day; the line happens to be out by then, so the wash runs inside the outage. The crews
are at full strength for the recording (no absences). Everything is synthetic.

    python unity/record_grid_demo.py

Play it with ``"TurbineIQ Worksite.exe" -tiq-replay-file grid-record.jsonl``.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

from turbineiq.api.work_orders import attach_board

from turbineiq.api.live import LiveState
from turbineiq.training.scenario import load_scenario
from turbineiq.training.session import RUNNING_STATE, TrainingSession

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "unity/TurbineIQSite/Assets/StreamingAssets/grid-record.jsonl"
OPERATOR = "Demo operator"
ORDER_AT_H, APPROVE_AT_H, WASH_AT_H = 6, 20, 25  # scenario hours; the line is out from 24 to 36
SNAPSHOT_STEPS = 4  # intervals already in the history when the recording opens


class Recorder(LiveState):
    """The API's live state, with every message it would stream kept in ``messages``."""

    def __init__(self, asset_id: str) -> None:
        super().__init__(asset_id=asset_id)
        self.messages: list[dict] = []

    def _publish(self, kind: str, data) -> None:
        self.messages.append(json.loads(json.dumps({"type": kind, "data": data})))
        super()._publish(kind, data)  # the work order board listens here


def record() -> list[dict]:
    """The snapshot a client gets on connecting, then the stream to the end of the scenario."""

    session = TrainingSession(
        load_scenario(ROOT / "scenarios/grid-disturbance.toml"), "demo", session_id="grid-demo"
    )
    state = Recorder(session.asset_id)
    state.connected = True
    commands: list[dict] = []

    def approver(rec_id: int, approved: bool, decided_by: str) -> dict:
        raise ValueError("there are no recommendations in this recording")

    def operator(command: str, mw: float | None, decided_by: str) -> dict:
        message = {"command": command, "request_id": f"op-demo-{len(commands) + 1}"}
        commands.append(message)
        return message

    board = attach_board(state, approver, operator)
    board.roster.crews = tuple(replace(crew, absence_probability=0.0) for crew in board.roster.crews)
    session.start()
    snapshot, order_id, sent = None, None, 0
    steps = 0
    while session.state == RUNNING_STATE:
        while sent < len(commands):
            state.on_ack(json.dumps(session.unit_command(commands[sent])).encode())
            sent += 1
        state.on_telemetry(json.dumps(session.step()).encode())
        estimate = session.shadow.last_estimate
        if estimate is not None:
            state.on_health(json.dumps(estimate.to_dict()).encode())
        steps += 1
        if steps == SNAPSHOT_STEPS:
            snapshot = json.loads(json.dumps({"type": "snapshot", "data": state.snapshot()}))
            state.messages.clear()
        hour = session.run.elapsed_h
        if hour == ORDER_AT_H:
            order_id = board.create("offline_wash", OPERATOR)["id"]
            start = session.scenario.start + timedelta(hours=WASH_AT_H)
            board.plan(order_id, OPERATOR, start)
        if hour == APPROVE_AT_H:
            board.approve(order_id, OPERATOR)
    return [snapshot, *state.messages]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args()
    messages = record()
    with args.out.open("w", encoding="utf-8", newline="\n") as out:
        for message in messages:
            out.write(json.dumps(message, separators=(",", ":")) + "\n")
    print(f"wrote {len(messages)} messages to {args.out}")


if __name__ == "__main__":
    main()
