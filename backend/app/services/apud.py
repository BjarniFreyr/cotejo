"""What the works cite at second hand, "quoted in" or "apud": the original, the work it was read in, and whether the user has it.

The engine says where a citation was read in `citation_events.via_source_id`. Half of what comes this way are not works but letters,
trials and newspapers, so primary sources are here too, each by what its citation says of it.
"""

import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services import bridge, maps
from app.services.citations.identify import Index, library_index, zotero_index
from app.services.names import strip_accents


class _Shelf:
    """Where the user has a work."""

    def __init__(self, conn: sqlite3.Connection):
        self.files = {r["id"]: r["file"] for r in conn.execute("SELECT w.id, EXISTS (SELECT 1 FROM documents WHERE work_id = w.id) AS file FROM works w")}
        self.by_item = {r["zotero_key"]: r["id"] for r in conn.execute("SELECT id, zotero_key FROM works WHERE zotero_key != ''")}
        # The user may have brought one since the citations were read.
        self.indexes: List[Index] = [i for i in (library_index(conn), zotero_index(conn)) if i]

    def find(self, author: str, title: str, year: int, work_id: Optional[int] = None, zotero_key: str = "") -> Dict[str, Any]:
        """`where`: `library`, with the file; `record`, here without it; `zotero`; or nowhere."""
        for index in self.indexes:
            if not work_id and not zotero_key and (known := index.match([author], title, year)):
                work_id, zotero_key = known.work_id, known.zotero_key
        work_id = work_id or self.by_item.get(zotero_key)
        where = "library" if self.files.get(work_id or 0) else "record" if work_id else "zotero" if zotero_key else ""
        return {"where": where, "work_id": work_id, "zotero_key": zotero_key}


def apud(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None) -> Dict[str, Any]:
    """
    Each pair of an original and the work it was read in, with the works that cite it so, by id. `originals` and `vias` are what the
    pairs point at, by position. The most cited first.
    """
    rows = {
        r["id"]: r
        for r in conn.execute(
            f"""SELECT ce.id, ce.citing_work_id AS work, ce.cited_kind AS kind, ce.cited_author_name AS author, ce.cited_title AS title, ce.cited_year AS year,
                       s.id AS via, s.kind AS via_kind, s.author AS via_author, s.title AS via_title, s.year AS via_year, s.work_id AS via_work, s.zotero_key AS via_item
                FROM citation_events ce JOIN cited_sources s ON s.id = ce.via_source_id
                WHERE ce.where_loc != 'reference_list' AND {maps.IN_SCOPE} ORDER BY ce.citing_work_id, ce.page_num, ce.id""",
            maps.limits(only, events),
        )
    }
    if not rows:
        return {"total": 0, "originals": [], "vias": [], "pairs": [], "works": []}
    shelf = _Shelf(conn)
    originals: Dict[str, Dict[str, Any]] = {}
    vias: Dict[str, Dict[str, Any]] = {}
    original_of: Dict[int, str] = {}

    # The same work written in two ways is one; so are two letters only when they are written the same.
    for source in bridge.gather(conn, None, {i for i, r in rows.items() if r["kind"] == "work"}, unsure=True):
        author, title, year = source.name
        kind, rest = source.key[0], source.key[1:]
        originals[source.key] = {"key": source.key, "kind": "work", "author": author, "title": title, "year": year, **shelf.find(author, title, year, int(rest) if kind == "w" else None, rest if kind == "z" else "")}
        original_of.update({i: source.key for ids in source.ids.values() for i in ids})
    for i, r in rows.items():
        if r["kind"] != "work":
            key = f"p{r['kind']}|{strip_accents(r['author'] + '|' + r['title']).lower()}"
            originals.setdefault(key, {"key": key, "kind": r["kind"], "author": r["author"], "title": r["title"], "year": r["year"], "where": "", "work_id": None, "zotero_key": ""})
            original_of[i] = key

    pairs: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    for i, r in rows.items():
        key = f"w{r['via_work']}" if r["via_work"] else f"z{r['via_item']}" if r["via_item"] else f"s{r['via']}"
        if key not in vias:
            had = shelf.find(r["via_author"], r["via_title"], r["via_year"], r["via_work"], r["via_item"])
            vias[key] = {"key": key, "kind": r["via_kind"], "author": r["via_author"], "title": r["via_title"], "year": r["via_year"], **had}
        pairs[original_of[i], key].append(i)
    at, via_at = ({k: n for n, k in enumerate(some)} for some in (originals, vias))
    names = [strip_accents(o["author"] or o["title"]).lower() for o in originals.values()]
    found = [{"original": at[a], "via": via_at[b], "works": sorted({rows[i]["work"] for i in ids}), "ids": ids} for (a, b), ids in pairs.items()]
    found.sort(key=lambda p: (-len(p["works"]), -len(p["ids"]), names[p["original"]]))
    return {"total": len(rows), "originals": list(originals.values()), "vias": list(vias.values()), "pairs": found, "works": maps._works(conn, (r["work"] for r in rows.values()))}
