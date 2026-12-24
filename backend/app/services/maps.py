"""The maps drawn from `citation_events`. Every point of a map carries the ids of its citations, so that any of them can be
read, with its passage, and opened in the Reader.

  focus          one citation and those tied to it: the same note, the same paragraph, the same work cited
  book           the chapters of a book against what it cites
  network        which works of the library cite which
  ages           the year of each work against the years of what it cites
  cross_readings what several works cite, to compare what each says of it
  sources        the primary sources, by archive, fund, series and box

Two things limit a map: `only`, the works that cite, as `scope` finds them, and `events`, the citations that count, as those in
the highlights with a code (`coded.py`) or the ones the user has checked (`kept`). None is no limit.
"""

import html
import json
import re
import sqlite3
from collections import Counter, defaultdict
from statistics import median
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.language import say
from app.services import currents, primary_sources
from app.services.citations.notes import Line, lines_of
from app.services.names import strip_accents
from app.services.pages import Page, Position, load_pages

# What makes two citations of the same work, whoever cites it: the work here, the item in Zotero, or the record of the source.
CITED = """CASE WHEN ce.cited_work_id THEN 'w' || ce.cited_work_id WHEN ce.cited_zotero_key != '' THEN 'z' || ce.cited_zotero_key
    WHEN ce.cited_source_id THEN 's' || ce.cited_source_id ELSE 't' || lower(ce.cited_author_name || '|' || ce.cited_title) END"""
RAW = "COALESCE(json_extract(ce.origins_json, '$[0].raw'), '') AS raw"
AUTHOR = "COALESCE((SELECT author_name FROM work_authors WHERE work_id = w.id ORDER BY author_order, id LIMIT 1), '') AS author"
PASSAGE = """ce.id, ce.citing_work_id AS work_id, ce.cited_author_name, ce.cited_title, ce.cited_year, ce.cited_kind, ce.stance, ce.page_num, ce.printed_page,
    ce.section_name, ce.quote_passage, ce.context_before, ce.context_after, ce.note_text, ce.review"""


# --------------------------------------------------------------------------- which works


def scope(conn: sqlite3.Connection, current: int = 0, collection: str = "", year_from: int = 0, year_to: int = 0) -> Optional[Set[int]]:
    """The works a map is limited to: by the current of an author, by Zotero collection and by year. None when all count."""
    chosen: Optional[Set[int]] = None

    def only(sql: str, params: Sequence[Any]) -> None:
        nonlocal chosen
        found = {r[0] for r in conn.execute(sql, params)}
        chosen = found if chosen is None else chosen & found

    if current:
        only(
            """SELECT wa.work_id FROM work_authors wa JOIN school_members sm ON sm.thinker_id = wa.thinker_id
               WHERE sm.school_id IN (SELECT value FROM json_each(?))""",
            (json.dumps(sorted(currents.descendants(conn, current))),),
        )
    if collection:
        only(
            """WITH RECURSIVE inside(key) AS (SELECT ? UNION SELECT c.key FROM collections c JOIN inside i ON c.parent_key = i.key)
               SELECT work_id FROM collection_works WHERE collection_key IN (SELECT key FROM inside)""",
            (collection,),
        )
    if year_from or year_to:
        only("SELECT id FROM works WHERE year BETWEEN ? AND ?", (year_from or 1, year_to or 9999))
    return chosen


def kept(conn: sqlite3.Connection, reviewed: bool = False, stance: str = "") -> Optional[Set[int]]:
    """The citations the user has checked, those with a stance, or those with both. None when all count."""
    if not reviewed and not stance:
        return None
    return {r[0] for r in conn.execute("SELECT id FROM citation_events WHERE (NOT ? OR review != '') AND ? IN ('', stance)", (reviewed, stance))}


