import json
import sqlite3
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, Iterable, List, Optional, Sequence

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from app import language
from app.db import db_session, resolve_upload
from app.services import ai_review, answers, corrections, documents, finder, highlights, maps
from app.services.citation_engine import get_citation_universe
from app.services.documents import read_document, resolve_document
from app.services.ingestor import READABLE, slugify
from app.services.llm_provider import ai_enabled, get_settings
from app.services.zotero_sync import drop_unused_authors

router = APIRouter(prefix="/api", tags=["library"])


def _newest() -> float:
    return max(f.stat().st_mtime for f in Path(__file__).parents[1].rglob("*.py"))


_LOADED = _newest()  # Python reads its files once, while those of the interface are read at each visit

WORK_COLUMNS = """w.id, w.bib_key, w.title, w.year, w.venue, w.work_type, w.url, w.held, w.starred, w.added_at,
    w.language, w.zotero_key, w.reading_only, EXISTS (SELECT 1 FROM documents WHERE work_id = w.id AND format IN ('pdf', 'epub')) AS has_file,
    (SELECT id FROM documents WHERE work_id = w.id AND is_main = 1) AS main_document, w.declared_ref_count, w.extracted_ref_count, w.verification_status,
    COALESCE((SELECT GROUP_CONCAT(author_name, '; ') FROM
        (SELECT author_name FROM work_authors WHERE work_id = w.id ORDER BY author_order)), '') AS authors,
    (SELECT COUNT(*) FROM citation_events WHERE citing_work_id = w.id) AS cites,
    (SELECT COUNT(*) FROM citation_events WHERE cited_work_id = w.id) AS cited_by"""
SORTS = {
    "added": "w.added_at DESC, w.id DESC",
    "title": "w.title COLLATE NOCASE",
    "year_desc": "w.year DESC",
    "year_asc": "w.year",
    "cites": "cites DESC",
}


def _get_work(conn: sqlite3.Connection, work_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM works WHERE id = ?", (work_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Obra não encontrada.")
    return row


@router.get("/bootstrap")
def bootstrap(collection: str = "", accept_language: str = Header("")) -> Dict[str, Any]:
    """What every screen needs: the language, totals, those of the collection in focus, the authors, the collections, the reading sets, and whether AI is on."""
    with db_session() as conn:
        def count(sql: str, *params: Any) -> int:
            return conn.execute(f"SELECT COUNT(*) FROM {sql}", params).fetchone()[0]

        inside = maps.scope(conn, collection=collection)
        return {
            "language": language.begin(conn, accept_language),
            "outdated": _newest() > _LOADED,
            "counts": {
                "works": count("works"),
                "held": count("works WHERE held = 1"),
                "citations": count("citation_events"),
                "hypotheses": count("hypotheses"),
            },
            "in_focus": None if inside is None else {
                "key": collection,
                "works": len(inside),
                "citations": count("citation_events WHERE citing_work_id IN (SELECT value FROM json_each(?))", json.dumps(sorted(inside))),
            },
            "collections": maps.collection_tree(conn),
            "authors": [
                dict(r)
                for r in conn.execute(
                    """SELECT t.id, t.name,
                              (SELECT COUNT(DISTINCT work_id) FROM work_authors WHERE thinker_id = t.id) AS works,
                              (SELECT COUNT(*) FROM citation_events ce JOIN work_authors wa ON wa.work_id = ce.citing_work_id
                               WHERE wa.thinker_id = t.id) AS cites,
                              (SELECT COUNT(*) FROM citation_events WHERE cited_thinker_id = t.id) AS cited_by
                       FROM thinkers t ORDER BY cites DESC, cited_by DESC, t.name"""
                )
            ],
            "bundles": _bundles(conn),
            "ai": ai_enabled(get_settings(conn)),
        }


