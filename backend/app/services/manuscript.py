"""Reviews a chapter of the dissertation, in .docx, against its list of references, ABNT and the user's own library.

The steps:

  1. `docx.read`      the paragraphs, with the notes
  2. `_references`    the entries of the list at the end
  3. `_uses`          every citation, in the text and in the notes, and which entry it is of
  4. `_quotations`    every direct quotation, and the citation that goes with it
  5. the checks       each gives findings: a citation without reference, a reference nobody cites, a page that is missing...

A finding has a key made of what it says and not of where it is, so that what the user dismissed stays dismissed when the
chapter is reviewed again. The same problem in several places is one finding, with its places. Nothing leaves the computer
and the file is not kept: only the findings are.
"""

import json
import re
import sqlite3
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.db import json_loads
from app.language import exact, say
from app.services import abnt, docx, zotero
from app.services.citations import author_date
from app.services.citations.author_date import PAGES, PAREN_RE, Mention
from app.services.citations.bibliography import AFTER_RE, HEADING_RE, SAME_AUTHOR_RE, Entry, _entry
from app.services.citations.engine import language_of
from app.services.citations.identify import Index, Known, library_index, zotero_index
from app.services.citations.notes import LO, UP, SourceNote
from app.services.citations.references import YEAR, Citation, fold, match_authors, parse_note
from app.services.citations.resolve import LOW, fits, resolve
from app.services.docx import Paragraph
from app.services.llm_provider import get_settings
from app.services.names import compatible, name_tokens
from app.services.pages import load_pages
from app.services.quotes import WORD_RE, Match, Text, pages_of

