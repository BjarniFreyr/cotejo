"""Full-text search over the library: the passages that cite something, and the pages of the works."""

import json
import math
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from app.services.names import strip_accents
from app.services.pages import Page, flow, load_pages

SMALL_WORDS = set(
    """a à ao aos as às até com como da das de dela dele do dos e é ela ele em entre era essa esse esta este eu foi
    foram há isso isto já mais mas me mesmo meu muito na não nas nem no nos num numa o os ou para pela pelas pelo pelos
    por porque qual quais quando que quem se sem ser seu seus são só sobre sua suas também tem teve um uma uns umas
    an and are at be but by can did do does for from had has have he her his how in into is it its not of on or she
    than that the their them they this to was were what when where which who why will with""".split()
)
# What a question says of the works, and not of its subject.
STOPWORDS = SMALL_WORDS | set("autor autores obra obras livro texto diz dizem fala falam".split())


def keywords(text: str, limit: int = 12) -> List[str]:
    words = [w for w in re.findall(r"\w{3,}", text.lower()) if w not in STOPWORDS and not re.fullmatch(r"\d{1,3}", w)]
    return list(dict.fromkeys(words))[:limit]


def fts_query(text: str, every: bool = False) -> str:
    """
    Any of the words, or every one, as prefixes, so that `aprendiz` also finds `aprendizes`. The index cuts words as if they
    were English and keeps `aprendizes` as `aprend`, so the beginning of a long word is looked for too.
    """
    words = [f'("{w}"* OR "{w[:-2]}"*)' if len(w) > 6 else f'"{w}"*' for w in keywords(text)]
    return (" AND " if every else " OR ").join(words)


def _these(works: Optional[Set[int]]) -> Optional[str]:
    return None if works is None else json.dumps(sorted(works))


def find_passages(conn: sqlite3.Connection, text: str, limit: int = 12, works: Optional[Set[int]] = None) -> List[Dict[str, Any]]:
    """The passages with citations that best answer to the words, in these works or, without them, in all."""
    query = fts_query(text)
    if not query:
        return []
    rows = conn.execute(
        """SELECT ce.id AS event_id, ce.citing_work_id AS work_id, w.title, w.year, ce.page_num, ce.printed_page, ce.section_name,
                  ce.quote_passage AS quote, ce.cited_author_name, ce.cited_title, ce.stance
           FROM passages_fts
           JOIN citation_events ce ON ce.id = passages_fts.event_id
           JOIN works w ON w.id = ce.citing_work_id
           WHERE passages_fts MATCH :query AND (:works IS NULL OR w.id IN (SELECT value FROM json_each(:works)))
           ORDER BY bm25(passages_fts) LIMIT :most""",
        {"query": query, "works": _these(works), "most": limit * 4},
    ).fetchall()
    # One passage often carries several citations: show it once, with everything it cites.
    passages: Dict[Any, Dict[str, Any]] = {}
    for r in rows:
        cited = {"author": r["cited_author_name"], "title": r["cited_title"]}
        key = (r["work_id"], r["page_num"], r["quote"])
        if key in passages:
            passages[key]["cited"].append(cited)
        elif len(passages) < limit:
            p = dict(r)
            del p["cited_author_name"], p["cited_title"]
            passages[key] = {**p, "cited": [cited]}
    return list(passages.values())


EXCERPT = 420  # characters
SENTENCE_END_RE = re.compile(r"[.!?…][”’\"]?\s+(?=[“\"‘(]?[A-ZÀ-Ý])")