@router.get("/works")
def search_works(
    q: str = "",
    author_id: Optional[int] = None,
    bundle_id: Optional[int] = None,
    work_type: str = "",
    starred: bool = False,
    held: bool = False,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    collection: str = "",
    sort: str = "added",
    place: finder.Where = "",
    wide: bool = False,
    samples: bool = True,
) -> Dict[str, Any]:
    """
    The works that pass every filter; and the types and authors there are to choose from, which are those of the collection.
    With `q`, each says in `found` why it is here, with `samples` of its passages, and they may be sorted by `relevance`: see `finder.py`.
    """
    where: List[str] = []
    params: List[Any] = []

    def add(condition: str, *values: Any) -> None:
        where.append(condition)
        params.extend(values)

    if author_id is not None:
        add("w.id IN (SELECT work_id FROM work_authors WHERE thinker_id = ?)", author_id)
    if bundle_id is not None:
        add("w.id IN (SELECT work_id FROM bundle_items WHERE bundle_id = ?)", bundle_id)
    if work_type:
        add("w.work_type = ?", work_type)
    if starred:
        add("w.starred = 1")
    if held:
        add("w.held = 1")
    if year_from is not None:
        add("w.year >= ?", year_from)
    if year_to is not None:
        add("w.year <= ?", year_to)

    with db_session() as conn:
        inside = maps.scope(conn, collection=collection)
        works = None if inside is None else json.dumps(sorted(inside))
        if works:
            add("w.id IN (SELECT value FROM json_each(?))", works)
        found = finder.find(conn, q, place, wide)
        if found:
            add("w.id IN (SELECT value FROM json_each(?))", json.dumps([*found.answers]))
        items = [
            dict(r)
            for r in conn.execute(
                f"SELECT {WORK_COLUMNS} FROM works w WHERE {' AND '.join(where) or '1'} ORDER BY {SORTS.get(sort, SORTS['added'])}",
                params,
            )
        ]
        if found:
            if sort == "relevance":
                order = {w: n for n, w in enumerate(found.answers)}
                items.sort(key=lambda w: order[w["id"]])
            why = finder.brief(conn, found, items, samples)
            items = [{**w, "found": why[w["id"]]} for w in items]
        of_these = "(:works IS NULL OR work_id IN (SELECT value FROM json_each(:works)))"
        types = [r[0] for r in conn.execute(f"SELECT DISTINCT work_type FROM (SELECT id AS work_id, work_type FROM works) WHERE {of_these} ORDER BY 1", {"works": works})]
        authors = [r[0] for r in conn.execute(f"SELECT DISTINCT thinker_id FROM work_authors WHERE thinker_id IS NOT NULL AND {of_these}", {"works": works})]
    return {"items": items, "types": types, "author_ids": authors, "also": found.also if found else [], "suggestion": found.suggestion if found else "", "broader": found.broader if found else ""}


@router.get("/search/ready")
def prepare_search() -> Dict[str, bool]:
    """Asked for when the user goes to the field, as the first search of the day has to read all the works."""
    with db_session() as conn:
        finder.prepare(conn)
    return {"ready": True}


@router.get("/works/{work_id}/found")
def found_in_work(work_id: int, q: str, place: finder.Where = "", wide: bool = False) -> Dict[str, Any]:
    """Every passage of a work that answers to the search of the library."""
    with db_session() as conn:
        _get_work(conn, work_id)
        return finder.within(conn, work_id, q, place, wide)


