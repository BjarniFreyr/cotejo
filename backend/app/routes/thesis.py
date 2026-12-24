"""What serves the writing of the dissertation: the comparison of two groups of works, the works that are missing, the
excerpts to take away, and the review of a chapter."""

import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, List

from fastapi import APIRouter, File, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from app.db import db_session
from app.routes._scope import Coded, Counted, Scope
from app.security import MAX_DOCX_BYTES
from app.services import bridge, coverage, docx, excerpts, manuscript, maps

router = APIRouter(prefix="/api", tags=["thesis"])


def _answer(work: Callable[[sqlite3.Connection], Any]) -> Any:
    with db_session() as conn:
        try:
            return work(conn)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))


def _drawn(work: Callable[[sqlite3.Connection], Dict[str, Any]]) -> Dict[str, Any]:
    """As in the maps, with how many of its citations the user has reviewed."""
    def both(conn: sqlite3.Connection) -> Dict[str, Any]:
        drawn = work(conn)
        return {**drawn, "reviewed": maps.checked(conn, drawn)}

    return _answer(both)


@router.get("/bridge")
def compare(a: str, b: str, counted: Counted, whole: bool = False) -> Dict[str, Any]:
    """Two collections of Zotero, by their keys. With `whole`, all the rows and not only the first."""
    return _drawn(lambda conn: bridge.bridge(conn, maps.scope(conn, collection=a) or set(), maps.scope(conn, collection=b) or set(), counted.events(conn), None if whole else bridge.MOST))


@router.get("/gaps")
def gaps(scope: Scope, whole: bool = False) -> Dict[str, Any]:
    return _drawn(lambda conn: bridge.gaps(conn, *scope.of(conn), most=None if whole else bridge.MOST))


@router.get("/coverage")
def by_author(scope: Scope) -> Dict[str, Any]:
    return _drawn(lambda conn: coverage.coverage(conn, *scope.of(conn)))


# --------------------------------------------------------------------------- excerpts


class Export(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    ids: List[str] = Field(min_length=1, max_length=excerpts.MOST)
    cites: bool = False


@router.get("/excerpts")
def list_excerpts(codes: Coded, work_id: int = 0, collection: str = "", q: str = "", highlights: bool = True, passages: bool = True) -> Dict[str, Any]:
    """Of one work or, by the words or by codes, of all or of a collection."""
    if not work_id and not q.strip() and not any(codes.code):
        raise HTTPException(status_code=400, detail="Escolha uma obra, um código ou escreva um tema.")
    return _answer(lambda conn: excerpts.collect(conn, {work_id} if work_id else maps.scope(conn, collection=collection), q, highlights, passages, codes.code, codes.every))


@router.post("/excerpts/export")
def export_excerpts(req: Export) -> Response:
    if not all(i[:1] in "hc" and i[1:].isdigit() for i in req.ids):
        raise HTTPException(status_code=400, detail="Trecho desconhecido.")
    return Response(_answer(lambda conn: excerpts.export(conn, req.title.strip(), req.ids, req.cites)), media_type=docx.MIME)


# --------------------------------------------------------------------------- the review of a chapter


class Dismiss(BaseModel):
    key: str = Field(min_length=1, max_length=400)
    dismissed: bool = True


@router.get("/manuscripts")
def list_manuscripts() -> List[Dict[str, Any]]:
    return _answer(manuscript.listed)


@router.post("/manuscripts")
def review(file: UploadFile = File(...)) -> Dict[str, Any]:
    content = file.file.read(MAX_DOCX_BYTES + 1)
    if len(content) > MAX_DOCX_BYTES:
        raise HTTPException(status_code=413, detail=f"O documento passa de {MAX_DOCX_BYTES // (1024 * 1024)} MB.")
    with db_session() as conn:
        try:
            found = manuscript.review(conn, content)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return manuscript.get(conn, manuscript.save(conn, Path(file.filename or "capítulo.docx").name, found))


@router.get("/manuscripts/{manuscript_id}")
def get_review(manuscript_id: int) -> Dict[str, Any]:
    return _answer(lambda conn: manuscript.get(conn, manuscript_id))


@router.post("/manuscripts/{manuscript_id}/dismiss")
def dismiss(manuscript_id: int, req: Dismiss) -> List[str]:
    return _answer(lambda conn: manuscript.dismiss(conn, manuscript_id, req.key, req.dismissed))


@router.delete("/manuscripts/{manuscript_id}")
def forget(manuscript_id: int) -> Dict[str, Any]:
    """Forgets the review. The file of the chapter was never kept."""
    with db_session() as conn:
        return {"deleted": conn.execute("DELETE FROM manuscripts WHERE id = ?", (manuscript_id,)).rowcount}
