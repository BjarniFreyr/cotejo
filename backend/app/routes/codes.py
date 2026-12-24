"""The codes of the user: the tree, what is done to a code wherever it is, and the passages that have it."""

from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import db_session
from app.services import codes, maps, zotero, zotero_write

router = APIRouter(prefix="/api/codes", tags=["codes"])


def _change(work: Callable[[], Any]) -> Any:
    """Does what the user asked, and has it sent to Zotero."""
    try:
        done = work()
    except (codes.CodeError, zotero.ZoteroError, ValueError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    zotero_write.start_sending()
    return done


def _tree(key: str = "") -> Dict[str, Any]:
    with db_session() as conn:
        return {**codes.tree(conn), "key": key}


@router.get("")
def get_codes() -> Dict[str, Any]:
    codes.first_look()
    return _tree()


class NewCode(BaseModel):
    name: str = Field(min_length=1, max_length=250)
    color: str = Field(default="", pattern=r"^(#[0-9a-f]{6})?$")
    memo: str = Field(default="", max_length=20000)


@router.post("")
def create_code(req: NewCode) -> Dict[str, Any]:
    def make() -> str:
        with db_session() as conn:
            return codes.create(conn, req.name, req.color, req.memo)

    return _tree(_change(make))


class Description(BaseModel):
    key: str
    color: Optional[str] = Field(default=None, pattern=r"^(#[0-9a-f]{6})?$")
    memo: Optional[str] = Field(default=None, max_length=20000)
    children: bool = False  # the colour goes also to the codes under it
    pinned: Optional[bool] = None


@router.patch("")
def describe_code(req: Description) -> Dict[str, Any]:
    def change() -> None:
        with db_session() as conn:
            if req.pinned is not None:
                codes.pin(conn, req.key, req.pinned)
            if req.color is not None or req.memo is not None:
                codes.describe(conn, req.key, req.color, req.memo, req.children)

    _change(change)
    return _tree(req.key)


class Rename(BaseModel):
    key: str
    to: str = Field(min_length=1, max_length=250)


@router.post("/rename")
def rename_code(req: Rename) -> Dict[str, Any]:
    """Another name or another place in the tree; with the name of one that exists, the two become one."""
    return _tree(_change(lambda: codes.rename(req.key, req.to)))


class Which(BaseModel):
    keys: List[str] = Field(min_length=1, max_length=500)


class Move(Which):
    to: str = Field(default="", max_length=250)  # empty is the first level
    join: bool = False


@router.post("/move")
def move_codes(req: Move) -> Dict[str, Any]:
    """Takes codes inside another, or makes them one with it. What they were in stays, even if empty."""
    _change(lambda: codes.move(req.keys, req.to, req.join))
    return _tree()


@router.post("/delete")
def delete_codes(req: Which) -> Dict[str, Any]:
    """Takes the codes off everything. The highlights stay."""
    _change(lambda: codes.delete(req.keys))
    return _tree()


@router.post("/undo/{edit_id}")
def undo_code(edit_id: int) -> Dict[str, Any]:
    _change(lambda: codes.undo(edit_id))
    return _tree()


class Question(BaseModel):
    every: List[str] = Field(default=[], max_length=500)
    some: List[str] = Field(default=[], max_length=500)
    none: List[str] = Field(default=[], max_length=500)
    branch: bool = True
    work_id: int = 0
    current: int = 0
    collection: str = ""
    year_from: int = 0
    year_to: int = 0


@router.post("/passages")
def find_passages(req: Question) -> Dict[str, Any]:
    """The highlights with all, some and none of these codes, by work."""
    with db_session() as conn:
        only = maps.scope(conn, req.current, req.collection, req.year_from, req.year_to)
        if req.work_id:
            only = {req.work_id} if only is None else only & {req.work_id}
        return codes.find(conn, req.every, req.some, req.none, req.branch, only)


class Marks(BaseModel):
    ids: List[int] = Field(max_length=500)


@router.post("/marks")
def read_marks(req: Marks) -> Dict[str, Any]:
    """The highlights behind a cell of the tables of codes. Changes nothing, as `/passages`."""
    with db_session() as conn:
        return codes.passages(conn, req.ids)
