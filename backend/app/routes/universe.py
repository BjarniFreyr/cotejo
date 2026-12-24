from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.db import db_session
from app.routes._scope import Scope
from app.routes._sse import sse
from app.services.citation_engine import citing_authors, get_citation_ledger, get_citation_universe, get_shared_universe, stream_memo

router = APIRouter(prefix="/api", tags=["universe"])


class MemoRequest(BaseModel):
    kind: Literal["universe_essay", "shared_essay", "citation_memo"]
    source_thinker_id: int
    target_thinker_id: Optional[int] = None


@router.get("/universe")
def authors(scope: Scope) -> List[Dict[str, Any]]:
    """Who can be chosen in these maps. Only what limits the works counts, so that the list stays the same while the citations are filtered."""
    with db_session() as conn:
        return citing_authors(conn, scope.works(conn))


@router.get("/universe/{thinker_id}")
def universe(
    thinker_id: int,
    scope: Scope,
    min_events: int = 1,
    include_self: bool = False,
    top_n: int = 60,
    rank_by: str = "engagement_importance",
    search_q: str = "",
) -> Dict[str, Any]:
    with db_session() as conn:
        works, events = scope.of(conn)
        try:
            return get_citation_universe(
                conn, thinker_id, min_events=min_events, include_self=include_self, top_n=top_n, rank_by=rank_by, search_q=search_q, only=events, works=works
            )
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))


@router.get("/universe/{a_id}/shared/{b_id}")
def shared_universe(a_id: int, b_id: int, scope: Scope, min_events: int = 1, include_self: bool = False, top_n: int = 60) -> Dict[str, Any]:
    with db_session() as conn:
        works, events = scope.of(conn)
        try:
            return get_shared_universe(conn, a_id, b_id, min_events=min_events, include_self=include_self, top_n=top_n, only=events, works=works)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))


@router.get("/ledger/{source_id}")
def ledger(source_id: int, scope: Scope, target_thinker_id: Optional[int] = None, target_author_name: Optional[str] = None) -> Dict[str, Any]:
    with db_session() as conn:
        works, events = scope.of(conn)
        try:
            return get_citation_ledger(conn, source_id, target_thinker_id, target_author_name, events, works)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))


@router.post("/memos/stream")
async def memo(req: MemoRequest) -> StreamingResponse:
    if req.kind != "universe_essay" and req.target_thinker_id is None:
        raise HTTPException(status_code=422, detail="Falta o segundo autor.")
    return sse(stream_memo(req.kind, req.source_thinker_id, req.target_thinker_id))
