"""Codes and citations together: what is cited in the highlights with a code.

  events   the citations in them, which limit any map to a theme
  table    each theme against whom it cites: authors, works or primary sources

A code stands also for those under it. Of many codes, a highlight counts when it has any of them or, with `every`, all.
Which citations are in a highlight is what `held.py` says; a highlight it could not find in the text is counted in `lost`,
as what it cites is not known.
"""

import json
import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from app.language import say
from app.services import bridge, held, maps, primary_sources
from app.services.codebook import above, has_codes, key_of, listed, order, under
from app.services.codes import CODED, ONLY, codes_in
from app.services.names import name_tokens

Ids = Dict[str, Set[int]]  # the citations of each column
Codes = Union[str, Sequence[str]]  # one, or many
MOST = 300


def _marks(conn: sqlite3.Connection, codes: Sequence[str], only: Optional[Set[int]], every: bool) -> Dict[int, Set[str]]:
    """The highlights over text with these codes, or with any when there is none, and all the codes they have."""
    found = {}
    for r in conn.execute(
        f"SELECT h.id, h.tags_json FROM highlights h JOIN documents d ON d.id = h.document_id WHERE h.kind IN ('highlight', 'underline') AND {CODED} AND {ONLY}",
        {"only": maps._ids(only)},
    ):
        keys = {key_of(t) for t in codes_in(json.loads(r["tags_json"]))}
        if keys and (not codes or has_codes(keys, codes, every)):
            found[r["id"]] = keys
    return found


def events(conn: sqlite3.Connection, code: Codes, only: Optional[Set[int]] = None, every: bool = False) -> Optional[Set[int]]:
    """The citations in the highlights with these codes, as `maps.py` takes them; None, which is all, when there is no code."""
    codes = listed(code)
    if not codes:
        return None
    return {c["id"] for citations in held.citations_in(conn, _marks(conn, codes, only, every)).values() for c in citations}


def _theme(key: str) -> Dict[str, Any]:
    return {"key": key, "highlights": 0, "ids": set()}


def _column(key: str, code: str) -> str:
    """The theme a code counts in: the first under `code`, or itself when it is that very one."""
    path = [*above(key), key]
    return path[min(path.index(code) + 1, len(path) - 1)] if code in path else path[0]


def _columns(keys: Set[str], codes: Sequence[str]) -> Set[str]:
    """The themes a highlight with these keys counts in."""
    if len(codes) > 1:
        return {c for c in codes if has_codes(keys, [c])}
    code = codes[0] if codes else ""
    return {_column(k, code) for k in keys if not code or under(k, code)}


def table(conn: sqlite3.Connection, code: Codes = "", by: str = "author", only: Optional[Set[int]] = None, every: bool = False, kept: Optional[Set[int]] = None, most: Optional[int] = MOST) -> Dict[str, Any]:
    """
    Whom each theme cites. The columns are the first codes or, with one chosen, those right under it; with many, they are the
    ones chosen, side by side, also those no highlight has. The rows are the most cited by `author`, `work` or `primary` source. Only the citations in `kept`
    count, when it is given; the highlights are all there still, as a theme without such citations says something.
    """
    codes = listed(code)
    marks = _marks(conn, codes, only, every)
    citations = {mark: [c for c in found if kept is None or c["id"] in kept] for mark, found in held.citations_in(conn, marks).items()}
    themes: Dict[str, Dict[str, Any]] = {c: _theme(c) for c in codes} if len(codes) > 1 else {}
    of: Dict[int, Set[str]] = defaultdict(set)  # the themes of each citation
    primary: Set[int] = set()
    for mark, keys in marks.items():
        for theme in _columns(keys, codes):
            themes.setdefault(theme, _theme(theme))["highlights"] += 1
            for c in citations.get(mark, ()):
                if c["where_loc"] != "reference_list":
                    of[c["id"]].add(theme)
                    if c["cited_kind"] != "work":
                        primary.add(c["id"])
    counted = primary if by == "primary" else of.keys() - primary
    for i in counted:
        for theme in of[i]:
            themes[theme]["ids"].add(i)

    rows = _primary(conn, only, counted) if by == "primary" else _works(conn, only, counted, by)
    shown = sorted(themes.values(), key=lambda t: order(t["key"]))
    columns = [t for t in shown if t["ids"]]
    for r in rows:
        r["cells"] = [{"column": n, "ids": ids} for n, t in enumerate(columns) if (ids := [i for i in r["ids"] if i in t["ids"]])]
    return {
        "highlights": len(marks), "citing": sum(bool(c) for c in citations.values()), "lost": len(marks) - len(citations),
        "citations": {"work": len(of) - len(primary), "primary": len(primary)},
        "columns": [{**t, "ids": sorted(t["ids"])} for t in columns],
        "silent": [{"key": t["key"], "highlights": t["highlights"]} for t in shown if not t["ids"]],
        "total": len(rows), "rows": rows[:most],
    }


def _row(key: str, label: str, detail: str, works: int, ids: Sequence[int], depth: int = 0, year: int = 0) -> Dict[str, Any]:
    return {"key": key, "label": label, "detail": detail, "year": year, "works": works, "ids": sorted(ids), "depth": depth}


def _works(conn: sqlite3.Connection, only: Optional[Set[int]], counted: Set[int], by: str) -> List[Dict[str, Any]]:
    sources = bridge.gather(conn, only, counted, unsure=True)
    if by == "work":
        rows = []
        for s in sources:
            r = s.row()
            rows.append(_row(r["key"], r["title"], r["author"], r["works"], r["ids"], year=r["year"]))
    else:
        people = bridge._people(sources)
        if nameless := [s for s in sources if not name_tokens(s.name[0])]:
            people.append({"name": say("Sem autor indicado"), "sources": nameless})
        rows = [
            _row(f"p{p['name'].lower()}", p["name"], "; ".join(dict.fromkeys(s.name[1] for s in sorted(p["sources"], key=lambda s: s.size, reverse=True))),
                 len({w for s in p["sources"] for w in s.ids}), [i for s in p["sources"] for ids in s.ids.values() for i in ids])
            for p in people
        ]
    return sorted(rows, key=lambda r: (-r["works"], -len(r["ids"]), r["label"]))


def _primary(conn: sqlite3.Connection, only: Optional[Set[int]], counted: Set[int]) -> List[Dict[str, Any]]:
    """The archives and newspapers, each followed by the funds and series inside it. Boxes and years are for the map of sources."""
    found: List[Tuple[Dict[str, Any], str]] = [(n, kind["label"]) for kind in maps.sources(conn, only, counted)["tree"] for n in kind["children"]]
    rows: List[Dict[str, Any]] = []

    def walk(node: Dict[str, Any], detail: str, depth: int) -> None:
        rows.append(_row(node["key"], node["label"], detail, len(node["works"]), primary_sources.ids_under(node), depth))
        for child in node["children"]:
            if child["level"] in ("fundo", "série", "título"):
                walk(child, say(child["level"]), depth + 1)

    for node, kind in sorted(found, key=lambda f: (-len(f[0]["works"]), -f[0]["count"], f[0]["label"])):
        walk(node, kind, 0)
    return rows
