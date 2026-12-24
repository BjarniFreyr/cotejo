"""The codes in tables, counting highlights and not citations (which is `coded.py`).

  across    each code against the works, or the groups of them (`groups.py`)
  together  each code against the others: in the same highlight, or on the same page

The codes in the rows are those `coded.table` has in its columns: the first ones, those right under the one chosen, or the ones
chosen, and each stands also for those under it. With `each`, the rows are all the codes there, whatever their level, and each
stands only for itself. Every cell carries the ids of its highlights, in `marks`: `ids` are of citations.
"""

import json
import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Literal, NamedTuple, Optional, Sequence, Set, Tuple

from app.services import coded, held, maps
from app.services.codebook import has_codes, key_of, order
from app.services.codes import CODED, ONLY, codes_in
from app.services.groups import groups

By = Literal["work", "collection", "current"]
Page = Tuple[int, int, int]  # the file, the page and, in an EPUB, which stretch of it
STRETCH = 2000  # characters: about a page, in an EPUB, where a "page" of the file is a whole chapter


class Mark(NamedTuple):
    work: int
    keys: Set[str]


def _marks(conn: sqlite3.Connection, only: Optional[Set[int]]) -> Dict[int, Mark]:
    """All the highlights with codes, also those over pictures."""
    found = {}
    for r in conn.execute(f"SELECT h.id, h.tags_json, d.work_id FROM highlights h JOIN documents d ON d.id = h.document_id WHERE {CODED} AND {ONLY}", {"only": maps._ids(only)}):
        if keys := {key_of(t) for t in codes_in(json.loads(r["tags_json"]))}:
            found[r["id"]] = Mark(r["work_id"], keys)
    return found


def _rows(marks: Dict[int, Mark], codes: Sequence[str], each: bool) -> Dict[str, Set[int]]:
    """The codes in the rows, in order, and the highlights of each. One the user chose is there even with none."""
    found: Dict[str, Set[int]] = defaultdict(set)
    if len(codes) > 1 and not each:
        found.update({c: set() for c in codes})
    for i, mark in marks.items():
        for key in ({k for k in mark.keys if not codes or has_codes([k], codes)} if each else coded._columns(mark.keys, codes)):
            found[key].add(i)
    return {k: found[k] for k in sorted(found, key=order)}


def across(conn: sqlite3.Connection, by: By = "work", codes: Sequence[str] = (), each: bool = False, only: Optional[Set[int]] = None, inside: str = "") -> Dict[str, Any]:
    """
    Codes in the rows; works, or groups of them inside `inside`, in the columns. `share` is what part of the coded highlights of
    the column, whatever their codes, has the code: it lets a book with hundreds be compared with an article. A column where no
    code of the rows is stays, as the absence says something; a work without coded highlights does not.
    """
    marks = _marks(conn, only)
    rows = _rows(marks, codes, each)
    works = maps._works(conn, {m.work for m in marks.values()})
    if by == "work":
        columns = [{"key": str(w["id"]), "label": w["title"], "works": [w["id"]], "more": False} for w in works]
    else:
        columns = groups(conn, by, inside, {w["id"] for w in works})
    of_work: Dict[int, Set[int]] = defaultdict(set)
    for i, mark in marks.items():
        of_work[mark.work].add(i)
    within = [{i for w in c["works"] for i in of_work[w]} for c in columns]
    return {
        "highlights": len(marks), "works": works,
        "columns": [{**c, "highlights": len(ids)} for c, ids in zip(columns, within)],
        "rows": [
            {"key": key, "marks": sorted(ids), "cells": [{"column": n, "marks": sorted(both), "share": round(len(both) / len(there), 4)} for n, there in enumerate(within) if (both := ids & there)]}
            for key, ids in rows.items()
        ],
    }


def _pages(conn: sqlite3.Connection, marks: Dict[int, Mark]) -> Dict[int, Page]:
    """The page of each highlight. One of an EPUB that was not found in the text has none."""
    found: Dict[int, Page] = {}
    flowing: Dict[int, List[sqlite3.Row]] = defaultdict(list)
    for r in conn.execute("SELECT h.*, d.format FROM highlights h JOIN documents d ON d.id = h.document_id WHERE h.id IN (SELECT value FROM json_each(?))", (json.dumps(list(marks)),)):
        if r["format"] == "epub":
            flowing[r["document_id"]].append(r)
        elif r["page_num"]:
            found[r["id"]] = (r["document_id"], r["page_num"], 0)
    for document, rows in flowing.items():
        at = held.places(conn, conn.execute("SELECT * FROM documents WHERE id = ?", (document,)).fetchone(), rows)
        for r in rows:
            if place := at.get(r["zotero_key"]):
                page, offset = place[0]
                found[r["id"]] = (document, page, offset // STRETCH)
    return found


def together(conn: sqlite3.Connection, codes: Sequence[str] = (), each: bool = False, near: Literal["highlight", "page"] = "highlight", only: Optional[Set[int]] = None) -> Dict[str, Any]:
    """
    Which codes come with which. `count` is of highlights with both or, by `page`, of pages where both are, in one highlight or in
    two; there the `marks` of a cell are the highlights of either on those pages. A cell comes once, with `row` before `column`.
    Codes that come with no other are in `alone`, and `lost` are the highlights whose page is not known.
    """
    marks = _marks(conn, only)
    pages: Dict[int, Any] = _pages(conn, marks) if near == "page" else {i: i for i in marks}
    rows = _rows({i: m for i, m in marks.items() if i in pages}, codes, each)
    places = {key: {pages[i] for i in ids} for key, ids in rows.items()}
    keys = list(rows)
    pairs = [(a, b, both) for n, a in enumerate(keys) for b in keys[n + 1:] if (both := places[a] & places[b])]
    paired = {k for a, b, _ in pairs for k in (a, b)}
    shown = [k for k in keys if k in paired]
    at = {k: n for n, k in enumerate(shown)}

    def row(key: str) -> Dict[str, Any]:
        return {"key": key, "count": len(places[key]), "marks": sorted(rows[key])}

    return {
        "highlights": len(marks), "lost": len(marks) - len(pages),
        "rows": [row(k) for k in shown], "alone": [row(k) for k in keys if k not in paired],
        "cells": [{"row": at[a], "column": at[b], "count": len(both), "marks": sorted(i for i in rows[a] | rows[b] if pages[i] in both)} for a, b, both in pairs],
    }
