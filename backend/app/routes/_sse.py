import json
from typing import Any, AsyncIterator, Dict

from fastapi.responses import StreamingResponse
from app.language import say


def sse(events: AsyncIterator[Dict[str, Any]]) -> StreamingResponse:
    """`data: {json}` lines. A failure mid-stream becomes an `error` event, as the status is already sent."""

    async def lines():
        try:
            async for ev in events:
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'detail': say(str(e)) or type(e).__name__})}\n\n"
            raise

    return StreamingResponse(lines(), media_type="text/event-stream")
