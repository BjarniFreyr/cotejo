"""Who cites the currents, and which works bring two of them together.

The citations of a member of a current are found by the name, as most of what is cited has no other link to its author: every
spelling that is surely the same person counts (`names.same_person`), and a bare surname does not.

  detail       a current, its members and the works that cite them
  people       the cited authors to choose from
  suggestions  who is cited by the works that cite a current
  cross        two currents, and which works cite both
"""

import sqlite3
from collections import Counter, defaultdict
from math import sqrt
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from app.services import maps
from app.services.currents import FIELDS, key_of, members, named
from app.services.names import name_tokens, same_person


class _Cited:
    """The citations of works, by who wrote what they cite. An author who cites their own work is not cited by it."""

    def __init__(self, conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None):
        self.wrote: Dict[int, List[Tuple[Optional[int], str]]] = defaultdict(list)
        for r in conn.execute("SELECT work_id, thinker_id, author_name FROM work_authors ORDER BY work_id, author_order, id"):
            self.wrote[r["work_id"]].append((r["thinker_id"], r["author_name"]))
        self.rows = conn.execute(
            f"""SELECT ce.id, ce.citing_work_id AS work, ce.cited_work_id, ce.cited_thinker_id, ce.cited_author_name AS author, ce.cited_title AS title, ce.cited_year AS year,
                       ce.note_id, ce.page_num, {maps.CITED} AS cited, COALESCE(d.format, 'pdf') AS format
                FROM citation_events ce LEFT JOIN documents d ON d.id = ce.document_id
                WHERE ce.cited_kind = 'work' AND ce.where_loc != 'reference_list' AND {maps.IN_SCOPE} ORDER BY ce.id""",
            maps.limits(only, events),
        ).fetchall()
        self.by_id: Dict[int, List[sqlite3.Row]] = defaultdict(list)
        self.by_name: Dict[str, Dict[str, List[sqlite3.Row]]] = defaultdict(lambda: defaultdict(list))  # surname -> spelling -> citations
        surnames: Dict[str, str] = {}
        for r in self.rows:
            # The citation names one author, and a work that is here may have more.
            for thinker_id in {r["cited_thinker_id"], *(i for i, _ in self.wrote.get(r["cited_work_id"], ()))} - {None}:
                self.by_id[thinker_id].append(r)
            name = r["author"]
            if name not in surnames:
                surnames[name] = (name_tokens(name) or [""])[-1]
            self.by_name[surnames[name]][name].append(r)

    def is_by(self, work_id: int, member: Dict[str, Any]) -> bool:
        return any((member["id"] and i == member["id"]) or same_person(n, member["name"]) for i, n in self.wrote.get(work_id, ()))

    def of(self, member: Dict[str, Any]) -> List[sqlite3.Row]:
        """The citations of an author, by other people."""
        found = {r["id"]: r for r in self.by_id.get(member["id"], ())} if member["id"] else {}
        for name, rows in self.by_name.get((name_tokens(member["name"]) or [""])[-1], {}).items():
            if name == member["name"] or same_person(name, member["name"]):
                found.update((r["id"], r) for r in rows)
        own = {w for w in {r["work"] for r in found.values()} if self.is_by(w, member)}
        return [found[i] for i in sorted(found) if found[i]["work"] not in own]

    def people(self, surnames: Optional[Iterable[str]] = None) -> List[Dict[str, Any]]:
        """The authors cited, each under the name most works use."""
        people = []
        for surname in self.by_name if surnames is None else surnames:
            if not surname:
                continue
            groups: List[Tuple[str, List[sqlite3.Row]]] = []
            for name, rows in sorted(self.by_name[surname].items(), key=lambda n: (-len({r["work"] for r in n[1]}), -len(n[1]), n[0])):
                same = next((g for g in groups if same_person(g[0], name)), None)
                if same:
                    same[1].extend(rows)
                else:
                    groups.append((name, list(rows)))
            for name, rows in groups:
                member = {"id": None, "name": name}
                by_others = [r for r in rows if not self.is_by(r["work"], member)]
                people.append({"name": name, "works": {r["work"] for r in by_others}, "citations": len(by_others)})
        return people


def detail(conn: sqlite3.Connection, school_id: int) -> Dict[str, Any]:
    row = named(conn, school_id)
    found, cited = members(conn, school_id), _Cited(conn)
    by_work: Counter = Counter()
    seen: Set[int] = set()
    for m in found:
        citations = cited.of(m)
        m["works"], m["citations"] = len({c["work"] for c in citations}), len(citations)
        by_work.update(c["work"] for c in citations if c["id"] not in seen)
        seen.update(c["id"] for c in citations)
    works = {w["id"]: w for w in maps._works(conn, by_work)}
    citing = [{"work_id": w, "title": works[w]["title"], "year": works[w]["year"], "citations": n} for w, n in by_work.most_common(50)]
    return {**{k: row[k] for k in ("id", *FIELDS)}, "members": found, "citing_works": citing}


