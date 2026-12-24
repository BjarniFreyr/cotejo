"""Excerpts for a "fichamento": the user's highlights in Zotero and the passages read here, by work or by theme.

An excerpt is known by `h12`, a highlight, or `c345`, a citation. Both ids change, one when synchronising and the
other when a work is read again, so they serve to choose what to export and are not kept.
"""

import json
import re
import sqlite3
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

from app.language import say
from app.services import abnt, docx, held, maps, primary_sources
from app.services.codebook import has_codes, is_code, key_of, listed
from app.services.epub import page_of_cfi
from app.services.names import strip_accents
from app.services.search import STOPWORDS

MOST = 1500
SAYS = "(h.text != '' OR h.comment != '')"
LONG = 240  # characters in about three lines: from there on, ABNT sets a quotation apart


def _words(text: str) -> List[str]:
    words = re.findall(r"\w{2,}", strip_accents(text).lower())
    return [w for w in words if w not in STOPWORDS] or words


def _has(words: Sequence[str], *texts: str) -> bool:
    """Whether every word is there, or begins one that is: `operári` finds `operários`."""
    text = strip_accents(" ".join(texts)).lower()
    return all(re.search(rf"\b{re.escape(w)}", text) for w in words)


def _tidy(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\xad", "")).strip()


def _short(text: str, most: int) -> str:
    text = _tidy(text).rstrip(" .,;:")
    return text if len(text) <= most else f"{text[:most - 1].rstrip()}…"


def cited_as(c: Mapping[str, Any], path: primary_sources.Path = ()) -> str:
    """What a citation is of, in few words. `path` is where a primary source is kept, when it is known."""
    if len(path) > 1 and path[0].label == primary_sources.KINDS["archive"] and path[1].label != primary_sources.UNPLACED:
        return ", ".join(step.label for step in path[1:])
    year = f" ({c['cited_year']})" if c["cited_year"] else ""
    author, title = _tidy(c["cited_author_name"]), _tidy(c["cited_title"])
    if c["cited_kind"] == "newspaper":
        return f"{author}{year}"
    if c["cited_kind"] not in ("work", "periodical piece"):
        return _short(title or author, 100)
    # A work known only by its author has the citation itself for a title: `Mendes (2004)`.
    title = "" if title.startswith(author) else _short(title.split(": ")[0], 80)
    return f"{', '.join(filter(None, (author, title)))}{year}"


def say_cited(conn: sqlite3.Connection, items: Sequence[Dict[str, Any]]) -> None:
    """Writes in each highlight what is cited in it."""
    found = held.citations_in(conn, [int(i["id"][1:]) for i in items if i["id"][0] == "h"])
    books = {c["citing_work_id"] for citations in found.values() for c in citations if c["cited_kind"] != "work"}
    paths = primary_sources.paths(maps.primary(conn, books)) if books else {}
    for i in items:
        if i["id"][0] == "h":
            citations = found.get(int(i["id"][1:]), ())
            i["cites"] = "; ".join(dict.fromkeys(cited_as(c, paths.get(c["id"], ())) for c in citations if c["where_loc"] != "reference_list"))


def of_highlights(conn: sqlite3.Connection, condition: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    found = []
    for r in conn.execute(
        f"""SELECT h.*, d.work_id, d.format, COALESCE(p.printed_page, '') AS printed
            FROM highlights h JOIN documents d ON d.id = h.document_id LEFT JOIN pages p ON p.document_id = h.document_id AND p.page_num = h.page_num AND h.page_num > 0
            WHERE {condition} ORDER BY d.is_main DESC, d.id, h.page_num, h.sort_index, h.id""",
        params,
    ):
        # What is printed on the page is worth more than the label, which Zotero often takes from the count of the file.
        label = r["printed"] or (r["page_label"] if r["page_label"] != str(r["page_num"]) else "")
        found.append({
            "id": f"h{r['id']}", "work_id": r["work_id"], "text": _tidy(r["text"]), "comment": _tidy(r["comment"]), "color": r["color"], "tags": json.loads(r["tags_json"]),
            "page_num": r["page_num"] or page_of_cfi(r["position_json"]), "printed_page": label, "in_flow": r["format"] == "epub", "cites": "", "embedded": r["embedded"],
        })
    return found


def _passages(conn: sqlite3.Connection, condition: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The passages with citations. One with several is a single excerpt, that says all it cites."""
    found: Dict[Tuple[int, int, str], Dict[str, Any]] = {}
    for r in conn.execute(
        f"""SELECT ce.id, ce.citing_work_id AS work_id, ce.quote_passage, ce.page_num, ce.printed_page, ce.cited_author_name, ce.cited_title, ce.cited_year, ce.cited_kind, d.format
            FROM citation_events ce LEFT JOIN documents d ON d.id = ce.document_id
            WHERE ce.quote_passage != '' AND ce.where_loc != 'reference_list' AND {condition} ORDER BY ce.citing_work_id, ce.page_num, ce.end_pos, ce.id""",
        params,
    ):
        cited = cited_as(r)
        key = (r["work_id"], r["page_num"], r["quote_passage"])
        if key in found:
            if cited not in found[key]["cites"].split("; "):
                found[key]["cites"] += f"; {cited}"
        else:
            found[key] = {
                "id": f"c{r['id']}", "work_id": r["work_id"], "text": _tidy(r["quote_passage"]), "comment": "", "color": "", "tags": [],
                "page_num": r["page_num"], "printed_page": r["printed_page"], "in_flow": r["format"] == "epub", "cites": cited,
            }
    return list(found.values())


def collect(conn: sqlite3.Connection, only: Optional[Set[int]] = None, q: str = "", highlights: bool = True, passages: bool = True, code: Union[str, Sequence[str]] = "", every: bool = False) -> Dict[str, Any]:
    """The excerpts of these works that have all the words, in the order of the books. With codes, the highlights that have one of them or, with `every`, all."""
    words, codes = _words(q), listed(code)
    scope = {"only": None if only is None else json.dumps(sorted(only))}
    found: List[Dict[str, Any]] = []
    if highlights:
        found += [
            h for h in of_highlights(conn, f"{SAYS} AND (:only IS NULL OR d.work_id IN (SELECT value FROM json_each(:only)))", scope)
            if _has(words, h["text"], h["comment"], *h["tags"]) and (not codes or has_codes({key_of(t) for t in h["tags"] if is_code(t)}, codes, every))
        ]
    if passages and not codes:
        condition = "(:only IS NULL OR ce.citing_work_id IN (SELECT value FROM json_each(:only)))"
        if words:  # the index gives those that may have the words, cutting them its own way, and `_has` decides
            condition += " AND ce.id IN (SELECT event_id FROM passages_fts WHERE passages_fts MATCH :words)"
            scope["words"] = "quote_passage : (" + " AND ".join(f'"{w[:max(4, len(w) - 4)]}"*' for w in words) + ")"
        found += [p for p in _passages(conn, condition, scope) if _has(words, p["text"])]
    say_cited(conn, found[:MOST])
    return {"total": len(found), "groups": by_work(conn, found[:MOST])}


def by_work(conn: sqlite3.Connection, items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    of: Dict[int, List[Dict[str, Any]]] = {}
    for item in items:
        of.setdefault(item["work_id"], []).append(item)
    return [{"work": w, "items": sorted(of[w["id"]], key=lambda i: i["page_num"])} for w in maps._works(conn, of)]


def page_label(item: Dict[str, Any]) -> str:
    """The page to cite. The count of the file is not one, so it says so."""
    if item["printed_page"]:
        return item["printed_page"] if "§" in item["printed_page"] else f"p. {item['printed_page']}"
    return say("p. {} do PDF", item["page_num"]) if item["page_num"] and not item["in_flow"] else ""


def _inside(text: str) -> str:
    """A text to go between quotation marks, where those it has become single."""
    whole = re.fullmatch(r"“([^“”]*)”", text)
    return whole[1] if whole else text.replace("“", "‘").replace("”", "’")


def quotation(text: str, said: str) -> str:
    """A passage with its citation, in quotation marks unless ABNT sets it apart."""
    return f"{text} {said}" if len(text) > LONG else f"“{_inside(text)}” {said}"


def export(conn: sqlite3.Connection, title: str, ids: Sequence[str], cites: bool = False) -> bytes:
    """The chosen excerpts as a .docx, each with its citation, and the references. With `cites`, also what is cited in each."""
    chosen = {kind: json.dumps([int(i[1:]) for i in ids if i[0] == kind]) for kind in "hc"}
    # A passage is asked for by one of its citations, so all those of the works come and the chosen ones stay.
    works = json.dumps([r[0] for r in conn.execute("SELECT DISTINCT citing_work_id FROM citation_events WHERE id IN (SELECT value FROM json_each(?))", (chosen["c"],))])
    items = of_highlights(conn, f"{SAYS} AND h.id IN (SELECT value FROM json_each(:ids))", {"ids": chosen["h"]})
    items += [p for p in _passages(conn, "ce.citing_work_id IN (SELECT value FROM json_each(:works))", {"works": works}) if p["id"] in set(ids)]
    if not items:
        raise LookupError("Estes trechos não existem mais. Abra o fichamento de novo.")
    if cites:
        say_cited(conn, items)
    groups = by_work(conn, items)
    records = abnt.records(conn, [g["work"]["id"] for g in groups])
    abnt.tell_apart(records.values())
    paragraphs: List[Tuple[str, Sequence[docx.Run]]] = [("title", [(title, "")])]
    if len(groups) == 1:
        paragraphs.append(("reference", abnt.reference(records[groups[0]["work"]["id"]])))
    for g in groups:
        record = records[g["work"]["id"]]
        if len(groups) > 1:
            paragraphs.append(("heading", [(f"{g['work']['title']} {abnt.citation(record)}", "")]))
        for item in g["items"]:
            said = abnt.citation(record, page_label(item))
            if item["text"]:
                paragraphs.append(("quote" if len(item["text"]) > LONG else "comment", [(f"{quotation(item['text'], said)}.", "")]))
            if item["comment"]:
                paragraphs.append(("comment", [(say("Comentário: "), "b"), (item["comment"] + ("" if item["text"] else f" {said}"), "")]))
            if cites and item["cites"]:
                paragraphs.append(("comment", [(say("Cita: "), "b"), (f"{item['cites']}.", "")]))
    if len(groups) > 1:
        paragraphs.append(("heading", [(say("REFERÊNCIAS"), "")]))
        paragraphs += [("reference", runs) for runs in sorted((abnt.reference(r) for r in records.values()), key=abnt.sort_key)]
    return docx.write(paragraphs)
