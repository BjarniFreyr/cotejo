"""The user's corrections of what was extracted, and how they outlive a new reading of the file.

`citation_events` holds only citations that count, so a rejected one leaves it. Every change is a row of
`citation_edits` with the whole citations before and after it, which is what undoing puts back.

When a file is read again, the citations the user reviewed stay as they are and the others are replaced.
Each citation knows its origins: the extracted ones it stands for, by page, note and text of the reference.
A new citation that matches an origin of something the user already dealt with is dropped, so what was
corrected does not come back wrong, and what was rejected does not come back at all.
"""

import json
import re
import sqlite3
import unicodedata
from bisect import bisect_left
from datetime import datetime
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.db import index_passages, insert_row
from app.services.pages import Flow, Page, Position, flow, load_pages, passage_text

Row = Dict[str, Any]
MAX_PASSAGE = 6000  # characters
NOWHERE = {"start_page": 0, "start_pos": 0, "end_page": 0, "end_pos": 0}


class CorrectionError(ValueError):
    """The correction cannot be made; the message is for the user."""


# --------------------------------------------------------------------------- making and undoing changes


def get(conn: sqlite3.Connection, event_id: int) -> Row:
    row = conn.execute("SELECT * FROM citation_events WHERE id = ?", (event_id,)).fetchone()
    if not row:
        raise CorrectionError("Esta citação não existe mais. Recarregue a página.")
    return dict(row)


def _write(conn: sqlite3.Connection, row: Row) -> int:
    """Saves a whole citation, whether it is there or not. What it pointed to may have been deleted since."""
    row = dict(row)
    for column, table in (("cited_work_id", "works"), ("cited_thinker_id", "thinkers"), ("document_id", "documents"), ("note_id", "notes"), ("cited_source_id", "cited_sources"), ("via_source_id", "cited_sources")):
        if row.get(column) and not conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (row[column],)).fetchone():
            row[column] = None
    event_id = row.pop("id", None)
    if event_id and conn.execute("SELECT 1 FROM citation_events WHERE id = ?", (event_id,)).fetchone():
        conn.execute(f"UPDATE citation_events SET {', '.join(f'{k} = ?' for k in row)} WHERE id = ?", [*row.values(), event_id])
        return event_id
    return insert_row(conn, "citation_events", {**row, **({"id": event_id} if event_id else {})})


def _make(conn: sqlite3.Connection, work_id: int, action: str, before: Sequence[Row], after: Sequence[Row], batch: int = 0) -> Tuple[int, List[Row]]:
    """Makes a change and records it: gives the number of the edit and the citations as they are now."""
    for event_id in {r["id"] for r in before} - {r.get("id") for r in after}:
        conn.execute("DELETE FROM citation_events WHERE id = ?", (event_id,))
    ids = [_write(conn, r) for r in after]
    after = [get(conn, i) for i in ids]
    index_passages(conn, [*ids, *(r["id"] for r in before)])
    edit_id = insert_row(conn, "citation_edits", {
        "work_id": work_id, "action": action, "batch": batch, "before_json": json.dumps(before, ensure_ascii=False), "after_json": json.dumps(after, ensure_ascii=False),
        "created_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
    })
    return edit_id, after


def _change(conn: sqlite3.Connection, work_id: int, action: str, before: Sequence[Row], after: Sequence[Row]) -> Row:
    """Makes a change in one work, and tells the screen of it. A row of `after` without an id is a new citation."""
    edit_id, after = _make(conn, work_id, action, before, after)
    ids = [r["id"] for r in after]
    return {
        "edit_id": edit_id, "changed": after, "removed": sorted({r["id"] for r in before} - set(ids)), "undoable": undoable(conn, work_id),
        "ai": _opinions_after(conn, work_id, [*before, *after]),
    }


def _opinions_after(conn: sqlite3.Connection, work_id: int, touched: Sequence[Row]) -> Row:
    """What the language model says of the notes of some citations depends on what is read in them now."""
    from app.services import ai_review  # which imports this module

    ai_review.update_opinions(conn, work_id, sorted({r["note_id"] for r in touched if r.get("note_id")}))
    return ai_review.opinions_of(conn, work_id)


