"""Tells which work of the library, or of the user's Zotero, a citation is of, and keeps one record for each cited source.

`cited_sources` has a row for every work or primary source cited, whoever cites it. A work imported later is
joined to the citations already there by `relink`.
"""

import re
import sqlite3
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.citations.references import Citation, fold
from app.services.citations.resolve import fits, title_key, title_words
from app.services.names import compatible, name_tokens


@dataclass
class Known:
    """A work that exists: in the library, in Zotero, or both."""

    title: str
    year: int
    authors: List[str]
    work_id: Optional[int] = None
    zotero_key: str = ""
    thinker_id: Optional[int] = None


def _main(title: str) -> str:
    """The title without the subtitle."""
    return re.split(r"[:.?!;]\s|\s[–—-]\s|\s\(", title, maxsplit=1)[0]


class Index:
    def __init__(self, works: Sequence[Known]):
        self.by_surname: Dict[str, List[Known]] = defaultdict(list)
        self.by_title: Dict[str, List[Known]] = defaultdict(list)
        for work in works:
            for surname in {t[-1] for a in work.authors if (t := name_tokens(a))}:
                self.by_surname[surname].append(work)
            for key in {title_key(work.title), title_key(_main(work.title))}:
                if key:
                    self.by_title[key].append(work)

    def match(self, authors: Sequence[str], title: str, year: int) -> Optional[Known]:
        """The work cited, or None unless title and author agree. The year need not, as there are other editions."""
        words = title_words(title)
        if not words:
            return None
        best: Tuple[float, Optional[Known]] = (0, None)
        for name in authors[:3]:
            tokens = name_tokens(name)
            for work in self.by_surname.get(tokens[-1], []) if tokens else []:
                if not any(compatible(name, a) for a in work.authors):
                    continue
                likeness = self.likeness(title, work.title)
                if likeness >= 0.75 and (score := likeness + 0.2 * (year == work.year and year > 0) + 0.1 * bool(work.work_id)) > best[0]:
                    best = (score, work)
        if best[1]:
            return best[1]
        # The name may be written in another way, or be that of the editor: a long title is enough.
        if len(words) >= 4:
            for work in self.by_title.get(title_key(title), []):
                if self.likeness(title, work.title) >= 0.9 and (not year or not work.year or abs(year - work.year) <= 1 or not authors):
                    return work
        return None

    def of_year(self, author: str, year: int, near: int = 0) -> Optional[Known]:
        """The only work there is by an author in a year, which is all that `(Silva, 2010)` says without a bibliography."""
        tokens = name_tokens(author)
        works = [w for w in self.by_surname.get(tokens[-1], []) if w.year and any(compatible(author, a) for a in w.authors)] if tokens and year else []
        for distance in range(near + 1):
            if same := [w for w in works if abs(w.year - year) == distance]:
                return same[0] if len({title_key(w.title) for w in same}) == 1 else None
        return None

    @staticmethod
    def likeness(cited: str, known: str) -> float:
        a, b = title_words(_main(cited)), title_words(_main(known))
        if not a or not b:
            return 0
        if a == b:
            return 1
        if len(a) == 1 or len(b) == 1:  # `Cultura` is not `Cultura e sociedade`
            return fits(cited, known) * 0.9 if len(title_words(cited)) >= 3 and len(title_words(known)) >= 3 else 0
        return min(1, 0.5 * fits(cited, known) + 0.5 * fits(known, cited)) if a[0] == b[0] else min(fits(cited, known), fits(known, cited)) * 0.9


def library_index(conn: sqlite3.Connection, but: int = 0) -> Index:
    authors: Dict[int, List[Tuple[str, Optional[int]]]] = defaultdict(list)
    for r in conn.execute("SELECT work_id, author_name, thinker_id FROM work_authors ORDER BY work_id, author_order, id"):
        authors[r["work_id"]].append((r["author_name"], r["thinker_id"]))
    return Index([
        Known(r["title"], r["year"], [n for n, _ in authors[r["id"]]], r["id"], r["zotero_key"], authors[r["id"]][0][1] if authors[r["id"]] else None)
        for r in conn.execute("SELECT id, title, year, zotero_key FROM works WHERE id != ?", (but,))
    ])