@router.get("/works/{work_id}")
def get_work(work_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        _get_work(conn, work_id)
        work = dict(conn.execute(f"SELECT {WORK_COLUMNS}, w.doi FROM works w WHERE w.id = ?", (work_id,)).fetchone())
        return {
            **work,
            "people": [
                dict(r)
                for r in conn.execute("SELECT thinker_id AS id, author_name AS name, role FROM work_authors WHERE work_id = ? ORDER BY author_order, id", (work_id,))
            ],
            "documents": [
                {
                    **{k: d[k] for k in ("id", "source", "zotero_key", "format", "is_main", "status", "error")},
                    "name": PureWindowsPath(d["path"].partition(":")[2] or d["path"]).name,
                    "found": resolve_document(conn, d) is not None,
                }
                for d in conn.execute("SELECT * FROM documents WHERE work_id = ? ORDER BY is_main DESC, format != 'pdf', id", (work_id,)).fetchall()
            ],
            "undoable": corrections.undoable(conn, work_id),
            "sample": answers.sample(conn, work_id),
            "ai": ai_review.opinions_of(conn, work_id),
            "citations": [
                dict(r)
                for r in conn.execute("SELECT * FROM citation_events WHERE citing_work_id = ? ORDER BY page_num, end_pos, id", (work_id,))
            ],
            "cited_in": [
                dict(r)
                for r in conn.execute(
                    """SELECT ce.id, ce.citing_work_id AS work_id, w.title, w.year, ce.page_num, ce.printed_page, ce.quote_passage
                       FROM citation_events ce JOIN works w ON w.id = ce.citing_work_id
                       WHERE ce.cited_work_id = ? ORDER BY w.year, ce.page_num""",
                    (work_id,),
                )
            ],
        }


@router.get("/works/{work_id}/highlights")
def get_highlights(work_id: int) -> Dict[str, Any]:
    """The user's Zotero annotations in every file of the work, in reading order, and the last change made to them here."""
    with db_session() as conn:
        _get_work(conn, work_id)
        return {"items": highlights.of_work(conn, work_id), "undoable": highlights.undoable(conn, work_id)}


def _find_file(conn: sqlite3.Connection, work_id: int, document_id: Optional[int], formats: Iterable[str]) -> sqlite3.Row:
    """The chosen file, or the main one, if it is in one of these formats."""
    _get_work(conn, work_id)
    row = conn.execute(
        "SELECT * FROM documents WHERE work_id = ? AND (id = ? OR (? IS NULL AND is_main = 1))", (work_id, document_id, document_id)
    ).fetchone()
    if not row or row["format"] not in formats:
        raise HTTPException(status_code=404, detail="Esta obra não tem esse arquivo.")
    return row


@router.get("/works/{work_id}/pdf")
def get_pdf(work_id: int, document_id: Optional[int] = None) -> FileResponse:
    with db_session() as conn:
        pdf = resolve_document(conn, _find_file(conn, work_id, document_id, ["pdf"]))
    if not pdf:
        raise HTTPException(status_code=404, detail="O PDF desta obra não está no caminho indicado.")
    return FileResponse(pdf, media_type="application/pdf", content_disposition_type="inline", filename=pdf.name)


@router.post("/works/{work_id}/star")
def toggle_star(work_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        starred = not _get_work(conn, work_id)["starred"]
        conn.execute("UPDATE works SET starred = ? WHERE id = ?", (starred, work_id))
        return {"starred": starred}


@router.post("/works/{work_id}/reextract")
def reextract_work(work_id: int, document_id: Optional[int] = None) -> Dict[str, Any]:
    """Throw away a work's extracted citations and read them again, from its main file or from another one. What the user reviewed stays."""
    with db_session() as conn:
        doc = _find_file(conn, work_id, document_id, READABLE)
    if doc["status"] == "reading":
        raise HTTPException(status_code=409, detail="Esta obra já está sendo lida.")
    try:
        return read_document(doc["id"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/works/{work_id}")
def delete_work(work_id: int) -> Dict[str, Any]:
    """
    Remove a work and everything extracted from it: its citation events, its search index
    entries, the PDF uploaded for it, and any of its authors left with no other work or analysis.
    Citations of this work made by other works are kept (they just lose the link).
    Files and items in Zotero are never touched.
    """
    with db_session() as conn:
        w = _get_work(conn, work_id)
        return {"title": w["title"], **_delete(conn, [w])}


def _delete(conn: sqlite3.Connection, works: Sequence[sqlite3.Row]) -> Dict[str, Any]:
    uploads: List[str] = []
    citations = 0
    for w in works:
        work_id = w["id"]
        author_ids = [r[0] for r in conn.execute("SELECT DISTINCT thinker_id FROM work_authors WHERE work_id = ? AND thinker_id IS NOT NULL", (work_id,))]
        citations += conn.execute("SELECT COUNT(*) FROM citation_events WHERE citing_work_id = ?", (work_id,)).fetchone()[0]
        conn.execute("DELETE FROM passages_fts WHERE citing_work_id = ?", (work_id,))
        conn.execute("DELETE FROM works_fts WHERE work_id = ?", (work_id,))
        uploads += [r["path"] for r in conn.execute("SELECT path FROM documents WHERE work_id = ? AND source = 'upload'", (work_id,))]
        conn.execute("DELETE FROM works WHERE id = ?", (work_id,))  # cascades authors, citation events, bundle items, documents
        drop_unused_authors(conn, author_ids)
        if w["zotero_key"]:
            conn.execute("INSERT OR IGNORE INTO zotero_ignored (item_key) VALUES (?)", (w["zotero_key"],))

    pdf_removed = False
    for path in uploads:  # after all the works, as a file does not come back if one of them fails
        pdf = resolve_upload(path)
        if pdf and not conn.execute("SELECT 1 FROM documents WHERE source = 'upload' AND path = ?", (path,)).fetchone():
            try:
                pdf.unlink()
                pdf_removed = True
            except OSError:  # open in another program: the work still goes, the file stays
                pass
    return {"citations_removed": citations, "pdf_removed": pdf_removed}


# --------------------------------------------------------------------------- many works at once. One that is no longer here is left out


class Works(BaseModel):
    works: List[int] = Field(min_length=1)


class Starred(Works):
    starred: bool


@router.put("/works/starred")
def star_works(req: Starred) -> Dict[str, Any]:
    with db_session() as conn:
        conn.executemany("UPDATE works SET starred = ? WHERE id = ?", [(req.starred, i) for i in req.works])
        return {"starred": req.starred}


@router.post("/works/reread")
def reread_works(req: Works) -> Dict[str, Any]:
    """Puts them in the reading queue: read one by one, in the background, they do not hold the screen as `reextract_work` does."""
    queued = documents.read_again(req.works)
    with db_session() as conn:
        return {"queued": queued, "reading": documents.progress(conn)}


@router.post("/works/delete")
def delete_works(req: Works) -> Dict[str, Any]:
    """All or none, each as in `delete_work`."""
    with db_session() as conn:
        works = conn.execute("SELECT * FROM works WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(req.works),)).fetchall()
        return {"deleted": len(works), **_delete(conn, works)}


@router.get("/authors/{thinker_id}")
def get_author(thinker_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        t = conn.execute("SELECT id, name, affiliation FROM thinkers WHERE id = ?", (thinker_id,)).fetchone()
        if not t:
            raise HTTPException(status_code=404, detail="Autor não encontrado.")

        def rows(sql: str) -> List[Dict[str, Any]]:
            return [dict(r) for r in conn.execute(sql, {"t": thinker_id})]

        uni = get_citation_universe(conn, thinker_id, top_n=15)
        return {
            **dict(t),
            "works": rows(f"SELECT {WORK_COLUMNS} FROM works w WHERE w.id IN (SELECT work_id FROM work_authors WHERE thinker_id = :t) ORDER BY w.year DESC"),
            "coauthors": rows(
                """SELECT author_name AS name, thinker_id AS id, COUNT(DISTINCT work_id) AS works FROM work_authors
                   WHERE work_id IN (SELECT work_id FROM work_authors WHERE thinker_id = :t) AND thinker_id IS NOT :t
                   GROUP BY author_name ORDER BY works DESC, name"""
            ),
            "currents": rows(
                "SELECT s.id, s.name, s.color FROM schools s JOIN school_members sm ON sm.school_id = s.id WHERE sm.thinker_id = :t ORDER BY s.name"
            ),
            "most_cited": uni["nodes"],
            "cited_in": rows(
                """SELECT w.id AS work_id, w.title, w.year, COUNT(*) AS citations FROM citation_events ce
                   JOIN works w ON w.id = ce.citing_work_id WHERE ce.cited_thinker_id = :t
                   GROUP BY w.id ORDER BY citations DESC"""
            ),
            "memos": uni["memos"] + ([uni["essay"]] if uni["essay"] else []),
        }


# --------------------------------------------------------------------------- reading sets


class BundleCreate(BaseModel):
    name: str = Field(min_length=1, pattern=r"\S")
    description: str = ""


class BundleItem(BaseModel):
    work_id: int
    note: str = ""


def _bundles(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    return [
        {
            **{k: b[k] for k in ("id", "name", "description")},
            "items": [
                dict(r)
                for r in conn.execute(
                    f"""SELECT {WORK_COLUMNS}, bi.note FROM bundle_items bi JOIN works w ON w.id = bi.work_id
                        WHERE bi.bundle_id = ? ORDER BY bi.item_order, bi.id""",
                    (b["id"],),
                )
            ],
        }
        for b in conn.execute("SELECT * FROM bundles ORDER BY name").fetchall()
    ]


def _bundle(conn: sqlite3.Connection, bundle_id: int) -> Dict[str, Any]:
    for b in _bundles(conn):
        if b["id"] == bundle_id:
            return b
    raise HTTPException(status_code=404, detail="Conjunto não encontrado.")


@router.post("/bundles")
def create_bundle(req: BundleCreate) -> Dict[str, Any]:
    with db_session() as conn:
        now = datetime.now()
        cur = conn.execute(
            "INSERT INTO bundles (name, slug, description, updated_at) VALUES (?, ?, ?, ?)",
            (req.name.strip(), f"{slugify(req.name)}-{now:%Y%m%d%H%M%S%f}", req.description, f"{now:%Y-%m-%d}"),
        )
        return _bundle(conn, cur.lastrowid)


@router.delete("/bundles/{bundle_id}")
def delete_bundle(bundle_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        _bundle(conn, bundle_id)
        conn.execute("DELETE FROM bundles WHERE id = ?", (bundle_id,))
        return {"deleted": bundle_id}


@router.put("/bundles/{bundle_id}/items")
def put_bundle_item(bundle_id: int, req: BundleItem) -> Dict[str, Any]:
    """Adds a work, or changes its note when it is already there."""
    with db_session() as conn:
        _bundle(conn, bundle_id)
        _get_work(conn, req.work_id)
        key = (bundle_id, req.work_id)
        if not conn.execute("UPDATE bundle_items SET note = ? WHERE bundle_id = ? AND work_id = ?", (req.note, *key)).rowcount:
            conn.execute(
                """INSERT INTO bundle_items (bundle_id, work_id, note, section_group, item_order)
                   VALUES (?, ?, ?, '', (SELECT COALESCE(MAX(item_order), 0) + 1 FROM bundle_items WHERE bundle_id = ?))""",
                (*key, req.note, bundle_id),
            )
        return _bundle(conn, bundle_id)


@router.post("/bundles/{bundle_id}/items")
def add_bundle_items(bundle_id: int, req: Works) -> Dict[str, Any]:
    """Adds many works, in this order. One that is already there keeps its place and its note."""
    with db_session() as conn:
        _bundle(conn, bundle_id)
        conn.executemany(
            """INSERT INTO bundle_items (bundle_id, work_id, note, section_group, item_order)
               SELECT :b, id, '', '', (SELECT COALESCE(MAX(item_order), 0) + 1 FROM bundle_items WHERE bundle_id = :b)
               FROM works WHERE id = :w AND id NOT IN (SELECT work_id FROM bundle_items WHERE bundle_id = :b)""",
            [{"b": bundle_id, "w": i} for i in req.works],
        )
        return _bundle(conn, bundle_id)


@router.delete("/bundles/{bundle_id}/items/{work_id}")
def remove_bundle_item(bundle_id: int, work_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        conn.execute("DELETE FROM bundle_items WHERE bundle_id = ? AND work_id = ?", (bundle_id, work_id))
        return _bundle(conn, bundle_id)


BIBTEX_TYPES = {"article": "article", "book": "book", "chapter": "incollection", "thesis": "phdthesis"}
BIBTEX_VENUE = {"article": "journal", "book": "publisher", "chapter": "booktitle", "thesis": "school"}


@router.get("/bundles/{bundle_id}/export")
def export_bundle(bundle_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        b = _bundle(conn, bundle_id)
    markdown = [f"# {b['name']}", ""]
    bibtex = []
    for w in b["items"]:
        source = ", ".join(str(x) for x in (w["venue"], w["year"]) if x)
        markdown.append(f"- **{w['title']}** ({source}). {w['authors']}." + (f" {w['note']}" if w["note"] else ""))
        fields = {
            "title": f"{{{w['title']}}}",
            "author": w["authors"].replace("; ", " and "),
            "year": w["year"] or "",
            BIBTEX_VENUE.get(w["work_type"], "howpublished"): w["venue"],
        }
        body = ",\n".join(f"  {k} = {{{v}}}" for k, v in fields.items() if v)
        bibtex.append(f"@{BIBTEX_TYPES.get(w['work_type'], 'misc')}{{{w['bib_key']},\n{body}\n}}")
    return {"name": b["name"], "markdown": "\n".join(markdown), "bibtex": "\n\n".join(bibtex)}
