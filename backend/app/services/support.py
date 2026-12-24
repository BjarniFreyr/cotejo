"""What each chapter of the dissertation rests on: how much it cites each work, from which collections those are, which sections lean
on a single work or on none, and what the user coded on a theme and has not cited yet.

A citation is of a work here (`w12`), of an item that is only in Zotero (`zKEY`), of an entry of the list of references (`r…`) or of
nothing more than an author and a year (`n…`). Sources of archives and newspapers are apart (`p…`), by the institution. Of an *apud*,
what counts is the work that was read.
"""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from typing import Any, Dict, List, Sequence, Set, Tuple

from app.language import exact, say
from app.services import coded, maps, primary_sources
from app.services.codebook import listed
from app.services.dissertation import Chapter, Whole, choices, of_chapters, place, read
from app.services.groups import groups
from app.services.manuscript import Reference, Use, _named, _Shelf
from app.services.names import strip_accents
from app.services.quotes import WORD_RE, pages_of

LEAN = 5  # citations a section must have for its weight on one work to say something
ARCHIVES = "fontes"  # the group of what is cited straight from an archive or a newspaper
OFFICIAL_RE = re.compile(r"(?:brasil|imperio do brasil|united states|estados unidos|u s|ministerio|secretaria|department|congresso|congress|camara|senado|senate)\b")
NO_ARCHIVE = "Fonte sem arquivo"
OUTSIDE = "fora"  # and of the works that are not here, whose collection nobody knows


def _of(shelf: _Shelf, use: Use, references: Sequence[Reference]) -> Dict[str, Any]:
    """The work a citation is of."""
    row = {"author": _named(use), "title": use.title, "year": use.year, "place": "missing", "work_id": None, "zotero_key": ""}
    if use.primary:
        path = primary_sources.path_of("archive", _named(use), use.raw, use.year)
        name = primary_sources.institution(path) or _named(use) or NO_ARCHIVE
        return {**row, "key": f"p{_plain(name)}", "title": exact(name) if name == NO_ARCHIVE else primary_sources.shown(path[0].label, name), "author": "", "year": 0, "place": "source"}
    if known := shelf.of_use(use):
        author = known.authors[0] if known.authors else row["author"]
        if known.work_id:
            return {**row, "key": f"w{known.work_id}", "author": author, "title": known.title, "year": known.year, "place": "here", "work_id": known.work_id, "zotero_key": known.zotero_key}
        return {**row, "key": f"z{known.zotero_key}", "author": author, "title": known.title, "year": known.year, "place": "zotero", "zotero_key": known.zotero_key}
    if OFFICIAL_RE.match(_plain(_named(use))):
        return {**row, "key": "poficial", "title": say("Documentos oficiais"), "author": "", "year": 0, "place": "source"}
    if r := use.reference:
        c = r.citation if r.citation and r.citation.kind == "full" else None
        return {**row, "key": f"r{references.index(r)}", "author": "; ".join(c.authors) if c else row["author"], "title": c.title if c else r.text[:160], "year": r.year}
    return {**row, "key": f"n{_plain(_named(use))}|{_plain(use.title)[:60] or f'{use.year}{use.letter}'}"}


def _plain(text: str) -> str:
    return re.sub(r"\W+", " ", strip_accents(text)).lower().strip()


def _read_uses(chapter: Chapter) -> List[Use]:
    return [u for u in chapter.uses if not u.via and (u.authors or u.primary)]


def _shown(chapter: Chapter, use: Use) -> Dict[str, Any]:
    """The citation in its place; one between parentheses, with the whole parenthesis."""
    p = chapter.paragraphs[use.paragraph]
    start, end = use.start, max(use.end, use.start + 1)
    opening, closing = p.text.rfind("(", 0, start + 1), p.text.find(")", end)
    if use.how == "parenthetical" and 0 <= opening and 0 <= closing and closing - opening < 400:
        start, end = opening, closing + 1
    return {"chapter": chapter.key, "page": use.page, **vars(place(p, start, end))}


# --------------------------------------------------------------------------- collections


def divisions(conn: sqlite3.Connection, works: Set[int]) -> Tuple[List[Dict[str, Any]], str]:
    """The collections that have others inside, and the one that divides these works best: with most of them in a single one of those."""
    rows = conn.execute("SELECT key, name, parent_key FROM collections").fetchall()
    names = {r["key"]: r["name"] for r in rows}
    parents = {r["parent_key"] for r in rows if r["parent_key"] in names}
    options = [{"key": "", "name": say("Todas as coleções")}, *({"key": k, "name": names[k]} for k in names if k in parents)]
    best, most = "", 0
    for option in options:
        inside = [g for g in groups(conn, "collection", option["key"], works) if g["key"]]
        once = Counter(w for g in inside for w in g["works"])
        alone = sum(n == 1 for n in once.values())
        if len(inside) > 1 and alone > most:
            best, most = option["key"], alone
    return options, best


# --------------------------------------------------------------------------- what is asked