def undoable(conn: sqlite3.Connection, work_id: int) -> Optional[Row]:
    """The latest correction of a work still in force."""
    row = conn.execute(
        """SELECT id, action, created_at AS at, CASE WHEN batch THEN (SELECT COUNT(*) FROM citation_edits WHERE batch = e.batch AND undone = 0) ELSE 1 END AS works
           FROM citation_edits e WHERE work_id = ? AND undone = 0 ORDER BY id DESC LIMIT 1""",
        (work_id,),
    ).fetchone()
    return dict(row) if row else None


def edits_of(conn: sqlite3.Connection, work_id: int) -> List[Row]:
    return [
        {**dict(r), "before": json.loads(r["before_json"]), "after": json.loads(r["after_json"])}
        for r in conn.execute("SELECT * FROM citation_edits WHERE work_id = ? AND undone = 0 ORDER BY id", (work_id,))
    ]


def undo(conn: sqlite3.Connection, edit_id: int) -> Row:
    """
    Puts back what a correction changed, unless a later one has changed the same citation again. One made in several works
    is undone in all of them; what it gives back is of the work of this edit.
    """
    found = conn.execute("SELECT work_id, undone, batch FROM citation_edits WHERE id = ?", (edit_id,)).fetchone()
    if not found or found["undone"]:
        raise CorrectionError("Esta correção já foi desfeita.")
    if found["batch"]:
        for other in conn.execute("SELECT id, work_id FROM citation_edits WHERE batch = ? AND undone = 0 AND id != ? ORDER BY id", (found["batch"], edit_id)).fetchall():
            _undo(conn, other["id"], other["work_id"], elsewhere=True)
    return _undo(conn, edit_id, found["work_id"], elsewhere=False)


def _undo(conn: sqlite3.Connection, edit_id: int, work_id: int, elsewhere: bool) -> Row:
    edits = edits_of(conn, work_id)
    edit = next(e for e in edits if e["id"] == edit_id)
    before, touched = edit["before"], {r["id"] for r in edit["before"] + edit["after"]}
    if any(e["id"] > edit_id and touched & {r["id"] for r in e["before"]} for e in edits):
        title = conn.execute("SELECT title FROM works WHERE id = ?", (work_id,)).fetchone()[0]
        raise CorrectionError(
            f"Em “{title}”, uma destas citações foi corrigida de novo depois. Desfaça primeiro essa correção, no Leitor." if elsewhere
            else "Esta citação foi corrigida de novo depois. Desfaça primeiro a correção mais recente."
        )
    removed = {r["id"] for r in edit["after"]} - {r["id"] for r in before}
    for event_id in removed:
        conn.execute("DELETE FROM citation_events WHERE id = ?", (event_id,))
    # The file may have been read again since, so each citation is found again in it.
    place = _Finder(conn)
    ids = [_write(conn, place.settle(r)) for r in before]
    conn.execute("UPDATE citation_edits SET undone = 1 WHERE id = ?", (edit_id,))
    index_passages(conn, touched)
    changed = [get(conn, i) for i in ids]
    return {
        "changed": changed, "removed": sorted(removed), "undoable": undoable(conn, work_id),
        "ai": _opinions_after(conn, work_id, [*edit["after"], *changed]),
    }


# --------------------------------------------------------------------------- the corrections


