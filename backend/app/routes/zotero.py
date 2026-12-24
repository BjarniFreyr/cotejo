from typing import Any, Dict, List

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import db_session
from app.services import documents, zotero
from app.services.llm_provider import get_settings
from app.services.zotero_sync import import_from_zotero, synchronise

router = APIRouter(prefix="/api", tags=["zotero"])

MAX_ITEMS_SHOWN = 300


class ImportRequest(BaseModel):
    items: List[str] = []
    collections: List[str] = []
    reading_only: bool = False


class PauseRequest(BaseModel):
    paused: bool


def _library(settings: Dict[str, str]) -> zotero.Library:
    try:
        return zotero.open_library(settings)
    except zotero.ZoteroError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/zotero")
def overview() -> Dict[str, Any]:
    """The collection tree, which of them are followed, and when the last synchronisation was."""
    with db_session() as conn:
        settings = get_settings(conn)
        followed = [dict(r) for r in conn.execute("SELECT key, name, reading_only FROM zotero_collections ORDER BY name COLLATE NOCASE")]
        synced = conn.execute("SELECT value FROM app_settings WHERE key = 'zotero_synced_at'").fetchone()
    library = _library(settings)
    return {
        "folder": str(zotero.folders(settings).data),
        "items": len(library.items),
        "collections": library.collections,
        "followed": followed,
        "synced_at": synced[0] if synced else "",
    }


@router.get("/zotero/items")
def items(q: str = "", collection: str = "") -> Dict[str, Any]:
    with db_session() as conn:
        settings = get_settings(conn)
        here = {r["zotero_key"]: r["id"] for r in conn.execute("SELECT zotero_key, id FROM works WHERE zotero_key != ''")}
    found = _library(settings).search(q, collection)
    return {
        "total": len(found),
        "items": [
            {
                "key": i.key,
                "title": i.title,
                "authors": "; ".join(name for name, _ in i.creators),
                "year": i.year,
                "work_type": i.work_type,
                "bib_key": i.citation_key,
                "tags": i.tags,
                "formats": [f.format for f in i.files],
                "work_id": here.get(i.key),
            }
            for i in found[:MAX_ITEMS_SHOWN]
        ],
    }


def _then_read(change: Any) -> Dict[str, Any]:
    try:
        result = change()
    except zotero.ZoteroError as e:
        raise HTTPException(status_code=400, detail=str(e))
    documents.start_reading()
    return result


@router.post("/zotero/import")
def import_works(req: ImportRequest) -> Dict[str, Any]:
    return _then_read(lambda: import_from_zotero(req.items, req.collections, req.reading_only))


@router.post("/zotero/sync")
def sync() -> Dict[str, Any]:
    return _then_read(synchronise)


@router.delete("/zotero/collections/{key}")
def unfollow(key: str) -> Dict[str, Any]:
    """Synchronising stops bringing new items of this collection. The works already here stay."""
    with db_session() as conn:
        conn.execute("DELETE FROM zotero_collections WHERE key = ?", (key,))
    return {"unfollowed": key}


# --------------------------------------------------------------------------- the reading queue


@router.get("/reading")
def reading() -> Dict[str, Any]:
    with db_session() as conn:
        return documents.progress(conn)


@router.post("/reading/pause")
def pause(req: PauseRequest) -> Dict[str, Any]:
    documents.set_paused(req.paused)
    return reading()


@router.post("/reading/retry")
def retry() -> Dict[str, Any]:
    documents.retry_errors()
    return reading()
