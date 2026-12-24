import sqlite3
from typing import Annotated, Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import db_session
from app.services import crossing, currents

router = APIRouter(prefix="/api/currents", tags=["currents"])


class CurrentCreate(BaseModel):
    name: str = Field(min_length=1, pattern=r"\S")
    description: str = ""
    color: str = ""
    parent_id: Optional[int] = None


class Names(BaseModel):
    names: List[Annotated[str, Field(min_length=1, max_length=300, pattern=r"\w")]] = Field(min_length=1, max_length=50)


class CurrentUpdate(BaseModel):
    name: str = Field(default="", min_length=1, pattern=r"\S")
    description: str = ""
    color: str = ""
    parent_id: Optional[int] = None


def _detail(conn: sqlite3.Connection, school_id: int) -> Dict[str, Any]:
    try:
        return crossing.detail(conn, school_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("")
def tree() -> List[Dict[str, Any]]:
    with db_session() as conn:
        return currents.list_tree(conn)


@router.post("")
def create(req: CurrentCreate) -> Dict[str, Any]:
    with db_session() as conn:
        if req.parent_id is not None:
            _detail(conn, req.parent_id)
        return _detail(conn, currents.create(conn, req.name.strip(), req.description, req.color, req.parent_id))


@router.get("/people")
def people(q: str) -> List[Dict[str, Any]]:
    """The authors with a name like this: those cited, and those with a work here."""
    with db_session() as conn:
        return crossing.people(conn, q)


@router.get("/{school_id}")
def detail(school_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        return _detail(conn, school_id)


@router.patch("/{school_id}")
def update(school_id: int, req: CurrentUpdate) -> Dict[str, Any]:
    with db_session() as conn:
        _detail(conn, school_id)
        if req.parent_id is not None:
            _detail(conn, req.parent_id)
        try:
            currents.update(conn, school_id, req.model_dump(exclude_unset=True))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return _detail(conn, school_id)


@router.delete("/{school_id}")
def delete(school_id: int) -> Dict[str, Any]:
    """Its authors stay in the library, and the currents nested in it move to the top level."""
    with db_session() as conn:
        _detail(conn, school_id)
        conn.execute("DELETE FROM schools WHERE id = ?", (school_id,))
        return {"deleted": school_id}


@router.get("/{school_id}/suggestions")
def suggestions(school_id: int) -> List[Dict[str, Any]]:
    """Authors cited by the works that cite this current."""
    with db_session() as conn:
        try:
            return crossing.suggestions(conn, school_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))


@router.post("/{school_id}/members")
def add_members(school_id: int, req: Names) -> Dict[str, Any]:
    """Authors by name, whether or not they have a work here."""
    with db_session() as conn:
        _detail(conn, school_id)
        for name in req.names:
            currents.add(conn, school_id, name)
        return _detail(conn, school_id)


@router.delete("/{school_id}/members")
def remove_member(school_id: int, name: str) -> Dict[str, Any]:
    with db_session() as conn:
        currents.remove(conn, school_id, name)
        return _detail(conn, school_id)
