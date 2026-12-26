"""One WebSocket connection fed from a state's event queue (live twin and training)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from typing import Any, Protocol

from fastapi import WebSocket, WebSocketDisconnect


class Source(Protocol):
    def subscribe(self, loop: asyncio.AbstractEventLoop) -> asyncio.Queue: ...
    def unsubscribe(self, queue: asyncio.Queue) -> None: ...


async def _until_closed(websocket: WebSocket) -> None:
    """Returns when the page leaves or the server shuts down. What a page sends is ignored."""

    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


async def stream(
    websocket: WebSocket,
    source: Source,
    snapshot: Callable[[], dict[str, Any]],
    logs: Iterable[str] = (),
) -> None:
    """Send the snapshot, then every event, until the connection ends.

    Waiting for the next event alone would not notice that the page has gone, and would keep
    the server from stopping, for as long as no event comes. ``logs`` are the snapshot's
    append-only lists: an event that is already in one of them is not sent a second time.
    """

    await websocket.accept()
    queue = source.subscribe(asyncio.get_running_loop())
    closed = asyncio.ensure_future(_until_closed(websocket))
    event: asyncio.Future | None = None
    try:
        first = snapshot()
        sent = [item for name in logs for item in first.get(name) or ()]
        seen = {id(item) for item in sent}  # ``sent`` keeps them alive, so ids stay unique
        await websocket.send_json({"type": "snapshot", "data": first})
        while True:
            event = asyncio.ensure_future(queue.get())
            await asyncio.wait({event, closed}, return_when=asyncio.FIRST_COMPLETED)
            if closed.done():
                break
            message = event.result()
            if id(message["data"]) not in seen:
                await websocket.send_json(message)
    except (WebSocketDisconnect, RuntimeError):
        pass  # the page left while something was being sent
    finally:
        source.unsubscribe(queue)
        for task in (event, closed):
            if task is not None:
                task.cancel()  # nothing to wait for: neither holds anything