_zotero: Tuple[float, Optional[Index]] = (0, None)
KEEP_SECONDS = 900  # the copy of Zotero is only for recognising titles, so it may be a little old


def zotero_index(conn: sqlite3.Connection, keep: float = KEEP_SECONDS) -> Optional[Index]:
    """The items of Zotero, for those who import from it. None when it cannot be read: the library still helps."""
    from app.services import zotero
    from app.services.llm_provider import get_settings

    global _zotero
    if not conn.execute("SELECT 1 FROM works WHERE zotero_key != '' LIMIT 1").fetchone():
        return None
    if _zotero[1] is None or time.monotonic() - _zotero[0] > keep:
        try:
            items = zotero.open_library(get_settings(conn)).items.values()
        except zotero.ZoteroError:
            return None
        _zotero = (time.monotonic(), Index([Known(i.title, i.year, [n for n, _ in i.creators], None, i.key) for i in items]))
    return _zotero[1]


# --------------------------------------------------------------------------- one record for each source


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", fold(text))


def source_key(kind: str, author: str, title: str) -> str:
    """What makes two citations of the same source. A primary source is its archive, newspaper or collection."""
    if kind != "work":
        return f"{kind}|{_letters(author)}"
    tokens = name_tokens(author)
    return f"work|{tokens[-1] if tokens else ''}|{title_key(_main(title))}"


def source_for(conn: sqlite3.Connection, kind: str, author: str, title: str, year: int, work_id: Optional[int] = None, zotero_key: str = "") -> Optional[int]:
    """The record of a cited source, made when there is none."""
    key = source_key(kind, author, title)
    if key.endswith("|"):
        return None
    found = conn.execute("SELECT * FROM cited_sources WHERE key = ?", (key,)).fetchone()
    if found:
        if (work_id and found["work_id"] != work_id) or (zotero_key and found["zotero_key"] != zotero_key):
            conn.execute("UPDATE cited_sources SET work_id = COALESCE(?, work_id), zotero_key = ? WHERE id = ?", (work_id, zotero_key or found["zotero_key"], found["id"]))
        return int(found["id"])
    return int(conn.execute(
        "INSERT INTO cited_sources (key, kind, author, title, year, work_id, zotero_key) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (key, kind, author, title if kind == "work" else author, year if kind == "work" else 0, work_id, zotero_key),
    ).lastrowid or 0)


def drop_unused(conn: sqlite3.Connection) -> None:
    conn.execute(
        """DELETE FROM cited_sources WHERE id NOT IN (SELECT cited_source_id FROM citation_events WHERE cited_source_id IS NOT NULL)
             AND id NOT IN (SELECT via_source_id FROM citation_events WHERE via_source_id IS NOT NULL)"""
    )


def relink(conn: sqlite3.Connection) -> int:
    """
    Joins the works of the library to the citations of them read before they were there. It only fills in which
    work it is, also in citations the user reviewed: what they say stays as it is.
    """
    index = library_index(conn)
    by_id = {work.work_id: work for works in index.by_title.values() for work in works}
    joined = 0
    for source in conn.execute(
        """SELECT * FROM cited_sources WHERE kind = 'work' AND (work_id IS NULL OR EXISTS (
             SELECT 1 FROM citation_events WHERE cited_source_id = cited_sources.id AND cited_work_id IS NULL AND citing_work_id != cited_sources.work_id))"""
    ).fetchall():
        work = by_id.get(source["work_id"]) or index.match([source["author"]], source["title"], source["year"])
        if not work:
            continue
        conn.execute("UPDATE cited_sources SET work_id = ?, zotero_key = ? WHERE id = ?", (work.work_id, work.zotero_key or source["zotero_key"], source["id"]))
        joined += conn.execute(
            """UPDATE citation_events SET cited_work_id = :w, cited_thinker_id = COALESCE(cited_thinker_id, :t), cited_zotero_key = CASE WHEN :z != '' THEN :z ELSE cited_zotero_key END
               WHERE cited_source_id = :s AND cited_work_id IS NULL AND citing_work_id != :w""",
            {"w": work.work_id, "t": work.thinker_id, "z": work.zotero_key, "s": source["id"]},
        ).rowcount
    return joined