def _place(conn: sqlite3.Connection, document_id: int, start: Position, end: Position) -> Row:
    """The columns that follow from where a passage begins and ends."""
    if start >= end:
        raise CorrectionError("O trecho está vazio.")
    pages = load_pages(conn, document_id, start[0], end[0])
    if not pages or pages[0].num != start[0] or pages[-1].num != end[0]:
        raise CorrectionError("O texto deste arquivo ainda não foi lido. Leia as citações dele primeiro.")
    quote = passage_text(pages, start, end)
    if not quote:
        raise CorrectionError("O trecho está vazio.")
    if len(quote) > MAX_PASSAGE:
        raise CorrectionError("O trecho é grande demais. Marque só o que se apoia na citação.")
    first, last = pages[0], pages[-1]
    return {
        "document_id": document_id, "start_page": start[0], "start_pos": start[1], "end_page": end[0], "end_pos": min(end[1], len(last.text)),
        "page_num": end[0], "printed_page": last.printed_at(end[1] - 1), "quote_passage": quote,
        "context_before": passage_text([first], (first.num, max(first.body_start, start[1] - 300)), start) if start[1] > first.body_start else "",
        "context_after": passage_text([last], end, (last.num, end[1] + 300)) if end[1] < last.body_end else "",
    }


def _reviewed(row: Row, **changes: Any) -> Row:
    review = "created" if row.get("review") == "created" else changes.pop("review", "corrected")
    return {**row, **changes, "review": review, "verified": 1}


def confirm(conn: sqlite3.Connection, event_id: int) -> Row:
    row = get(conn, event_id)
    return _change(conn, row["citing_work_id"], "confirm", [row], [_reviewed(row, review="corrected" if row["review"] == "corrected" else "confirmed")])


def reject(conn: sqlite3.Connection, event_id: int, also: Sequence[int] = ()) -> Row:
    rows = [get(conn, i) for i in (event_id, *also)]
    return _change(conn, rows[0]["citing_work_id"], "reject", rows, [])


def _thinker(conn: sqlite3.Connection, name: str) -> Optional[int]:
    from app.services.ingestor import name_tokens, same_person, slugify  # which imports this module

    if not (tokens := name_tokens(name)):
        return None
    near = conn.execute("SELECT id, name FROM thinkers WHERE slug LIKE ?", (f"%{slugify(tokens[-1])}%",)).fetchall()
    same = [r["id"] for r in near if same_person(r["name"], name)]
    return same[0] if len(same) == 1 else None


def _same_cited(row: Row) -> Tuple[str, str, int]:
    return row["cited_author_name"], row["cited_title"], row["cited_year"]


def update(conn: sqlite3.Connection, event_id: int, fields: Row, everywhere: bool = False, also: Sequence[int] = ()) -> Row:
    """
    Changes which work is cited, or how. With `everywhere`, the cited work is changed in every other citation
    of the same one in this book, as a wrong reading usually repeats itself; `also` says in which others.
    """
    row = get(conn, event_id)
    changes = {k: v for k, v in fields.items() if v is not None}
    cited = {k: changes[k] for k in changes.keys() & {"cited_work_id", "cited_author_name", "cited_title", "cited_year", "cited_zotero_key", "cited_kind"}}
    if cited:
        cited = _cited(conn, {**{k: row[k] for k in ("cited_author_name", "cited_title", "cited_year", "cited_kind")}, "cited_work_id": None, "cited_zotero_key": "", **cited})
        changes.update(cited)
    before, after = [row], [_reviewed(row, **changes)]
    if (everywhere or also) and cited:
        for r in conn.execute("SELECT * FROM citation_events WHERE citing_work_id = ? AND id != ?", (row["citing_work_id"], event_id)).fetchall():
            if r["id"] in also or everywhere and _same_cited(dict(r)) == _same_cited(row):
                before.append(dict(r))
                after.append(_reviewed(dict(r), **cited))
    return _change(conn, row["citing_work_id"], "update", before, after)


IDENTITY = ("cited_work_id", "cited_author_name", "cited_title", "cited_year", "cited_zotero_key", "cited_kind")