MONTHS = ("janeiro", "fevereiro", "marco", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")
SHORT = 5  # words: a quotation with fewer is a term, not a passage
UNSOURCED = 8  # words from which a passage in quotation marks without a citation is worth a warning


@dataclass
class Reference:
    """An entry of the list at the end."""

    text: str
    order: int
    citation: Optional[Citation]
    year: int
    letter: str
    heads: List[str]  # surnames, folded, or the whole name of a body
    is_person: bool
    part: int = 0  # of the list: sources and bibliography each have their own order
    cited: bool = False


@dataclass
class Use:
    """A citation in its place."""

    paragraph: int
    start: int
    end: int
    authors: List[str]
    year: int
    letter: str
    title: str
    page: str  # as it is written; empty when there is none
    how: str  # parenthetical | explicit | note
    raw: str
    sure: bool = True
    primary: bool = False
    reference: Optional[Reference] = None
    via: Optional["Use"] = None  # apud: where it was read
    is_ibid: bool = False  # `(Ibidem, p. 5)` in the text


@dataclass
class Quotation:
    paragraph: int
    start: int
    end: int
    text: str
    is_block: bool
    use: Optional[Use] = None


@dataclass
class Place:
    section: str
    note: int
    before: str
    hit: str
    after: str
    better: str = ""  # what to write there


@dataclass
class Finding:
    kind: str
    key: str
    title: str
    detail: str = ""
    suggestion: List[abnt.Run] = field(default_factory=list)  # the reference, as the data of the work give it
    places: List[Place] = field(default_factory=list)
    work_id: Optional[int] = None
    page_num: int = 0  # in the file of that work
    zotero_key: str = ""


# --------------------------------------------------------------------------- the list of references


def _is_list_heading(p: Paragraph) -> bool:
    return p.kind != "contents" and not p.in_table and len(p.text) < 70 and bool(HEADING_RE.match(p.text))


def _references(paragraphs: Sequence[Paragraph]) -> Tuple[List[Reference], Set[int]]:
    """The entries, and which paragraphs are not text: the list itself."""
    text = [i for i, p in enumerate(paragraphs) if not p.note and not p.in_table]
    found: List[Reference] = []
    taken: Set[int] = set()
    at = 0
    while at < len(text):
        if not _is_list_heading(paragraphs[text[at]]):
            at += 1
            continue
        # `Fontes primárias`, `Livros` and `Jornais` may be parts of the same list, so it goes on after them while there are entries.
        while at < len(text):
            end = next((j for j in range(at + 1, len(text)) if _ends_list(paragraphs[text[j]])), len(text))
            entries = _entries([paragraphs[i] for i in text[at + 1:end]], len(found))
            if entries is None:
                at += 1
                break
            for entry in entries:
                entry.part = at
            found += entries
            taken.update(text[at:end])
            at = end
            if at < len(text) and AFTER_RE.match(paragraphs[text[at]].text):
                break
    return found, taken


def _ends_list(p: Paragraph) -> bool:
    return p.kind == "heading" or _is_list_heading(p) or len(p.text) < 60 and bool(AFTER_RE.match(p.text))


def _entries(paragraphs: Sequence[Paragraph], order: int) -> Optional[List[Reference]]:
    """What is under a heading, if it is a list of references: `Fontes` may also be a chapter on them."""
    found: List[Reference] = []
    authors: List[str] = []
    alike = 0
    texts: List[str] = []
    for p in paragraphs:
        text = re.sub(r"\s+", " ", p.text).strip()
        if texts and re.match(r"https?://|Acess(?:o|ado) em", text):  # the address went to a line of its own
            texts[-1] += f" {text}"
        else:
            texts.append(text)
    for text in texts:
        if len(text) < 15 or text.startswith("["):  # an instruction of the template
            continue
        citation = _entry(text, authors)
        if citation and citation.kind == "full":
            authors = citation.authors
        found.append(_reference(text, order + len(found), citation))
        if SAME_AUTHOR_RE.match(text) and len(found) > 1:
            found[-1].heads, found[-1].is_person = found[-2].heads, found[-2].is_person
        alike += bool(citation or SAME_AUTHOR_RE.match(text) or re.match(rf"[{UP}][{UP}\s,'’.-]{{3,}}", text) and re.search(YEAR, text))
    return found if found and alike >= 0.4 * len(found) else None


def _reference(text: str, order: int, citation: Optional[Citation]) -> Reference:
    known = match_authors(text)
    is_person = bool(known and known.style in ("abnt", "inverted") and "," in text[:known.end])
    people = citation.authors if citation and (citation.kind == "full" or is_person) else known.names if known else []
    heads = [t[-1] for a in people if (t := name_tokens(a))]
    if not is_person:  # `BRASIL. Ministério da Marinha`, `INSTITUTO BRASILEIRO DE GEOGRAFIA E ESTATÍSTICA`
        heads = [_letters(re.split(r"[.(,]", text, maxsplit=1)[0])]
    # The year of the entry is the last one, but not the day the page was opened.
    said = re.split(r"\b(?:Acess(?:o|ado)|Dispon[íi]vel)\b", text, flags=re.I)[0]
    years = [(int(m[1]), m[2]) for m in re.finditer(rf"(?<![\d./-])c?({YEAR})([a-z]?)(?![\w/]|\s?[-–]\s?\d)", said)]
    wanted = citation.year if citation else 0
    year, letter = next((y for y in reversed(years) if not wanted or y[0] == wanted), years[-1] if years else (wanted, ""))
    return Reference(text, order, citation, year, letter, heads, is_person)


def _named(use: Use) -> str:
    return "; ".join("Brasil" if a == "Brasil (governo)" else a for a in use.authors)


def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", " ", fold(text)).strip()


# --------------------------------------------------------------------------- the citations

LOCATOR_RE = re.compile(r"\s*[,:;]?\s*((?:pp?|pgs?|p[áa]gs?|fls?|ff?|fols?|locs?|local|posi[çc][ãa]o|pos|caps?|cap[íi]tulo|v|vol|t)\s?\.?\s*[\divxlc]+(?:\s?[-–,]\s?\d+)*|n\. ?p\.|n[ãa]o paginado|online|§+\s?\d+|:?\s*\d+(?:\s?[-–]\s?\d+)?(?=\s*[);,]))", re.I)
PAGE_IN_NOTE_RE = re.compile(r"(?:\bpp?|\bpgs?|\bp[áa]gs?|\bfls?|\bcaps?)\.?\s*([\divxlc]+(?:\s?[-–]\s?\d+)?)|[,:]\s(\d{1,4}(?:\s?[-–]\s?\d+)?)\.?\s*$", re.I)


IBID_IN_TEXT_RE = re.compile(r"\((ibid(?:em)?\.?|idem|id\.)(?=[\s,;.)])[^()]{0,40}\)", re.I)


def _page_after(text: str, at: int) -> str:
    """The page that comes after a year: `2010, p. 45`."""
    m = LOCATOR_RE.match(text, re.compile(r"[a-z]?").match(text, at).end())  # type: ignore[union-attr]
    return m[1].strip() if m else ""


def _uses(paragraphs: Sequence[Paragraph], skip: Set[int], references: Sequence[Reference]) -> List[Use]:
    """Every citation, each with its entry."""
    uses: List[Use] = []
    by_citation: Dict[int, Use] = {}
    vias: List[Tuple[Use, Citation]] = []

    def add(use: Use, citation: Citation) -> None:
        uses.append(use)
        by_citation[id(citation)] = use
        if citation.via:
            vias.append((use, citation.via))

    noted: Dict[int, List[int]] = defaultdict(list)
    for i, p in enumerate(paragraphs):
        if p.note:
            noted[p.note].append(i)
        elif i not in skip and p.kind != "contents":
            for m in _mentions(p.text, references):
                add(_from_mention(m, i, p), m.citation)
            for m in IBID_IN_TEXT_RE.finditer(p.text):
                before = [u for u in uses if (u.paragraph, u.start) < (i, m.start())]
                if before:
                    last = max(before, key=lambda u: (u.paragraph, u.start))
                    last = last.via or last
                    other = re.match(rf"[\s,.]*({YEAR})([a-z]?)\b", p.text[m.end(1):])  # (Idem, 2009, p. 5): another work of the same author
                    end = m.end(1) + (other.end() if other else 0)
                    uses.append(replace(
                        last, paragraph=i, start=m.start(1), end=end, page=_page_after(p.text, end), how="parenthetical", via=None, is_ibid=True,
                        year=int(other[1]) if other else last.year, letter=other[2] if other else last.letter,
                    ))

    # The notes are read by the rules of the citation engine, which knows what ibid. and op. cit. stand for.
    called = {number: (i, offset) for i, p in enumerate(paragraphs) for offset, number in p.calls}
    read: List[Tuple[SourceNote, List[Citation]]] = []
    where: Dict[int, int] = {}
    for number, group in sorted(noted.items()):
        for i in group:
            p = paragraphs[i]
            citations = parse_note(p.text)
            said = " ".join(c.raw for c in citations)
            for m in author_date.in_note(p.text):
                if not (str(m.citation.year) in said and m.citation.authors[0].split()[-1] in said):
                    add(_from_mention(m, i, p), m.citation)
            if citations:
                at = called.get(number, (i, 0))
                note = SourceNote(str(number), p.section, p.text, [(at, at)], "footnote", (at, at))
                where[id(note)] = i
                read.append((note, citations))
    entries = [Entry(r.citation, (0, 0), (0, 0)) for r in references if r.citation and r.citation.kind == "full"]
    for f in resolve(read, [], entries, {}):
        if not f.note:
            continue
        i = where[id(f.note)]
        start = max(0, paragraphs[i].text.find(f.raw[:40]))
        page = PAGE_IN_NOTE_RE.search(f.raw)
        c = f.citation
        add(
            Use(i, start, start + len(f.raw), list(c.authors), c.year, c.letter, c.title, (page[1] or page[2]) if page else "", "note", f.raw, f.level > LOW and c.sure, c.kind == "primary"),
            c,
        )
    for use, via in vias:
        use.via = by_citation.get(id(via))
    for use in uses:
        use.reference = _find(use, references)
        # `em Corrientes, e Ricardo Salles (1990)`: what comes before the name of the author may look like another one.
        for n in range(1, len(use.authors)) if use.how == "explicit" and not use.reference else ():
            if found := _find(replace(use, authors=use.authors[n:]), references):
                use.authors, use.reference = use.authors[n:], found
                break
    return uses


BODY_ITEM_RE = re.compile(rf"(?:^|;\s*|\b(?:apud|ver|cf\.)\s)(?P<name>[{UP}][^;:,()\d]{{2,120}}?),\s(?P<year>{YEAR})(?P<letter>[a-z]?)\b(?!\s?[-–]\s?\d)")
SMALL = {"de", "da", "do", "das", "dos", "e", "para", "a", "o", "em", "of", "the", "and", "for"}


def _mentions(text: str, references: Sequence[Reference]) -> List[Mention]:
    """The citations by author and year, with those of institutions, which the engine leaves out as it cannot tell them from places and events."""
    found = author_date.find(text)
    bodies = [r for r in references if not r.is_person and r.heads and r.heads[0]]
    for m in PAREN_RE.finditer(text) if bodies or re.search(YEAR, text) else ():
        years = re.match(rf"\s*({YEAR})([a-z]?)\b", m[1])
        if years:  # segundo o Instituto Tal (1993)
            before = _letters(text[max(0, m.start() - 160):m.start()])
            # `Universidade Federal de Santa Catarina` is not `Santa Catarina`.
            body = next((r for r in bodies if len(r.heads[0]) > 3 and re.search(rf"(?:^|(?<!\sde)\s){re.escape(r.heads[0])}$", before)), None)
            if body:
                name = re.split(r"[.(,]", body.text, maxsplit=1)[0].strip()
                found = [f for f in found if not m.start() < f.start < m.end() or f.start > m.start(1) + years.end()]
                start = m.start(1) + years.start(1)
                found.append(Mention(start, m.start(1) + years.end(), Citation("short", [name], "", int(years[1]), f"{name}, {years[1]}", "autor-data", letter=years[2]), "explicit", True))
            elif not any(m.start() < f.start < m.end() and f.how == "explicit" for f in found) and (name := _listed_before(text[:m.start()], int(years[1]), references)):
                found.append(Mention(m.start(1) + years.start(1), m.start(1) + years.end(), Citation("short", [name], "", int(years[1]), f"{name}, {years[1]}", "autor-data", letter=years[2]), "explicit", True))
            continue
        for item in BODY_ITEM_RE.finditer(m[1]):
            start = m.start(1) + item.start("year")
            name = item["name"].strip()
            words = [w for w in name.split() if w.lower() not in SMALL]
            if any(abs(f.start - start) < 5 for f in found) or len(words) > 10 or not all(w[0].isupper() for w in words) or re.match(rf"\d|(?:ibid|ibidem|idem|id)\b|{'|'.join(MONTHS)}", fold(name)):
                continue
            found.append(Mention(start, m.start(1) + item.end(), Citation("short", [name], "", int(item["year"]), f"{name}, {item['year']}", "autor-data", letter=item["letter"]), "parenthetical", True))
    return sorted(found, key=lambda f: f.start)


def _listed_before(text: str, year: int, references: Sequence[Reference]) -> str:
    """
    `Segundo Álvaro Pereira do Monte (2001)`. The engine takes no name with a particle there, as `Batalha de Tsushima (1905)` looks
    the same, but here the list says who is an author.
    """
    before = author_date.BEFORE_RE.search(text[-110:])
    words = re.split(r"[,;]\s", before["people"])[-1].split() if before else []
    listed = [a for r in references if r.is_person and r.year == year and r.citation for a in r.citation.authors]
    return next((name for n in range(len(words) - 1) if words[n][0].isupper() for name in [" ".join(words[n:])] if any(compatible(name, a) for a in listed)), "")


# With a capital at the beginning of a sentence, these look like given names: `Também Silva (1998)`.
OPENINGS = set("tambem ainda ja assim como para portanto entao mas aqui depois antes hoje entretanto contudo porem quando enquanto embora afinal recentemente alem apos desde ate foi sao era outro outra asi ademas tambien".split())


def _from_mention(m: Mention, i: int, p: Paragraph) -> Use:
    names = [a for a in m.citation.authors if fold(a) not in OPENINGS]
    if names and (words := names[0].split()) and len(words) > 1 and fold(words[0]) in OPENINGS:
        names[0] = " ".join(words[1:])
    m.citation.authors = names or m.citation.authors
    return Use(i, m.start, m.end, m.citation.authors, m.citation.year, m.citation.letter, "", _page_after(p.text, m.start + 4), "note" if p.note else m.how, m.citation.raw, m.how == "parenthetical" or m.paged)


def _same_head(use: Use, r: Reference) -> bool:
    name = "Brasil" if use.authors[0] == "Brasil (governo)" else use.authors[0]
    whole, tokens = _letters(name), name_tokens(name)
    if r.is_person:
        if len(use.authors) > 1 and {t[-1] for a in use.authors if (t := name_tokens(a))} == set(r.heads):
            return True  # in another order
        return bool(tokens) and (tokens[-1] in r.heads[:1] or len(r.heads) > 1 and tokens[-1] in r.heads and len(use.authors) == 1 and use.title != "")
    head = r.heads[0]
    if not whole or not head:
        return False
    initials = "".join(w[0] for w in head.split() if len(w) > 2)
    return head.startswith(whole) or whole.startswith(head) or " " not in whole and len(whole) >= 3 and (whole == initials or whole in head.split() or whole in _letters(r.text[:120]).split())


def _find(use: Use, references: Sequence[Reference]) -> Optional[Reference]:
    if not use.authors:
        return None
    same = [r for r in references if _same_head(use, r)]
    if use.title:  # a note says the title, which tells more than the year
        titled = [r for r in same if fits(use.title, r.citation.title if r.citation else r.text) >= 0.75]
        return next((r for r in titled if r.year == use.year), titled[0] if titled else None)
    same = [r for r in same if r.year == use.year]
    return next((r for r in same if r.letter == use.letter), same[0] if same else None)


# --------------------------------------------------------------------------- the direct quotations

QUOTE_RE = re.compile(r"“([^“”]{3,3000})”|«([^«»]{3,3000})»|(?<![\w\"])\"([^\"]{3,3000})\"(?!\w)")
SENTENCE_RE = re.compile(rf"[.!?…](?=\s+[{UP}“\"])")


def _quotations(paragraphs: Sequence[Paragraph], skip: Set[int], uses: Sequence[Use]) -> List[Quotation]:
    here: Dict[int, List[Use]] = defaultdict(list)
    in_note: Dict[int, List[Use]] = defaultdict(list)
    for u in uses:
        here[u.paragraph].append(u)
        if number := paragraphs[u.paragraph].note:
            in_note[number].append(u)
    found: List[Quotation] = []
    for i, p in enumerate(paragraphs):
        if i in skip or p.kind in ("contents", "heading"):
            continue
        # In the notes, titles of articles are in quotation marks too: only what cites by author and year is looked at.
        citations = sorted(here[i], key=lambda u: u.start)
        if p.note and any(u.title for u in citations):
            continue
        if p.kind == "quote" and len(WORD_RE.findall(p.text)) >= UNSOURCED:
            last = PAREN_RE.search(p.text, max(0, p.text.rfind("(", 0, len(p.text))))
            end = last.start() if last and any(last.start() <= u.start < last.end() for u in citations) else len(p.text)
            use = next((u for u in citations if u.start >= end), None) or _called(p, len(p.text) - 3, len(p.text), in_note) or _just_before(paragraphs, i, here)
            found.append(Quotation(i, 0, end, p.text[:end].strip(), True, use))
            continue
        for m in QUOTE_RE.finditer(p.text):
            text = next(g for g in m.groups() if g)
            if len(WORD_RE.findall(text)) >= SHORT:
                found.append(Quotation(i, m.start(), m.end(), text.strip(), False, _of_quote(p, m.start(), m.end(), citations, in_note)))
    return found


def _called(p: Paragraph, start: int, end: int, in_note: Dict[int, List[Use]]) -> Optional[Use]:
    """What is cited by the note called there."""
    return next((in_note[number][0] for offset, number in p.calls if start <= offset <= end and in_note[number]), None)


def _just_before(paragraphs: Sequence[Paragraph], i: int, here: Dict[int, List[Use]]) -> Optional[Use]:
    """`Segundo Silva (2010, p. 45):` and then the quotation."""
    if i and paragraphs[i - 1].text.rstrip().endswith(":") and here[i - 1]:
        return max(here[i - 1], key=lambda u: u.start)
    return None


def _of_quote(p: Paragraph, start: int, end: int, citations: Sequence[Use], in_note: Dict[int, List[Use]]) -> Optional[Use]:
    """The citation that goes with a quotation: right after it, in the note it calls, before it in the sentence, or further on in it."""
    stop = SENTENCE_RE.search(p.text, end)
    stop_at = stop.start() if stop else len(p.text)
    if noted := _called(p, end, end + 3, in_note):
        return noted
    after = [u for u in citations if end <= u.start <= stop_at]
    if after and "“" not in p.text[end:after[0].start] and after[0].start - end < 60:
        return after[0]
    begins = [m.end() for m in SENTENCE_RE.finditer(p.text, 0, start)]
    before = [u for u in citations if (begins[-1] if begins else 0) <= u.start < start]
    if before:
        return before[-1]
    return after[0] if after else _called(p, end, stop_at + 2, in_note)


# --------------------------------------------------------------------------- the library


class _Shelf:
    """What the user has: the works here, with their text, and the items of Zotero."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.library: Index = library_index(conn)
        self.zotero = zotero_index(conn, keep=0)
        self._items: Optional[zotero.Library] = None
        if self.zotero:
            try:
                self._items = zotero.open_library(get_settings(conn))
            except zotero.ZoteroError:
                pass
        self._texts: Dict[int, Optional[Text]] = {}
        self._cited: Optional[Dict[Tuple[str, int], List[Citation]]] = None
        self._records: Dict[Tuple[Optional[int], str], Optional[abnt.Record]] = {}

    def _look(self, find: Callable[[Index], Optional[Known]]) -> Optional[Known]:
        return find(self.library) or (find(self.zotero) if self.zotero else None)

    def of_reference(self, r: Reference) -> Optional[Known]:
        c = r.citation
        return self._look(lambda index: index.match(c.authors, c.title, c.year)) if c and c.kind == "full" else None

    def of_use(self, use: Use) -> Optional[Known]:
        if use.reference and (known := self.of_reference(use.reference)):
            return known
        if not use.authors:
            return None
        if use.title:
            return self._look(lambda index: index.match(use.authors, use.title, use.year))
        return self._look(lambda index: index.of_year(use.authors[0], use.year))

    def by_author(self, name: str) -> List[Known]:
        """What there is by an author, in any year: the edition cited is often another."""
        tokens = name_tokens(name)
        found: Dict[str, Known] = {}
        for index in filter(None, (self.library, self.zotero)):
            for work in index.by_surname.get(tokens[-1], ()) if tokens else ():
                if any(compatible(name, a) for a in work.authors):
                    found.setdefault(work.zotero_key or f"w{work.work_id}", work)
        return list(found.values())

    def in_corpus(self, use: Use) -> Optional[Citation]:
        """What the works of the library cite as `Holloway, 1993`: they tell the title that a citation in the text does not."""
        tokens = name_tokens(use.authors[0]) if use.authors else []
        if not tokens or not use.year:
            return None
        if self._cited is None:
            self._cited = defaultdict(list)
            for r in self.conn.execute(
                """SELECT cs.author, cs.title, cs.year, COUNT(DISTINCT ce.citing_work_id) AS works FROM cited_sources cs JOIN citation_events ce ON ce.cited_source_id = cs.id
                   WHERE cs.kind = 'work' AND cs.year > 0 AND cs.title != '' GROUP BY cs.id ORDER BY works DESC, COUNT(*) DESC, cs.id"""
            ):
                if t := name_tokens(r["author"]):
                    self._cited[t[-1], r["year"]].append(Citation("full", [r["author"]], r["title"], r["year"], ""))
        same = [c for c in self._cited.get((tokens[-1], use.year), ()) if compatible(use.authors[0], c.authors[0])]
        return same[0] if same and all(compatible(same[0].authors[0], c.authors[0]) and Index.likeness(same[0].title, c.title) >= 0.75 for c in same) else None

    def record(self, known: Known) -> Optional[abnt.Record]:
        key = (known.work_id, known.zotero_key)
        if key not in self._records:
            item = self._items.by_key.get(known.zotero_key) if self._items and known.zotero_key else None
            self._records[key] = abnt.from_zotero(self._items, item) if self._items and item else abnt.records(self.conn, [known.work_id]).get(known.work_id) if known.work_id else None
        return self._records[key]

    def reference(self, known: Known) -> List[abnt.Run]:
        record = self.record(known)
        return abnt.reference(record) if record else []

    def text(self, work_id: int) -> Optional[Text]:
        if work_id not in self._texts:
            doc = self.conn.execute("SELECT id FROM documents WHERE work_id = ? AND is_main = 1 AND status = 'read'", (work_id,)).fetchone()
            self._texts[work_id] = Text(pages) if doc and (pages := load_pages(self.conn, doc["id"])) else None
        return self._texts[work_id]

    def language(self, work_id: int) -> str:
        row = self.conn.execute("SELECT profile_json FROM documents WHERE work_id = ? AND is_main = 1", (work_id,)).fetchone()
        return json_loads(row["profile_json"], {}).get("language", "") if row else ""


# --------------------------------------------------------------------------- the checks


class _Review:
    def __init__(self, conn: sqlite3.Connection, paragraphs: Sequence[Paragraph]):
        self.paragraphs = paragraphs
        self.shelf = _Shelf(conn)
        self.references, self.skip = _references(paragraphs)
        self.uses = _uses(paragraphs, self.skip, self.references)
        self.quotations = _quotations(paragraphs, self.skip, self.uses)
        body = [p.text for i, p in enumerate(paragraphs) if i not in self.skip and p.kind != "contents"]
        self.language = language_of("\n".join(body))
        self.words = sum(len(WORD_RE.findall(t)) for t in body)
        self.findings: Dict[str, Finding] = {}
        self.checked: List[Dict[str, Any]] = []

    def place(self, i: int, start: int, end: int) -> Place:
        p = self.paragraphs[i]
        a, b = max(0, start - 90), min(len(p.text), end + 60)
        a = p.text.find(" ", a, start) + 1 or a if a else 0
        b = p.text.rfind(" ", end, b) if b < len(p.text) and p.text.rfind(" ", end, b) > 0 else b
        return Place(p.section, p.note, ("…" if a else "") + p.text[a:start], p.text[start:end], p.text[end:b] + ("…" if b < len(p.text) else ""))

    def add(self, kind: str, about: str, title: str, place: Optional[Place] = None, **more: Any) -> Finding:
        key = f"{kind}|{_letters(about)[:160]}"
        finding = self.findings.setdefault(key, Finding(kind, key, title, **more))
        if place:
            finding.places.append(place)
        return finding

    def run(self) -> None:
        for use in self.uses:
            if use.reference:
                use.reference.cited = True
        self._without_reference()
        if self.references:
            self._not_cited()
            self._list()
        self._quotes()
        self._format()
        self._apud()

    def _shown(self, use: Use) -> Place:
        """The citation with the parenthesis it is in."""
        text = self.paragraphs[use.paragraph].text
        if use.how != "note" or not use.title:
            opening = text.rfind("(", 0, use.start + 1)
            closing = text.find(")", use.end)
            if opening >= 0 and closing >= 0 and closing - opening < 400:
                return self.place(use.paragraph, opening, closing + 1)
        return self.place(use.paragraph, use.start, max(use.end, use.start + 1))

    def _suggest(self, finding: Finding, known: Optional[Known], year: int) -> None:
        """The reference of a work the user has, if it is of the same edition."""
        if not known:
            return
        finding.work_id, finding.zotero_key = known.work_id, known.zotero_key
        if known.year == year or not year:
            finding.suggestion = self.shelf.reference(known)
        else:
            finding.detail = f"{finding.detail} Você tem outra edição, de {known.year or 'data não informada'}.".strip()

    def _without_reference(self) -> None:
        for use in self.uses:
            if use.reference or use.primary or not use.authors or use.via:  # of an apud, only the work that was read goes in the list
                continue
            name = f"{_named(use)}, {use.title or use.year or 's. d.'}{use.letter}"
            known = self.shelf.of_use(use)
            other = [r for r in self.references if _same_head(use, r) and r.year] if not use.title and use.year else []
            if other:
                years = ", ".join(sorted({f"{r.year}{r.letter}" for r in other}))
                self._suggest(self.add("other_year", name, name, self._shown(use), detail=f"Nas referências, este autor está com: {years}."), known, use.year)
            elif known or use.sure or use.how == "parenthetical":
                finding = self.add("no_reference", name, name, self._shown(use))
                self._suggest(finding, known, use.year)
                if not known and not use.title and (cited := self.shelf.in_corpus(use)):
                    finding.detail = f"Quem é citado assim no seu acervo: {cited.authors[0]}, {cited.title}, {cited.year}."
            elif use.how == "note" and (use.title or not use.year):
                self.add("unclear_note", use.raw, use.raw[:160], self._shown(use), detail="Não sei a que obra esta forma abreviada se refere.")
            else:
                self.add("maybe_reference", name, name, self._shown(use), detail="Um nome seguido de ano, sem referência. Pode não ser uma citação.")

    def _not_cited(self) -> None:
        for r in self.references:
            if not r.cited:
                self.add("not_cited", r.text, r.text)

    def _list(self) -> None:
        """The entries: their form, their order, and those that are there twice."""
        by_name: Dict[Tuple[str, int], List[Reference]] = defaultdict(list)
        for r in self.references:
            if SAME_AUTHOR_RE.match(r.text):
                self.add("reference_format", "traço", "O traço no lugar do autor saiu da norma em 2018: repita o nome.", Place("", 0, "", r.text, ""))
            if problems := _entry_problems(r):
                self._suggest(self.add("reference_format", r.text, r.text, detail=" ".join(problems)), self.shelf.of_reference(r), r.year)
            if r.heads and r.year:
                by_name[" ".join(r.heads), r.year].append(r)
        for part in {r.part for r in self.references}:
            for r in _out_of_order([r for r in self.references if r.part == part]):
                self.add("reference_format", f"ordem {r.text}", r.text, detail="Está fora da ordem alfabética.")
        for same in by_name.values():
            titles = {_letters(r.citation.title if r.citation else r.text)[:60] for r in same}
            if len(same) > 1 and len(titles) == 1:
                self.add("reference_format", f"repetida {same[0].text}", same[0].text, detail="Aparece mais de uma vez na lista.")
            elif len({r.letter for r in same}) < len(same):
                self.add(
                    "reference_format", f"letras {same[0].text}", " / ".join(r.text[:90] for r in same),
                    detail=f"São obras diferentes do mesmo autor e ano. Distinga-as por letra, na lista e no texto: {same[0].year}a, {same[0].year}b.",
                )

    def _quotes(self) -> None:
        for q in self.quotations:
            if q.use is None and any(f" {_letters(q.text)} " in f" {_letters(r.text)} " for r in self.references):
                continue  # the title of a work
            if q.use is None:
                # Before the first heading come the cover, the dedication and the epigraph.
                if len(WORD_RE.findall(q.text)) >= UNSOURCED and not (q.is_block and not self.paragraphs[q.paragraph].section):
                    self.add("no_source", q.text, "Trecho entre aspas sem citação" if not q.is_block else "Citação recuada sem fonte", self.place(q.paragraph, q.start, q.end))
                continue
            row = self._compare(q)
            if not q.use.page and not q.use.primary:
                finding = self.add("no_page", q.text, "Citação direta sem página", self.place(q.paragraph, q.start, q.end), detail=f"Citação: {self._shown(q.use).hit}.")
                if row and row["page"]:
                    finding.detail += f" No arquivo, o trecho está na {row['page'] if '§' in row['page'] else 'p. ' + row['page']}."
                    finding.work_id, finding.page_num = row["work_id"], row["page_num"]

    def _compare(self, q: Quotation) -> Optional[Dict[str, Any]]:
        """The quotation against the file, when the work is here."""
        assert q.use
        use = q.use.via or q.use  # one read through another is in the book where it was read
        known = self.shelf.of_use(use)
        p = self.paragraphs[q.paragraph]
        row: Dict[str, Any] = {
            "key": f"quote|{_letters(q.text)[:160]}", "text": q.text, "citation": self._shown(q.use).hit, "section": p.section, "note": p.note, "cited_page": use.page,
            "status": "absent", "work_id": None, "title": "", "page_num": 0, "page": "", "original": "", "differences": [], "remark": "",
        }
        if known:
            row.update(work_id=known.work_id, title=known.title)
        text = self.shelf.text(known.work_id) if known and known.work_id else None
        if text is None:
            if use.primary:
                return None
            row["remark"] = (
                "A obra está no acervo, mas o texto dela ainda não foi lido." if known and known.work_id else
                "A obra está no seu Zotero. Importe-a para conferir." if known else "Não encontrei esta obra no acervo nem no Zotero."
            )
            self.checked.append(row)
            return row
        cited = pages_of(use.page)
        match = text.find(q.text, use.page)
        if not match:
            language = self.shelf.language(known.work_id) if known and known.work_id else ""
            translated = bool(re.search(r"tradu[çc][ãa]o (?:nossa|minha|livre|d[oa] autora?)|trad\. ", p.text, re.I))
            row["status"] = "missing"
            if translated or language and self.language and language != self.language:
                row["remark"] = "A obra está em outra língua, e uma tradução não pode ser comparada." + ("" if translated else " Se a tradução é sua, a ABNT pede “tradução nossa”.")
                row["status"] = "translated"
            self.checked.append(row)
            return row
        self._found(row, text, match, cited)
        self.checked.append(row)
        return row

    @staticmethod
    def _found(row: Dict[str, Any], text: Text, match: Match, cited: Sequence[str]) -> None:
        first, last = text.printed(match.start), text.printed((match.end[0], max(0, match.end[1] - 1)))
        there = pages_of(f"{first}-{last}") if first.isdigit() and last.isdigit() and int(last) >= int(first) else [first] if first else []
        wrong_page = bool(cited and there and there[0].isdigit() and not set(cited) & set(there))
        row.update(
            page_num=match.start[0], page=first if first == last or not last else f"{first}-{last}", original=match.original, differences=[asdict(d) for d in match.differences],
            status="words" if any(not d.slight for d in match.differences) else "page" if wrong_page else "slight" if match.differences else "same", wrong_page=wrong_page,
        )
        if cited and not there:
            row["remark"] = "O arquivo não diz o número impresso das páginas, então só as palavras foram conferidas."

    def _format(self) -> None:
        for i, p in enumerate(self.paragraphs):
            if i in self.skip or p.kind == "contents":
                continue
            for m in PAREN_RE.finditer(p.text):
                inside = [u for u in self.uses if u.paragraph == i and not u.title and m.start() < u.start < m.end()]
                if not inside or p.note and any(u.title for u in self.uses if u.paragraph == i):
                    continue
                u = inside[0]
                if u.is_ibid and p.note:
                    continue
                if u.is_ibid:
                    better, problems = f"{_named(u)}, {u.year}{u.letter}{f', {u.page}' if u.page else ''}" if u.year else "", ["Ibidem e idem só cabem nas notas. No texto, repita a citação."]
                else:
                    better, problems = _better_citation(m[1], inside)
                for problem in problems:  # one finding for each mistake, as whoever makes one makes it everywhere
                    place = self.place(i, m.start(), m.end())
                    place.better = f"({better})" if better else ""
                    self.add("citation_format", problem, problem, place)

    def _apud(self) -> None:
        """What was cited second-hand and the user could read first-hand."""
        for use in self.uses:
            if not use.via or not use.authors:
                continue
            exact, author = self.shelf.of_use(use), use.authors[0]
            if not exact and (cited := self.shelf.in_corpus(use)):
                author = cited.authors[0]
                exact = self.shelf.of_use(replace(use, authors=cited.authors, title=cited.title, reference=None))
            candidates = [exact] if exact else self.shelf.by_author(author)
            if not exact and len(name_tokens(author)) < 2 and len({" ".join(name_tokens(k.authors[0])) for k in candidates}) > 1:
                continue  # a surname that several authors have
            if not candidates:
                continue
            name = f"{_named(use)}, {use.title or use.year or 's. d.'}, por meio de {_named(use.via)}"
            best = min(candidates, key=lambda k: (not k.work_id, abs(k.year - use.year) if use.year and k.year else 999))
            finding = self.add("apud", name, name, self._shown(use), work_id=best.work_id, zotero_key=best.zotero_key)
            if exact:
                finding.detail = f"Você tem a obra original {'no acervo' if best.work_id else 'no Zotero'}{f', em edição de {best.year}' if best.year and best.year != use.year else ''}."
            else:
                titles = "; ".join(f"{k.title} ({k.year or 's.d.'})" for k in sorted(candidates, key=lambda k: abs(k.year - use.year))[:3])
                finding.detail = f"Você tem deste autor, com outro ano: {titles}. Veja se é a mesma obra."
            finding.suggestion = self.shelf.reference(best) if exact else []
            quoted = next((q for q in self.quotations if q.use in (use, use.via)), None)
            text = self.shelf.text(best.work_id) if quoted and best.work_id else None
            if text and quoted and (match := text.find(quoted.text)):
                page = text.printed(match.start)
                finding.detail += f" O trecho citado está na {f'p. {page}' if page and '§' not in page else page or f'p. {match.start[0]} do PDF'} do original."
                finding.page_num = match.start[0]


# --------------------------------------------------------------------------- the form


def _out_of_order(references: Sequence[Reference]) -> List[Reference]:
    """The fewest entries that would have to move for the list to be in order: those outside its longest run in order."""
    listed = [(abnt.sort_key([(r.text, "")]).split(), r) for r in references if not SAME_AUTHOR_RE.match(r.text)]
    # Works of one author may be by title or by year.
    keys = [" ".join(words[:2] if r.is_person else words[:1]) for words, r in listed]
    best: List[int] = []
    before: List[int] = []
    for i, key in enumerate(keys):
        previous = max((j for j in range(i) if keys[j] <= key), key=lambda j: best[j], default=-1)
        best.append(best[previous] + 1 if previous >= 0 else 1)
        before.append(previous)
    kept = set()
    at = max(range(len(keys)), key=lambda i: best[i], default=-1)
    while at >= 0:
        kept.add(at)
        at = before[at]
    return [r for i, (_, r) in enumerate(listed) if i not in kept]


def _entry_problems(r: Reference) -> List[str]:
    text, found = r.text, []
    known = match_authors(text)
    if known and known.style == "inverted":
        found.append("O sobrenome vem em maiúsculas.")
    elif known and known.style == "direct" and len(known.names[0].split()) > 1 and not re.match(rf"[{UP}\W]+(?:[.,]|$)", text[:known.end]):
        found.append("O autor vem pelo sobrenome, em maiúsculas, seguido do nome.")
    if not re.search(r"[.>]\s*$", text) and not re.search(r"https?://\S+$", text):
        found.append("Falta o ponto final.")
    in_archive = re.search(r"\b(?:manuscrit|fundo\b|caixa\b|cx\.|c[óo]dices?|ma[çc]os?\b|arquivo\b|biblioteca\b|acervo\b|s[ée]rie\b)", text, re.I)
    if not r.year and not in_archive and not re.search(rf"{YEAR}|\[[^\]]*(?:\d{{2,4}}|s\. ?d)[^\]]*\]|\bs\. ?d\.", text):
        found.append("Falta o ano, ou [s. d.].")
    online = re.search(r"dispon[íi]vel em|https?://", text, re.I)
    if online and not re.search(r"\b(?:acess|consult|visit)[oa]|\baccess|DOI", text, re.I):
        found.append("Falta a data de acesso.")
    elsewhere = re.search(r"\b(?:v|vol|n|nº|t)[.º°]\s*\d|\bIn[:.]|\bTes[ei]s?\b|\bthesis\b|Disserta|Trabalho de Conclus|\bLei\b|Decreto|Relat[óo]rio|DOI|\bpp?\. ?\d+\s?[-–]\s?\d", text, re.I)
    if known and re.match(rf"\W*\({YEAR}", text[known.end:]):
        found.append("O ano vem no fim, depois da editora.")
    elif r.citation and r.citation.kind == "full" and r.year and not online and not elsewhere and not in_archive and not re.search(rf"[{LO}{UP}.\])]\s?:\s[^:]{{2,90}},\s*(?:\[?c?\d|\w+\.?\s\d{{4}})", text):
        found.append("Não reconheci local e editora, na forma “Local: Editora, ano”.")
    return found


def _capitals(name: str) -> str:
    """MINISTÉRIO DA MARINHA -> Ministério da Marinha."""
    return re.sub(r"[^\W\d_]+", lambda m: m[0].lower() if m.start() and m[0].lower() in SMALL else m[0][0] + m[0][1:].lower(), name)


def _better_citation(inside: str, uses: Sequence[Use]) -> Tuple[str, List[str]]:
    """The inside of a parenthesis as NBR 10520:2023 asks, and what was changed in it."""
    text, problems = inside, []

    def change(pattern: str, by: Any, problem: str, flags: int = 0) -> None:
        nonlocal text
        new = re.sub(pattern, by, text, flags=flags)
        if new != text:
            text = new
            problems.append(problem)

    people = [u for u in uses if u.how != "explicit"]
    for u in people:
        for name in u.authors:
            name = "Brasil" if name == "Brasil (governo)" else name
            found = re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.I) or re.search(rf"(?<!\w){re.escape(name.split()[-1])}(?!\w)", text, re.I)
            if not found or found[0] != found[0].upper() or len(found[0]) < 2:
                continue
            # `IBGE` and `ABNT` are always in capitals. A short name nobody explains may be one of those.
            short = " " not in found[0] and len(found[0]) <= 5
            if short and len(u.authors) == 1 and (not u.reference or not u.reference.is_person and not u.reference.heads[0].startswith(_letters(found[0]))):
                continue
            text = text[:found.start()] + _capitals(found[0]) + text[found.end():]
            if not problems:
                problems.append("Desde 2023, só a inicial do nome é maiúscula.")
        if len(u.authors) > 1:
            listed = r"(\s*(?:,\s*(?:e|and|&)|[,;&]|\se|\sand)\s+)".join(re.escape(a) for a in u.authors)
            change(rf"(?<!\w){listed}(?=[\s,])", "; ".join(u.authors), "Dentro dos parênteses, os autores se separam com ponto e vírgula.", re.I)
    if people:
        change(rf"(?<=[{LO}{UP}.])(?<!\se)(?<!\sde)(?<!\sem)(?<!\sin)(?<!apud)\s(?={YEAR}[a-z]?\b)", ", ", "Falta a vírgula antes do ano.")
    change(r"\bet\.? al\b(?!\.)|\bet\. al\.", "et al.", "A forma é “et al.”.")
    change(rf"({YEAR}[a-z]?)\s?:\s*(?=\d)", r"\1, p. ", "A página vem depois de vírgula, com “p.”.")
    change(rf"({YEAR}[a-z]?),\s(?=\d{{1,3}}(?:\s?[-–]\s?\d{{1,4}})?\s*(?:$|;))", r"\1, p. ", "Falta o “p.” antes da página.")
    change(r"\b(?:pp|pgs?|p[áa]gs?)\.?\s?(?=\d)", "p. ", "A abreviatura de página é “p.”.")
    change(r"\bp(?:\.(?=\d)|\s?(?=\d))", "p. ", "Falta o ponto ou o espaço em “p. ”.")
    return text, problems


# --------------------------------------------------------------------------- the whole


def review(conn: sqlite3.Connection, content: bytes) -> Dict[str, Any]:
    paragraphs = docx.read(content)
    if not paragraphs:
        raise ValueError("Este documento está vazio.")
    r = _Review(conn, paragraphs)
    r.run()
    return {
        "counts": {
            "words": r.words, "citations": len(r.uses), "works": len({(tuple(u.authors), u.title or u.year) for u in r.uses if not u.primary}),
            "references": len(r.references), "notes": len({p.note for p in paragraphs if p.note}), "quotations": len(r.quotations),
        },
        "zotero": r.shelf.zotero is not None,
        "findings": [asdict(f) for f in r.findings.values()],
        "quotes": r.checked,
    }


def save(conn: sqlite3.Connection, name: str, found: Dict[str, Any]) -> int:
    """Keeps the last review of each file, by its name, and what was dismissed in the ones before."""
    now = datetime.now().isoformat(timespec="seconds")
    conn.execute(
        """INSERT INTO manuscripts (name, review_json, reviewed_at) VALUES (:n, :r, :t)
           ON CONFLICT (name) DO UPDATE SET review_json = :r, reviewed_at = :t""",
        {"n": name, "r": json.dumps(found, ensure_ascii=False), "t": now},
    )
    return int(conn.execute("SELECT id FROM manuscripts WHERE name = ?", (name,)).fetchone()[0])


def get(conn: sqlite3.Connection, manuscript_id: int) -> Dict[str, Any]:
    row = conn.execute("SELECT * FROM manuscripts WHERE id = ?", (manuscript_id,)).fetchone()
    if not row:
        raise LookupError("Esta revisão não existe mais.")
    found = json.loads(row["review_json"])
    for f in found["findings"]:  # kept in Portuguese, whatever the language of that day; the title is often a text of the chapter
        f.update(title=(say if f["kind"] == "apud" else exact)(f["title"]), detail=say(f["detail"]))
    return {"id": row["id"], "name": row["name"], "reviewed_at": row["reviewed_at"], "dismissed": json_loads(row["dismissed_json"], []), **found}


def listed(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute("SELECT id, name, reviewed_at FROM manuscripts ORDER BY reviewed_at DESC, id DESC")]


def dismiss(conn: sqlite3.Connection, manuscript_id: int, key: str, dismissed: bool) -> List[str]:
    keys: Iterable[str] = get(conn, manuscript_id)["dismissed"]
    keys = sorted({*keys, key} if dismissed else {*keys} - {key})
    conn.execute("UPDATE manuscripts SET dismissed_json = ? WHERE id = ?", (json.dumps(keys, ensure_ascii=False), manuscript_id))
    return keys