def find_pages(conn: sqlite3.Connection, text: str, but: Iterable[str] = (), limit: int = 6, works: Optional[Set[int]] = None) -> List[Dict[str, Any]]:
    """
    Of each work whose text best answers to the words, the stretch of a page that has most of them. `but` are passages already
    found, not to be repeated. Only in `works`, if they are given.
    """
    query, words = fts_query(text), [strip_accents(w) for w in keywords(text)]
    if not query:
        return []
    # Without the last letter, `pagamentos` finds `pagamento` too.
    patterns = {w: re.compile(rf"\b{re.escape(w[:-1] if len(w) > 5 else w)}") for w in words}
    shown = [re.sub(r"\W+", "", strip_accents(q)).lower() for q in but]
    found = []
    for r in conn.execute(
        """SELECT w.id AS work_id, w.title, w.year, d.id AS document_id FROM works_fts JOIN works w ON w.id = works_fts.work_id
           JOIN documents d ON d.work_id = w.id AND d.is_main = 1 AND d.status = 'read'
           WHERE works_fts MATCH :query AND (:works IS NULL OR w.id IN (SELECT value FROM json_each(:works)))
           ORDER BY bm25(works_fts) LIMIT :most""",
        {"query": query, "works": _these(works), "most": limit * 2},
    ).fetchall():
        pages = load_pages(conn, r["document_id"])
        on: Dict[int, Set[str]] = {p.num: {w for w, rx in patterns.items() if rx.search(strip_accents(p.text).lower())} for p in pages}
        # A word that is on every page tells little.
        weight = {w: math.log(1 + len(pages) / (1 + sum(w in said for said in on.values()))) for w in words}
        best = None
        for page in sorted(pages, key=lambda p: -sum(weight[w] for w in on[p.num]))[:5]:
            running = flow([page])
            plain = strip_accents(running.text).lower()
            hits = sorted((m.start(), w) for w, rx in patterns.items() for m in rx.finditer(plain)) if len(plain) == len(running.text) else []
            for at, _ in hits:
                here = {w for start, w in hits if at <= start < at + EXCERPT}
                excerpt = running.text[at:at + EXCERPT]
                # An index, a table, a list of references or a title page.
                if len(re.findall(r"\d", excerpt)) > 0.05 * len(excerpt) or sum(c.isupper() for c in excerpt) > 0.2 * len(excerpt):
                    continue
                score = sum(weight[w] for w in here)
                if here and (best is None or score > best[0]):
                    best = (score, len(here), page, running, at)
        if best is None or best[1] < min(2, len(words)):
            continue
        _, _, page, running, at = best
        begins = [m.end() for m in SENTENCE_END_RE.finditer(running.text, max(0, at - 250), at)]
        start = begins[-1] if begins else running.text.find(" ", max(0, at - 80)) + 1 if at > 80 else 0
        ends = [m.start() + 1 for m in SENTENCE_END_RE.finditer(running.text, at + EXCERPT // 2, start + 2 * EXCERPT)]
        end = ends[0] if ends else min(len(running.text), start + 2 * EXCERPT)
        quote = running.text[start:end].strip()
        key = re.sub(r"\W+", "", strip_accents(quote)).lower()
        if any(key[:80] in q or q[:80] in key for q in shown if q):
            continue
        found.append({
            "event_id": None, "work_id": r["work_id"], "title": r["title"], "year": r["year"], "page_num": page.num, "printed_page": page.printed_at(running.position(start)[1]),
            "section_name": "", "quote": quote, "stance": "", "cited": [],
        })
        if len(found) == limit:
            break
    return found


MOST_IN_BOOK = 500


def _bare(text: str) -> str:
    """Lower case and without accents, with every character in the same place."""
    plain = {}
    for c in set(text):
        bare = strip_accents(c).lower()
        plain[ord(c)] = bare if len(bare) == 1 else c
    return text.translate(plain)


def in_pages(pages: Sequence[Page], q: str) -> Dict[str, Any]:
    """Every place of a document with these words, one after the other, notes included."""
    words = _bare(q).split()
    if not words:
        return {"total": 0, "hits": []}
    whole = flow(pages, notes=True)
    text = _bare(whole.text)
    by_num = {p.num: p for p in pages}
    hits, total = [], 0
    for m in re.finditer(r"\s+".join(map(re.escape, words)), text):
        total += 1
        if len(hits) < MOST_IN_BOOK:
            start, end = whole.interval(*m.span())
            hits.append({
                "start": start, "end": end, "page_num": start[0], "printed_page": by_num[start[0]].printed_at(start[1]),
                "before": whole.text[max(0, m.start() - 50):m.start()], "match": whole.text[m.start():m.end()], "after": whole.text[m.end():m.end() + 70],
            })
    return {"total": total, "hits": hits}
