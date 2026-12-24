"""Highlights that are pieces of one: on the tablet, or over a break of line or page, a passage is often marked in several strokes.

`suggest` finds them: the same colour and kind, one right after the other, with nothing but spaces and punctuation
between, in the same paragraph. It only suggests. `join` makes one of each group the user accepted, as one change.
"""

import json
import re
import sqlite3
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services import highlights, maps
from app.services.codebook import key_of
from app.services.codes import codes_in
from app.services.documents import resolve_document
from app.services.epub import page_of_cfi
from app.services.held import Piece, placed
from app.services.highlights import HighlightError
from app.services.pages import Page, Position, flow, load_pages


def _pieces(conn: sqlite3.Connection, doc: sqlite3.Row, pages: Dict[int, Page], ids: Optional[Sequence[int]] = None) -> List[Piece]:
    """The highlights of a file that can be joined, in the order of the text."""
    file = resolve_document(conn, doc)
    rows = conn.execute(
        "SELECT * FROM highlights WHERE document_id = ? AND embedded = 0 AND kind IN ('highlight', 'underline') AND (? IS NULL OR id IN (SELECT value FROM json_each(?)))",
        (doc["id"], *[ids and json.dumps(list(ids))] * 2),
    )
    return sorted((p for r in rows if (p := placed(r, pages, file))), key=lambda p: (p.start, p.end))


def _zone(page: Page, offset: int) -> Tuple[int, ...]:
    """The part of a page a place is in: the running text, a note, or what is above and below."""
    for a, b in page.holes:
        if a <= offset < b:
            return page.num, a
    return () if page.body_start <= offset < page.body_end else (page.num, -1 if offset < page.body_start else -2)


def _go_together(pages: Dict[int, Page], a: Piece, b: Piece) -> bool:
    """Whether the second goes on from the first."""
    codes = [{key_of(t) for t in codes_in(json.loads(p.row["tags_json"]))} for p in (a, b)]
    if all(codes) and codes[0] != codes[1]:  # they were told apart on purpose
        return False
    if _zone(pages[a.end[0]], a.end[1] - 1) != _zone(pages[b.start[0]], b.start[1]):
        return False
    if b.start < a.end:
        return True
    if b.start[0] - a.end[0] > 1:
        return False
    around = [pages[n] for n in range(a.end[0], b.start[0] + 1) if n in pages]
    if a.end < b.start and any(c.isalnum() for c in flow(around, a.end, b.start, markers=False).text):
        return False
    return not maps.paragraph_between(around, a.end, b.start)


def _cut(pages: Dict[int, Page], a: Piece, b: Piece) -> bool:
    """Whether one sentence goes on from a piece to the next. If not, they may have been marked apart on purpose."""
    page = pages[b.start[0]]
    said = a.row["text"].rstrip() + ("" if a.end[0] != b.start[0] else page.text[a.end[1]:b.start[1]])
    return b.start < a.end or not re.search(r"[.!?…][^\w,;:]*$", said) or page.text[b.start[1]:b.end[1]].lstrip("“\"‘'(—– \n")[:1].islower()


def suggest(conn: sqlite3.Connection, work_id: int) -> List[Dict[str, Any]]:
    """The groups of highlights of a work that look like pieces of one, in the order of the book."""
    groups = []
    for doc in conn.execute("SELECT * FROM documents d WHERE work_id = ? AND EXISTS (SELECT 1 FROM highlights WHERE document_id = d.id) ORDER BY is_main DESC, id", (work_id,)).fetchall():
        pages = {p.num: p for p in load_pages(conn, doc["id"])}
        chains: List[List[Piece]] = []
        of_look: Dict[Tuple[str, str], List[Piece]] = {}  # the chain being made for each colour and kind
        for piece in _pieces(conn, doc, pages):
            look = (piece.row["kind"], piece.row["color"])
            chain = of_look.get(look)
            if chain and max(piece.end, chain[-1].end)[0] - chain[0].start[0] <= (0 if doc["format"] == "epub" else 1):
                last = max(chain, key=lambda p: p.end)
                if _go_together(pages, last, piece):
                    chain.append(piece)
                    continue
            of_look[look] = chain = [piece]
            chains.append(chain)
        for chain in chains:
            if len(chain) > 1:
                groups.append({
                    "ids": [p.row["id"] for p in chain], "document_id": doc["id"], "page_num": chain[0].start[0], "color": chain[0].row["color"],
                    "pieces": [p.row["text"] for p in chain], "cut": any(_cut(pages, a, b) for a, b in zip(chain, chain[1:])),
                })
    return groups


def join(conn: sqlite3.Connection, work_id: int, groups: Sequence[Sequence[int]]) -> Dict[str, Any]:
    """Makes one highlight of each group: the first grows to where the last ends. `left` counts the groups that could not be joined."""
    highlights._begin(conn)
    changes: Dict[str, Dict[str, Any]] = {}
    left, problem = 0, ""
    for ids in groups:
        try:
            joined = _joined(conn, work_id, ids)
        except HighlightError as e:
            left, problem = left + 1, str(e)
            continue
        if changes.keys() & joined.keys():
            raise HighlightError("O mesmo destaque está em dois grupos.")
        changes.update(joined)
    if not changes:
        raise HighlightError(problem)
    return {**highlights._record(conn, work_id, "join", changes), "left": left}


def _joined(conn: sqlite3.Connection, work_id: int, ids: Sequence[int]) -> Dict[str, Dict[str, Any]]:
    rows = [highlights._editable(conn, i) for i in dict.fromkeys(ids)]
    if len(rows) < 2 or any(r["work_id"] != work_id or r["document_id"] != rows[0]["document_id"] for r in rows):
        raise HighlightError("Escolha dois ou mais destaques do mesmo arquivo.")
    doc = conn.execute("SELECT * FROM documents WHERE id = ?", (rows[0]["document_id"],)).fetchone()
    nums = [r["page_num"] or page_of_cfi(r["position_json"]) for r in rows]
    pages = {p.num: p for p in load_pages(conn, doc["id"], min(nums), max(nums) + 1)}
    pieces = _pieces(conn, doc, pages, ids)
    if len(pieces) < len(rows):
        raise HighlightError("Não achei no texto do livro um destes destaques.")
    states = [highlights.state_of(p.row) for p in pieces]
    tags = {t for s in states for t in json.loads(s["tags_json"])}
    whole = {
        **states[0], **highlights._passage(conn, doc, pieces[0].start, max(p.end for p in pieces)),
        "comment": "\n".join(dict.fromkeys(c for s in states if (c := s["comment"].strip()))), "tags_json": json.dumps(sorted(tags), ensure_ascii=False),
    }
    return {
        p.row["zotero_key"]: {"attachment": doc["zotero_key"], "before": s, "after": whole if n == 0 else None}
        for n, (p, s) in enumerate(zip(pieces, states))
    }
