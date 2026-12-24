"""What the works of the library cite, seen from the dissertation.

  bridge   two groups of works, such as the Brazilian and the American historiography: what both cite, what only
           one does, the authors both read, and the works of one that cite those of the other
  gaps     the works most cited here that the user does not have, neither in the library nor in Zotero

As in the maps, everything carries the ids of its citations.
"""

import sqlite3
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.services import maps
from app.services.citations.identify import Index, zotero_index
from app.services.names import compatible, name_tokens, same_person, strip_accents


class _Source:
    """A work cited, under any of the ways it was written."""

    def __init__(self, key: str):
        self.key = key
        self.names: Dict[Tuple[str, str, int], List[int]] = defaultdict(list)  # (author, title, year) -> who writes it so
        self.ids: Dict[int, List[int]] = defaultdict(list)  # citing work -> its citations
        self.spellings: Dict[Tuple[str, str, str, int], List[int]] = defaultdict(list)  # (key, author, title, year) -> the citations that say so

    @property
    def name(self) -> Tuple[str, str, int]:
        """The way most works write it, among those that say the year."""
        return max(self.names, key=lambda n: (n[2] > 0, len(set(self.names[n])), len(self.names[n])))

    @property
    def size(self) -> Tuple[int, int]:
        return len(self.ids), sum(map(len, self.ids.values()))

    def join(self, other: "_Source") -> None:
        for name, works in other.names.items():
            self.names[name] += works
        for work, ids in other.ids.items():
            self.ids[work] += ids
        for spelling, ids in other.spellings.items():
            self.spellings[spelling] += ids

    def row(self, only: Optional[Set[int]] = None) -> Dict[str, Any]:
        author, title, year = self.name
        ids = {w: i for w, i in self.ids.items() if only is None or w in only}
        return {"key": self.key, "author": author, "title": title, "year": year, "works": len(ids), "citing": sorted(ids), "ids": sorted(i for some in ids.values() for i in some)}


def gather(conn: sqlite3.Connection, only: Optional[Set[int]], events: Optional[Set[int]] = None, unsure: bool = False) -> List[_Source]:
    """
    The works cited by these works. Records whose author and title agree are the same work, written in two ways. Those of
    which only an author or a short title is known are left out, unless `unsure`.
    """
    found: Dict[str, _Source] = {}
    for r in conn.execute(
        f"""SELECT ce.id, ce.citing_work_id AS work, ce.cited_author_name AS author, ce.cited_title AS title, ce.cited_year AS year, {maps.CITED} AS cited
            FROM citation_events ce WHERE ce.cited_kind = 'work' AND ce.where_loc != 'reference_list'
              AND (:unsure OR ce.cited_work_id IS NOT NULL OR ce.cited_zotero_key != '' OR ce.cited_source_id IS NOT NULL)
              AND {maps.IN_SCOPE} ORDER BY ce.id""",
        {**maps.limits(only, events), "unsure": unsure},
    ):
        source = found.setdefault(r["cited"], _Source(r["cited"]))
        source.names[r["author"], r["title"], r["year"]].append(r["work"])
        source.ids[r["work"]].append(r["id"])
        source.spellings[r["cited"], r["author"], r["title"], r["year"]].append(r["id"])

    by_surname: Dict[str, List[_Source]] = defaultdict(list)
    for source in sorted(found.values(), key=lambda s: s.size, reverse=True):
        author, title, _ = source.name
        tokens = name_tokens(author)
        same = by_surname[tokens[-1] if tokens else ""]
        # Two works that are here, or in Zotero, are two because the user has them as two.
        twin = next((s for s in same if not (s.key[0] in "wz" and source.key[0] in "wz") and compatible(author, s.name[0]) and Index.likeness(title, s.name[1]) >= 0.9), None) if tokens else None
        if twin:
            twin.join(source)
            if source.key[0] in "wz":
                twin.key = source.key
        else:
            same.append(source)
    return [s for some in by_surname.values() for s in some]


