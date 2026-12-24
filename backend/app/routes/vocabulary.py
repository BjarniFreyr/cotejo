"""The words and places counted in the text of the works: see services/vocabulary.py."""

import sqlite3
from typing import Annotated, Any, Callable, Dict, List, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import db_session
from app.routes._scope import Scope
from app.services import vocabulary

router = APIRouter(prefix="/api/vocabulary", tags=["vocabulary"])

Kind = Literal["term", "place"]
Way = Annotated[str, Field(max_length=200)]


class Entry(BaseModel):
    kind: Kind
    name: str = Field(min_length=1, max_length=200, pattern=r"\w")
    variants: List[Way] = Field(default=[], max_length=60)


def _answer(work: Callable[[sqlite3.Connection], Any]) -> Any:
    with db_session() as conn:
        try:
            return work(conn)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))


@router.get("")
def table(scope: Scope, kind: Kind = "term", by: Literal["work", "collection", "current"] = "work", notes: bool = False) -> Dict[str, Any]:
    """Only the works are limited: what is asked of citations and codes says nothing of the text."""
    return _answer(lambda conn: vocabulary.table(conn, kind, by, notes, scope.works(conn), scope.inside(by)))


@router.get("/try")
def attempt(way: Annotated[List[Way], Query(max_length=60)], notes: bool = False) -> Dict[str, Any]:
    return _answer(lambda conn: vocabulary.attempt(conn, way, notes))


@router.post("")
def create(req: Entry) -> Dict[str, int]:
    return _answer(lambda conn: {"id": vocabulary.save(conn, req.kind, req.name, req.variants)})


@router.post("/start")
def start(kind: Kind) -> Dict[str, bool]:
    """Begins the list with the suggestions."""
    _answer(lambda conn: vocabulary.start(conn, kind))
    return {"ok": True}


@router.put("/{entry_id}")
def update(entry_id: int, req: Entry) -> Dict[str, int]:
    return _answer(lambda conn: {"id": vocabulary.save(conn, req.kind, req.name, req.variants, entry_id)})


@router.delete("/{entry_id}")
def delete(entry_id: int) -> Dict[str, int]:
    def work(conn: sqlite3.Connection) -> Dict[str, int]:
        vocabulary.get(conn, entry_id)
        conn.execute("DELETE FROM vocabulary WHERE id = ?", (entry_id,))
        return {"deleted": entry_id}

    return _answer(work)


@router.get("/{entry_id}/passages")
def passages(entry_id: int, work_id: int, notes: bool = False) -> Dict[str, Any]:
    return _answer(lambda conn: vocabulary.passages(conn, entry_id, work_id, notes))