def update_all(conn: sqlite3.Connection, event_ids: Sequence[int], fields: Row) -> Row:
    """
    Says which work is cited by many citations, in whatever works they are. It is a single correction to undo, kept as an edit
    in each work. The citations that already say so are left alone: the user has not looked at them one by one.
    """
    cited = _cited(conn, {"cited_work_id": None, "cited_zotero_key": "", "cited_year": 0, "cited_kind": "work", **{k: v for k, v in fields.items() if k in IDENTITY and v is not None}})
    by_work: Dict[int, List[Row]] = {}
    for event_id in dict.fromkeys(event_ids):
        row = get(conn, event_id)
        if any(row[k] != cited[k] for k in IDENTITY):
            by_work.setdefault(row["citing_work_id"], []).append(row)
    if not by_work:
        raise CorrectionError("Nada a corrigir: todas estas citações já dizem isso.")
    batch = 0
    for work_id, rows in by_work.items():
        edit_id, after = _make(conn, work_id, "update", rows, [_reviewed(r, **cited) for r in rows], batch)
        if not batch:
            batch = edit_id
            conn.execute("UPDATE citation_edits SET batch = id WHERE id = ?", (edit_id,))
        _opinions_after(conn, work_id, after)
    return {"edit_id": batch, "citations": sum(map(len, by_work.values())), "works": len(by_work), "example": next(iter(by_work.values()))[0]["id"]}


def _cited(conn: sqlite3.Connection, cited: Row) -> Row:
    """Completes the cited work: one of the library brings its own data."""
    from app.services.citations.identify import source_for

    if cited["cited_work_id"]:
        work = conn.execute("SELECT id, title, year, zotero_key FROM works WHERE id = ?", (cited["cited_work_id"],)).fetchone()
        if not work:
            raise CorrectionError("A obra citada não está mais no acervo.")
        author = conn.execute("SELECT thinker_id, author_name FROM work_authors WHERE work_id = ? ORDER BY author_order, id LIMIT 1", (work["id"],)).fetchone()
        return {
            "cited_work_id": work["id"], "cited_title": work["title"], "cited_year": work["year"], "cited_zotero_key": work["zotero_key"],
            "cited_author_name": author["author_name"] if author else cited["cited_author_name"], "cited_thinker_id": author["thinker_id"] if author else None,
            "cited_kind": "work", "cited_source_id": source_for(conn, "work", author["author_name"] if author else "", work["title"], work["year"], work["id"], work["zotero_key"]),
            "resolved": 1,
        }
    cited = {**cited, "cited_author_name": cited["cited_author_name"].strip(), "cited_title": cited["cited_title"].strip(), "resolved": 1}
    if not cited["cited_author_name"] or not cited["cited_title"]:
        raise CorrectionError("Informe o autor e o título da obra citada.")
    if cited["cited_zotero_key"]:
        cited["cited_kind"] = "work"
    is_work = cited["cited_kind"] == "work"
    return {
        **cited, "cited_thinker_id": _thinker(conn, cited["cited_author_name"]) if is_work else None,
        "cited_source_id": source_for(conn, cited["cited_kind"], cited["cited_author_name"], cited["cited_title"], cited["cited_year"], None, cited["cited_zotero_key"]),
    }


def resize(conn: sqlite3.Connection, event_id: int, document_id: int, start: Position, end: Position) -> Row:
    row = get(conn, event_id)
    _check_document(conn, row["citing_work_id"], document_id)
    return _change(conn, row["citing_work_id"], "resize", [row], [_reviewed(row, **_place(conn, document_id, start, end))])


def resize_as(conn: sqlite3.Connection, event_id: int, start: Position, end: Position, quote: str) -> Row:
    """The same, by somebody who had another copy of the text: the passage is where it says `quote`, near that place."""
    where = _where(conn, get(conn, event_id), start, end, quote)
    if not where:
        raise CorrectionError("Não encontrei este trecho no texto do livro. Mude-o aqui, no Leitor.")
    return resize(conn, event_id, *where)


def _where(conn: sqlite3.Connection, row: Row, start: Position, end: Position, quote: str) -> Optional[Tuple[int, Position, Position]]:
    """The document and the place where a passage is, for somebody who had another copy of the text. `row` says of which work and document."""
    row = _Finder(conn).settle({**row, "start_page": start[0], "start_pos": start[1], "end_page": end[0], "end_pos": end[1], "page_num": end[0], "quote_passage": quote})
    return (row["document_id"], (row["start_page"], row["start_pos"]), (row["end_page"], row["end_pos"])) if row["start_page"] else None


