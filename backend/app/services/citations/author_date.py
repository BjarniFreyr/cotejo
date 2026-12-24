"""Citations in the running text by author and year.

  (SILVA, 2010, p. 45)   (Silva, 2010: 45)   (Silva & Souza, 2010; Lima et al., 2001a, 2003)   ABNT, Chicago, APA
  segundo Silva (2010, p. 45)                                                                    the author in the sentence
  (LIMA, 1950 apud SILVA, 2010)                                                                  read in another work

`find` gives every mention that looks like one. Whether they are citations is decided for the whole work, in
engine.py: `Paris (1990)` or `a Constituição (1891)` look the same as an author.
"""

import re
from dataclasses import dataclass
from typing import Iterator, List, Optional, Tuple

from app.services.citations.notes import LO, UP, squeeze
from app.services.citations.references import IS_PLACE_RE, NAME_STOPWORDS, PARTICLE, YEAR, Citation, _is_name, _proper, fold
from app.services.pages import Position

WORD = rf"(?:[DOdLl]['’])?(?:(?:Mc|Mac)?[{UP}][{LO}'’]+|[{UP}]{{2,}})(?:-[{UP}{LO}]+)*"
ONE = rf"(?:(?:[{UP}]\.\s?)+)?(?:{PARTICLE}\s)?{WORD}(?:\s(?:(?:{PARTICLE}|e|E|DE|DA|DO|DOS|DAS)\s)?{WORD}){{0,3}}(?:,\s(?:[{UP}]\.[\s-]?)+)?(?:,?\s(?:Jr|Sr)\.?)?"
PEOPLE = rf"{ONE}(?:(?:,\s|;\s|,?\s(?:e|and|y|&|et|und)\s){ONE}){{0,4}}(?:,?\s(?:et\.?\s?al(?:ii|\.)?|e outros|e cols?\.|and others))?"
ONE_YEAR = rf"(?:[\[(]{YEAR}[\])]\s?)?{YEAR}[a-z]?(?![\w])(?!\s?[-–/]\s?\d)(?:\s?[\[(]{YEAR}[\])])?"
PAGES = r"(?:\s?[:,]\s*(?:(?:pp?|pgs?|p[áa]gs?|fls?|caps?|chaps?|chapter|vol|v|t|n|nota|note)\s?\.?\s*)[\divxlc]+(?:\s?[-–,]\s?\d+)*(?:\s?(?:ss|ff|et seq|passim)\.?)?|\s?:\s*\d+(?:\s?[-–,]\s?\d+)*|,\s\d{1,3}(?!\d)(?:\s?[-–]\s?\d+)?(?!\s?[.,]?\d))?"
YEARS = rf"{ONE_YEAR}{PAGES}(?:\s?[,;]\s?(?:{ONE_YEAR}){PAGES})*"
ITEM_RE = re.compile(rf"(?P<people>{PEOPLE}),?\s(?:\(?org[s]?\.\)?,?\s)?(?P<years>{YEARS})")
YEARS_RE = re.compile(YEARS)
YEAR_TOKEN_RE = re.compile(rf"(?:[\[(]{YEAR}[\])]\s?)?(?P<year>{YEAR})(?P<letter>[a-z]?)(?![\w])")
PAREN_RE = re.compile(r"\(((?:[^()]|\([^()]{0,40}\)){4,500})\)")
BEFORE_RE = re.compile(rf"(?P<people>{PEOPLE})(?:['’]s)?\s?$")
LEAD_IN_RE = re.compile(r"(?:(?:cf|cfr|ver|vide|veja|see|also|e\.g|i\.e|por exemplo|for example|como|in|em|segundo|conforme|tb|também|entre outros|and|e)\.?,?:?\s+)+", re.I)
NOT_PEOPLE = {fold(w) for w in NAME_STOPWORDS} | {
    "figure", "fig", "figura", "table", "tabela", "section", "chapter", "appendix", "gravura", "mapa", "grafico", "imagem", "foto", "constituicao", "codigo", "revista", "jornal", "act", "war", "guerra", "revolucao",
    "tratado", "treaty", "congresso", "rei", "king", "imperador", "since", "between", "desde", "ca", "circa", "nascido", "born", "morto", "died", "reeditado", "publicado", "published", "press", "university", "universidade", "editora", "edicoes", "imprensa", "typographia", "verso", "longman", "macmillan", "routledge", "penguin", "gallimard", "brasiliense", "vozes",
}


@dataclass
class Mention:
    start: int  # in the text it was found in
    end: int
    citation: Citation
    how: str  # parenthetical | explicit (the author is in the sentence)
    paged: bool  # says the page, as no date of birth does
    at: Position = (0, 0)  # in the document
    passage: Optional[Tuple[Position, Position]] = None
    context: Tuple[str, str] = ("", "")
    section: str = ""


