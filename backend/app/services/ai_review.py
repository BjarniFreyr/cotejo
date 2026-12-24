"""Compares what the citation engine read in each note with what a language model read, and keeps the differences.

Nothing here changes a citation. A difference is a suggestion the user accepts or not, and accepting is a
correction like any other, made by `corrections`:

- `agrees`: the two read the same work, without knowing of each other. It leaves the list of what is to be checked
- `fix`: the model read another author or title, or the same ones without the wrong letters
- `reject`: the model saw no source where the engine did
- `add`: the model saw a source the engine did not
"""

import json
import re
import sqlite3
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.db import insert_row
from app.services import corrections
from app.services.ai_reader import Source, is_damaged, key_of, share_in, understood
from app.services.citations.identify import Index, Known, library_index, zotero_index
from app.services.citations.references import IBID_RE, OP_CIT_RE, fold, surname_of
from app.services.citations.resolve import fits, title_words
from app.services.names import compatible, name_tokens

Row = Dict[str, Any]
NAMELESS = {"court case": "Processos judiciais", "law": "Legislação", "archive": "Arquivos e fontes oficiais"}  # as the engine calls them


@dataclass
class Opinion:
    kind: str  # agrees | fix | reject | add
    event_id: Optional[int] = None
    source: Optional[Source] = None  # what the model read there
    known: Optional[Known] = None  # the work it is, when this book cites it elsewhere or it is in the library or in Zotero


def _packed(text: str) -> str:
    return re.sub(r"[\W_]+", "", fold(text))


def _find(wanted: str, text: str, after: int = 0) -> int:
    """Where some words are in a text, both without spaces and accents; -1 when they are not there."""
    for size in (len(wanted), 18, 10):
        if len(wanted) >= min(size, 6) and (at := text.find(wanted[:size], after)) >= 0:
            return at
    return -1


def _places(sources: Sequence[Source], text: str) -> List[int]:
    """Where each source begins in the packed text of the note, in order; -1 for those that cannot be placed."""
    places, last = [], 0
    for s in sources:
        tries = (_packed(s.begins), _packed(surname_of(s.author)) if s.author else "", _packed(s.title))
        at = next((p for t in tries if t and (p := _find(t, text, last)) >= 0), -1)
        places.append(at)
        last = max(last, at)
    return places


def _same_name(a: str, b: str) -> bool:
    """Whether two authors may be the same, when either may have wrong letters."""
    if compatible(a, b):
        return True
    x, y = name_tokens(a), name_tokens(b)
    if not x or not y:
        return False
    return any(SequenceMatcher(None, p, q, autojunk=False).ratio() >= 0.8 for p in x[-1:] for q in y if len(p) > 3) or x[-1] in y and len(x[-1]) > 3 or y[-1] in x and len(y[-1]) > 3


def _same_title(a: str, b: str) -> bool:
    return max(fits(a, b), fits(b, a)) >= 0.6 or max(share_in(title_words(a)[:8], b), share_in(title_words(b)[:8], a)) >= 0.6


def _agrees(event: Row, source: Source) -> bool:
    named = _same_name(event["cited_author_name"], source.author) if source.author else True
    if source.kind != "work" and source.author and named:  # the title of a primary source is anyone's description
        return True
    if event["cited_kind"] != "work":  # its author is an archive or a newspaper, and its title the whole reference
        return named or source.kind != "work" or share_in(title_words(source.title), event["cited_title"]) >= 0.6
    titled = not source.title or _same_title(event["cited_title"], source.title)
    if not source.author:  # `Congressional Globe` is both author and title
        return titled or share_in(name_tokens(event["cited_author_name"]), source.title) == 1
    return named and titled


def _is_clean(work: Known) -> bool:
    """Whether the title is worth copying. One this book gives may have wrong letters, or a page at its end."""
    return bool(work.work_id or work.zotero_key) or not (is_damaged(work.title) or re.search(r"\bIn: ", work.title) or re.search(r"[,:]\s*[\divxlcIVXLC]+\s*[:,–—-]?\s*\d*\b[^A-Za-z]*$", work.title))