def update_as(conn: sqlite3.Connection, event_id: int, start: Position, end: Position, quote: str, fields: Row) -> Row:
    """The work and the passage of a citation in one correction, the passage as in `resize_as`."""
    where = _where(conn, get(conn, event_id), start, end, quote)
    if not where:
        raise CorrectionError("Não encontrei este trecho no texto do livro. Mude-o aqui, no Leitor.")
    return update(conn, event_id, {**fields, **_place(conn, *where)})


def split(conn: sqlite3.Connection, event_id: int, at: Optional[Position] = None) -> Row:
    """Two citations out of one: each with its part of the passage or, without `at`, both with all of it."""
    row = get(conn, event_id)
    first, second = _reviewed(row), {k: v for k, v in _reviewed(row).items() if k != "id"}
    if at:
        start, end = (row["start_page"], row["start_pos"]), (row["end_page"], row["end_pos"])
        if not start < at < end:
            raise CorrectionError("Escolha uma palavra dentro do trecho, depois da primeira.")
        first.update(_place(conn, row["document_id"], start, at))
        second.update(_place(conn, row["document_id"], at, end))
    return _change(conn, row["citing_work_id"], "split", [row], [first, second])


def merge(conn: sqlite3.Connection, event_id: int, other_id: int) -> Row:
    """One citation with the passages of two; which work is cited comes from the first."""
    row, other = get(conn, event_id), get(conn, other_id)
    if event_id == other_id or row["citing_work_id"] != other["citing_work_id"]:
        raise CorrectionError("Escolha outra citação da mesma obra.")
    origins = json.loads(row["origins_json"]) + [o for o in json.loads(other["origins_json"]) if o not in json.loads(row["origins_json"])]
    changes: Row = {"origins_json": json.dumps(origins, ensure_ascii=False)}
    placed = [r for r in (row, other) if r["start_page"]]
    if placed and len({r["document_id"] for r in placed}) == 1:
        changes.update(_place(
            conn, placed[0]["document_id"], min((r["start_page"], r["start_pos"]) for r in placed), max((r["end_page"], r["end_pos"]) for r in placed)
        ))
    if other["note_text"] and other["note_text"] not in row["note_text"]:
        changes["note_text"] = f"{row['note_text']}\n{other['note_text']}".strip()
    return _change(conn, row["citing_work_id"], "merge", [row, other], [_reviewed(row, **changes)])


def create(conn: sqlite3.Connection, work_id: int, document_id: int, start: Position, end: Position, fields: Row) -> Row:
    """A citation the program did not find, from a passage the user marked."""
    from app.services.ingestor import detect_section
    from app.services.citations.notes import section_at

    _check_document(conn, work_id, document_id)
    cited = _cited(conn, {
        "cited_work_id": None, "cited_author_name": "", "cited_title": "", "cited_year": 0, "cited_zotero_key": "", "cited_kind": "work",
        **{k: v for k, v in fields.items() if v is not None and k.startswith("cited_")},
    })
    place = _place(conn, document_id, start, end)
    note = conn.execute(  # the note called at the end of the passage, or inside it
        """SELECT * FROM notes WHERE document_id = :d AND (marker_page, marker_start) >= (:p, :a) AND (marker_page, marker_start) <= (:q, :b + 3)
           ORDER BY marker_page DESC, marker_start DESC LIMIT 1""",
        {"d": document_id, "p": start[0], "a": start[1], "q": end[0], "b": end[1]},
    ).fetchone()
    outline = json.loads(conn.execute("SELECT outline_json FROM documents WHERE id = ?", (document_id,)).fetchone()[0])
    row = {
        "citing_work_id": work_id, **cited, **place, "where_loc": "footnotes" if note else "in_text", "how_cited": "explicit",
        "stance": fields.get("stance") or "cites", "engagement_depth": fields.get("engagement_depth") or "undetermined",
        "section_name": section_at(outline, end) or detect_section(place["context_before"]),
        "note_id": note["id"] if note else None, "note_text": f"[{note['number']}] {note['text']}"[:4000] if note else "",
        "explanation": "Criada por você", "confidence": "high", "review": "created", "verified": 1,
        "origins_json": json.dumps([{"page": end[0], "pos": end[1], "note": note["number"] if note else "", "raw": ""}]),
    }
    return _change(conn, work_id, "create", [], [row])


