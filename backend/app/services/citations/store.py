"""Saves the citations of a document: one row of `citation_events` for each, with the passage it supports."""

import json
import re
import sqlite3
from collections import Counter, defaultdict
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.db import insert_row
from app.services.citations import engine, identify
from app.services.citations.notes import SourceNote, section_at
from app.services.citations.references import PRIMARY_LABELS, QUOTED_RE, YEAR_RE, Citation, fold, surname_of
from app.services.citations.resolve import LEVELS, LOW, MEDIUM, Found
from app.services.names import same_person
from app.services.pages import Page, passage_text

NOTE_NAMES = {"footnote": "Nota de rodapé", "chapter": "Nota de fim de capítulo", "endnote": "Nota", "linked": "Nota"}

# Tried in this order, on what the note says around the reference and on what the text says near the author's name.
STANCE_CUES = [
    ("criticizes", re.compile(
        r"\b(?:contrary to|fails? to|unlike|overlook\w*|misread\w*|disagree\w*|mistaken\w*|for a (?:critique|criticism|different view|dissenting)|criti(?:que|cism|ci[sz]es?|ci[sz]ed) (?:of)?|challenges?|"
        r"cr[íi]ticas? (?:a|à|ao|aos|às|d[aeo]s?|contundente|feita)|critic(?:a|ou|am|aram|ado|ando)|discord\w+|refut\w+|contest(?:a|ou|am|ado|ando)|equivoc\w+|equ[íi]voco|ao contr[áa]rio d|diverg\w+|diverj\w+|"
        r"em desacordo|problematiza\w*|n[ãa]o concord\w+|reducionis\w+|simplifica\w* demais)\b", re.I)),
    ("builds_on", re.compile(
        r"\b(?:build(?:s|ing)? (?:up)?on|following|draw(?:s|ing|n)? (?:up)?on|inspired by|based on|indebted to|i (?:follow|rely|owe|borrow)|relies on|as (?:\w+ ){0,3}(?:shows?|has shown|have shown|argues?|has argued|demonstrates?|points? out|notes?)|"
        r"basead[oa]s? em|com base em|a partir d|apoi(?:o|a|ado|ada|amos|ando)(?:-me|-se)? (?:em|n)|inspirad[oa]s? (?:em|n)|sig(?:o|uimos|uindo)|na esteira d|tribut[áa]ri[oa] d|"
        r"segundo|conforme|de acordo com|para (?=[A-ZÀ-Ý])|como (?:\w+ ){0,3}(?:mostr\w+|demonstr\w+|argument\w+|observ\w+|apont\w+|indic\w+|suger\w+|afirm\w+|assinal\w+|ressalt\w+|lembr\w+|destac\w+)|"
        r"seg[úu]n|suivant|selon|laut|nach)\b", re.I)),
    ("comparison", re.compile(
        r"\b(?:compar(?:e|ed|ing|ison)|similar(?:ly)? to|in contrast|by contrast|whereas|parallels?|"
        r"compar(?:e-se|ar|a[çc][ãa]o|ativamente|ando)|semelhante\w*|ao passo que|em contraste|diferentemente d|paralelo\w*|por outro lado|em contrapartida)\b", re.I)),
]


def _stance(found: Found, passage: str, note_text: str) -> str:
    citation = found.citation
    if citation.kind == "primary":
        return "evidence"
    surname = re.escape(surname_of(citation.authors[0])) if citation.authors else ""
    # What the note says before the title, not what the title says.
    probe = QUOTED_RE.sub(" ", found.raw.replace(citation.title, " ") if citation.title else found.raw)
    probe = re.split(rf"\b{surname}\b", probe, maxsplit=1, flags=re.I)[0][-200:] if surname and re.search(rf"\b{surname}\b", probe, re.I) else ""
    if not found.mention and probe and (at := note_text.find(found.raw[:40])) > 0 and len(probe) < 40:  # the sentence that leads to it
        probe = re.split(r"[;.]\s", note_text[max(0, at - 160):at])[-1] + probe
    for stance, cue in STANCE_CUES:
        if cue.search(probe):
            return stance
    if surname and (named := re.search(rf"\b{surname}\b", passage)):
        near = passage[max(0, named.start() - 90):named.end() + 90]
        for stance, cue in STANCE_CUES:
            if cue.search(near):
                return stance
    return "cites"


