"""The given names there are, as the authors cited in the library have them: thousands, in the languages the user reads."""

import sqlite3
from collections import defaultdict
from typing import Dict, FrozenSet, Set, Tuple

from app.services.names import name_tokens

LEAST = 2  # surnames a given name must be seen with, as one alone may be a word read as a name
# Those of people of the time, whom nobody cites as authors.
OF_THE_TIME = "joaquim jose joao manoel manuel antonio francisco pedro luiz luis carlos domingos inacio ignacio bernardo candido eusebio honorio irineu firmino marcilio felisberto benedito benedicta raimundo gideon abraham ulysses jefferson".split()
_known: Tuple[Tuple[int, int], FrozenSet[str]] = ((-1, -1), frozenset())


def given_names(conn: sqlite3.Connection) -> FrozenSet[str]:
    global _known
    stamp = tuple(conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM cited_sources").fetchone())
    if _known[0] != stamp:
        seen: Dict[str, Set[str]] = defaultdict(set)
        for (author,) in conn.execute("SELECT DISTINCT author FROM cited_sources WHERE kind = 'work' UNION SELECT author_name FROM work_authors"):
            tokens = name_tokens(author or "")
            if 1 < len(tokens) < 6 and len(tokens[0]) > 2:
                seen[tokens[0]].add(tokens[-1])
        _known = stamp, frozenset({n for n, last in seen.items() if len(last) >= LEAST} | set(OF_THE_TIME))  # type: ignore[assignment]
    return _known[1]
