"""The maps of works: see services/maps.py. Those of authors are in universe.py."""

import sqlite3
from typing import Annotated, Any, Callable, Dict, List, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.db import db_session
from app.routes._scope import Counted, Scope
from app.services import apud, coded, coupling, crossing, groups, maps, matrix
from app.services.codebook import listed

router = APIRouter(prefix="/api/maps", tags=["maps"])
Whole = Annotated[bool, Query(description="All the rows, to take away, and not only the first, which are what the screen shows")]


class Ids(BaseModel):
    ids: List[int] = Field(max_length=500)


def _answer(draw: Callable[[sqlite3.Connection], Dict[str, Any]]) -> Dict[str, Any]:
    with db_session() as conn:
        try:
            return draw(conn)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))


def _draw(draw: Callable[[sqlite3.Connection], Dict[str, Any]]) -> Dict[str, Any]:
    """A map, with how many of its citations the user has reviewed."""
    def both(conn: sqlite3.Connection) -> Dict[str, Any]:
        drawn = draw(conn)
        return {**drawn, "reviewed": maps.checked(conn, drawn)}

    return _answer(both)


def _must_exist(conn: sqlite3.Connection, work_id: int) -> None:
    if not conn.execute("SELECT 1 FROM works WHERE id = ?", (work_id,)).fetchone():
        raise LookupError("Obra não encontrada.")


@router.get("/filters")
def filters() -> Dict[str, Any]:
    return _answer(maps.filters)


@router.post("/passages")
def passages(req: Ids) -> Dict[str, Any]:
    """Changes nothing: it is a POST because a point of a map may have hundreds of citations."""
    return _answer(lambda conn: maps.passages(conn, req.ids))


@router.get("/focus")
def focus_start(work_id: int) -> Dict[str, Any]:
    """The citation to begin with in a book; 0 when it has none."""
    def find(conn: sqlite3.Connection) -> Dict[str, Any]:
        _must_exist(conn, work_id)
        return {"event_id": maps.start_of(conn, work_id) or 0}

    return _answer(find)


@router.get("/focus/{event_id}")
def focus(event_id: int) -> Dict[str, Any]:
    return _answer(lambda conn: maps.focus(conn, event_id))


@router.get("/book/{work_id}")
def book(work_id: int, counted: Counted, by: Literal["author", "work", "primary"] = "author", split: str = "") -> Dict[str, Any]:
    def draw(conn: sqlite3.Connection) -> Dict[str, Any]:
        _must_exist(conn, work_id)
        return maps.book(conn, work_id, by, split, events=counted.events(conn, {work_id}))

    return _draw(draw)


@router.get("/network")
def network(scope: Scope) -> Dict[str, Any]:
    return _draw(lambda conn: maps.network(conn, *scope.of(conn)))


@router.get("/coupling")
def bibliographic_coupling(scope: Scope, least: Annotated[int, Query(ge=1, le=1000)] = 2) -> Dict[str, Any]:
    """Which works cite the same works, at least so many."""
    return _draw(lambda conn: coupling.coupling(conn, *scope.of(conn), least))


@router.get("/groups")
def work_groups(scope: Scope, by: groups.By) -> Dict[str, Any]:
    """The works by collection or current: the first ones or, with one in the filter, those right under it."""
    return _answer(lambda conn: {"groups": groups.groups(conn, by, scope.inside(by), scope.works(conn))})


@router.get("/ages")
def ages(scope: Scope) -> Dict[str, Any]:
    return _draw(lambda conn: maps.ages(conn, *scope.of(conn)))


@router.get("/cross")
def cross(scope: Scope, kind: Literal["work", "primary"] = "work", q: str = "", whole: Whole = False) -> Dict[str, Any]:
    return _draw(lambda conn: maps.cross_readings(conn, *scope.of(conn), kind, q, None if whole else maps.MOST))


@router.get("/sources")
def sources(scope: Scope) -> Dict[str, Any]:
    return _draw(lambda conn: maps.sources(conn, *scope.of(conn)))


@router.get("/themes")
def themes(scope: Scope, by: Literal["author", "work", "primary"] = "author", whole: Whole = False) -> Dict[str, Any]:
    """Whom each code cites: the first of the tree, those right under the one chosen, or the ones chosen side by side."""
    return _draw(lambda conn: coded.table(conn, scope.code, by, scope.works(conn), scope.every, scope.kept(conn), None if whole else coded.MOST))


@router.get("/matrix")
def codes_across(scope: Scope, by: matrix.By = "work", each: bool = False) -> Dict[str, Any]:
    """The highlights of each code in each work, or group of works. Codes choose the rows and are not crossed."""
    return _answer(lambda conn: matrix.across(conn, by, listed(scope.code), each, scope.works(conn), scope.inside(by)))


@router.get("/together")
def codes_together(scope: Scope, near: Literal["highlight", "page"] = "highlight", each: bool = False) -> Dict[str, Any]:
    """Which codes are in the same highlights, or on the same pages. Codes choose the rows and are not crossed."""
    return _answer(lambda conn: matrix.together(conn, listed(scope.code), each, near, scope.works(conn)))


@router.get("/apud")
def second_hand(scope: Scope) -> Dict[str, Any]:
    """What is cited through another work."""
    return _draw(lambda conn: apud.apud(conn, *scope.of(conn)))


@router.get("/currents")
def currents_crossed(scope: Scope, a: int, b: int) -> Dict[str, Any]:
    """Which works cite authors of two currents."""
    return _draw(lambda conn: crossing.cross(conn, a, b, *scope.of(conn)))