def _known(source: Source, indexes: Sequence[Index]) -> Optional[Known]:
    """The work a source is, looked for among those this book cites, those of the library and those of Zotero."""
    if not source.author or not source.title:
        return None
    for index in indexes:
        if source.form == "short":
            tokens = name_tokens(source.author)
            near = [w for w in index.by_surname.get(tokens[-1], []) if any(compatible(source.author, a) for a in w.authors) and fits(source.title, w.title) >= 0.75 and _is_clean(w)] if tokens else []
            if near:
                return max(near, key=lambda w: (bool(w.work_id), bool(w.zotero_key), len(w.title)))
        elif (found := index.match([source.author], source.title, source.year)) and _is_clean(found):
            return found
    return None


def _improves(event: Row, source: Source) -> bool:
    """Whether the model read the same reference better: whole, without the wrong letters of a scan, or as the primary source it is."""
    if event["cited_work_id"] or event["cited_zotero_key"] or event["cited_kind"] != "work":
        return False
    if source.kind != "work":
        return event["confidence"] != "high"
    if not source.author or not source.title:
        return False
    ours, theirs = f"{event['cited_author_name']} {event['cited_title']}", f"{source.author} {source.title}"
    have, given = _packed(event["cited_title"]), _packed(source.title)
    if is_damaged(ours) and not is_damaged(theirs) and _packed(ours) != _packed(theirs) and len(given) >= 0.6 * len(have):
        return True
    unnamed = re.fullmatch(r".*\(\d{4}\)", event["cited_title"]) is not None  # the engine found no title
    return event["confidence"] != "high" and (unnamed or bool(source.year and not event["cited_year"]) or given.startswith(have[:-1]) and len(given) > 1.4 * len(have))


def _has_wrong_year(event: Row, source: Source, raw: str) -> bool:
    """A doubtful citation whose year the model did not see in the reference: it may be from the sentence that follows."""
    return event["confidence"] == "low" and event["cited_year"] > 0 and source.year != event["cited_year"] and str(event["cited_year"]) in raw


def compare(note: str, events: Sequence[Row], sources: Sequence[Source], indexes: Sequence[Index] = ()) -> List[Opinion]:
    """What the model's reading of a note says of the citations the engine found in it."""
    text = _packed(note)
    places = _places(sources, text)
    ends = [min((p for p in places[i + 1:] if p > at), default=len(text) + 1) for i, at in enumerate(places)]
    opinions: List[Opinion] = []
    met = set()  # the sources the engine has too
    left: List[Tuple[Row, List[int], str]] = []
    for e in events:
        raw = (json.loads(e["origins_json"]) or [{"raw": ""}])[0]["raw"]
        packed = _packed(raw)
        at = _find(packed, text)
        # The sources that begin in the reference the engine cut, or the one it is a piece of.
        here = [i for i, p in enumerate(places) if p >= 0 and at >= 0 and (at - 2 <= p < at + len(packed) or p <= at < ends[i])]
        same = [i for i, s in enumerate(sources) if (s.author or s.title) and _agrees(e, s)]
        if same:
            i = next((i for i in same if i in here), same[0])
            met.add(i)
            if _improves(e, sources[i]):
                opinions.append(Opinion("fix", e["id"], sources[i], _known(sources[i], indexes)))
            elif not _has_wrong_year(e, sources[i], raw):
                opinions.append(Opinion("agrees", e["id"], sources[i]))
        else:
            left.append((e, here, raw))
    for e, here, raw in left:
        free = next((i for i in here if i not in met and sources[i].form != "ibid"), -1)
        if e["review"]:  # the user has said what it is
            met.update({free} - {-1})
            continue
        if any(sources[i].form == "ibid" for i in here) or IBID_RE.match(raw.strip()) or OP_CIT_RE.search(raw) and (free < 0 or not sources[free].author):
            continue  # what `ibid.` is depends on other notes, which the model has not seen
        source = sources[free] if free >= 0 else None
        if source and source.kind == "work" and source.author and (source.title or e["cited_kind"] == "work" and source.form == "short"):
            met.add(free)
            opinions.append(Opinion("fix", e["id"], source, _known(source, indexes)))
        elif not source and (e["confidence"] != "high" or is_damaged(note)):  # a chapter and its book are two citations for the engine
            opinions.append(Opinion("reject", e["id"]))
    for i, s in enumerate(sources):
        if i in met or s.form == "ibid" or s.kind != "work" or not s.author or not s.title:
            continue
        opinions.append(Opinion("add", None, s, _known(s, indexes)))
    return opinions