def create_as(conn: sqlite3.Connection, work_id: int, start: Position, end: Position, quote: str, fields: Row) -> Row:
    """The same, by somebody who had another copy of the text, as in `resize_as`. It goes in the main file of the work."""
    main = conn.execute("SELECT id FROM documents WHERE work_id = ? AND is_main = 1", (work_id,)).fetchone()
    where = main and _where(conn, {"citing_work_id": work_id, "document_id": main["id"], "note_id": None, "note_text": ""}, start, end, quote)
    if not where:
        raise CorrectionError("Não encontrei este trecho no texto do livro. Crie a citação aqui, no Leitor.")
    return create(conn, work_id, *where, fields)


def create_from_note(conn: sqlite3.Connection, work_id: int, note_id: int, raw: str, fields: Row, how: str = "criada por você") -> Row:
    """A citation the program did not find in one of the notes it read. The passage is the one the note supports, if its marker was found."""
    from app.services.citations.notes import section_at, sentence_before

    note = conn.execute("SELECT n.*, d.work_id, d.outline_json FROM notes n JOIN documents d ON d.id = n.document_id WHERE n.id = ?", (note_id,)).fetchone()
    if not note or note["work_id"] != work_id:
        raise CorrectionError("Esta nota não existe mais. Recarregue a página.")
    document_id, at = note["document_id"], (note["marker_page"], note["marker_start"])
    neighbour = conn.execute("SELECT * FROM citation_events WHERE note_id = ? AND start_page > 0 ORDER BY id LIMIT 1", (note_id,)).fetchone()
    if neighbour:
        place = _place(conn, document_id, (neighbour["start_page"], neighbour["start_pos"]), (neighbour["end_page"], neighbour["end_pos"]))
    elif note["marker_page"]:
        page = load_pages(conn, document_id, at[0], at[0])[0]
        start, end = sentence_before(page.text, at[1], page.body_start)
        place = _place(conn, document_id, (at[0], start), (at[0], end)) if start < end else {}
    else:
        place, at = {}, (note["start_page"], note["start_pos"])
    if not place:
        page = load_pages(conn, document_id, at[0], at[0])[0]
        place = {**NOWHERE, "document_id": document_id, "page_num": at[0], "printed_page": page.printed_at(at[1]) if note["marker_page"] or note["kind"] == "footnote" else ""}
    row = {
        "citing_work_id": work_id, **_cited(conn, {"cited_work_id": None, "cited_zotero_key": "", "cited_year": 0, "cited_kind": "work", **{k: v for k, v in fields.items() if k in IDENTITY and v is not None}}), **place, "where_loc": "footnotes", "how_cited": "not_named",
        "stance": fields.get("stance") or "cites", "engagement_depth": fields.get("engagement_depth") or "undetermined", "section_name": (note["section"] or section_at(json.loads(note["outline_json"]), at))[:120],
        "note_id": note_id, "note_text": f"[{note['number']}] {note['text']}"[:4000], "explanation": f"Nota {note['number']} · {how}",
        "confidence": "high", "review": "created", "verified": 1,
        "origins_json": json.dumps([{"page": at[0], "pos": at[1], "note": note["number"], "raw": raw[:200]}], ensure_ascii=False),
    }
    return _change(conn, work_id, "create", [], [row])


def _check_document(conn: sqlite3.Connection, work_id: int, document_id: int) -> None:
    if not conn.execute("SELECT 1 FROM documents WHERE id = ? AND work_id = ?", (document_id, work_id)).fetchone():
        raise CorrectionError("Este arquivo não é desta obra.")


# --------------------------------------------------------------------------- after a new reading


