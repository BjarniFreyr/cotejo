"""Checking while reading: of the citations of a book, only those in what the user highlighted need to be checked.

  within       the citations in each highlight, and the notes called inside it where none was read
  left, close  what is missing for a work to be closed: highlights without a code, citations not checked in those that
               have one, and changes that Zotero has not received
  cited        the works most cited in the library, with the ways each was written, to correct in all the works at once

`held.py` says which citations are in each highlight.

A closed work reopens by itself. `closings` keeps how its highlights and the citations in them were, and `closed` compares: it
is closed while nothing is different, so undoing a change closes it again. The places of the coded highlights are kept with
that, because finding them again in every closed work would take too long for a list. A new reading brings them up to date.
"""

import hashlib
import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from app.language import say
from app.services import bridge, corrections, held, highlights
from app.services.citations.identify import Index
from app.services.codebook import is_code, key_of
from app.services.corrections import CorrectionError, fold
from app.services.names import compatible, name_tokens, strip_accents

Row = Dict[str, Any]


# --------------------------------------------------------------------------- what is in the highlights


def _marks(conn: sqlite3.Connection, work_id: int) -> List[sqlite3.Row]:
    """The highlights over the text of a work, in any of its files."""
    return conn.execute(
        "SELECT h.* FROM highlights h JOIN documents d ON d.id = h.document_id WHERE d.work_id = ? AND h.kind IN ('highlight', 'underline') ORDER BY h.document_id, h.sort_index, h.id", (work_id,)
    ).fetchall()


def _codes(row: Mapping[str, Any]) -> List[str]:
    return sorted({key_of(t) for t in json.loads(row["tags_json"]) if is_code(t)})


def _note_key(number: str, text: str) -> str:
    return f"{number}|{fold(text[:200])[:60]}"


def _comments(conn: sqlite3.Connection, work_id: int) -> Set[str]:
    """The notes the user has already dealt with: said to be only a comment, or whose citations were all rejected."""
    said = {r["key"] for r in conn.execute("SELECT key FROM comment_notes WHERE work_id = ?", (work_id,))}
    for e in corrections.edits_of(conn, work_id):
        for r in e["before"] if e["action"] == "reject" else ():
            number, _, text = r["note_text"].partition("] ")
            said.add(_note_key(number.lstrip("["), text))
    return said


def within(conn: sqlite3.Connection, work_id: int) -> Row:
    """
    What there is to check in the highlights of a work: `marks` has, by highlight, the ids of its `citations` and of the
    notes `missed`; `notes`, those notes; and `closing`, what is missing to close the work.
    """
    marks, doc = _marks(conn, work_id), held.main(conn, work_id)
    places = held.places(conn, doc, marks) if doc and marks else {}
    inside = held.inside(conn, doc["id"], places) if doc and places else {}
    comments = _comments(conn, work_id)
    notes = {n["id"]: n for _, missed in inside.values() for n in missed}
    return {
        "marks": {m["id"]: {"citations": [c["id"] for c in found[0]], "missed": [n["id"] for n in found[1]]} for m in marks if any(found := inside.get(m["zotero_key"], ((), ())))},
        "unplaced": [m["id"] for m in marks if m["zotero_key"] not in places] if doc and doc["status"] == "read" else [],
        "notes": [
            {**{k: n[k] for k in ("id", "number", "text", "marker_page", "marker_start")}, "is_comment": _note_key(n["number"], n["text"]) in comments}
            for n in sorted(notes.values(), key=lambda n: (n["marker_page"], n["marker_start"]))
        ],
        "closing": {**_left(conn, work_id, marks, inside), **closed(conn, [work_id]).get(work_id, {"closed_at": "", "reopened": ""})},
    }


def set_comment(conn: sqlite3.Connection, work_id: int, note_id: int, is_comment: bool) -> None:
    note = conn.execute("SELECT n.* FROM notes n JOIN documents d ON d.id = n.document_id WHERE n.id = ? AND d.work_id = ?", (note_id, work_id)).fetchone()
    if not note:
        raise CorrectionError("Esta nota não existe mais. Recarregue a página.")
    key = (work_id, _note_key(note["number"], note["text"]))
    conn.execute("INSERT OR IGNORE INTO comment_notes (work_id, key) VALUES (?, ?)" if is_comment else "DELETE FROM comment_notes WHERE work_id = ? AND key = ?", key)


# --------------------------------------------------------------------------- closing a work


def _unsent(conn: sqlite3.Connection, work_id: int) -> int:
    return conn.execute("SELECT COUNT(*) FROM highlight_queue WHERE attachment_key IN (SELECT zotero_key FROM documents WHERE work_id = ? AND zotero_key != '')", (work_id,)).fetchone()[0]