def people(conn: sqlite3.Connection, q: str, most: int = 12) -> List[Dict[str, Any]]:
    """The authors with a name like this, cited or with a work here, the most cited first."""
    words = name_tokens(q)
    if not words:
        return []

    def fits(name: str) -> bool:
        tokens = name_tokens(name)
        return all(any(t.startswith(w) for t in tokens) for w in words)

    cited = _Cited(conn)
    surnames = [s for s, names in cited.by_name.items() if any(fits(n) for n in names)]
    found = [{**p, "works": len(p["works"])} for p in cited.people(surnames) if fits(p["name"])]
    for r in conn.execute("SELECT name FROM thinkers ORDER BY name"):
        if fits(r["name"]) and not any(same_person(p["name"], r["name"]) for p in found):
            found.append({"name": r["name"], "works": 0, "citations": 0})
    return sorted(found, key=lambda p: (-p["works"], -p["citations"], p["name"]))[:most]


def suggestions(conn: sqlite3.Connection, school_id: int, most: int = 12) -> List[Dict[str, Any]]:
    """
    Authors cited by the works that cite this current. An author that every work cites says little of it, so what counts is how
    alike the two sets of works are, where a work that cites many members weighs more. `with_it` is how many of the works that
    cite the author also cite the current.
    """
    named(conn, school_id)
    cited, inside = _Cited(conn), members(conn, school_id)
    weight: Counter = Counter()
    for m in {key_of(m): m for m in inside}.values():
        weight.update({r["work"] for r in cited.of(m)})
    size = sqrt(sum(n * n for n in weight.values()))
    found = []
    for p in cited.people() if weight else ():
        shared = p["works"] & weight.keys()
        # A single word is seldom a person: `Mrs`, or the name of a newspaper.
        if len(shared) > 1 and len(name_tokens(p["name"])) > 1 and not any(same_person(p["name"], m["name"]) for m in inside):
            found.append((sum(weight[w] for w in shared) / (size * sqrt(len(p["works"]))), {"name": p["name"], "works": len(p["works"]), "with_it": len(shared), "citations": p["citations"]}))
    return [p for _, p in sorted(found, key=lambda f: (-f[0], f[1]["name"]))[:most]]


# --------------------------------------------------------------------------- two currents


def cross(conn: sqlite3.Connection, a: int, b: int, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None) -> Dict[str, Any]:
    """
    Which works cite authors of two currents, the ones that read most of both first, and those that cite a single one. `sides` has
    whom each work cites of the first and of the second, and `wrote` whether its own author is in them. `near` are the places
    where a work brings the two together: the same page or, in an EPUB, where a "page" is a chapter, the same note.
    An author who is in both currents would make every work cite both, and stays out.
    """
    names = [named(conn, i)["name"] for i in (a, b)]
    groups = [{key_of(m): m for m in members(conn, i)} for i in (a, b)]
    both = groups[0].keys() & groups[1].keys()
    in_both = sorted(groups[0][k]["name"] for k in both)
    groups = [{k: m for k, m in g.items() if k not in both} for g in groups]
    cited = _Cited(conn, only, events)

    sides: Dict[int, Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]] = defaultdict(lambda: ([], []))
    places: Dict[int, Dict[int, Tuple[Set[int], Set[int]]]] = defaultdict(lambda: defaultdict(lambda: (set(), set())))
    uncited: List[List[str]] = [[], []]
    for side, group in enumerate(groups):
        for m in group.values():
            by_work: Dict[int, Dict[str, Dict[str, Any]]] = defaultdict(dict)
            for r in cited.of(m):
                source = by_work[r["work"]].setdefault(r["cited"], {"key": r["cited"], "title": r["title"], "year": r["year"], "ids": []})
                source["ids"].append(r["id"])
                if place := r["page_num"] if r["format"] == "pdf" else r["note_id"]:
                    places[r["work"]][place][side].add(r["id"])
            for work, sources in by_work.items():
                sides[work][side].append({"name": m["name"], "sources": sorted(sources.values(), key=lambda s: (-len(s["ids"]), s["title"]))})
            if not by_work:
                uncited[side].append(m["name"])

    works = []
    for w in maps._works(conn, sides):
        for people_cited in sides[w["id"]]:
            people_cited.sort(key=lambda p: (-sum(len(s["ids"]) for s in p["sources"]), p["name"]))
        meet = [x | y for x, y in places[w["id"]].values() if x and y]
        works.append({
            **w, "sides": list(sides[w["id"]]), "wrote": [any(cited.is_by(w["id"], m) for m in g.values()) for g in groups],
            "near": {"places": len(meet), "ids": sorted(set().union(*meet))},
        })

    def order(w: Dict[str, Any]) -> Tuple[int, ...]:
        n = [len(s) for s in w["sides"]]
        return -min(n), -w["near"]["places"], -sum(n), -sum(len(s["ids"]) for side in w["sides"] for p in side for s in p["sources"])

    return {
        "currents": [{"id": i, "name": n, "authors": len(g), "uncited": sorted(u)} for i, n, g, u in zip((a, b), names, groups, uncited)],
        "in_both": in_both, "read": len({r["work"] for r in cited.rows}), "works": sorted(works, key=order),
    }
