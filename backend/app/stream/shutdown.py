"""End open streams as soon as the server is told to stop.

Uvicorn waits for every open response to finish *before* it runs the lifespan shutdown,
and an event stream never finishes by itself. Without this, `StreamHub.aclose()` in the
lifespan would run only after uvicorn's graceful timeout (unlimited by default). The
hook wraps the server's own SIGINT and SIGTERM handlers, closes the hub on the event
loop, then lets the server carry on with its usual shutdown.
"""

import asyncio
import signal
import threading
from collections.abc import Callable
from types import FrameType
from typing import Any

from app.stream.hub import StreamHub

EXIT_SIGNALS = (signal.SIGINT, signal.SIGTERM)


def close_on_exit_signals(hub: StreamHub) -> Callable[[], None]:
    """Install the hook; returns a function that removes it. Call from the running loop.

    Only a callable handler (a server's) is wrapped. Signals can only be handled on the
    main thread, so elsewhere (TestClient, a server run in a thread) this does nothing.
    """
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    loop = asyncio.get_running_loop()
    previous: dict[int, Callable[[int, FrameType | None], Any]] = {}

    def handler(sig: int, frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(hub.close)
        previous[sig](sig, frame)

    for sig in EXIT_SIGNALS:
        current = signal.getsignal(sig)
        if callable(current):
            previous[sig] = current
            signal.signal(sig, handler)

    def restore() -> None:
        for sig, prior in previous.items():
            if signal.getsignal(sig) is handler:
                signal.signal(sig, prior)

    return restore