def _names(people: str) -> List[str]:
    people = re.sub(r",?\s(?:et\.?\s?al(?:ii|\.)?|e outros|e cols?\.|and others)$", "", people.strip(" ,"))
    if re.fullmatch(r"BRA[SZ]IL", people):  # the author of laws and reports
        return ["Brasil (governo)"]
    names = []
    people = re.sub(r",?\s(?:Jr|Sr)\.?$", "", people)
    for part in re.split(rf";\s|,?\s(?:and|y|&|et|und)\s|,?\se\s(?![{UP}]{{2,}}(?:,|$)(?<=\s))|,\s(?!(?:[{UP}]\.))", people):
        surname, _, initials = part.partition(", ")
        if surname.strip():
            names.append(squeeze(f"{initials} {_proper(surname.strip())}"))
    return names


def _valid(names: List[str]) -> bool:
    return names == ["Brasil (governo)"] or bool(names) and all(
        _is_name(n) and not IS_PLACE_RE.match(n) and not {fold(w).strip(".,") for w in n.split()} & NOT_PEOPLE and len(re.sub(r"\W", "", n)) > 2 for n in names
    )


def _expand(names: List[str], years: re.Match, base: int, how: str) -> Iterator[Mention]:
    for y in YEAR_TOKEN_RE.finditer(years[0]):
        raw = f"{', '.join(names)}, {y['year']}{y['letter']}"
        paged = bool(re.search(r"\bpp?\.|p[áa]g|:\s*\d|,\s\d{1,3}\b", years[0][y.end():y.end() + 8]))
        yield Mention(base + years.start() + y.start(), base + years.start() + y.end(), Citation("short", names, "", int(y["year"]), raw, "autor-data", resolved=False, letter=y["letter"]), how, paged)


def _in_parenthesis(inside: str, base: int) -> List[Mention]:
    found: List[Mention] = []
    at = 0
    names: List[str] = []
    via = False
    while at < len(inside):
        gap = re.compile(r"[\s;,]*(?:apud\s|(?:cited|quoted) (?:in|by)\s|citad[oa] (?:por|em)\s)?", re.I).match(inside, at)
        via = bool(re.search(r"[a-z]", gap[0], re.I)) and bool(found)
        at = gap.end()
        if lead := LEAD_IN_RE.match(inside, at):
            at = lead.end()
        if m := ITEM_RE.match(inside, at):
            names = _names(m["people"])
            years = YEARS_RE.search(inside, m.start("years"))
        elif names and (years := YEARS_RE.match(inside, at)):
            pass
        else:  # a comment: on to the next `;`
            following = inside.find(";", at)
            if following < 0:
                break
            at, names = following + 1, []
            continue
        if _valid(names):
            new = list(_expand(names, years, base, "parenthetical"))
            if via and found and new:
                found[-1].citation.via = new[0].citation
                found[-1].citation.rule = "autor-data, por meio de outra obra"
            found += new
        at = years.end()
    return found


def find(text: str) -> List[Mention]:
    found: List[Mention] = []
    for m in PAREN_RE.finditer(text):
        inside = m[1]
        if not re.search(YEAR, inside):
            continue
        years = YEARS_RE.match(inside)
        if years and re.match(r"\s*(?:$|[;,.]|apud\b)", inside[years.end():]):
            before = BEFORE_RE.search(text[max(0, m.start() - 110):m.start()])
            names = _names(before["people"]) if before else []
            while names and (first := names[0].split()) and len(first) > 1 and fold(first[0]).strip(".,") in NOT_PEOPLE:
                names[0] = " ".join(first[1:])  # `Segundo Silva (2010)`
            if names and not _valid(names):
                names = names[-1:]  # `In Boston, Smith (1990)`
            if _valid(names):
                found += _expand(names, years, m.start(1), "explicit")
                rest = inside[years.end():]
                found += _in_parenthesis(rest, m.start(1) + years.end()) if re.search(YEAR, rest) else []
                continue
        found += _in_parenthesis(inside, m.start(1))
    return found


def in_note(text: str) -> List[Mention]:
    """In a note, also without parentheses: `Rizzini, 1992, Pilotti e Rizzini, 1995.`"""
    found = find(text)
    taken = [(m.start(1), m.end(1)) for m in PAREN_RE.finditer(text)]
    for m in ITEM_RE.finditer(text):
        if any(a <= m.start() < b for a, b in taken) or any(m.start() <= f.start < m.end() for f in found):
            continue
        names = _names(m["people"])
        while names and (first := names[0].split()) and len(first) > 1 and fold(first[0]).strip(".,") in NOT_PEOPLE:
            names[0] = " ".join(first[1:])
        if _valid(names):
            found += _expand(names, YEARS_RE.search(text, m.start("years")), 0, "explicit")
    return sorted(found, key=lambda m: m.start)


def spread(mentions: List[Mention]) -> Tuple[int, int]:
    """How many different authors, and how many of the mentions say the page."""
    return len({fold(m.citation.authors[0]) for m in mentions}), sum(m.paged for m in mentions)


def surname_and_year(citation: Citation) -> Optional[Tuple[str, int]]:
    return (fold(citation.authors[0].split()[-1]), citation.year) if citation.authors and citation.year else None