def support(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    The works each chapter cites, with every place, and the `group` of each: the collections inside the one the user chose to divide them.
    A work in two collections is in a group of the two, so that the parts add up to the whole.
    """
    whole, _ = read(conn)
    shelf = _Shelf(conn)
    rows: Dict[str, Dict[str, Any]] = {}
    sections: List[Dict[str, Any]] = []
    for c in whole.chapters:
        quoted = {id(q.use.via or q.use) for q in c.quotations if q.use}
        here: Dict[str, Counter] = defaultdict(Counter)
        for use in _read_uses(c):
            found = _of(shelf, use, whole.references)
            row = rows.setdefault(found["key"], {**found, "counts": Counter(), "quotes": 0, "places": []})
            row["counts"][c.key] += 1
            row["quotes"] += id(use) in quoted
            row["places"].append(_shown(c, use))
            here[c.paragraphs[use.paragraph].section][found["key"]] += 1
        sections += _sections(c, here)
    for use_row in rows.values():
        use_row["citations"] = sum(use_row["counts"].values())

    works = {r["work_id"] for r in rows.values() if r["work_id"]}
    options, best = divisions(conn, works)
    chosen = choices(conn)["divide"] or best
    chosen = chosen if any(o["key"] == chosen for o in options) else best
    of_work: Dict[int, List[str]] = defaultdict(list)
    whole_groups = groups(conn, "collection", chosen)
    for g in whole_groups:
        for w in g["works"]:
            of_work[w].append(g["key"])
    names = {g["key"]: g["label"] for g in whole_groups}
    found_groups: Dict[str, Dict[str, Any]] = {}
    for row in rows.values():
        keys = of_work.get(row["work_id"], [""]) if row["work_id"] else [ARCHIVES if row["place"] == "source" else OUTSIDE]
        row["group"] = "+".join(keys)
        found_groups.setdefault(row["group"], {"key": row["group"], "label": {ARCHIVES: say("Arquivos e jornais"), OUTSIDE: say("Fora do Cotejo")}.get(row["group"]) or say(" e ").join(names.get(k, say("Sem coleção")) for k in keys)})
    place_in = {g["key"]: n for n, g in enumerate(whole_groups)}
    listed_groups = sorted(found_groups.values(), key=lambda g: ({OUTSIDE: 2, ARCHIVES: 1}.get(g["key"], 0), place_in.get(g["key"].split("+")[0], 99), "+" in g["key"], g["key"]))
    unused = [
        {"key": g["key"], "label": g["label"], "total": len(g["works"]), "works": [w for w in maps._works(conn, set(g["works"]) - works)]}
        for g in whole_groups if g["key"] and any(g["key"] in x["key"].split("+") for x in listed_groups)
    ]
    return {
        "chapters": of_chapters(whole), "works": sorted(rows.values(), key=lambda r: (-r["citations"], r["title"])), "sections": sections, "groups": listed_groups, "unused": unused,
        "divide": chosen, "options": options, "zotero": shelf.zotero is not None, "lean": LEAN,
    }


def _sections(c: Chapter, here: Dict[str, Counter]) -> List[Dict[str, Any]]:
    """Each part of a chapter under a heading: how many words and citations, and the work it cites most."""
    words: Dict[str, int] = {}
    for i in c.text:
        p = c.paragraphs[i]
        words[p.section] = words.get(p.section, 0) + (len(WORD_RE.findall(p.text)) if p.kind != "heading" else 0)
    found = []
    for name, n in words.items():
        cited = here.get(name, Counter())
        if n >= 20 or cited:
            top, most = cited.most_common(1)[0] if cited else ("", 0)
            found.append({"chapter": c.key, "name": name or c.name, "words": n, "citations": sum(cited.values()), "works": len(cited), "top": top, "most": most})
    return found


# --------------------------------------------------------------------------- coded and not used


def unused_codes(conn: sqlite3.Connection, code: Sequence[str], every: bool = False, chapter: str = "") -> Dict[str, Any]:
    """
    The highlights with these codes, by work, and which of them a chapter already used: it cites the page the highlight is on, or quotes it.
    `cited` is whether it cites the work at all.
    """
    codes = listed(code)
    marks = coded._marks(conn, codes, None, every) if codes else {}
    whole, _ = read(conn)
    shelf = _Shelf(conn)
    pages: Dict[int, Set[str]] = defaultdict(set)
    said: Dict[int, List[str]] = defaultdict(list)
    cited: Counter = Counter()
    for c in whole.chapters:
        if chapter and c.key != chapter:
            continue
        for use in _read_uses(c):
            if not use.primary and (known := shelf.of_use(use)) and known.work_id:
                cited[known.work_id] += 1
                pages[known.work_id].update(pages_of(use.page))
        for q in c.quotations:
            if q.use and not q.use.primary and (known := shelf.of_use(q.use.via or q.use)) and known.work_id:
                said[known.work_id].append(_plain(q.text))
    by_work: Dict[int, Dict[str, List[int]]] = defaultdict(lambda: {"used": [], "left": []})
    for r in conn.execute(
        """SELECT h.id, h.text, h.page_label, h.page_num, d.id AS document_id, d.work_id FROM highlights h JOIN documents d ON d.id = h.document_id
           WHERE h.id IN (SELECT value FROM json_each(?)) ORDER BY h.page_num, h.id""", (json.dumps([*marks]),)
    ).fetchall():
        printed = conn.execute("SELECT printed_page FROM pages WHERE document_id = ? AND page_num = ?", (r["document_id"], r["page_num"])).fetchone()
        numbers = {n for n in ((printed and printed[0]) or "", r["page_label"] or "") if n} if cited[r["work_id"]] else set()
        text = _plain(r["text"] or "")
        used = bool(numbers & pages[r["work_id"]]) or len(text) > 20 and any(q in text or text in q for q in said[r["work_id"]] if len(q) > 20)
        by_work[r["work_id"]]["used" if used else "left"].append(r["id"])
    works = [{**w, **by_work[w["id"]], "cited": cited[w["id"]]} for w in maps._works(conn, by_work)]
    works.sort(key=lambda w: (not w["left"], w["cited"] > 0, -len(w["left"]), w["title"]))
    return {"total": len(marks), "used": sum(len(w["used"]) for w in works), "works": works}