def _depth(times: int, named: int) -> str:
    """How much the book deals with a work: how many times it is cited, and whether the text names its author."""
    if times >= 8 or named >= 2 and times >= 4:
        return "central"
    if times >= 3 or named >= 1:
        return "substantive"
    return "supporting" if times == 2 else "passing"


def _known_names(conn: sqlite3.Connection) -> Dict[str, List[Tuple[int, str]]]:
    names: Dict[str, List[Tuple[int, str]]] = defaultdict(list)
    for r in conn.execute("SELECT id, name FROM thinkers"):
        names[fold(surname_of(r["name"]))].append((r["id"], r["name"]))
    return names


class _Saver:
    def __init__(self, conn: sqlite3.Connection, work_id: int, document_id: int, pages: Sequence[Page], outline: Sequence[Sequence[Any]]):
        self.conn, self.work_id, self.document_id, self.pages, self.outline = conn, work_id, document_id, pages, outline
        self.by_num = {p.num: p for p in pages}
        self.library = identify.library_index(conn, but=work_id)
        self.zotero = identify.zotero_index(conn)
        self.names = _known_names(conn)
        self._identified: Dict[Tuple[str, str, int], Dict[str, Any]] = {}

    def cited(self, citation: Citation, resolved: bool) -> Dict[str, Any]:
        """The columns that say which work or source it is."""
        author = citation.authors[0] if citation.authors else "Autor desconhecido"
        if citation.kind == "primary":
            title = (citation.title or citation.raw)[:300]
            return {
                "cited_author_name": author, "cited_title": title, "cited_year": citation.year, "cited_kind": citation.primary_type,
                "cited_source_id": identify.source_for(self.conn, citation.primary_type, author, "", 0),
            }
        key = (author, citation.title, citation.year)
        if key not in self._identified:
            self._identified[key] = self._work(citation, author, resolved)
        return self._identified[key]

    def _work(self, citation: Citation, author: str, resolved: bool) -> Dict[str, Any]:
        same = [(i, n) for i, n in self.names.get(fold(surname_of(author)), []) if same_person(n, author)]
        thinker_id, author = same[0] if len(same) == 1 else (None, author)
        known = self.library.match(citation.authors, citation.title, citation.year) if citation.title else None
        in_zotero = self.zotero.match(citation.authors, citation.title, citation.year) if self.zotero and citation.title else None
        if not citation.title and citation.authors:
            known = self.library.of_year(citation.authors[0], citation.year, near=1)
            in_zotero = self.zotero.of_year(citation.authors[0], citation.year) if self.zotero else None
        row: Dict[str, Any] = {"cited_kind": "work", "cited_thinker_id": thinker_id, "cited_work_id": known.work_id if known else None}
        if it_is := known or in_zotero:
            row["cited_zotero_key"] = (known and known.zotero_key) or (in_zotero.zotero_key if in_zotero else "")
            if it_is.authors:
                author = it_is.authors[0]
                row["cited_thinker_id"] = it_is.thinker_id or thinker_id
        title = it_is.title if it_is else citation.title
        year = (it_is.year if it_is else 0) or citation.year
        row.update(cited_author_name=author, cited_title=(title or (f"{author} ({year})" if year else citation.raw))[:300], cited_year=year)
        if title and (resolved or it_is):
            row["cited_source_id"] = identify.source_for(self.conn, "work", author, title, year, row["cited_work_id"], row.get("cited_zotero_key", ""))
        return row

    def notes(self, notes: Sequence[SourceNote]) -> Dict[int, int]:
        ids = {}
        for n in notes:
            (start, end), *more = n.parts
            ids[id(n)] = insert_row(self.conn, "notes", {
                "document_id": self.document_id, "number": n.number, "section": n.section[:120], "text": n.text, "kind": n.kind,
                "start_page": start[0], "start_pos": start[1], "end_page": end[0], "end_pos": end[1],
                "more_json": json.dumps([[a[0], a[1], b[1]] for a, b in more]),
                "marker_page": n.marker[0][0] if n.marker else 0, "marker_start": n.marker[0][1] if n.marker else 0, "marker_end": n.marker[1][1] if n.marker else 0,
            })
        return ids

    def text(self, passage: Optional[Tuple[Tuple[int, int], Tuple[int, int]]]) -> str:
        return passage_text(self.pages[passage[0][0] - 1:passage[1][0]], *passage) if passage else ""


