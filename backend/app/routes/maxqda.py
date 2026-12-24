"""Taking the closed works to MAXQDA."""

from typing import Any, Callable, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import db_session
from app.services import maxqda

router = APIRouter(prefix="/api/maxqda", tags=["maxqda"])


class Export(BaseModel):
    works: List[int] = Field(min_length=1, max_length=2000)
    unused: bool = True
    collection: str = ""


class Apply(BaseModel):
    project: str = Field(min_length=1, max_length=1000)
    in_place: bool = False


def _try(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except maxqda.MaxqdaError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("")
def status(collection: str = "") -> Dict[str, Any]:
    with db_session() as conn:
        return maxqda.status(conn, collection)


@router.get("/progress")
def progress() -> Dict[str, Any]:
    return maxqda.progress()


@router.post("")
def export(req: Export) -> Dict[str, Any]:
    return _try(lambda: maxqda.start(req.works, req.unused, req.collection))


@router.get("/projects")
def projects() -> List[Dict[str, str]]:
    with db_session() as conn:
        return maxqda.projects(conn)


@router.post("/{export_id}/open")
def open_folder(export_id: int) -> Dict[str, bool]:
    _try(lambda: maxqda.open_folder(export_id))
    return {"opened": True}


@router.post("/{export_id}/apply")
def apply(export_id: int, req: Apply) -> Dict[str, Any]:
    return _try(lambda: maxqda.apply(export_id, req.project, req.in_place))