def collection_tree(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    """The collections with works of ours, each after the one it is in, and how many works it has with those inside it."""
    rows = {r["key"]: dict(r) for r in conn.execute("SELECT * FROM collections")}
    direct: Dict[str, Set[int]] = defaultdict(set)
    for r in conn.execute("SELECT * FROM collection_works"):
        key = r["collection_key"]
        while key in rows:
            direct[key].add(r["work_id"])
            key = rows[key]["parent_key"]
    children: Dict[Optional[str], List[str]] = defaultdict(list)
    for key in sorted(rows, key=lambda k: strip_accents(rows[k]["name"]).lower()):
        parent = rows[key]["parent_key"]
        children[parent if parent in rows else None].append(key)
    collections: List[Dict[str, Any]] = []

    def walk(parent: Optional[str], level: int) -> None:
        for key in children[parent]:
            collections.append({"key": key, "name": rows[key]["name"], "level": level, "works": len(direct[key])})
            walk(key, level + 1)

    walk(None, 0)
    return collections


def filters(conn: sqlite3.Connection) -> Dict[str, Any]:
    """What the maps can be limited to."""
    years = conn.execute("SELECT MIN(year), MAX(year) FROM works WHERE year > 0").fetchone()
    return {"collections": collection_tree(conn), "currents": currents.list_tree(conn), "years": [years[0] or 0, years[1] or 0]}


def _ids(only: Optional[Set[int]]) -> Optional[str]:
    return None if only is None else json.dumps(sorted(only))


IN_SCOPE = """(:only IS NULL OR ce.citing_work_id IN (SELECT value FROM json_each(:only)))
    AND (:events IS NULL OR ce.id IN (SELECT value FROM json_each(:events)))"""


def limits(only: Optional[Set[int]], events: Optional[Set[int]] = None) -> Dict[str, Any]:
    """The parameters of `IN_SCOPE`."""
    return {"only": _ids(only), "events": _ids(events)}


def _works(conn: sqlite3.Connection, ids: Iterable[int]) -> List[Dict[str, Any]]:
    return [
        dict(r)
        for r in conn.execute(f"SELECT w.id, w.title, w.year, {AUTHOR} FROM works w WHERE w.id IN (SELECT value FROM json_each(?)) ORDER BY w.year, w.title", (json.dumps(sorted(set(ids))),))
    ]


def passages(conn: sqlite3.Connection, ids: Sequence[int]) -> Dict[str, Any]:
    """The citations behind a point of a map, in the order of the books, and the works they are in."""
    rows = [
        dict(r)
        for r in conn.execute(
            f"""SELECT {PASSAGE} FROM citation_events ce JOIN works w ON w.id = ce.citing_work_id
                WHERE ce.id IN (SELECT value FROM json_each(?)) ORDER BY w.year, w.id, ce.page_num, ce.end_pos, ce.id""",
            (json.dumps(list(ids)),),
        )
    ]
    return {"works": _works(conn, (r["work_id"] for r in rows)), "passages": rows}


def checked(conn: sqlite3.Connection, drawn: Any) -> Dict[str, int]:
    """How many of the citations a map shows the user has reviewed. The others are as the program read them."""
    ids: Set[int] = set()

    def walk(part: Any) -> None:
        if isinstance(part, dict):
            ids.update(part.get("ids", ()))
            part = part.values()
        elif not isinstance(part, list):
            return
        for inside in part:
            if isinstance(inside, (dict, list)):
                walk(inside)

    walk(drawn)
    return {"citations": len(ids), "checked": sum(r[0] in ids for r in conn.execute("SELECT id FROM citation_events WHERE review != ''"))}


# --------------------------------------------------------------------------- one citation


def _begins(line: Line, before: Optional[Line], after: Optional[Line]) -> bool:
    """Whether a line of a PDF begins a paragraph, by its indentation, the space above it, or the last line having been short."""
    if before is None or not line.words or not before.words:
        return False
    em = line.size or 10
    same_page = before.page == line.page
    beside = same_page and line.y0 < before.y0 - em  # the next column
    if same_page and not beside and line.y0 - before.y0 > 2.1 * max(em, before.size):
        return True
    margin = after.x0 if after and after.words and after.page == line.page and abs(after.x0 - line.x0) < 6 * em else before.x0
    if 0.8 * em < line.x0 - margin < 6 * em and (beside or not same_page or line.x0 - before.x0 > 0.8 * em or before.x0 - margin > 0.8 * em):
        return True
    # In a text without indentation, a paragraph ends in a full stop well before the margin.
    widest = max((n.x1 for n in (line, after) if n and n.words), default=line.x1)
    return same_page and not beside and before.x1 < widest - 6 * em and before.text.rstrip()[-1:] in ".!?”\"’:" and line.text.lstrip()[:1].isupper()


def paragraph_at(pages: Sequence[Page], at: Position) -> Tuple[Position, Position]:
    """The paragraph a place is in. `pages` are the page and its neighbours, as a paragraph may go on in the next one."""
    page = next((p for p in pages if p.num == at[0]), None)
    if page is None:
        return at, at
    if page.is_flow:  # in an EPUB each paragraph is a line
        start = page.text.rfind("\n", 0, at[1]) + 1
        end = page.text.find("\n", at[1])
        return (page.num, start), (page.num, end if end >= 0 else len(page.text))
    lines = [n for p in pages for n in lines_of(p) if not any(a <= n.start < b for a, b in p.holes)]
    here = max((i for i, n in enumerate(lines) if (n.page, n.start) <= at), default=0)
    if not lines:
        return at, at

    def begins(i: int) -> bool:
        return _begins(lines[i], lines[i - 1] if i else None, lines[i + 1] if i + 1 < len(lines) else None)

    first = here
    while first > 0 and here - first < 80 and not begins(first):
        first -= 1
    last = here
    while last + 1 < len(lines) and last - here < 80 and not begins(last + 1):
        last += 1
    return (lines[first].page, lines[first].start), (lines[last].page, lines[last].end)


def paragraph_between(pages: Sequence[Page], after: Position, until: Position) -> bool:
    """Whether a paragraph begins between two places. `pages` are those of both."""
    if any(p.is_flow for p in pages):
        return after[0] != until[0] or any("\n" in p.text[after[1]:until[1]] for p in pages if p.num == after[0])
    lines = [n for p in pages for n in lines_of(p) if p.body_start <= n.start < p.body_end and not any(a <= n.start < b for a, b in p.holes)]
    return any(
        _begins(n, lines[i - 1] if i else None, lines[i + 1] if i + 1 < len(lines) else None)
        for i, n in enumerate(lines) if after <= (n.page, n.start) <= until
    )


def start_of(conn: sqlite3.Connection, work_id: int) -> Optional[int]:
    """Where to begin in a book nobody chose a citation of: the first one, of the work it cites most, whose passage was found."""
    row = conn.execute(
        f"""SELECT COALESCE(MIN(CASE WHEN ce.start_page > 0 THEN ce.id END), MIN(ce.id)) FROM citation_events ce WHERE ce.citing_work_id = ? AND ce.cited_kind = 'work' AND ce.where_loc != 'reference_list'
            GROUP BY {CITED} ORDER BY COUNT(*) DESC, 1 LIMIT 1""",
        (work_id,),
    ).fetchone()
    return row[0] if row else None


def focus(conn: sqlite3.Connection, event_id: int) -> Dict[str, Any]:
    """A citation and those tied to it. One that is tied in two ways comes only in the closer: note, paragraph, same work."""
    centre = conn.execute(
        f"SELECT {PASSAGE}, ce.note_id, ce.document_id, ce.start_page, ce.end_page, ce.end_pos, {CITED} AS cited FROM citation_events ce WHERE ce.id = ?", (event_id,)
    ).fetchone()
    if not centre:
        raise LookupError("Esta citação não existe mais. A obra pode ter sido lida de novo.")
    taken = {event_id}

    def tied(condition: str, **params: Any) -> List[Dict[str, Any]]:
        found = [
            dict(r)
            for r in conn.execute(f"SELECT {PASSAGE} FROM citation_events ce WHERE ce.citing_work_id = :work AND {condition} ORDER BY ce.page_num, ce.end_pos, ce.id", {"work": centre["work_id"], **params})
            if r["id"] not in taken
        ]
        taken.update(r["id"] for r in found)
        return found

    same_note = tied("ce.note_id = :note", note=centre["note_id"]) if centre["note_id"] else []
    paragraph: List[Dict[str, Any]] = []
    if centre["start_page"] and centre["document_id"]:
        end = (centre["end_page"], max(0, centre["end_pos"] - 1))
        start, stop = paragraph_at(load_pages(conn, centre["document_id"], end[0] - 1, end[0] + 1), end)
        paragraph = tied(
            "ce.document_id = :doc AND ce.start_page > 0 AND (ce.end_page, ce.end_pos) > (:p0, :o0) AND (ce.end_page, ce.end_pos) <= (:p1, :o1 + 1)",
            doc=centre["document_id"], p0=start[0], o0=start[1], p1=stop[0], o1=stop[1],
        )
    is_work = centre["cited_kind"] == "work"
    # Of a primary source, the record is only the archive or the newspaper, which is too much to call the same.
    same = tied(f"{CITED} = :cited" if is_work else "ce.cited_kind = :kind AND ce.cited_author_name = :name AND ce.cited_title = :title",
                **({"cited": centre["cited"]} if is_work else {"kind": centre["cited_kind"], "name": centre["cited_author_name"], "title": centre["cited_title"]}))
    elsewhere: Dict[int, List[int]] = defaultdict(list)
    if is_work and not centre["cited"].startswith("t"):
        for r in conn.execute(f"SELECT ce.id, ce.citing_work_id FROM citation_events ce WHERE {CITED} = ? AND ce.citing_work_id != ? ORDER BY ce.page_num, ce.id", (centre["cited"], centre["work_id"])):
            elsewhere[r["citing_work_id"]].append(r["id"])
    return {
        "centre": {k: centre[k] for k in centre.keys() if k not in ("document_id", "start_page", "end_page", "end_pos", "note_id")},
        "work": _works(conn, [centre["work_id"]])[0],
        "note": same_note, "paragraph": paragraph, "same": same,
        "elsewhere": [{**w, "ids": elsewhere[w["id"]]} for w in _works(conn, elsewhere)],
    }


# --------------------------------------------------------------------------- one book

SLICES = 12
NOWHERE = "Sem posição no texto"


def _key(title: str) -> str:
    """A heading without accents, case or punctuation: the notes at the end of a book seldom repeat it to the letter."""
    return re.sub(r"[\W_]+", "", strip_accents(title)).lower()


def _pages_label(first: sqlite3.Row, last: sqlite3.Row) -> str:
    a, b = first["printed_page"], last["printed_page"]
    if a.isdigit() and b.isdigit() and int(b) - int(a) == last["page_num"] - first["page_num"]:
        return say("p. {} a {}", a, b)
    return say("Páginas {} a {} do arquivo", first["page_num"], last["page_num"])


def _splits(conn: sqlite3.Connection, document_id: int, events: Sequence[sqlite3.Row]) -> Dict[str, List[Dict[str, Any]]]:
    """
    The ways a book may be divided: by its outline down to each depth (`1` to `3`), by the headings its notes are under
    (`secoes`), as some files have no outline worth the name, and by equal stretches of pages (`paginas`).
    """
    outline = json.loads(conn.execute("SELECT outline_json FROM documents WHERE id = ?", (document_id,)).fetchone()[0])
    entries = [
        {"title": re.sub(r"\s+", " ", html.unescape(title)).strip() or say("Sem título"), "level": depth, "page": page, "offset": (rest or [0])[0]}
        for depth, title, page, *rest in outline
    ]
    out: Dict[str, List[Dict[str, Any]]] = {}
    for depth in range(1, 4):
        if any(e["level"] == depth for e in entries):
            out[str(depth)] = [e for e in entries if e["level"] <= depth]

    first: Dict[str, Dict[str, Any]] = {}
    last: Dict[str, int] = {}
    for e in sorted((e for e in events if e["start_page"] and e["section_name"].strip()), key=lambda e: (e["end_page"], e["end_pos"])):
        key = _key(e["section_name"])
        first.setdefault(key, {"title": html.unescape(e["section_name"]).strip(), "level": 1, "page": e["end_page"], "offset": 0})
        last[key] = e["end_page"]
    sections = list(first.items())
    if len(sections) > 1 and all(last[a] <= other["page"] for (a, _), (_, other) in zip(sections, sections[1:])):
        out["secoes"] = [s for _, s in sections]

    pages = conn.execute("SELECT page_num, printed_page FROM pages WHERE document_id = ? ORDER BY page_num", (document_id,)).fetchall()
    size = max(1, -(-len(pages) // SLICES))
    slices = [pages[i:i + size] for i in range(0, len(pages), size)]
    out["paginas"] = [{"title": _pages_label(s[0], s[-1]), "level": 1, "page": s[0]["page_num"], "offset": 0} for s in slices]
    return out


def _widest(chapters: Sequence[Dict[str, Any]], lengths: Sequence[Tuple[int, int]]) -> float:
    """What part of the text of a book the longest stretch without a division takes."""
    starts = [(c["page"], c["offset"]) for c in chapters]
    sums = [0] * (len(starts) + 1)
    for page, length in lengths:
        within = [s[1] for s in starts if s[0] == page]
        at = sum(1 for s in starts if s[0] < page)
        for a, b in zip([0, *within], [*within, length]):
            sums[at] += max(0, b - a)
            at += 1
    return max(sums) / (sum(sums) or 1)


def _divide(splits: Dict[str, List[Dict[str, Any]]], events: Sequence[sqlite3.Row], lengths: Sequence[Tuple[int, int]]) -> str:
    """The first division fine enough to tell something. Parts are too few, and some outlines stop at the introduction."""
    fair = "paginas"
    for name, chapters in splits.items():
        if name == "paginas":
            continue
        widest = _widest(chapters, lengths)
        if widest <= 0.25 and len(set(_rows_of(events, chapters)) - {-1}) >= 5:
            return name
        if widest <= 0.5 and len(chapters) > 2:
            fair = name
    return fair


def _rows_of(events: Sequence[sqlite3.Row], chapters: Sequence[Dict[str, Any]]) -> List[int]:
    """In which chapter each citation is; -1 when it is not known. A note nobody found the marker of may still tell its chapter."""
    names = [_key(c["title"]) for c in chapters]
    starts = [(c["page"], c["offset"]) for c in chapters]
    known: Dict[str, int] = {}

    def named(section: str) -> int:
        key = _key(section)
        if key not in known:
            same = (i for i, n in enumerate(names) if n == key or (min(len(n), len(key)) >= 8 and (n.startswith(key) or key.startswith(n))))
            known[key] = next(same, -1) if key else -1
        return known[key]

    found = []
    for e in events:
        if not e["start_page"] and e["where_loc"] == "footnotes" and not e["marker_page"] and e["note_kind"] != "footnote":
            found.append(named(e["section_name"]))
            continue
        at = (e["end_page"], e["end_pos"]) if e["start_page"] else (e["page_num"], 1 << 30)
        found.append(max((i for i, s in enumerate(starts) if s <= at), default=-1))
    return found


def book(conn: sqlite3.Connection, work_id: int, by: str = "author", split: str = "", top: int = 40, events: Optional[Set[int]] = None) -> Dict[str, Any]:
    """
    Chapters against what they cite, by `author`, `work` or `primary` source. `split` is a key of `_splits`; without one, the
    best is chosen. The chapters are the same whatever the `events` that count, so that a theme can be seen to be absent.
    """
    every = conn.execute(
        f"""SELECT ce.*, {CITED} AS cited, {RAW}, COALESCE(n.marker_page, 0) AS marker_page, COALESCE(n.kind, '') AS note_kind
            FROM citation_events ce LEFT JOIN notes n ON n.id = ce.note_id
            WHERE ce.citing_work_id = ? AND ce.where_loc != 'reference_list' AND (ce.cited_kind = 'work') = ? ORDER BY ce.page_num, ce.end_pos, ce.id""",
        (work_id, by != "primary"),
    ).fetchall()
    main = conn.execute("SELECT id FROM documents WHERE work_id = ? AND is_main = 1", (work_id,)).fetchone()
    out: Dict[str, Any] = {"work": next(iter(_works(conn, [work_id])), None), "splits": [], "split": "", "chapters": [], "columns": [], "all_columns": 0, "cells": [], "total": sum(events is None or e["id"] in events for e in every)}
    if not out["total"] or not main:
        return out
    # How long each page of the text is, up to the last citation: the notes and the bibliography at the end are not a chapter.
    last = max((e["end_page"] for e in every if e["start_page"]), default=1 << 30)
    lengths = [(r[0], r[1]) for r in conn.execute("SELECT page_num, LENGTH(text) FROM pages WHERE document_id = ? AND page_num <= ? ORDER BY page_num", (main["id"], last))]
    splits = _splits(conn, main["id"], every)
    split = split if split in splits else _divide(splits, every, lengths)
    chapters = splits[split]
    all_rows = _rows_of(every, chapters)
    counted = [(e, row) for e, row in zip(every, all_rows) if events is None or e["id"] in events]

    placed = primary_sources.paths(every) if by == "primary" else {}
    columns: Dict[str, Dict[str, Any]] = {}
    cells: Dict[Tuple[int, str], List[int]] = defaultdict(list)
    stances: Dict[Tuple[int, str], Counter] = defaultdict(Counter)
    for e, row in counted:
        if by == "primary":
            label = primary_sources.institution(placed[e["id"]]) or e["cited_author_name"]
            kind = placed[e["id"]][0].label
            key, label, detail = strip_accents(label).lower(), primary_sources.shown(kind, label), say(kind)
        elif by == "work":
            key, label, detail = e["cited"], e["cited_title"], e["cited_author_name"]
        else:
            label = e["cited_author_name"]
            key, detail = f"a{e['cited_thinker_id']}" if e["cited_thinker_id"] else strip_accents(label).lower(), ""
        column = columns.setdefault(key, {"key": key, "label": label, "detail": detail, "year": e["cited_year"] if by == "work" else 0, "count": 0, "first": len(columns)})
        column["count"] += 1
        cells[row, key].append(e["id"])
        stances[row, key][e["stance"]] += 1
    shown = sorted(columns.values(), key=lambda c: (-c["count"], c["first"]))[:top]
    kept = {c["key"]: i for i, c in enumerate(shown)}

    totals = Counter(row for _, row in counted)
    cites = set(all_rows)
    used = sorted(cites - {-1})
    # A chapter that cites nothing says something; the page with the title of a part, or the contents, does not.
    order = [r for r in range(used[0], used[-1] + 1) if r in cites or chapters[r + 1]["page"] - chapters[r]["page"] > 3] if used else []
    if -1 in totals:
        order.append(-1)
    place = {row: i for i, row in enumerate(order)}
    return {
        **out, "splits": list(splits), "split": split,
        "chapters": [{**(chapters[r] if r >= 0 else {"title": say(NOWHERE), "level": 1, "page": 0, "offset": 0}), "count": totals[r]} for r in order],
        "columns": shown,
        "all_columns": len(columns),
        "cells": [
            {"row": place[row], "column": kept[key], "ids": ids, "critical": stances[row, key]["criticizes"]}
            for (row, key), ids in cells.items() if key in kept
        ],
    }


# --------------------------------------------------------------------------- the library


def network(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None) -> Dict[str, Any]:
    """The works of the library, and which of them cite which. When only some `events` count, the works are those they are in and those they are of."""
    works = {
        r["id"]: {**dict(r), "cites": 0, "cited_by": 0}
        for r in conn.execute(
            f"""SELECT w.id, w.title, w.year, {AUTHOR}, EXISTS (SELECT 1 FROM citation_events WHERE citing_work_id = w.id) AS was_read
                FROM works w WHERE (:only IS NULL OR w.id IN (SELECT value FROM json_each(:only)))
                  AND (:events IS NULL OR w.id IN (SELECT citing_work_id FROM citation_events WHERE id IN (SELECT value FROM json_each(:events))
                                                   UNION SELECT cited_work_id FROM citation_events WHERE id IN (SELECT value FROM json_each(:events))))
                ORDER BY w.year, w.id""",
            limits(only, events),
        )
    }
    edges: Dict[Tuple[int, int], Dict[str, Any]] = {}
    for e in conn.execute(
        """SELECT id, citing_work_id AS a, cited_work_id AS b, stance FROM citation_events
           WHERE cited_work_id IS NOT NULL AND cited_work_id != citing_work_id ORDER BY page_num, id"""
    ):
        if e["a"] in works and e["b"] in works and (events is None or e["id"] in events):
            edge = edges.setdefault((e["a"], e["b"]), {"source": e["a"], "target": e["b"], "ids": [], "stances": Counter()})
            edge["ids"].append(e["id"])
            edge["stances"][e["stance"]] += 1
    for a, b in edges:
        works[a]["cites"] += 1
        works[b]["cited_by"] += 1
    return {"nodes": list(works.values()), "edges": list(edges.values())}


def ages(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None) -> Dict[str, Any]:
    """
    For each work, the years of the works it cites. Each cited work counts once, however many times it is cited. A year after
    that of the citing work can only be a mistake, of reading or of the record, so it stays out of the median.
    """
    cited: Dict[int, Dict[int, Dict[str, List[int]]]] = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    unknown: Counter = Counter()
    for r in conn.execute(
        f"""SELECT ce.id, ce.citing_work_id AS work, ce.cited_year AS year, {CITED} AS cited FROM citation_events ce
            WHERE ce.cited_kind = 'work' AND {IN_SCOPE} ORDER BY ce.page_num, ce.id""",
        limits(only, events),
    ):
        if r["year"]:
            cited[r["work"]][r["year"]][r["cited"]].append(r["id"])
        else:
            unknown[r["work"]] += 1
    rows, undated = [], []
    for w in _works(conn, cited):
        years = cited[w["id"]]
        if not w["year"]:
            undated.append(w)
            continue
        before = [y for y, sources in years.items() for _ in sources if y <= w["year"]]
        rows.append({
            **w, "median": median(before) if before else 0, "sources": len(before), "unknown": unknown[w["id"]],
            "years": [{"year": y, "sources": len(sources), "ids": [i for ids in sources.values() for i in ids]} for y, sources in sorted(years.items())],
        })
    return {"works": rows, "undated": undated}


MOST = 200


def cross_readings(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None, kind: str = "work", q: str = "", most: Optional[int] = MOST) -> Dict[str, Any]:
    """What at least two works cite, the most shared first: works or, with `primary`, the places primary sources are in. `citing` says which."""
    wanted = strip_accents(q).lower().split()

    def matches(*texts: str) -> bool:
        text = strip_accents(" ".join(texts)).lower()
        return all(w in text for w in wanted)

    found: List[Dict[str, Any]] = []
    if kind == "primary":
        def walk(nodes: Sequence[Dict[str, Any]], above: Tuple[str, ...]) -> None:
            for n in nodes:
                shared = [c for c in n["children"] if len(c["works"]) > 1]
                # An archive as a whole says little when something inside it is shared.
                if n["level"] != "tipo" and len(n["works"]) > 1 and not n["vague"] and matches(*above, n["label"]):
                    path = (*above[:-1], f"{above[-1]}, {n['label']}") if n["level"] == "ano" else (*above, n["label"])
                    found.append({"key": n["key"], "author": " › ".join(path[1:-1]) or path[0], "title": path[-1], "year": 0, "works": len(n["works"]), "citing": sorted(w for w, _ in n["works"]), "ids": primary_sources.ids_under(n), "inner": len(shared)})
                walk(n["children"], (*above, n["label"]))

        walk(sources(conn, only, events)["tree"], ())
    else:
        groups: Dict[str, Dict[str, Any]] = {}
        for r in conn.execute(
            f"""SELECT ce.id, ce.citing_work_id, ce.cited_author_name, ce.cited_title, ce.cited_year, {CITED} AS cited FROM citation_events ce
                WHERE ce.cited_kind = 'work' AND ce.where_loc != 'reference_list' AND (ce.cited_work_id IS NOT NULL OR ce.cited_zotero_key != '' OR ce.cited_source_id IS NOT NULL) AND {IN_SCOPE}
                ORDER BY ce.page_num, ce.id""",
            limits(only, events),
        ):
            g = groups.setdefault(r["cited"], {"works": set(), "ids": [], "names": Counter()})
            g["works"].add(r["citing_work_id"])
            g["ids"].append(r["id"])
            g["names"][r["cited_author_name"], r["cited_title"], r["cited_year"]] += 1
        for key, g in groups.items():
            author, title, year = g["names"].most_common(1)[0][0]
            if len(g["works"]) > 1 and matches(author, title, str(year)):
                found.append({"key": key, "author": author, "title": title, "year": year, "works": len(g["works"]), "citing": sorted(g["works"]), "ids": g["ids"], "inner": 0})
    found.sort(key=lambda s: (-s["works"], -len(s["ids"]), s["title"]))
    found, total = found[:most], len(found)
    return {"total": total, "sources": found, "works": _works(conn, (w for s in found for w in s["citing"]))}


def primary(conn: sqlite3.Connection, only: Optional[Set[int]] = None) -> List[sqlite3.Row]:
    """The citations of primary sources of these works, as `primary_sources.py` takes them: it needs all those of a book to say where one is kept."""
    return conn.execute(
        f"""SELECT ce.id, ce.citing_work_id, ce.cited_kind, ce.cited_author_name, ce.cited_title, ce.cited_year, ce.review, {RAW}
            FROM citation_events ce WHERE ce.cited_kind != 'work' AND {IN_SCOPE} ORDER BY ce.citing_work_id, ce.page_num, ce.id""",
        limits(only),
    ).fetchall()


def sources(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None) -> Dict[str, Any]:
    rows = primary(conn, only)
    placed = primary_sources.paths(rows)
    rows = [r for r in rows if events is None or r["id"] in events]
    return {"tree": primary_sources.tree(rows, placed), "works": _works(conn, (r["citing_work_id"] for r in rows)), "total": len(rows)}
