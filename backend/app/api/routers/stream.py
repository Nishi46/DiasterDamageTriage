"""`GET /stream`: the dispatcher's server-sent events (Feature 4, contracts "Live updates").

The generator subscribes on its first step, inside the response, so a request that ends
before streaming starts never leaves a subscriber behind. It ends when its subscriber is
closed (it fell behind, or the app is stopping) or once the dispatcher's session has
expired; the client then reconnects and gets a 401. A client disconnect cancels it, and
`finally` unsubscribes either way. Each open stream holds one of
`STREAM_MAX_SUBSCRIBERS` slots until its response has finished.
"""

import math
from collections.abc import AsyncIterator, Callable
from datetime import datetime
from http import HTTPStatus
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from app.api.deps import Clock, DispatcherDep, get_clock, get_stream_hub, require_dispatcher
from app.api.errors import ApiError
from app.config import Settings, get_settings
from app.domain.error_codes import STREAM_BUSY
from app.stream.hub import StreamHub, SubscriberClosed
from app.stream.sse import format_comment, format_event, format_retry

router = APIRouter(tags=["stream"], dependencies=[Depends(require_dispatcher)])

EVENT_STREAM = "text/event-stream"
# Proxies (Render, Cloudflare, nginx) must pass each frame through as it's written.
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
PING = "ping"
STREAM_BUSY_MESSAGE = "Too many live map connections are open. Try again in a moment."
_MS_PER_S = 1000


class _SlotResponse(StreamingResponse):
    """Gives the stream's slot back when the response ends, however it ends: even when
    the client is gone before the first frame and the generator never runs."""

    def __init__(self, content: AsyncIterator[bytes], *, release: Callable[[], None]) -> None:
        super().__init__(content, media_type=EVENT_STREAM, headers=STREAM_HEADERS)
        self._release = release

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._release()


@router.get("/stream", response_class=StreamingResponse)
async def stream(
    session: DispatcherDep,
    hub: Annotated[StreamHub, Depends(get_stream_hub)],
    settings: Annotated[Settings, Depends(get_settings)],
    clock: Annotated[Clock, Depends(get_clock)],
) -> StreamingResponse:
    if not hub.reserve_stream(settings.stream_max_subscribers):
        raise ApiError(
            code=STREAM_BUSY,
            message=STREAM_BUSY_MESSAGE,
            status=HTTPStatus.SERVICE_UNAVAILABLE,
            headers={"Retry-After": str(math.ceil(settings.stream_retry_ms / _MS_PER_S))},
        )
    frames = _frames(
        hub,
        retry_ms=settings.stream_retry_ms,
        heartbeat_s=settings.stream_heartbeat_s,
        expires_at=session.expires_at,
        clock=clock,
    )
    return _SlotResponse(frames, release=hub.release_stream)


async def _frames(
    hub: StreamHub,
    *,
    retry_ms: int,
    heartbeat_s: float,
    expires_at: datetime,
    clock: Clock,
) -> AsyncIterator[bytes]:
    subscriber = await hub.subscribe()
    try:
        yield format_retry(retry_ms)
        while True:
            message = await subscriber.receive(timeout=heartbeat_s)
            # The heartbeat timeout bounds how long an expired session keeps its stream.
            if clock() >= expires_at:
                return
            if message is None:
                yield format_comment(PING)
            else:
                yield format_event(message.event, message.data, id=message.id)
    except SubscriberClosed:
        return
    finally:
        hub.unsubscribe(subscriber)