def _left(conn: sqlite3.Connection, work_id: int, marks: Sequence[sqlite3.Row], inside: Mapping[str, Tuple[List[sqlite3.Row], List[sqlite3.Row]]]) -> Row:
    coded = {m["zotero_key"] for m in marks if _codes(m)}
    return {
        "marks": len(marks),
        "uncoded": [m["id"] for m in marks if m["zotero_key"] not in coded and not m["embedded"]],  # Zotero does not let the others have codes
        "pending": sorted({c["id"] for key, (citations, _) in inside.items() if key in coded for c in citations if not c["review"]}),
        "unsent": _unsent(conn, work_id),
        "reading": bool(conn.execute("SELECT 1 FROM documents WHERE work_id = ? AND status IN ('pending', 'reading')", (work_id,)).fetchone()),
    }


def _seal(*said: Any) -> str:
    return hashlib.sha1(json.dumps(said, ensure_ascii=False).encode()).hexdigest()[:16]


def _look(mark: sqlite3.Row) -> str:
    return _seal(mark["kind"], mark["color"], mark["text"], mark["comment"])


def _said(c: sqlite3.Row) -> str:
    """What the user checked in a citation. Which work it is of the library is left out, as it may be found later."""
    return _seal(c["cited_kind"], c["cited_author_name"], c["cited_title"], c["cited_year"], c["stance"], c["engagement_depth"], c["quote_passage"])


def _cited_in(conn: sqlite3.Connection, document_id: int, places: Mapping[str, Sequence[Any]]) -> Dict[str, str]:
    inside = held.inside(conn, document_id, {key: (tuple(start), tuple(end)) for key, (start, end) in places.items()}) if places else {}
    return {str(c["id"]): _said(c) for citations, _ in inside.values() for c in citations}


def close(conn: sqlite3.Connection, work_id: int) -> None:
    highlights._begin(conn)
    left = within(conn, work_id)["closing"]
    if not left["marks"]:
        raise CorrectionError("Esta obra ainda não tem destaques.")
    if left["uncoded"] or left["pending"] or left["unsent"] or left["reading"]:
        raise CorrectionError("Ainda falta algo para fechar esta obra. Recarregue a página para ver o quê.")
    marks, doc = _marks(conn, work_id), held.main(conn, work_id)
    places = held.places(conn, doc, [m for m in marks if _codes(m)]) if doc else {}
    state = {
        "marks": {m["zotero_key"]: _look(m) for m in marks}, "codes": {m["zotero_key"]: _codes(m) for m in marks},
        "document": doc["id"] if doc else 0, "places": places, "cited": _cited_in(conn, doc["id"], places) if doc else {},
    }
    conn.execute("INSERT OR REPLACE INTO closings (work_id, closed_at, state_json) VALUES (?, ?, ?)", (work_id, f"{datetime.now():%Y-%m-%d %H:%M:%S}", json.dumps(state, ensure_ascii=False)))


def reopen(conn: sqlite3.Connection, work_id: int) -> None:
    conn.execute("DELETE FROM closings WHERE work_id = ?", (work_id,))


def _count(n: int, one: str, many: str) -> List[str]:
    return [f"{n} {say(one if n == 1 else many)}"] if n else []


def _differences(conn: sqlite3.Connection, work_id: int, state: Row) -> List[str]:
    marks = {m["zotero_key"]: m for m in _marks(conn, work_id)}
    before, codes = state["marks"], state["codes"]
    both = marks.keys() & before.keys()
    cited = _cited_in(conn, state["document"], state["places"])
    return [
        *_count(len(marks.keys() - before.keys()), "destaque novo", "destaques novos"),
        *_count(len(before.keys() - marks.keys()), "destaque excluído", "destaques excluídos"),
        *_count(sum(_look(marks[k]) != before[k] or _codes(marks[k]) != codes[k] for k in both), "destaque mudou", "destaques mudaram"),
        *_count(len(cited.keys() - state["cited"].keys()), "citação nova em trecho codificado", "citações novas em trechos codificados"),
        *_count(len(state["cited"].keys() - cited.keys()), "citação a menos em trecho codificado", "citações a menos em trechos codificados"),
        *_count(sum(cited[k] != state["cited"][k] for k in cited.keys() & state["cited"].keys()), "citação mudou", "citações mudaram"),
        *_count(_unsent(conn, work_id), "mudança por enviar ao Zotero", "mudanças por enviar ao Zotero"),
    ]


