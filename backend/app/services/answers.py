"""The answers the user gives when checking citations, used to measure how well a document is read.

For each work, a sample of its citations is picked by chance, always the same one. What the user confirms,
corrects, rejects or adds to them says what a reading should have given; `measure` reads the file again
without those corrections, and compares. `python -m app.measure` does it for every work with answers.
"""

import hashlib
import json
import sqlite3
from typing import Any, Dict, List, Optional, Tuple

from app.services import corrections
from app.services.citations.identify import Index, source_key
from app.services.names import compatible

Row = Dict[str, Any]
SAMPLE = 30


def _drawn(origin: Row) -> str:
    """A number by chance that a citation keeps while the user corrects it."""
    return hashlib.sha1(f"{origin['page']}|{origin['note']}|{origin['raw']}".encode()).hexdigest()


def answers_of(conn: sqlite3.Connection, work_id: int) -> List[Tuple[Row, Optional[Row]]]:
    """What the user said of each extracted citation: its origin, and the right citation, or None when it is not one."""
    rows = [dict(r) for r in conn.execute("SELECT * FROM citation_events WHERE citing_work_id = ? AND review != ''", (work_id,))]
    right = [(origin, r) for r in rows for origin in json.loads(r["origins_json"])]
    known = {_drawn(o) for o, _ in right}
    rejected = {
        _drawn(o): (o, None)
        for e in corrections.edits_of(conn, work_id) if e["action"] == "reject"
        for r in e["before"] for o in json.loads(r["origins_json"])
        if r["review"] != "created"
    }
    return right + [a for drawn, a in rejected.items() if drawn not in known]


def sample(conn: sqlite3.Connection, work_id: int) -> Row:
    """The citations the user is asked to check in a work, and how many are done."""
    drawn = {}
    for r in conn.execute(
        "SELECT id, review, origins_json FROM citation_events WHERE citing_work_id = ? AND review != 'created' AND where_loc != 'reference_list' ORDER BY id", (work_id,)
    ):
        for origin in json.loads(r["origins_json"])[:1]:
            drawn.setdefault(_drawn(origin), (r["id"], bool(r["review"])))
    for origin, right in answers_of(conn, work_id):
        if right is None:
            drawn.setdefault(_drawn(origin), (0, True))
    chosen = [drawn[k] for k in sorted(drawn)[:SAMPLE]]
    return {"ids": [i for i, _ in chosen if i], "done": sum(done for _, done in chosen), "total": len(chosen)}


def is_same_work(got: Row, right: Row) -> bool:
    if (got["cited_kind"] == "work") != (right["cited_kind"] == "work"):
        return False
    if right["cited_kind"] != "work":
        return source_key("", got["cited_author_name"], "") == source_key("", right["cited_author_name"], "")
    for column in ("cited_work_id", "cited_zotero_key"):
        if got[column] and got[column] == right[column]:
            return True
    return compatible(got["cited_author_name"], right["cited_author_name"]) and Index.likeness(got["cited_title"], right["cited_title"]) >= 0.6


def notes_expected(conn: sqlite3.Connection, work_id: int) -> Tuple[int, int]:
    """
    How many notes were read, and how many there should be going by their numbers, which are not supposed to skip.
    A great leap is not a gap: the count goes back to where it was after a list with numbers of its own.
    """
    found = expected = last = 0
    for r in conn.execute("SELECT number FROM notes n JOIN documents d ON d.id = n.document_id WHERE d.work_id = ? ORDER BY n.id", (work_id,)):
        if not r["number"].isdigit():
            continue
        number = int(r["number"])
        found += 1
        gap = number - last if number > last else number
        expected += gap if gap <= 30 else 1
        last = number
    return found, max(found, expected)


def compare(conn: sqlite3.Connection, work_id: int, answers: List[Tuple[Row, Optional[Row]]]) -> Row:
    """What a reading made without the user's corrections has of what they said."""
    fresh: Dict[int, List[Tuple[Row, Row]]] = {}
    for r in conn.execute("SELECT * FROM citation_events WHERE citing_work_id = ? AND origins_json != '[]'", (work_id,)):
        origin = json.loads(r["origins_json"])[0]
        fresh.setdefault(origin["page"], []).append((origin, dict(r)))
    score = {"answers": 0, "found": 0, "identified": 0, "not_citations": 0, "still_there": 0}
    for origin, right in answers:
        near = [(new, row) for page in range(origin["page"] - 1, origin["page"] + 2) for new, row in fresh.get(page, [])]
        same = [row for new, row in near if corrections.how_alike(origin, new, right or {"cited_author_name": ""} | corrections.NOWHERE)]
        if right is None:
            score["not_citations"] += 1
            score["still_there"] += bool(same)
            continue
        score["answers"] += 1
        score["found"] += bool(same)
        score["identified"] += any(is_same_work(row, right) for row in same)
    return score
