"""Reads the citations of a document: which systems it uses, where each citation is and what it says.

A history book often has notes, author and year in the text and a bibliography, all at once, so every system is
looked for in every book. The steps, each in its module:

  notes.py, author_date.py, numeric.py, bibliography.py   where the citations are
  unlinked.py                                             the notes of an EPUB that nothing in the text calls
  references.py                                           what each one says
  resolve.py                                              which work a short form stands for
  identify.py                                             which work of the library, or of Zotero, it is
  store.py                                                saves them

`read` works on the pages alone and may run in another process. `choose` decides which systems count, from what
was found and from what the user said of this document.
"""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.services.citations import author_date, numeric
from app.services.citations.author_date import Mention, surname_and_year
from app.services.citations.bibliography import Entry, find_bibliography
from app.services.citations.notes import SourceNote, around, clean_note, find_notes, section_at, sentence_before
from app.services.citations.references import Citation, parse_note
from app.services.citations.resolve import Found, find_siglas, resolve
from app.services.citations.unlinked import find_unlinked
from app.services.epub import LinkedNote
from app.services.pages import Page, flow
from app.services.pdf import Eyes

NOTE_KINDS = ("footnote", "chapter", "endnote", "linked")
SYSTEMS = (*NOTE_KINDS, "author_date", "numeric")
# Where `(Boston, 1850)` is where a picture was printed.
PICTURES_RE = re.compile(
    r"\W*(?:list of |table of )?(?:illustrations?|figures|maps|plates|tables|photographs)(?: and .{3,30})?(?: credits)?\W*$|"
    r"\W*(?:lista|[íi]ndice) d[aeo]s? (?:ilustra[çc][õo]es|figuras|imagens|mapas|tabelas|gr[áa]ficos|fotografias)(?: e .{3,30})?\W*$",
    re.I,
)
LANGUAGE_WORDS = {
    "PT": "que não uma para com dos como pelo são também sua mais foi ao das",
    "ES": "que una para con los del como por las también su más fue y el",
    "EN": "the of and to that was with for his were which from had by not",
    "FR": "les des une dans que pour qui par sur est plus au avec du pas",
    "DE": "der die und den von das mit sich des auf für ist nicht ein dem",
    "IT": "che di della una per con sono del dei nel gli più alla le non",
}


@dataclass
class Reading:
    """Everything that may be a citation, before deciding which systems the book really uses."""

    language: str = ""
    notes: List[Tuple[SourceNote, List[Citation], List[Mention]]] = field(default_factory=list)
    mentions: List[Mention] = field(default_factory=list)
    numbers: List[Mention] = field(default_factory=list)
    entries: List[Entry] = field(default_factory=list)
    siglas: Dict[str, str] = field(default_factory=dict)


def language_of(text: str) -> str:
    words = Counter(re.findall(r"[^\W\d_]+", text.lower()))
    scores = {name: sum(words[w] for w in common.split()) for name, common in LANGUAGE_WORDS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] >= 20 else ""


SENTENCE_END_RE = re.compile(r"[.!?][”’\"]?\d{0,3}\s+(?=[“\"‘(]?[A-ZÀ-Ý])")


def _sentence_around(text: str, start: int, end: int) -> Tuple[int, int]:
    """The sentence that holds `text[start:end]`, within limits, as PDF text does not always have a full stop."""
    earliest = max(0, start - 400)
    begins = [earliest + m.end() for m in SENTENCE_END_RE.finditer(text[earliest:start]) if not re.search(r"\b(?:p|pp|al|cf|ed|org|n|v|vol|[A-Z])\.\s*$", text[earliest:earliest + m.end()])]
    a = begins[-1] if begins else (text.find(" ", earliest, start) + 1 or earliest) if earliest else 0
    after = SENTENCE_END_RE.search(text, end)
    b = after.start() + 1 if after else len(text)
    if b - end > 400:
        b = text.rfind(" ", end, end + 400)
        b = b if b > end else min(len(text), end + 400)
    return a, b


def _linked(pages: Sequence[Page], outline: Sequence[Sequence[Any]], linked: Sequence[LinkedNote]) -> List[SourceNote]:
    """The notes of an EPUB, which the file itself joins to their markers."""
    by_num = {p.num: p for p in pages}
    notes = []
    for n in linked:
        by_num[n.start[0]].holes.append((n.start[1], n.end[1]))
    for p in pages:
        p.holes.sort()
    body = flow(pages)
    for n in sorted(linked, key=lambda n: n.marker):
        (page, start), end = n.marker
        note = SourceNote(n.number, section_at(outline, (page, start), by_num[page].format["title"]), "", [(n.start, n.end)], "linked", n.marker)
        paragraph = by_num[page].text.rfind("\n", 0, start) + 1
        a, b = sentence_before(body.text, body.index((page, start)), body.index((page, paragraph)))
        note.text = clean_note(flow([by_num[n.start[0]]], n.start, n.end).text)
        if b > a:
            note.passage, note.context = body.interval(a, b), around(body.text, a, b)
        notes.append(note)
    return notes


