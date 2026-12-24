"""Bibliographic coupling: which works of the library cite the same works, whether or not they cite each other.

Only works count. Of a primary source the record is the archive or the newspaper, and two books that used the same archive do not
have a reference in common; for those there is the map of sources.
"""

import sqlite3
from collections import defaultdict
from itertools import combinations
from typing import Any, Dict, List, Optional, Set, Tuple

from app.services import bridge, maps


def coupling(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None, least: int = 2) -> Dict[str, Any]:
    """
    The pairs of works with at least `least` references in common. `sources` has what they share, each with its citations by work,
    and `shared` in a pair says which. `most` is the largest number a pair has, whatever `least` is, and `references` how many
    works each cites: a long bibliography has more in common with any other.
    """
    nodes = [{**n, "references": 0, "coupled": 0} for n in maps.network(conn, only, events)["nodes"]]
    of = {n["id"]: n for n in nodes}
    shared: Dict[Tuple[int, int], List[int]] = defaultdict(list)
    sources = []
    for source in bridge.gather(conn, only, events):
        # What cites itself does so by a mistake of reading, and it is not a reference in common with who cites it.
        by_work = {w: ids for w, ids in source.ids.items() if source.key != f"w{w}" and w in of}
        for w in by_work:
            of[w]["references"] += 1
        if len(by_work) > 1:
            for pair in combinations(sorted(by_work), 2):
                shared[pair].append(len(sources))
            sources.append((source, by_work))
    pairs = {p: found for p, found in shared.items() if len(found) >= max(1, least)}
    for a, b in pairs:
        of[a]["coupled"] += 1
        of[b]["coupled"] += 1
    # Only what the pairs shown point at, and only the citations of the works in them.
    used: Dict[int, Set[int]] = defaultdict(set)
    for pair, found in pairs.items():
        for n in found:
            used[n].update(pair)
    order = sorted(used, key=lambda n: (-len(used[n]), sources[n][0].name[0]))
    place = {n: i for i, n in enumerate(order)}
    listed = []
    for n in order:
        source, by_work = sources[n]
        author, title, year = source.name
        listed.append({"key": source.key, "author": author, "title": title, "year": year, "by_work": [{"work": w, "ids": sorted(by_work[w])} for w in sorted(used[n])]})
    return {
        "nodes": nodes, "sources": listed, "most": max(map(len, shared.values()), default=0),
        "edges": [{"source": a, "target": b, "shared": sorted(place[n] for n in found)} for (a, b), found in sorted(pairs.items(), key=lambda p: -len(p[1]))],
    }