# --------------------------------------------------------------------------- the opinions of a work


def _cited(source: Source, known: Optional[Known], event: Optional[Row]) -> Row:
    """The columns of a citation, as the model read them or, better, as the work is known."""
    year = source.year or (event["cited_year"] if event and _same_title(event["cited_title"], source.title) else 0)
    said = {"cited_work_id": None, "cited_zotero_key": "", "cited_author_name": source.author or NAMELESS.get(source.kind, source.title), "cited_title": source.title or source.author, "cited_year": year, "cited_kind": source.kind}
    if known:
        said.update(cited_work_id=known.work_id, cited_zotero_key=known.zotero_key, cited_kind="work")
        if known.work_id or known.zotero_key or len(known.title) > len(source.title):
            said["cited_title"] = known.title
        said["cited_year"] = known.year if known.year and (known.work_id or known.zotero_key) else year or known.year
        said["cited_author_name"] = next((a for a in known.authors if _same_name(a, source.author)), source.author)
    return said


def _dismissal(note: Row, cited: Row) -> str:
    return f"{note['number']}|{_packed(note['text'])[:60]}|{_packed(cited['cited_author_name'])}|{_packed(cited['cited_title'])[:60]}"


class _Opinions:
    """Writes the opinions of the notes of one work."""

    def __init__(self, conn: sqlite3.Connection, work_id: int):
        self.conn, self.work_id = conn, work_id
        cited = conn.execute(
            """SELECT cited_title, cited_year, cited_author_name, cited_work_id, cited_zotero_key FROM citation_events
               WHERE citing_work_id = ? AND cited_kind = 'work' AND resolved = 1 AND (confidence != 'low' OR review != '') GROUP BY 1, 2, 3""",
            (work_id,),
        )
        here = Index([Known(r["cited_title"], r["cited_year"], [r["cited_author_name"]], r["cited_work_id"], r["cited_zotero_key"]) for r in cited])
        self.indexes = [i for i in (here, library_index(conn, but=work_id), zotero_index(conn, keep=float("inf"))) if i]
        self.rejected = [r for e in corrections.edits_of(conn, work_id) if e["action"] == "reject" for r in e["before"]]
        self.dismissed = {r["key"] for r in conn.execute("SELECT key FROM ai_dismissed WHERE work_id = ?", (work_id,))}

    def write(self, note: Row) -> None:
        self.conn.execute("DELETE FROM ai_opinions WHERE note_id = ?", (note["id"],))
        answer = self.conn.execute("SELECT answer FROM ai_answers WHERE key = ?", (key_of(note["text"]),)).fetchone()
        if not answer:
            return
        events = [dict(r) for r in self.conn.execute("SELECT * FROM citation_events WHERE note_id = ? AND citing_work_id = ? ORDER BY id", (note["id"], self.work_id))]
        by_id = {e["id"]: e for e in events}
        refused = [r for r in self.rejected if note["text"][:60] in r["note_text"]]
        for o in compare(note["text"], events, understood(answer["answer"], note["text"]), self.indexes):
            event = by_id.get(o.event_id or 0)
            if event and event["review"] and o.kind != "agrees":
                continue  # the user has seen it
            cited = _cited(o.source, o.known, event) if o.source and o.kind in ("fix", "add") else {}
            if o.kind == "fix" and event and all(event[k] == cited[k] for k in ("cited_author_name", "cited_title", "cited_year", "cited_kind")):
                o.kind, cited = "agrees", {}
            if o.kind == "add" and o.source and (any(_agrees(r, o.source) for r in refused) or _dismissal(note, cited) in self.dismissed):
                continue
            insert_row(self.conn, "ai_opinions", {
                "work_id": self.work_id, "note_id": note["id"], "event_id": o.event_id, "kind": o.kind,
                "cited_json": json.dumps({**cited, "begins": o.source.begins if o.source and o.kind == "add" else ""}, ensure_ascii=False) if cited else "{}",
            })


def update_opinions(conn: sqlite3.Connection, work_id: int, note_ids: Optional[Sequence[int]] = None) -> None:
    """Compares again the notes the model has read: all those of a work or, after a correction, only some."""
    if not conn.execute("SELECT 1 FROM ai_answers LIMIT 1").fetchone():
        return
    chosen = "" if note_ids is None else "AND n.id IN (SELECT value FROM json_each(:ids))"
    notes = conn.execute(
        f"SELECT n.* FROM notes n JOIN documents d ON d.id = n.document_id WHERE d.work_id = :w {chosen} ORDER BY n.id", {"w": work_id, "ids": json.dumps(note_ids)}
    ).fetchall()
    if notes:
        opinions = _Opinions(conn, work_id)
        for note in notes:
            opinions.write(dict(note))


