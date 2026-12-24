"""The works in groups, by Zotero collection or by the current of their authors, for the maps that compare or colour them.

Both are trees, and the groups are one level of it: the first or, inside one that was chosen, those right under it. Each has also
the works of those under it. A work may be in many groups; one that is in none is in the last, so that nothing is left out unsaid.
"""

import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Literal, Optional, Set

from app.language import say
from app.services.codebook import order

By = Literal["collection", "current"]
NONE = {"collection": "Sem coleção", "current": "Sem corrente"}


def groups(conn: sqlite3.Connection, by: By, inside: str = "", only: Optional[Set[int]] = None) -> List[Dict[str, Any]]:
    """The groups that have some of these works. `more` is whether there are others inside one."""
    direct: Dict[str, Set[int]] = defaultdict(set)
    if by == "collection":
        rows = conn.execute("SELECT key, name, parent_key AS parent FROM collections").fetchall()
        belongs = conn.execute("SELECT collection_key, work_id FROM collection_works")
    else:
        rows = conn.execute("SELECT CAST(id AS TEXT) AS key, name, CAST(parent_id AS TEXT) AS parent FROM schools").fetchall()
        belongs = conn.execute("SELECT CAST(sm.school_id AS TEXT), wa.work_id FROM school_members sm JOIN work_authors wa ON wa.thinker_id = sm.thinker_id")
    for key, work in belongs:
        direct[key].add(work)
    names = {r["key"]: r["name"] for r in rows}
    children: Dict[str, List[str]] = defaultdict(list)
    for r in rows:
        children[r["parent"] if r["parent"] in names else ""].append(r["key"])

    def works_of(key: str) -> Set[int]:
        found, seen, queue = set(), set(), [key]
        while queue:
            at = queue.pop()
            if at not in seen:
                seen.add(at)
                found |= direct[at]
                queue += children[at]
        return found

    inside = inside if inside in names else ""
    every = only if only is not None else {r[0] for r in conn.execute("SELECT id FROM works")}
    found = [{"key": k, "label": names[k], "works": sorted(works), "more": bool(children[k])} for k in sorted(children[inside], key=lambda k: order(names[k])) if (works := works_of(k) & every)]
    if left := every - {w for g in found for w in g["works"]}:
        found.append({"key": "", "label": say("Só em {}", names[inside]) if inside else say(NONE[by]), "works": sorted(left), "more": False})
    return found