def save(conn: sqlite3.Connection, work_id: int, document_id: int, pages: Sequence[Page], outline: Sequence[Sequence[Any]], reading: engine.Reading) -> Dict[str, Any]:
    from app.services.ingestor import detect_section

    said = json.loads(conn.execute("SELECT profile_set_json FROM documents WHERE id = ?", (document_id,)).fetchone()[0])
    found, notes, profile = engine.choose(reading, said)
    conn.execute("UPDATE documents SET profile_json = ? WHERE id = ?", (json.dumps(profile, ensure_ascii=False), document_id))
    saver = _Saver(conn, work_id, document_id, pages, outline)
    note_ids = saver.notes(notes)

    rows: List[Tuple[Found, Dict[str, Any], str]] = []
    seen = set()
    for f in found:
        cited = saver.cited(f.citation, f.level > LOW or f.work is not None)
        passage = f.note.passage if f.note else f.mention.passage if f.mention else None
        if not f.note:  # the same work twice in one sentence is one citation
            key = (passage, cited["cited_author_name"], cited["cited_title"], cited["cited_year"])
            if key in seen:
                continue
            seen.add(key)
        rows.append((f, cited, saver.text(passage)))

    places: Dict[Any, set] = defaultdict(set)
    named: Counter = Counter()
    keys = []
    for f, cited, quote in rows:
        key = cited.get("cited_source_id") or (cited["cited_author_name"], cited["cited_title"])
        surname = surname_of(cited["cited_author_name"])
        in_text = f.mention.how == "explicit" if f.mention and not f.note else bool(
            f.citation.kind != "primary" and len(surname) > 2 and re.search(rf"\b{re.escape(surname)}\b", quote)
        )
        places[key].add(id(f.note) if f.note else f.mention and f.mention.passage)
        named[key] += in_text
        keys.append((key, in_text))

    for (f, cited, quote), (key, in_text) in zip(rows, keys):
        note, mention = f.note, f.mention
        level = max(f.level, MEDIUM) if cited.get("cited_zotero_key") or cited.get("cited_work_id") else f.level
        if note and note.placed:  # nothing calls it: its passage was found by what it says
            level = min(level, MEDIUM if note.placed == "sure" else LOW)
        elif note and not note.marker:  # nobody knows which passage it supports
            level = min(level, MEDIUM if note.kind == "footnote" else LOW)
        elif note and note.guessed:
            level = min(level, MEDIUM)
        kind = f"fonte primária ({PRIMARY_LABELS.get(f.citation.primary_type, f.citation.primary_type)})" if f.citation.kind == "primary" else ""
        via = saver.cited(f.via.citation, f.via.work is not None) if f.via else {}
        explanation = " · ".join(filter(None, [
            f"{NOTE_NAMES[note.kind]} {note.number if note.number != '?' else 'sem número'}" if note else "No texto", kind, f.rule,
            f"citada por meio de {via['cited_author_name']}, {via['cited_title'][:80]}" if via else "",
            "" if not note or note.marker or note.placed else "chamada não encontrada no texto",
            "trecho deduzido pelo que a nota diz e pela ordem das notas" if note and note.placed else "",
            "chamada deduzida pelas notas vizinhas" if note and note.guessed else "",
        ]))
        passage = note.passage if note else mention.passage if mention else None
        start, end = passage or ((0, 0), (0, 0))
        # Without a marker, the note itself is what can be shown.
        page, offset = (note.marker[0] if note.marker else note.passage[1] if note.passage else note.start) if note else mention.at if mention else (0, 0)
        origin = note.start if note and note.placed else (page, offset)  # a better guess of the place must not make it another citation
        context = note.context if note else mention.context if mention else ("", "")
        section = note.section if note else (mention.section if mention else "") or detect_section(saver.by_num[page].text[:offset])
        insert_row(conn, "citation_events", {
            "citing_work_id": work_id, **cited, "via_source_id": via.get("cited_source_id"),
            "where_loc": "footnotes" if note else "in_text",
            "how_cited": "explicit" if in_text else "not_named" if note else "parenthetical",
            "stance": _stance(f, quote, note.text if note else ""), "engagement_depth": _depth(len(places[key]), named[key]),
            "page_num": page, "printed_page": saver.by_num[page].printed_at(offset) if not note or note.marker or note.passage or note.kind == "footnote" else "",
            "section_name": section[:120], "quote_passage": quote, "context_before": context[0], "context_after": context[1],
            "note_text": f"[{note.number}] {note.text}"[:4000] if note else "", "explanation": explanation,
            "resolved": int(level > LOW or f.work is not None or f.citation.kind == "primary"), "verified": 0,
            "document_id": document_id, "start_page": start[0], "start_pos": start[1], "end_page": end[0], "end_pos": end[1],
            "note_id": note_ids[id(note)] if note else None, "confidence": LEVELS[level],
            "origins_json": json.dumps([{"page": origin[0], "pos": origin[1], "note": note.number if note else "", "raw": f.raw[:200]}], ensure_ascii=False),
        })

    listed = _listed_only(conn, saver, reading, {cited.get("cited_work_id") for _, cited, _ in rows})
    unread = _unread(notes, found)
    unresolved = sum(1 for f, cited, _ in rows if f.citation.kind == "short" and not f.work and not cited.get("cited_zotero_key") and not cited.get("cited_work_id"))
    total = len(rows) + unread
    conn.execute(
        """UPDATE works SET declared_ref_count = ?, extracted_ref_count = ?, unresolved_ref_count = ?, verification_status = ?, read_status = 'parsed' WHERE id = ?""",
        (total, len(rows), unread + unresolved, "ok" if total == 0 or len(rows) >= 0.8 * total else "warning", work_id),
    )
    return {
        "mode": "+".join(profile["systems"]) or "none", "profile": profile, "notes_total": len(notes), "notes_anchored_in_body": sum(1 for n in notes if n.marker),
        "notes_with_citations": len({id(f.note) for f in found if f.note}), "events_created": len(rows) + listed,
        "primary_sources": sum(1 for f, _, _ in rows if f.citation.kind == "primary"), "declared_refs": total, "unresolved": unread + unresolved,
    }