def after_reading(conn: sqlite3.Connection, work_id: int) -> None:
    """The notes of a work are new rows after it is read again, but what the model said of the same text still counts."""
    answered = {r["key"] for r in conn.execute("SELECT key FROM ai_answers")}
    if not answered:
        return
    notes = conn.execute("SELECT n.id, n.text FROM notes n JOIN documents d ON d.id = n.document_id WHERE d.work_id = ?", (work_id,)).fetchall()
    conn.executemany("UPDATE notes SET ai_read = 1 WHERE id = ?", [(n["id"],) for n in notes if key_of(n["text"]) in answered])
    update_opinions(conn, work_id)


def opinions_of(conn: sqlite3.Connection, work_id: int) -> Row:
    """For the screen: the citations the two readings agree on, the suggestions, and how much the model has read."""
    rows = conn.execute("SELECT * FROM ai_opinions WHERE work_id = ? ORDER BY note_id, id", (work_id,)).fetchall()
    read = conn.execute(
        "SELECT COUNT(*) AS total, COALESCE(SUM(n.ai_read != 0), 0) AS read FROM notes n JOIN documents d ON d.id = n.document_id WHERE d.work_id = ?", (work_id,)
    ).fetchone()
    return {
        **dict(read), "agrees": [r["event_id"] for r in rows if r["kind"] == "agrees"],
        "suggestions": [{**{k: r[k] for k in ("id", "note_id", "event_id", "kind")}, "cited": json.loads(r["cited_json"])} for r in rows if r["kind"] != "agrees"],
    }


def _opinion(conn: sqlite3.Connection, opinion_id: int) -> Row:
    row = conn.execute("SELECT * FROM ai_opinions WHERE id = ?", (opinion_id,)).fetchone()
    if not row:
        raise corrections.CorrectionError("Esta sugestão não vale mais. Recarregue a página.")
    return {**dict(row), "cited": json.loads(row["cited_json"])}


def accept(conn: sqlite3.Connection, opinion_id: int, everywhere: bool = False) -> Row:
    """Makes the correction the model suggests; with `everywhere`, also in the citations with the same mistake and the same suggestion."""
    o = _opinion(conn, opinion_id)
    begins = o["cited"].pop("begins", "")
    also = _alike(conn, o) if everywhere and o["event_id"] else []
    if o["kind"] == "add":
        return corrections.create_from_note(conn, o["work_id"], o["note_id"], begins, o["cited"], "lida pela IA e aceita por você")
    if o["kind"] == "reject":
        return corrections.reject(conn, o["event_id"], also=also)
    return corrections.update(conn, o["event_id"], o["cited"], also=also)


def _alike(conn: sqlite3.Connection, opinion: Row) -> List[int]:
    wrong = corrections.get(conn, opinion["event_id"])
    same = conn.execute(
        """SELECT o.event_id FROM ai_opinions o JOIN citation_events ce ON ce.id = o.event_id
           WHERE o.work_id = ? AND o.kind = ? AND o.id != ? AND o.cited_json = ? AND ce.cited_author_name = ? AND ce.cited_title = ? AND ce.review = ''""",
        (opinion["work_id"], opinion["kind"], opinion["id"], opinion["cited_json"], wrong["cited_author_name"], wrong["cited_title"]),
    )
    return [r["event_id"] for r in same]


def dismiss(conn: sqlite3.Connection, opinion_id: int) -> int:
    """An addition the user does not want. The other suggestions go away when the citation is confirmed."""
    o = _opinion(conn, opinion_id)
    note = dict(conn.execute("SELECT * FROM notes WHERE id = ?", (o["note_id"],)).fetchone())
    conn.execute("INSERT OR IGNORE INTO ai_dismissed (work_id, key) VALUES (?, ?)", (o["work_id"], _dismissal(note, o["cited"])))
    conn.execute("DELETE FROM ai_opinions WHERE id = ?", (opinion_id,))
    return int(o["work_id"])
