"""The second reading of the notes by a language model, and the suggestions that come from it."""

from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import db_session
from app.services import ai_queue, ai_review
from app.services.llm_provider import get_settings, installed_models

router = APIRouter(prefix="/api", tags=["ai"])


class Start(BaseModel):
    work_id: int = 0  # the one to read before the others


class Accept(BaseModel):
    everywhere: bool = False


@router.get("/ai")
def progress() -> Dict[str, Any]:
    with db_session() as conn:
        return ai_queue.progress(conn)


@router.post("/ai/start")
def start(req: Start) -> Dict[str, Any]:
    """Goes on after a failure, or with another work first."""
    ai_queue.start(req.work_id)
    return progress()


@router.get("/ai/models")
def models() -> List[Dict[str, Any]]:
    with db_session() as conn:
        cfg = get_settings(conn)
    return installed_models(cfg["ollama_base_url"])


@router.get("/works/{work_id}/opinions")
def opinions(work_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        return ai_review.opinions_of(conn, work_id)


@router.post("/opinions/{opinion_id}/accept")
def accept(opinion_id: int, req: Accept) -> Dict[str, Any]:
    with db_session() as conn:
        try:
            return ai_review.accept(conn, opinion_id, req.everywhere)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))


@router.post("/opinions/{opinion_id}/dismiss")
def dismiss(opinion_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        try:
            work_id = ai_review.dismiss(conn, opinion_id)
            return ai_review.opinions_of(conn, work_id)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
