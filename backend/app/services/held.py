"""Which citations are in each highlight.

Highlights are a mirror of Zotero, so where they are in the text is worked out when it is asked for, and never stored in them.
A place is kept in memory while neither the highlight nor the text of the book changes: the filters by code ask for those of
all the works at once.
"""

import json
import sqlite3
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional, Tuple

from app.services import highlights
from app.services.corrections import Searchable
from app.services.documents import resolve_document
from app.services.epub import page_of_cfi
from app.services.pages import Page, Position, load_pages

Place = Tuple[Position, Position]
MARKER = 3  # characters: how far after a highlight the number of its last note may be


class Piece(NamedTuple):
    row: sqlite3.Row
    start: Position
    end: Position


def placed(row: sqlite3.Row, pages: Dict[int, Page], file: Optional[Path]) -> Optional[Piece]:
    """Where a highlight begins and ends in the text of the book."""
    first = row["page_num"] or page_of_cfi(row["position_json"])
    found = [
        (n, place) for n in (first, first + 1)
        if n in pages and (place := highlights.place_on(row, pages[n], file)) and "start" in place
    ]
    return Piece(row, (found[0][0], found[0][1]["start"]), (found[-1][0], found[-1][1]["end"])) if found else None


def main(conn: sqlite3.Connection, work_id: int) -> Optional[sqlite3.Row]:
    """The file the citations come from."""
    return conn.execute("SELECT * FROM documents WHERE work_id = ? AND is_main = 1", (work_id,)).fetchone()


# By document and reading of it: the place of each highlight, with what it was found from.
_known: Dict[int, Tuple[int, Dict[str, Tuple[Tuple[Any, ...], Optional[Place]]]]] = {}


def places(conn: sqlite3.Connection, doc: sqlite3.Row, marks: Iterable[sqlite3.Row]) -> Dict[str, Place]:
    """Where each highlight is in this file. One made in another file of the work, as in the EPUB of a book whose citations come from the PDF, is found by its words."""
    reading, known = _known.get(doc["id"], (-1, {}))
    if reading != doc["readings"]:
        known = {}
        _known[doc["id"]] = doc["readings"], known
    look = {m["zotero_key"]: tuple(m[k] for k in ("document_id", "kind", "text", "page_num", "page_label", "position_json")) for m in marks}
    missing = [m for m in marks if known.get(m["zotero_key"], (None,))[0] != look[m["zotero_key"]]]
    if missing:
        pages = load_pages(conn, doc["id"])
        if not pages:
            return {}
        by_num, file = {p.num: p for p in pages}, resolve_document(conn, doc)
        printed = {p.printed: p.num for p in reversed(pages) if p.printed}
        words: Optional[Searchable] = None
        for m in missing:
            place = None
            if m["document_id"] == doc["id"]:
                if piece := placed(m, by_num, file):
                    place = piece.start, piece.end
            else:
                words = words or Searchable(pages)
                place = words.find(m["text"], (printed.get(m["page_label"], 1), 0))
            known[m["zotero_key"]] = look[m["zotero_key"]], place
    return {key: place for key in look if (place := known[key][1])}


def inside(conn: sqlite3.Connection, document_id: int, places: Mapping[str, Place]) -> Dict[str, Tuple[List[sqlite3.Row], List[sqlite3.Row]]]:
    """
    For each place, the citations it holds, and the notes called in it where no citation was read. It holds a citation when
    it has any of its passage, or the number of its note: people highlight a part of what a note supports.
    """
    wanted = {"d": document_id, "a": min((start[0] for start, _ in places.values()), default=0), "b": max((end[0] for _, end in places.values()), default=0)}
    citations = conn.execute(
        """SELECT ce.*, n.marker_page, n.marker_start FROM citation_events ce LEFT JOIN notes n ON n.id = ce.note_id
           WHERE ce.document_id = :d AND (ce.start_page > 0 AND ce.start_page <= :b AND ce.end_page >= :a OR n.marker_page BETWEEN :a AND :b) ORDER BY ce.page_num, ce.end_pos, ce.id""",
        wanted,
    ).fetchall()
    bare = conn.execute(
        """SELECT * FROM notes n WHERE document_id = :d AND marker_page > 0 AND marker_page BETWEEN :a AND :b AND NOT EXISTS (SELECT 1 FROM citation_events WHERE note_id = n.id)
           ORDER BY marker_page, marker_start""",
        wanted,
    ).fetchall()
    on_page: Dict[int, List[sqlite3.Row]] = defaultdict(list)
    for c in citations:
        for n in {*range(c["start_page"], c["end_page"] + 1), c["marker_page"] or 0} - {0}:
            on_page[n].append(c)
    markers = [(n["marker_page"], n["marker_start"]) for n in bare]

    def holds(start: Position, end: Position, c: sqlite3.Row) -> bool:
        if c["start_page"] and start < (c["end_page"], c["end_pos"]) and (c["start_page"], c["start_pos"]) < end:
            return True
        return bool(c["marker_page"]) and start <= (c["marker_page"], c["marker_start"]) <= (end[0], end[1] + MARKER)

    found = {}
    for key, (start, end) in places.items():
        near = {c["id"]: c for n in range(start[0], end[0] + 1) for c in on_page[n]}
        first, last = bisect_right(markers, (start[0], start[1] - 1)), bisect_right(markers, (end[0], end[1] + MARKER))
        found[key] = [c for c in near.values() if holds(start, end, c)], bare[first:last]
    return found


def citations_in(conn: sqlite3.Connection, ids: Iterable[int]) -> Dict[int, List[sqlite3.Row]]:
    """
    The citations in each of these highlights, of any works. One that is not in the answer was not found in the text the
    citations come from, or that text was not read, or it is not over text: nobody knows what it holds.
    """
    of_work: Dict[int, List[sqlite3.Row]] = defaultdict(list)
    for r in conn.execute(
        """SELECT h.*, d.work_id FROM highlights h JOIN documents d ON d.id = h.document_id
           WHERE h.id IN (SELECT value FROM json_each(?)) AND h.kind IN ('highlight', 'underline')""",
        (json.dumps(list(ids)),),
    ):
        of_work[r["work_id"]].append(r)
    found: Dict[int, List[sqlite3.Row]] = {}
    for work_id, marks in of_work.items():
        doc = main(conn, work_id)
        at = places(conn, doc, marks) if doc else {}
        held = inside(conn, doc["id"], at) if at else {}
        found.update({m["id"]: held[m["zotero_key"]][0] for m in marks if m["zotero_key"] in held})
    return found
