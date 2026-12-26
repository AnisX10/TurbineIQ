"""Work order routes on the live API (Phase 9b, synthetic crews, simulator only).

* ``GET  /api/live/work-orders``                 orders, crews, crew calendar and maintenance log
* ``POST /api/live/work-orders``                 a job without a recommendation
* ``POST /api/live/work-orders/{id}/plan``       a start time (default: the next free slot)
* ``POST /api/live/work-orders/{id}/assign``     a crew
* ``POST /api/live/work-orders/{id}/approve``    approve it for its slot
* ``POST /api/live/work-orders/{id}/cancel``     cancel it before it starts

Every write carries the person's name. The live snapshot has ``work_orders`` and ``crews``,
and the stream sends ``work_order`` and ``crews`` messages. The board adds no path to the
plant of its own: an approved job goes through the same approver (for a recommendation, so
the decision and the command stay linked in the database) or unit command as the other pages.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime, Field

from turbineiq.api.live import Approver, Decision, LiveState, Operator, Unavailable
from turbineiq.plant.work_orders import BoardError, Order, WorkOrderBoard

BOARD_DIR = Path("data/generated/work_orders")


def _in_thread(job: Callable[[], None]) -> None:
    threading.Thread(target=job, name="work-order-send", daemon=True).start()


def attach_board(
    state: LiveState,
    approver: Approver,
    operator: Operator,
    path: Path | None = None,
    background: Callable[[Callable[[], None]], None] = _in_thread,
) -> WorkOrderBoard:
    """A board fed by the live state's events, sending through its approver and operator.

    A send that a slot triggers runs in ``background``, off the thread that reads the bus.
    """

    def _open_recommendation(rec_id: int | None) -> bool:
        rec = None if rec_id is None else state.recommendations.get(rec_id)
        return rec is not None and rec["status"] == "open"

    def _call(action, *args) -> dict:
        try:
            return action(*args)
        except (ValueError, Unavailable) as exc:
            raise BoardError(str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - the database or the broker is down
            raise BoardError(f"the decision could not be recorded ({type(exc).__name__})") from exc

    def dispatch(order: Order) -> str:
        if not state.connected:
            raise BoardError("the twin is not connected to the plant simulator")
        by = order.decided_by or ""
        rec_id = order.recommendation_id
        # A recommendation can be approved once. After a refusal the job goes as a unit command.
        if _open_recommendation(rec_id) and order.request_id != f"rec-{rec_id}":
            _call(approver, rec_id, True, by)
            return f"rec-{rec_id}"
        return _call(operator, order.kind, None, by)["request_id"]

    def reject(rec_id: int, by: str) -> None:
        if _open_recommendation(rec_id):
            _call(approver, rec_id, False, by)

    board = WorkOrderBoard(
        path=path, dispatch=dispatch, reject=reject, notify=state.publish, background=background
    )
    handlers = {
        "telemetry": board.on_telemetry,
        "recommendation": board.on_recommendation,
        "decision": board.on_decision,
        "ack": board.on_ack,
    }
    state.views["work_orders"] = board.orders_view
    state.views["crews"] = board.crews_view
    state.observers.append(lambda kind, data: handlers.get(kind, lambda _data: None)(data))
    for rec in sorted(state.snapshot()["recommendations"], key=lambda r: r["id"]):
        board.on_recommendation(rec)  # open ones from before this process
    return board


def board_path(asset_id: str) -> Path:
    return Path(os.environ.get("TURBINEIQ_WORK_ORDER_DIR", BOARD_DIR)) / f"{asset_id}.json"


class NewOrder(Decision):
    kind: Literal["offline_wash", "filter_change"]


class Plan(Decision):
    start: AwareDatetime | None = None
    crew: str | None = Field(default=None, min_length=1, max_length=80)


class Assign(Decision):
    crew: str = Field(min_length=1, max_length=80)


class Cancel(Decision):
    reason: str = Field(default="", max_length=300)


def create_work_order_router(board: WorkOrderBoard | None) -> APIRouter:
    router = APIRouter(prefix="/api/live/work-orders", tags=["work orders"])

    def _board() -> WorkOrderBoard:
        if board is None:
            raise HTTPException(status_code=503, detail="live twin is not enabled")
        return board

    def _step(body: Decision, action) -> dict[str, Any]:
        target, by = _board(), body.decided_by.strip()
        if not by:
            raise HTTPException(status_code=422, detail="decided_by must not be blank")
        try:
            return action(target, by)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=f"no work order {exc.args[0]}") from exc
        except BoardError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @router.get("")
    def work_orders() -> dict[str, Any]:
        return _board().view()

    @router.post("")
    def create(body: NewOrder) -> dict[str, Any]:
        return _step(body, lambda b, by: b.create(body.kind, by))

    @router.post("/{order_id}/plan")
    def plan(order_id: str, body: Plan) -> dict[str, Any]:
        start: datetime | None = body.start
        return _step(body, lambda b, by: b.plan(order_id, by, start, body.crew))

    @router.post("/{order_id}/assign")
    def assign(order_id: str, body: Assign) -> dict[str, Any]:
        return _step(body, lambda b, by: b.assign(order_id, by, body.crew))

    @router.post("/{order_id}/approve")
    def approve(order_id: str, body: Decision) -> dict[str, Any]:
        return _step(body, lambda b, by: b.approve(order_id, by))

    @router.post("/{order_id}/cancel")
    def cancel(order_id: str, body: Cancel) -> dict[str, Any]:
        return _step(body, lambda b, by: b.cancel(order_id, by, body.reason))

    return router