def _unread(notes: Sequence[SourceNote], found: Sequence[Found]) -> int:
    """The notes that look like they cite something, and gave nothing."""
    read = {id(f.note) for f in found if f.note}
    return sum(1 for n in notes if id(n) not in read and len(n.text) < 600 and re.search(rf"{YEAR_RE.pattern}|\bpp?\.\s?\d|cit\.", n.text))


def _listed_only(conn: sqlite3.Connection, saver: _Saver, reading: engine.Reading, cited: set) -> int:
    """The works of the library that are in the bibliography of this one and that its text never cites."""
    added = 0
    for entry in reading.entries:
        work = saver.library.match(entry.citation.authors, entry.citation.title, entry.citation.year) if entry.citation.kind == "full" else None
        if not work or work.work_id in cited:
            continue
        cited.add(work.work_id)
        columns = saver.cited(entry.citation, True)
        (page, start), (last, end) = entry.start, entry.end
        insert_row(conn, "citation_events", {
            "citing_work_id": saver.work_id, **columns, "where_loc": "reference_list", "how_cited": "not_named",
            "page_num": page, "printed_page": saver.by_num[page].printed_at(start), "section_name": section_at(saver.outline, entry.start, "Referências")[:120],
            "quote_passage": saver.text((entry.start, entry.end)), "explanation": "Só na bibliografia da obra", "resolved": 1, "verified": 0,
            "document_id": saver.document_id, "start_page": page, "start_pos": start, "end_page": last, "end_pos": end, "confidence": "high",
            "origins_json": json.dumps([{"page": page, "pos": start, "note": "", "raw": entry.citation.raw[:200]}], ensure_ascii=False),
        })
        added += 1
    return added