def fold(text: str) -> str:
    """Only letters and digits, lower case and without accents: what stays the same when a file is read another way."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFD", text)).lower()


_letters = lru_cache(maxsize=None)(fold)  # of a single character


class Searchable:
    """The text of a document, to find in it a passage written a little differently."""

    def __init__(self, pages: Sequence[Page]):
        self.flow: Flow = flow(pages, markers=False)
        letters, self._index = [], []
        for i, c in enumerate(self.flow.text):
            for letter in _letters(c):
                letters.append(letter)
                self._index.append(i)
        self.text = "".join(letters)

    def _nearest(self, wanted: str, near: int) -> int:
        """Where `wanted` begins, taking the occurrence closest to `near`; -1 when it is not there."""
        before = self.text.rfind(wanted, 0, near + len(wanted))
        after = self.text.find(wanted, near)
        found = [i for i in (before, after) if i >= 0]
        return min(found, key=lambda i: abs(i - near)) if found else -1

    def find(self, passage: str, near: Position = (0, 0)) -> Optional[Tuple[Position, Position]]:
        wanted = fold(passage)
        if len(wanted) < 12:
            return None
        around = bisect_left(self._index, self.flow.index(near))
        start = self._nearest(wanted, around)
        end = start + len(wanted)
        if start < 0:  # a word may have changed in the middle: the two ends are enough, if they are about as far apart
            tail = self._nearest(wanted[-60:], around)
            if tail < 0:
                return None
            end = tail + len(wanted[-60:])
            start = self.text.rfind(wanted[:40], max(0, end - 2 * len(wanted)), end)
            start = tail if start < 0 else start
        a, b = self._index[start], self._index[end - 1] + 1
        opening, closing = re.match(r"[\W_]*", passage)[0], re.search(r"[\W_]*$", passage)[0]  # quotation marks, full stop
        if opening and self.flow.text[max(0, a - len(opening)):a] == opening:
            a -= len(opening)
        if closing and self.flow.text.startswith(closing, b):
            b += len(closing)
        return self.flow.interval(a, b)


class _Finder:
    """Finds citations again in the document their work is now read from."""

    def __init__(self, conn: sqlite3.Connection, pages: Optional[Sequence[Page]] = None, document_id: int = 0):
        self.conn = conn
        self._pages = {document_id: list(pages)} if pages is not None else {}
        self._texts: Dict[int, Searchable] = {}

    def pages(self, document_id: int) -> List[Page]:
        if document_id not in self._pages:
            self._pages[document_id] = load_pages(self.conn, document_id)
        return self._pages[document_id]

    def settle(self, row: Row, document_id: Optional[int] = None) -> Row:
        """The same citation, with the place its passage has now, or none if the passage is not there any more."""
        if not document_id:
            main = self.conn.execute("SELECT id FROM documents WHERE work_id = ? ORDER BY is_main DESC, id LIMIT 1", (row["citing_work_id"],)).fetchone()
            document_id = row["document_id"] if self.pages(row["document_id"] or 0) else main["id"] if main else 0
        pages = self.pages(document_id or 0)
        if not pages or not row["quote_passage"]:
            return row
        start, end = (row["start_page"], row["start_pos"]), (row["end_page"], row["end_pos"])
        in_place = row["document_id"] == document_id and start[0] and end[0] <= len(pages)
        if not in_place or passage_text(pages[start[0] - 1:end[0]], start, end) != row["quote_passage"]:
            if document_id not in self._texts:
                self._texts[document_id] = Searchable(pages)
            found = self._texts[document_id].find(row["quote_passage"], (row["page_num"], 0))
            row = {**row, **NOWHERE, "document_id": document_id}
            if found:
                start, end = found
                row.update(
                    start_page=start[0], start_pos=start[1], end_page=end[0], end_pos=end[1],
                    page_num=end[0], printed_page=pages[end[0] - 1].printed_at(end[1] - 1),
                )
        note = self.conn.execute("SELECT id FROM notes WHERE id = ?", (row["note_id"],)).fetchone() if row["note_id"] else None
        if not note and row["note_text"]:
            number, _, text = row["note_text"].partition("] ")
            same = self.conn.execute(
                "SELECT id FROM notes WHERE document_id = ? AND number = ? ORDER BY substr(text, 1, 40) != ?, abs(marker_page - ?) LIMIT 1",
                (document_id, number.lstrip("["), text[:40], row["page_num"]),
            ).fetchone()
            row = {**row, "note_id": same["id"] if same else None}
        return row


def how_alike(origin: Row, new: Row, claimed: Row) -> int:
    """How surely an extracted citation is the one an origin tells of: 3 to 1, or 0 when it is another."""
    if origin["note"] != new["note"]:
        return 0
    a, b = fold(origin["raw"]), fold(new["raw"])
    if a == b:
        return 3
    if min(len(a), len(b)) >= 12 and (a in b or b in a):
        return 2
    if a:  # a better way of extracting may cut the reference in another place
        return int(SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.6)
    # One the user created: the program has found it now if the same surname is in the same note or passage.
    surname = fold((claimed["cited_author_name"].split() or [""])[-1])
    here = (claimed["start_page"], claimed["start_pos"]) <= (new["page"], new["pos"]) <= (claimed["end_page"], claimed["end_pos"])
    return int(len(surname) > 2 and surname in b and (bool(origin["note"]) or here))


PASSAGE = ("document_id", "page_num", "printed_page", "start_page", "start_pos", "end_page", "end_pos", "quote_passage", "context_before", "context_after")


def reapply(conn: sqlite3.Connection, work_id: int, document_id: int, pages: Sequence[Page]) -> None:
    """Called when the citations of a work have just been extracted again: gives precedence to the user's."""
    kept = [dict(r) for r in conn.execute("SELECT * FROM citation_events WHERE citing_work_id = ? AND review != ''", (work_id,))]
    handled = kept + [r for e in edits_of(conn, work_id) for r in e["before"]]
    if not handled:
        return
    place = _Finder(conn, pages, document_id)
    resized = {r["id"] for e in edits_of(conn, work_id) if e["action"] == "resize" for r in e["after"]}
    lost: Dict[int, Row] = {}  # the user's whose passage is not in the text any more, though the reference may be
    claims: Dict[str, Tuple[Row, Row]] = {}  # by origin, so that each claims a single citation
    for n, row in enumerate(handled):
        now = place.settle(row, document_id)
        if n < len(kept) and now != row:
            _write(conn, now)
        if n < len(kept) and row["start_page"] and not now["start_page"] and row["id"] not in resized:
            lost[row["id"]] = now
        moved = now["page_num"] - row["page_num"] if now["start_page"] else 0
        for origin in json.loads(row["origins_json"]):
            claims.setdefault(json.dumps(origin, sort_keys=True), ({**origin, "page": origin["page"] + moved}, now))

    fresh = {
        r["id"]: json.loads(r["origins_json"])[0]
        for r in conn.execute("SELECT id, origins_json FROM citation_events WHERE citing_work_id = ? AND review = '' AND origins_json != '[]'", (work_id,))
    }
    pairs = sorted(
        (-likeness, abs(new["page"] - origin["page"]), abs(new["pos"] - origin["pos"]), event_id, key)
        for key, (origin, row) in claims.items()
        for event_id, new in fresh.items()
        if abs(new["page"] - origin["page"]) <= 1 and (likeness := how_alike(origin, new, row))
    )
    for _, _, _, event_id, key in pairs:  # the surest first
        if event_id in fresh and key in claims:
            for row in [r for r in lost.values() if key in {json.dumps(o, sort_keys=True) for o in json.loads(r["origins_json"])}]:
                here = conn.execute(f"SELECT {', '.join(PASSAGE)} FROM citation_events WHERE id = ?", (event_id,)).fetchone()
                _write(conn, {**lost.pop(row["id"]), **dict(here)})
            conn.execute("DELETE FROM citation_events WHERE id = ?", (event_id,))
            del fresh[event_id], claims[key]