def closed(conn: sqlite3.Connection, only: Optional[Iterable[int]] = None) -> Dict[int, Row]:
    """The works the user closed: when, and, for those that are open again, why."""
    rows = conn.execute("SELECT * FROM closings WHERE ? IS NULL OR work_id IN (SELECT value FROM json_each(?))", [None if only is None else json.dumps(list(only))] * 2).fetchall()
    return {r["work_id"]: {"closed_at": r["closed_at"], "reopened": ", ".join(_differences(conn, r["work_id"], json.loads(r["state_json"])))} for r in rows}


def _update(conn: sqlite3.Connection, work_id: int, state: Row) -> None:
    conn.execute("UPDATE closings SET state_json = ? WHERE work_id = ?", (json.dumps(state, ensure_ascii=False), work_id))


def after_reading(conn: sqlite3.Connection, work_id: int) -> None:
    """The text of a work was read again: the highlights of a closed one may be in other places of it, or in another file."""
    row = conn.execute("SELECT state_json FROM closings WHERE work_id = ?", (work_id,)).fetchone()
    doc = held.main(conn, work_id)
    if row and doc:
        state = json.loads(row[0])
        _update(conn, work_id, {**state, "document": doc["id"], "places": held.places(conn, doc, [m for m in _marks(conn, work_id) if state["codes"].get(m["zotero_key"])])})


def follow_codes(conn: sqlite3.Connection, changes: Mapping[str, Mapping[str, List[str]]]) -> None:
    """A code was renamed, joined or deleted everywhere, which says nothing of whether each work is done: the closed ones stay so."""
    for row in conn.execute("SELECT work_id, state_json FROM closings").fetchall() if changes else ():
        state = json.loads(row["state_json"])
        moved = {}
        for key in changes.keys() & state["codes"].keys():
            before, after = (sorted({key_of(t) for t in changes[key][side] if is_code(t)}) for side in ("before", "after"))
            if state["codes"][key] == before and after:
                moved[key] = after
        if moved:
            _update(conn, row["work_id"], {**state, "codes": {**state["codes"], **moved}})


# --------------------------------------------------------------------------- by cited work

MOST = 200
NEAR = 12


def _tokens(text: str) -> List[str]:
    return strip_accents(text).lower().split()


def _reviewed(conn: sqlite3.Connection) -> Set[int]:
    return {r[0] for r in conn.execute("SELECT id FROM citation_events WHERE review != ''")}


def _summary(source: Any, reviewed: Set[int]) -> Row:
    row = source.row()
    return {**row, "checked": sum(i in reviewed for i in row["ids"]), "spellings": len({s[1:] for s in source.spellings})}


def most_cited(conn: sqlite3.Connection, q: str = "") -> Row:
    """The works most cited, by how many works cite them. What was written in two ways and is surely one comes as one."""
    wanted, reviewed = _tokens(q), _reviewed(conn)
    sources = bridge.gather(conn, None)
    if wanted:
        sources = [s for s in sources if any(all(w in text for w in wanted) for text in (" ".join(_tokens(f"{a} {t} {y or ''}")) for _, a, t, y in s.spellings))]
    sources.sort(key=lambda s: (-s.size[0], -s.size[1], s.name[1]))
    return {"total": len(sources), "sources": [_summary(s, reviewed) for s in sources[:MOST]]}


def cited_work(conn: sqlite3.Connection, event_id: int) -> Row:
    """
    The work a citation is of, with every way it was written, and other works that may be the same. It is asked for by one of
    its citations, as its own key changes when it is corrected.
    """
    sources, reviewed = bridge.gather(conn, None), _reviewed(conn)
    source = next((s for s in sources if any(event_id in ids for ids in s.ids.values())), None)
    if not source:
        raise LookupError("Esta obra citada não está mais aqui. Recarregue a lista.")
    citing = {i: work for work, ids in source.ids.items() for i in ids}
    author, title, year = source.name

    def alike(other: Any) -> float:
        name, other_title, other_year = other.name
        if not compatible(author, name) and strip_accents(author).lower() != strip_accents(name).lower():
            return 0
        return Index.likeness(title, other_title) + (0.2 if year and year == other_year else 0)

    surname = name_tokens(author)[-1:]
    near = sorted(((alike(s), s) for s in sources if s is not source and name_tokens(s.name[0])[-1:] == surname), key=lambda x: (-x[0], x[1].name[1]))
    return {
        **_summary(source, reviewed),
        "spellings": [
            {"key": key, "author": a, "title": t, "year": y, "ids": ids, "works": len({citing[i] for i in ids}), "checked": sum(i in reviewed for i in ids)}
            for (key, a, t, y), ids in sorted(source.spellings.items(), key=lambda s: (-len(s[1]), s[0][2]))
        ],
        "near": [{**_summary(s, reviewed), "likeness": round(score, 2)} for score, s in near[:NEAR] if score >= 0.5],
    }
