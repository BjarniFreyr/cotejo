"""How much of what is cited of each author the user has. `bridge.gaps` looks at one work at a time, and does not show an author
cited by many works under many titles.

Whose a citation is comes from the name it gives (`bridge._people`), so a work of two authors counts for the first. What an
author cites of their own does not count, nor does a citation with a bare surname, which may be of anyone.

The titles of one author are joined further than those of `bridge.gather`, as inside a single author a short form is seldom of
another work: `Um estadista, 2:71` is `Um estadista do Império` (`_join`). A translation is another title, and shows as one the user does not have until they say which
work it is, in the screen of cited works.
"""

import re
import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Optional, Sequence, Set

from app.services import maps
from app.services.bridge import _people, _Source, gather
from app.services.citations.identify import zotero_index
from app.services.citations.references import fold
from app.services.names import name_tokens, same_person

# Where a title ends and the volume, the page or the edition begins.
LOCATOR_RE = re.compile(r"[\s,.;:(]+(?:v(?:ol(?:ume)?s?)?\b\.?|t(?:omo)?\b\.|bk\b\.?|pp?\.|(?:\d+|[IVX]+)\s*[:,]|\d+(?:\W{0,3}(?:[aª]\b)?\s*ed\b|\s*n?\.?\s*$|[-–]\d)|\d+\s*\W{1,3}\s*edi[çc])", re.I)
PIECE_RE = re.compile(r"[:.;,(/]|\s[–—-]\s")
ARTICLES = {"o", "a", "os", "as", "um", "uma", "the", "an", "el", "la", "los", "las", "le", "les"}


def _words(text: str) -> List[str]:
    return [w for w in re.findall(r"[^\W_]+", fold(text)) if w not in ARTICLES]


def _short(title: str) -> List[str]:
    """The words of a title without what says where in it. Empty when they are too few to say which work it is."""
    found = LOCATOR_RE.search(title, 3)
    words = _words(title[:found.start()] if found else title)
    return words if len(words) > 1 and any(len(w) > 3 for w in words) or words and len(words[0]) > 5 else []


def _is_in(short: Sequence[str], title: str, cut: bool) -> bool:
    """Whether these words are a whole piece of a title, between its punctuation, or with `cut` the beginning of one."""
    pieces = [w for p in PIECE_RE.split(title) if (w := _words(p))]
    for i in range(len(pieces)):
        words: List[str] = []
        for piece in pieces[i:]:
            words += piece
            if words == short or cut and words[: len(short)] == short:
                return True
            if len(words) >= len(short):
                break
    return False


def _join(sources: Sequence[_Source]) -> List[_Source]:
    """The works of one author, those the user has first, with the short forms of a title in the work they are of."""
    ranked = sorted(sources, key=lambda s: (s.key[0] not in "wz", -s.size[0], -s.size[1]))
    kept: List[_Source] = []
    for wait in (False, True):  # a title that was cut may be of many works, so all of them are known before
        for source in ranked if not wait else [s for s in kept if s.key[0] not in "wz" and not s.name[2]]:
            _, title, year = source.name
            short = _short(title)

            def same(other: _Source) -> bool:
                if other is source or other.key[0] in "wz" and source.key[0] in "wz":
                    return False
                theirs = other.name[1]
                return bool(short) and _is_in(short, theirs, wait) or not wait and bool(s := _short(theirs)) and _is_in(s, title, False)

            twins = [k for k in kept if same(k)]
            if wait and len(twins) > 1:  # another title without a year may itself be a piece of a sentence
                twins = [k for k in twins if k.name[2]]
            if len(twins) == 1 or twins and not wait:
                twins[0].join(source)
                if wait:
                    kept.remove(source)
            elif not wait:
                kept.append(source)
    return kept


def _named(source: _Source) -> Dict[str, Any]:
    """The title and the year to show: of the ways it was written, one without a page or an edition in it."""
    _, title, year = max(source.names, key=lambda n: (not LOCATOR_RE.search(n[1], 3), n[2] > 0, len(set(source.names[n])), len(source.names[n])))
    return {"title": title, "year": year}


def coverage(conn: sqlite3.Connection, only: Optional[Set[int]] = None, events: Optional[Set[int]] = None, least: int = 2) -> Dict[str, Any]:
    """
    The authors that at least `least` works cite, the ones most works cite first, and each work of theirs that is cited, with where
    it is: `here`, in `zotero` only, or `missing`. `vague` are the citations that do not say which work, and stay out of the share.
    """
    in_zotero = zotero_index(conn)
    ours = {r["zotero_key"]: r["id"] for r in conn.execute("SELECT id, zotero_key FROM works WHERE zotero_key != ''")}
    wrote: Dict[int, List[str]] = defaultdict(list)
    for r in conn.execute("SELECT work_id, author_name FROM work_authors"):
        wrote[r["work_id"]].append(r["author_name"])

    def place(source: _Source) -> str:
        keys = {key for key, *_ in source.spellings}
        if any(k[0] == "w" or k[0] == "z" and k[1:] in ours for k in keys):
            return "here"
        known = [m.zotero_key for author, title, year in source.names if (m := in_zotero.match([author], title, year))] if in_zotero else []
        return "here" if any(k in ours for k in known) else "zotero" if known or any(k[0] == "z" for k in keys) else "missing"

    authors, nameless = [], 0
    for person in _people(gather(conn, only, events, unsure=True)):
        name = person["name"]
        if len(name_tokens(name)) < 2:
            nameless += sum(s.size[1] for s in person["sources"])
            continue
        citing = {w for s in person["sources"] for w in s.ids}
        others = {w for w in citing if not any(same_person(n, name) for n in wrote[w])}
        if len(others) < least:
            continue
        titled = [s for s in person["sources"] if any(key[0] != "t" for key, *_ in s.spellings)]
        vague = sorted(i for s in person["sources"] if s not in titled for w, ids in s.ids.items() if w in others for i in ids)
        rows = [{**row, **_named(s), "place": place(s)} for s in _join(titled) if (row := s.row(others))["ids"]]
        rows.sort(key=lambda s: (-s["works"], -len(s["ids"]), s["title"]))
        count = {p: sum(len(s["ids"]) for s in rows if s["place"] == p) for p in ("here", "zotero", "missing")}
        authors.append({"key": " ".join(name_tokens(name)), "name": name, "works": len(others), "citations": sum(count.values()) + len(vague), **count, "sources": rows, "vague": {"ids": vague}})
    authors.sort(key=lambda p: (-p["works"], -p["citations"], p["name"]))
    return {"authors": authors, "nameless": nameless, "zotero": in_zotero is not None}
