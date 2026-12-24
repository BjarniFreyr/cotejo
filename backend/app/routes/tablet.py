"""Taking books to the tablet."""

from typing import Any, Dict, List, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import db_session
from app.services import tablet, tablet_requests

router = APIRouter(prefix="/api/tablet", tags=["tablet"])


class Task(BaseModel):
    action: Literal["send", "update", "remove"]
    works: List[int] = Field(default=[], max_length=2000)


class Choice(BaseModel):
    side: Literal["tablet", "here"]


@router.get("")
def status() -> Dict[str, Any]:
    with db_session() as conn:
        return tablet.status(conn)


@router.get("/progress")
def progress() -> Dict[str, Any]:
    return tablet.progress()


@router.post("/look")
def look() -> Dict[str, Any]:
    try:
        tablet.look()
    except tablet.TabletError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return status()


@router.post("")
def start(req: Task) -> Dict[str, Any]:
    try:
        return tablet.start(req.action, req.works)
    except tablet.TabletError as e:
        raise HTTPException(status_code=400, detail=str(e))


# --------------------------------------------------------------------------- the corrections asked in the tablet


@router.get("/requests")
def get_requests() -> Dict[str, Any]:
    with db_session() as conn:
        return tablet_requests.status(conn, tablet.asked())


@router.post("/requests")
def bring_requests(said: Dict[str, Any]) -> Dict[str, Any]:
    """From a file made in the tablet, for who does not use Koofr."""
    try:
        tablet.bring(said)
    except tablet.TabletError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return get_requests()


@router.post("/requests/apply")
def apply_requests() -> Dict[str, Any]:
    with db_session() as conn:
        applied = tablet_requests.apply(conn, tablet.asked())
    return {**get_requests(), "applied": applied}


@router.post("/requests/{request_id}/choose")
def choose_request(request_id: str, req: Choice) -> Dict[str, Any]:
    try:
        with db_session() as conn:
            tablet_requests.choose(conn, tablet.asked(), request_id, req.side)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return get_requests()