def read(pages: Sequence[Page], outline: Sequence[Sequence[Any]], linked: Sequence[LinkedNote] = (), eyes: Optional[Eyes] = None) -> Reading:
    """Where every citation is, and what it says. The pages come out with their notes marked as holes. `eyes` looks at the picture of a page."""
    notes = _linked(pages, outline, linked) if len(linked) >= 5 else find_unlinked(pages, outline) or find_notes(pages, outline, eyes)
    reading = Reading(notes=[(n, parse_note(n.text), author_date.in_note(n.text)) for n in notes])
    reading.entries = find_bibliography(pages, outline)
    reading.siglas = find_siglas(pages)

    # The running text, without the notes and without the bibliography, where names and years are not citations.
    listed = [(e.start, e.end) for e in reading.entries]
    body = flow(pages)
    reading.language = language_of(body.text[len(body.text) // 4:len(body.text) // 4 + 60000] or body.text)

    def place(start: int, end: int, citation: Citation, how: str, paged: bool) -> Optional[Mention]:
        at = body.position(start)
        section = section_at(outline, at)
        if any(a <= at < b for a, b in listed) or PICTURES_RE.match(section):
            return None
        a, b = _sentence_around(body.text, start, end)
        return Mention(start, end, citation, how, paged, at, body.interval(a, b), around(body.text, a, b), section)

    reading.mentions = [p for m in author_date.find(body.text) if (p := place(m.start, m.end, m.citation, m.how, m.paged))]
    known = {e.number for e in reading.entries if e.number}
    if len(known) >= 5:
        reading.numbers = [
            p for start, end, n in numeric.find(body.text, known)
            if (p := place(start, end, Citation("short", [], str(n), 0, f"[{n}]", "numérico", resolved=False), "parenthetical", False))
        ]
    return reading


def _is_author_date(reading: Reading, known: set) -> bool:
    """Whether the book cites by author and year, or only has names followed by dates."""
    if not reading.notes:  # nothing else it could cite by
        return bool(reading.mentions)
    if sum(bool(c) for _, c, _ in reading.notes) < 0.5 * len(reading.notes) and sum(m.how == "parenthetical" for m in reading.mentions) >= 3:
        return True  # the notes are mostly comments
    everything = reading.mentions + [m for _, citations, found in reading.notes if not citations for m in found]
    authors, paged = author_date.spread(everything)
    given = sum(surname_and_year(m.citation) in known for m in everything)
    return authors >= 5 and paged >= 10 or given >= 5 and given >= 0.3 * len(everything)


def choose(reading: Reading, said: Optional[Dict[str, Any]] = None) -> Tuple[List[Found], List[SourceNote], Dict[str, Any]]:
    """
    The citations of the systems this document uses, resolved; its notes; and its profile. `said` is what the
    user corrected in the profile: `{"footnote": False}`. The profile also has what was seen and not counted, so
    that the user can say it counts.
    """
    asked = said or {}
    notes = [(n, list(c), m) for n, c, m in reading.notes if asked.get(n.kind, True)]
    full = [e.citation for e in reading.entries] + [c for _, cs, _ in notes for c in cs if c.kind == "full"]
    known = {key for c in full for a in c.authors if (key := surname_and_year(Citation("", [a], "", c.year, "")))}
    is_author_date = asked.get("author_date", _is_author_date(reading, known))
    has_bibliography = len(reading.entries) >= 20

    def counts(m: Mention) -> bool:
        if asked.get("author_date") is False:
            return False
        if surname_and_year(m.citation) in known:
            return True
        # Without a reference, a name before a date may be anything: `Paris (1990)`.
        return is_author_date and (m.paged or not has_bibliography or m.how == "parenthetical")

    interpreted: List[Tuple[SourceNote, List[Citation]]] = []
    in_notes = 0
    for note, citations, mentions in notes:
        said_already = " ".join(c.raw for c in citations)
        more = [m.citation for m in mentions if counts(m) and not (str(m.citation.year) in said_already and m.citation.authors[0].split()[-1] in said_already)]
        in_notes += len(more)
        interpreted.append((note, citations + more))
    mentions = [m for m in reading.mentions if counts(m)]
    numbers = reading.numbers if asked.get("numeric", len(reading.numbers) >= 5) else []

    found = resolve(interpreted, sorted(mentions + numbers, key=lambda m: m.at), reading.entries, reading.siglas)
    kinds = Counter(n.kind for n, _, _ in reading.notes)
    seen = {k: kinds[k] for k in NOTE_KINDS} | {"author_date": len(reading.mentions), "numeric": len(reading.numbers)}
    used = {k: v for k, v in seen.items() if asked.get(k, True)} | {"author_date": len(mentions) + in_notes, "numeric": len(numbers)}
    profile = {
        "language": reading.language,
        "systems": {k: v for k, v in used.items() if v},
        "unused": {k: v for k, v in seen.items() if v and not used.get(k)},
        "bibliography": len(reading.entries),
        "siglas": len(reading.siglas),
    }
    return found, [n for n, _ in interpreted], profile
