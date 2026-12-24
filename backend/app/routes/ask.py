from typing import Any, Dict, List, Literal

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.db import db_session
from app.routes._sse import sse
from app.services.ask import list_questions, stream_ask

router = APIRouter(prefix="/api/ask", tags=["ask"])


class AskRequest(BaseModel):
    kind: Literal["question", "claim", "hypothesis"] = "question"
    text: str = Field(min_length=3, max_length=4000)
    collection: str = Field(default="", max_length=40)  # its key; empty for all the library


@router.post("/stream")
async def ask(req: AskRequest) -> StreamingResponse:
    return sse(stream_ask(req.kind, req.text.strip(), req.collection))


@router.get("/history")
def history() -> List[Dict[str, Any]]:
    with db_session() as conn:
        return list_questions(conn)


@router.delete("/history")
def clear_history() -> Dict[str, Any]:
    with db_session() as conn:
        return {"deleted": conn.execute("DELETE FROM chat_messages").rowcount}
