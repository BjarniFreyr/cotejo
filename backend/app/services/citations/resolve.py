"""Says which work a short form stands for: ibid., idem, op. cit., `Silva, 2010`, `Kett, Rites of Passage`, siglas.

A registry holds every work the book gives in full, in its notes or in its bibliography, and when each one was
last cited. The citations are read in order, as `ibid.` and `op. cit.` point back. Each one comes out with the
rule that decided and how sure it is, from the explicit reference (high) to the guess (low).
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.services.citations.author_date import Mention
from app.services.citations.bibliography import Entry
from app.services.citations.notes import SourceNote, lines_of
from app.services.citations.references import DATE_RE, Citation, fold, years_in
from app.services.names import compatible, name_tokens
from app.services.pages import Page

HIGH, MEDIUM, LOW = 2, 1, 0
LEVELS = ("low", "medium", "high")
STOP = {
    "the", "and", "for", "from", "with", "of", "in", "on", "an", "to", "a", "as", "at", "by", "its",
    "o", "os", "um", "uma", "de", "do", "da", "dos", "das", "e", "em", "no", "na", "nos", "nas", "ao", "aos", "para", "por", "com", "sobre", "entre",
    "el", "la", "los", "las", "y", "del", "en", "un", "una", "le", "les", "des", "du", "et", "der", "die", "das", "und", "il", "lo", "gli", "i", "della", "di", "nel",
}


def title_words(title: str) -> List[str]:
    return [w for w in re.findall(r"[^\W_]+", fold(re.sub(r"['’]s\b", "", title))) if w not in STOP]


def title_key(title: str) -> str:
    return " ".join(title_words(title)[:5])


def fits(short: str, full: str) -> float:
    """How much of a shortened title is in the whole one, from 0 to 1. The words must begin near the beginning."""
    a, b = title_words(short), title_words(full)
    if not a or not b:
        return 0
    a = a[:8]
    shared = sum(w in b or len(w) > 4 and any(x.startswith(w[:-1]) or w.startswith(x[:-1]) for x in b if len(x) > 4) for w in a) / len(a)
    return shared if a[0] in b[:6] or shared == 1 else shared * 0.6


@dataclass
class Work:
    citation: Citation  # the fullest reference there is to it
    in_bibliography: bool = False
    cited: List[int] = field(default_factory=list)  # when, in the order of the book


@dataclass
class Found:
    """A citation in its place, ready to be saved."""

    citation: Citation
    raw: str
    order: int
    level: int
    rule: str
    work: Optional[Work] = None
    note: Optional[SourceNote] = None
    mention: Optional[Mention] = None
    via: Optional["Found"] = None


class Registry:
    def __init__(self) -> None:
        self.by_surname: Dict[str, List[Work]] = defaultdict(list)
        self.numbers: Dict[int, Work] = {}

    @staticmethod
    def _surnames(citation: Citation) -> List[str]:
        return [t[-1] for a in citation.authors if (t := name_tokens(a))]

    def add(self, citation: Citation, order: int = -1) -> Work:
        """Records a full reference, joining it to the same work seen before."""
        surnames = self._surnames(citation)
        for surname in surnames[:1]:
            for work in self.by_surname[surname]:
                have = work.citation
                if max(fits(citation.title, have.title), fits(have.title, citation.title)) >= 0.8 and compatible(have.authors[0], citation.authors[0]):
                    if len(" ".join(citation.authors)) > len(" ".join(have.authors)) and len(citation.authors) >= len(have.authors):
                        have.authors = citation.authors
                    have.year = have.year or citation.year
                    if len(citation.title) > len(have.title) and citation.sure:
                        have.title = citation.title
                    break
            else:
                continue
            break
        else:
            work = Work(Citation(**{**citation.__dict__, "via": None}))
            for surname in dict.fromkeys(surnames):
                self.by_surname[surname].append(work)
        if order >= 0:
            work.cited.append(order)
        else:
            work.in_bibliography = True
        return work

    def named(self, authors: Sequence[str]) -> List[Work]:
        """The works whose authors may be these ones, given as they are in a short form."""
        if not authors or not (tokens := name_tokens(authors[0])):
            return []
        found = self.by_surname.get(tokens[-1], [])
        if len(tokens) > 1:
            same = [w for w in found if any(compatible(authors[0], a) for a in w.citation.authors)]
            # `Bengoechea Rolón` and `Barreto de Souza` are only surnames.
            found = same or [w for w in found if all(t in name_tokens(" ".join(w.citation.authors)) for t in tokens)]
        if len(authors) > 1:
            others = {name_tokens(a)[-1] for a in authors[1:] if name_tokens(a)}
            found = [w for w in found if others <= set(self._surnames(w.citation))] or found
        return found

    def find(self, short: Citation, order: int) -> Tuple[Optional[Work], int, str]:
        works = self.named(short.authors)
        if not works:
            return None, LOW, "autor sem referência completa na obra"
        before = [w for w in works if w.cited and w.cited[0] < order]
        if short.title:
            scored = sorted(((fits(short.title, w.citation.title), w in before, w.in_bibliography, w.cited[-1] if w in before else -1, i) for i, w in enumerate(works)), reverse=True)
            if scored[0][0] >= 0.6:
                sure = scored[0][0] >= 0.75
                return works[scored[0][4]], HIGH if sure else MEDIUM, "título abreviado de uma referência completa"
            return None, LOW, "título abreviado sem referência completa na obra"
        if short.year:
            same = [w for w in works if w.citation.year == short.year]
            if short.letter and len(same) > 1:
                marked = [w for w in same if w.citation.letter == short.letter or re.search(rf"{short.year}\s?{short.letter}\b", w.citation.raw)]
                same = marked or same
            if same:
                return same[0], HIGH if len(same) == 1 else MEDIUM, "autor e ano de uma referência da obra" if len(same) == 1 else "autor e ano comuns a mais de uma referência"
            if short.rule == "op. cit." and len(works) == 1:
                return works[0], MEDIUM, "única obra do autor, com outro ano"
            return None, LOW, "ano sem referência completa na obra"
        if before:
            latest = max(before, key=lambda w: max(c for c in w.cited if c < order))
            if len(before) == 1:
                return latest, HIGH if len(works) == 1 or short.rule == "op. cit." else MEDIUM, "única obra do autor citada antes"
            return latest, MEDIUM, "última obra do autor citada antes"
        if len(works) == 1:
            return works[0], MEDIUM, "única obra do autor na bibliografia" if works[0].in_bibliography else "única obra do autor, citada depois"
        return None, LOW, "autor com mais de uma obra na bibliografia"


SIGLA = r"[A-Z][A-Za-zÇÃÕ]{0,3}[A-Z][A-Z&./-]{0,8}"
SIGLAS_HEADING_RE = re.compile(r"\W*(?:lista (?:de|das) )?(?:principais )?(?:abreviaturas|abreviações|siglas|abbreviations|abreviaturas e siglas|siglas e abreviaturas|abbreviations used.{0,30}|list of abbreviations.*|abreviaturas .{0,30})\W*$", re.I)


def find_siglas(pages: Sequence[Page]) -> Dict[str, str]:
    """What the list of abbreviations of the book says each one is: `ACD – Anais da Câmara dos Deputados`."""
    found: Dict[str, str] = {}
    lines = [line for p in pages for line in lines_of(p)]
    for i, line in enumerate(lines):
        if not (len(line.text) < 70 and SIGLAS_HEADING_RE.match(line.text)):
            continue
        waiting = ""
        for following in lines[i + 1:i + 120]:
            text = re.sub(r"\s+", " ", following.text).strip()
            if m := re.match(rf"({SIGLA})\s*(?:[-–—:=.]+\s*|\s)([A-ZÀ-Ý].{{5,140}})$", text):
                found.setdefault(m[1].strip("."), m[2].strip(" .;"))
                waiting = ""
            elif re.fullmatch(SIGLA, text):
                waiting = text
            elif waiting:
                found.setdefault(waiting, text.strip(" .;-–—:="))
                waiting = ""
    return found if len(found) >= 3 else {}


def _expand(citation: Citation, siglas: Dict[str, str]) -> Citation:
    """A sigla in place of the name of an archive or of a collection."""
    if citation.authors and (whole := siglas.get(citation.authors[0])):
        citation.authors = [whole]
        if citation.kind != "primary":
            citation.kind, citation.primary_type, citation.resolved = "primary", "archive", True
        citation.rule = f"{citation.rule}, sigla da lista da obra"
    return citation


def resolve(notes: Iterable[Tuple[SourceNote, List[Citation]]], mentions: Sequence[Mention], entries: Sequence[Entry], siglas: Dict[str, str]) -> List[Found]:
    """Every citation of the book, in the order of the text, each with the work it is of."""
    registry = Registry()
    for entry in entries:
        if entry.citation.kind == "full":
            work = registry.add(entry.citation)
            if entry.number:
                registry.numbers.setdefault(entry.number, work)

    # Notes and mentions in the order a reader meets them.
    places: List[Tuple[Tuple[int, int], int, Optional[SourceNote], List[Citation], Optional[Mention]]] = []
    for n, (note, citations) in enumerate(notes):
        places.append((note.marker[0] if note.marker else (0, 0), n, note, citations, None))
    last = (0, 0)
    for i, (at, n, note, citations, mention) in enumerate(places):  # a note without a marker comes after the one before it
        last = at if at > (0, 0) else last
        places[i] = (last, n, note, citations, mention)
    places += [(m.at, 1 << 30, None, [m.citation], m) for m in mentions]
    places.sort(key=lambda p: (p[0], p[1]))

    # All the full references first, so that a short form that comes before its reference is known too.
    order = 0
    in_order: List[Tuple[int, Optional[SourceNote], Citation, Optional[Mention]]] = []
    works: Dict[int, Work] = {}
    for _, _, note, citations, mention in places:
        for citation in citations:
            order += 1
            _expand(citation, siglas)
            in_order.append((order, note, citation, mention))
            if citation.kind == "full":
                works[order] = registry.add(citation, order)

    found: List[Found] = []
    by_citation: Dict[int, Found] = {}
    read_in: List[Tuple[Found, Citation]] = []  # apud
    prev: Optional[Found] = None
    for order, note, citation, mention in in_order:
        if note and prev and prev.note and prev.note is not note and note.number == "1" and note.kind != "footnote":
            prev = None  # ibid. never refers to the note of another chapter
        here = _one(registry, order, note, citation, mention, prev, works)
        if not here:
            continue
        found.append(here)
        by_citation[id(citation)] = here
        if citation.via:
            read_in.append((here, citation.via))
        if here.work and order not in here.work.cited:
            here.work.cited.append(order)
        if note:
            prev = here
    for f, via in read_in:
        f.via = by_citation.get(id(via))
    _join_names(found)
    return found


def _one(registry: Registry, order: int, note: Optional[SourceNote], citation: Citation, mention: Optional[Mention], prev: Optional[Found], works: Dict[int, Work]) -> Optional[Found]:
    raw = citation.raw
    if citation.kind == "ibid":
        if prev is None:
            return None
        gap = 0
        if note and prev.note and note is not prev.note and note.number.isdigit() and prev.note.number.isdigit():
            gap = int(note.number) - int(prev.note.number)
        near = note is prev.note or gap == 1 or note is not None and note.number == "1"
        level = min(prev.level, HIGH if near else MEDIUM)
        cited = prev.citation
        if cited.kind == "primary" and (dates := DATE_RE.search(raw)):  # the same newspaper, or archive, on another day
            cited = Citation(**{**cited.__dict__, "title": re.sub(r"^\W*\w+\.?", cited.authors[0], raw), "year": years_in(dates[0])[-1] if years_in(dates[0]) else cited.year})
        return Found(cited, raw, order, level, "ibidem: a citação anterior" if near else f"ibidem: a última citação, {gap} notas antes" if gap > 1 else "ibidem: a última citação", prev.work, note, mention)
    if citation.kind == "idem":
        if prev is None or not prev.citation.authors:
            return None
        whole = Citation(**{**citation.__dict__, "authors": prev.citation.authors, "kind": "full" if citation.resolved else "short"})
        if whole.kind == "full":
            return Found(whole, raw, order, min(prev.level, HIGH if whole.sure else MEDIUM), "idem: o autor da citação anterior", registry.add(whole, order), note, mention)
        work, level, rule = registry.find(whole, order)
        return Found(work.citation if work else whole, raw, order, min(prev.level, level), f"idem: o autor da citação anterior; {rule}", work, note, mention)
    if citation.kind == "full":
        work = works[order]
        level = HIGH if citation.sure or work.in_bibliography or len(work.cited) > 2 else MEDIUM
        return Found(work.citation, raw, order, level, citation.rule, work, note, mention)
    if citation.kind == "primary":
        return Found(citation, raw, order, HIGH if citation.sure else MEDIUM, citation.rule, None, note, mention)
    if citation.rule == "numérico":
        work, level, rule = registry.numbers.get(int(citation.title)), HIGH, "número da bibliografia"
    else:
        work, level, rule = registry.find(citation, order)
    if work:
        return Found(work.citation, raw, order, level, f"{citation.rule}: {rule}" if citation.rule != "forma curta" else rule, work, note, mention)
    if citation.sure and len(title_words(citation.title)) >= 2:  # author and title are there, even if the rest is nowhere in the book
        return Found(citation, raw, order, MEDIUM, "forma curta, sem referência completa na obra", None, note, mention)
    return Found(citation, raw, order, LOW, rule, None, note, mention)


def _join_names(found: Sequence[Found]) -> None:
    """One spelling for each author inside the book: the longest that cannot be anyone else."""
    names = Counter(a for f in found if f.citation.kind != "primary" for a in f.citation.authors)
    by_surname: Dict[str, List[str]] = defaultdict(list)
    for name in names:
        if tokens := name_tokens(name):
            by_surname[tokens[-1]].append(name)
    chosen: Dict[str, str] = {}
    for name in names:
        tokens = name_tokens(name)
        longer = [o for o in by_surname.get(tokens[-1], []) if len(name_tokens(o)) > 1 and compatible(name, o) and len(o) > len(name)] if tokens else []
        if longer and all(compatible(a, b) for a in longer for b in longer):
            chosen[name] = max(longer, key=len)
    for f in found:
        if f.citation.kind != "primary":
            f.citation.authors = [chosen.get(a, a) for a in f.citation.authors]