def _people(sources: Iterable[_Source]) -> List[Dict[str, Any]]:
    """Whose works these are, one entry for each author."""
    people: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for source in sorted(sources, key=lambda s: -len(s.name[0])):  # the longest spelling first, as it decides the others
        name = source.name[0]
        tokens = name_tokens(name)
        if not tokens:
            continue
        same = people[tokens[-1]]
        person = next((p for p in same if strip_accents(p["name"]).lower() == strip_accents(name).lower() or same_person(p["name"], name)), None)
        if not person:
            same.append(person := {"name": name, "sources": []})
        person["sources"].append(source)
    return [p for some in people.values() for p in some]


MOST = 300


def bridge(conn: sqlite3.Connection, a: Set[int], b: Set[int], events: Optional[Set[int]] = None, most: Optional[int] = MOST) -> Dict[str, Any]:
    """
    Compares two groups of works. A work that is in both would make them look alike, so it stays out. Of each side, `read` are the
    works with citations, and `counted` those with some among the `events`.
    """
    both = a & b
    a, b = a - both, b - both
    sources = gather(conn, a | b, events)

    def sides(ids: Iterable[int]) -> Tuple[int, int]:
        ids = set(ids)
        return len(ids & a), len(ids & b)

    shared, alone = [], ([], [])  # type: ignore[var-annotated]
    for source in sources:
        in_a, in_b = sides(source.ids)
        if in_a and in_b:
            shared.append({**source.row(), "a": in_a, "b": in_b})
        elif max(in_a, in_b) > 1:  # what a single work cites tells of that work, not of the group
            alone[0 if in_a else 1].append(source.row())
    shared.sort(key=lambda s: (-min(s["a"], s["b"]), -s["works"], -len(s["ids"]), s["title"]))

    authors = []
    for person in _people(sources):
        works = {w for s in person["sources"] for w in s.ids}
        in_a, in_b = sides(works)
        if in_a and in_b:
            authors.append({
                "key": f"p{strip_accents(person['name']).lower()}", "name": person["name"], "a": in_a, "b": in_b, "titles": len(person["sources"]), "citing": sorted(works),
                "ids": sorted(i for s in person["sources"] for ids in s.ids.values() for i in ids),
            })
    authors.sort(key=lambda p: (-min(p["a"], p["b"]), -p["a"] - p["b"], -len(p["ids"]), p["name"]))

    links = [
        {**e, "from_a": e["source"] in a}
        for e in maps.network(conn, a | b, events)["edges"]
        if (e["source"] in a) != (e["target"] in a)
    ]
    links.sort(key=lambda e: -len(e["ids"]))
    read = {r["work"]: r["counted"] for r in conn.execute(
        "SELECT citing_work_id AS work, MAX(:events IS NULL OR id IN (SELECT value FROM json_each(:events))) AS counted FROM citation_events GROUP BY 1", {"events": maps._ids(events)}
    )}
    side_a, side_b = ({"works": len(side), "read": len(side & read.keys()), "counted": sum(read.get(w, 0) for w in side)} for side in (a, b))
    return {
        "a": side_a, "b": side_b, "in_both": maps._works(conn, both),
        "works": [{**w, "in_a": w["id"] in a} for w in maps._works(conn, a | b)],
        "shared": shared[:most], "all_shared": len(shared),
        "only": [{"total": len(side), "sources": sorted(side, key=lambda s: (-s["works"], -len(s["ids"]), s["title"]))[:most]} for side in alone],
        "authors": authors[:most], "all_authors": len(authors), "links": links,
    }


def gaps(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None, least: int = 2, most: Optional[int] = MOST) -> Dict[str, Any]:
    """The works that at least `least` works cite and the user does not have, the most cited first."""
    # The user may have brought one to Zotero since the citations were read.
    in_zotero = zotero_index(conn)
    found = []
    for source in gather(conn, only, events):
        if source.key[0] in "wz" or len(source.ids) < least:
            continue
        if in_zotero and any(in_zotero.match([author], title, year) for author, title, year in source.names):
            continue
        found.append(source.row())
    found.sort(key=lambda s: (-s["works"], -len(s["ids"]), s["title"]))
    return {"total": len(found), "sources": found[:most], "zotero": in_zotero is not None}
