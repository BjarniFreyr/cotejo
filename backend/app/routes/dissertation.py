"""The dissertation as a whole: see services/dissertation.py, people.py and support.py."""

import sqlite3
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import db_session
from app.routes._scope import Coded
from app.services import dissertation, people, support

router = APIRouter(prefix="/api/dissertation", tags=["dissertation"])


class Choice(BaseModel):
    folder: Optional[str] = Field(default=None, max_length=1000)
    order: Optional[List[str]] = Field(default=None, max_length=500)
    off: Optional[List[str]] = Field(default=None, max_length=500)
    divide: Optional[str] = Field(default=None, max_length=50)


class Say(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    what: Literal["hidden", "known", "added"]
    on: bool = True


def _answer(work: Callable[[sqlite3.Connection], Any]) -> Any:
    with db_session() as conn:
        try:
            return work(conn)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))


@router.get("")
def told() -> Dict[str, Any]:
    return _answer(dissertation.told)


@router.put("")
def choose(req: Choice) -> Dict[str, Any]:
    """The folder, which of its files are chapters and in what order, and the collection that divides the works cited."""
    def work(conn: sqlite3.Connection) -> Dict[str, Any]:
        dissertation.choose(conn, **req.model_dump(exclude_none=True))
        return dissertation.told(conn)

    return _answer(work)


@router.get("/people")
def who() -> Dict[str, Any]:
    return _answer(people.table)


@router.get("/people/places")
def where(key: str) -> List[Dict[str, Any]]:
    return _answer(lambda conn: people.places(conn, key))


@router.post("/people")
def say(req: Say) -> Dict[str, bool]:
    _answer(lambda conn: people.say(conn, req.name, req.what, req.on))
    return {"ok": True}


@router.get("/words")
def words(kind: Literal["term", "place"] = "term", notes: bool = False) -> Dict[str, Any]:
    return _answer(lambda conn: dissertation.words(conn, kind, notes))


@router.get("/words/{entry_id}")
def word_places(entry_id: int, chapter: str = "", notes: bool = False) -> List[Dict[str, Any]]:
    return _answer(lambda conn: dissertation.word_places(conn, entry_id, chapter, notes))


@router.get("/support")
def rests_on() -> Dict[str, Any]:
    return _answer(support.support)


@router.get("/support/codes")
def coded(codes: Coded, chapter: str = "") -> Dict[str, Any]:
    return _answer(lambda conn: support.unused_codes(conn, codes.code, codes.every, chapter))
