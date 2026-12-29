"""Serve a live demo plant for the Unity worksite, without a broker or a database.

The same live state, work order board and routes as the API, with the simulator of
``scenarios/grid-disturbance.toml`` answering their commands in this process. It is for trying the buttons in Unity:

    python unity/serve_demo_plant.py --faults
    Unity.exe ... -executeMethod TurbineIQ.EditorTools.ReviewShots.Run
        -tiq-api http://127.0.0.1:8011 -tiq-order-check <folder>

``-tiq-own-call-check <folder>``, with a server started without ``--faults``, presses the wash and filter buttons in the
equipment inspectors instead.

Simulated time stands at 07:30, inside the day crew's shift, until the first client connects. ``--faults`` makes the
first approved job fail to send and leaves the first cancel without an answer, to see what the client makes of it.
Everything is synthetic and nothing is saved.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import queue
import threading
import time
from dataclasses import replace
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from turbineiq.api.live import LiveState, create_router
from turbineiq.api.work_orders import attach_board, create_work_order_router
from turbineiq.training.scenario import load_scenario
from turbineiq.training.session import RUNNING_STATE, TrainingSession

ROOT = Path(__file__).resolve().parents[1]
WARM_UP_H = 1.5
SILENCE_S = 40  # longer than Unity waits


class WatchedState(LiveState):
    """The API's live state, which also says when the first client is there."""

    def __init__(self, asset_id: str) -> None:
        super().__init__(asset_id=asset_id)
        self.watched = threading.Event()

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue:
        events = super().subscribe(loop)
        self.watched.set()
        return events


def build(faults: bool, seconds_per_sample: float) -> tuple[FastAPI, threading.Thread]:
    session = TrainingSession(load_scenario(ROOT / "scenarios/grid-disturbance.toml"), "demo")
    state = WatchedState(session.asset_id)
    state.connected = True
    commands: queue.Queue[dict] = queue.Queue()
    fail_send, stay_silent = [faults], [faults]
    sent = 0

    def approver(rec_id: int, approved: bool, decided_by: str) -> dict:
        raise ValueError("there are no recommendations in this demo")

    def operator(command: str, mw: float | None, decided_by: str) -> dict:
        nonlocal sent
        if fail_send[0]:
            fail_send[0] = False
            raise ValueError("the twin is not connected to the plant simulator")
        sent += 1
        message = {"command": command, "request_id": f"op-demo-{sent}"}
        if mw is not None:
            message["mw"] = mw
        commands.put(message)
        state.on_operation({**message, "mw": mw, "decided_by": decided_by, "target": "simulator"})
        return message

    board = attach_board(state, approver, operator)
    board.roster.crews = tuple(replace(crew, absence_probability=0.0) for crew in board.roster.crews)

    def run() -> None:
        session.start()
        while session.state == RUNNING_STATE:
            while not commands.empty():
                state.on_ack(json.dumps(session.unit_command(commands.get())).encode())
            state.on_telemetry(json.dumps(session.step()).encode())
            estimate = session.shadow.last_estimate
            if estimate is not None:
                state.on_health(json.dumps(estimate.to_dict()).encode())
            if session.run.elapsed_h >= WARM_UP_H:
                state.watched.wait()
                time.sleep(seconds_per_sample)

    app = FastAPI(title="TurbineIQ demo plant")

    @app.middleware("http")
    async def silent_cancel(request: Request, call_next):
        if stay_silent[0] and request.url.path.endswith("/cancel"):
            stay_silent[0] = False
            await asyncio.sleep(SILENCE_S)
            return JSONResponse({"detail": "left unanswered on purpose"}, status_code=504)
        return await call_next(request)

    app.include_router(create_router(state, approver, operator))
    app.include_router(create_work_order_router(board))
    return app, threading.Thread(target=run, name="demo-plant", daemon=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--seconds-per-sample", type=float, default=6.0, help="one sample is 30 min")
    parser.add_argument("--faults", action="store_true", help="fail the first send, ignore the first cancel")
    args = parser.parse_args()
    app, plant = build(args.faults, args.seconds_per_sample)
    plant.start()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="info")


if __name__ == "__main__":
    main()
