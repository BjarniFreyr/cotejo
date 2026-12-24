"""The bibliography of a work: the entries under “Referências”, “Bibliografia” or “Fontes”, each with its place.

It says who the short forms are, and gives the whole reference of what the text cites by author and year.
"""

import re
from collections import Counter
from dataclasses import dataclass
from statistics import median
from typing import Any, List, Optional, Sequence, Tuple

from app.services.citations.notes import Line, _unspaced, clean_note, lines_of
from app.services.citations.references import Citation, match_authors, parse_reference
from app.services.pages import Page, Position, flow_of

TITLE = (
    r"(?:refer[êe]ncias(?: bibliogr[áa]ficas| documentais)?(?: e fontes)?|bibliografia(?: (?:geral|citada|consultada|b[áa]sica|selecionada|final))?|fontes(?: e bibliografia| e refer[êe]ncias.*| prim[áa]rias| impressas| manuscritas)?|obras (?:citadas|consultadas|de refer[êe]ncia)|"
    r"(?:select(?:ed)? |a note on )?(?:bibliography|sources)(?: and .{3,30})?|references(?: cited)?|works cited|(?:primary|secondary|published|archival) sources|literature cited|"
    r"bibliograf[íi]a(?: citada)?|referencias(?: bibliogr[áa]ficas)?|fuentes(?: y bibliograf[íi]a)?|bibliographie|literaturverzeichnis)"
)
HEADING_RE = re.compile(rf"\W*(?:\d+(?:\.\d+)*\W+)?{TITLE}\W*$", re.I)
AFTER_RE = re.compile(r"\W*(?:[íi]ndice(?: .{0,30})?|index|anexos?|ap[êe]ndices?|appendix(?: .{0,30})?|gloss[áa]rio|notas|notes|sobre [oa]s? autora?(?:es)?|about the authors?|contributors|agradecimentos|acknowledge?ments|cr[ée]ditos.*|cap[íi]tulo \d+.*)\W*$", re.I)
SAME_AUTHOR_RE = re.compile(r"^\W*(?:[_–—-]\s?){3,}[.,:;]*\s*|^[–—]{1,2}[.,]\s*")
NUMBER_RE = re.compile(r"^\s*(?:\[(\d{1,3})\]|(\d{1,3})[.)])\s+(?=\S)")


@dataclass
class Entry:
    citation: Citation
    start: Position
    end: Position
    number: int = 0  # in a numbered bibliography


def _sections(pages: Sequence[Page], outline: Sequence[Sequence[Any]], lines: Sequence[Line], guess: bool = True) -> List[Tuple[int, int]]:
    """The stretches of lines that are bibliography. A chapter of a collection may have its own. Without `guess`, only those under a title, which is much quicker."""
    headings = {i for i, line in enumerate(lines) if len(line.text) < 70 and HEADING_RE.match(_unspaced(line.text))}
    begins = {i: i + 1 for i in headings}
    for entry in outline:  # one in letters the PDF does not tell apart, or in a picture
        if HEADING_RE.match(_unspaced(entry[1])) and not any(lines[i].page == entry[2] for i in headings):
            if (first := next((i for i, line in enumerate(lines) if line.page >= entry[2]), 0)):
                begins.setdefault(first, first)
    # Those of the table of contents, in the first pages, have no entries below them.
    chapters = sorted({(entry[2], entry[3] if len(entry) > 3 else 0) for entry in outline if not HEADING_RE.match(_unspaced(entry[1]))})
    found: List[Tuple[int, int]] = []
    for i, first in sorted(begins.items()):
        if found and i < found[-1][1]:
            continue
        here = (lines[i].page, lines[i].end)
        chapter = next((c for c in chapters if c > here and c[0] > here[0]), (1 << 30, 0))
        end = next((j for j in range(i + 1, len(lines)) if (lines[j].page, lines[j].start) >= chapter or len(lines[j].text) < 60 and AFTER_RE.match(lines[j].text)), len(lines))
        if end - i > 4:
            found.append((first, end))
    if not found and guess:
        found = _unannounced(lines)
    return found


def _unannounced(lines: Sequence[Line]) -> List[Tuple[int, int]]:
    """A bibliography whose title is a picture: pages in the second half where many lines begin with an inverted name."""
    pages: dict = {}
    for i, line in enumerate(lines):
        pages.setdefault(line.page, []).append(i)
    numbers = sorted(pages)
    listed = set()
    for num in numbers[len(numbers) // 2:]:
        names = sum(1 for i in pages[num] if (known := match_authors(lines[i].text)) and known.style in ("abnt", "inverted") and "," in lines[i].text[:known.end] or SAME_AUTHOR_RE.match(lines[i].text))
        if names >= 5 and names >= 0.15 * len(pages[num]):
            listed.add(num)
    best: List[int] = []
    run: List[int] = []
    for num in sorted(listed):
        run = run + [num] if run and num - run[-1] <= 2 else [num]
        best = max(best, run, key=len)
    return [(pages[best[0]][0], pages[best[-1]][-1] + 1)] if len(best) >= 3 else []


def _begins(lines: Sequence[Line]) -> List[bool]:
    """Which lines begin an entry: the ones that stick out to the left or, without that, those after a gap or a short line."""
    if not lines[0].words:  # an EPUB, or the tests: a paragraph for each entry
        return [True] * len(lines)
    begins = [False] * len(lines)
    by_page: dict = {}
    right = median(sorted(line.x1 for line in lines)[len(lines) // 2:])
    unit = max(1, right / 500)  # some scanned pages are several times larger than paper
    for i, line in enumerate(lines):
        by_page.setdefault((line.page, line.x0 > 300 * unit), []).append(i)
    hanging = 0
    lefts = {}
    for key, on_page in by_page.items():
        common = [x for x, n in Counter(round(lines[i].x0 / (4 * unit)) * 4 * unit for i in on_page).items() if n >= 2] or [lines[on_page[0]].x0]
        lefts[key] = min(common)
        hanging += sum(8 * unit < lines[i].x0 - lefts[key] < 80 * unit for i in on_page)
    is_hanging = hanging > 0.2 * len(lines)
    pitch = median([b.y0 - a.y0 for a, b in zip(lines, lines[1:]) if a.page == b.page and 0 < b.y0 - a.y0 < 60 * unit] or [12])
    for key, on_page in by_page.items():
        for i in on_page:
            line, before = lines[i], lines[i - 1] if i else None
            if is_hanging:
                begins[i] = line.x0 - lefts[key] <= 6 * unit
            elif not before:
                begins[i] = True
            else:
                gap = before.page == line.page and line.y0 - before.y0 > 1.35 * pitch
                over = bool(re.search(r"[.\d)>/]\s*$", before.text))
                known = match_authors(line.text)
                named = bool(SAME_AUTHOR_RE.match(line.text) or known and known.style in ("abnt", "inverted") and "," in line.text[:known.end])
                begins[i] = gap or over and (named or before.x1 < right - 60 * unit) or bool(NUMBER_RE.match(line.text)) and over
    begins[0] = True
    return begins


def find_bibliography(pages: Sequence[Page], outline: Sequence[Sequence[Any]]) -> List[Entry]:
    if not pages:
        return []
    lines = [line for p in pages for line in lines_of(p) if not any(a <= line.start < b for a, b in p.holes)]
    entries: List[Entry] = []
    for first, last in _sections(pages, outline, lines):
        section = lines[first:last]
        begins = [i for i, b in enumerate(_begins(section)) if b]
        found: List[Entry] = []
        authors: List[str] = []
        misses = 0
        for a, b in zip(begins, [*begins[1:], len(section)]):
            b = min(b, a + 14)
            start, end = (section[a].page, section[a].start), (section[b - 1].page, section[b - 1].end)
            text = clean_note(flow_of(pages, [((line.page, line.start), (line.page, line.end)) for line in section[a:b]]).text)
            number = NUMBER_RE.match(text)
            text = text[number.end():] if number else text
            citation = _entry(text, authors)
            if not citation:
                misses += 1
                continue
            authors = citation.authors if citation.kind == "full" else authors
            found.append(Entry(citation, start, end, int(number[1] or number[2]) if number else 0))
        if len(found) >= 3 and len(found) >= 0.25 * (len(found) + misses):
            entries += found
    return entries


def _entry(text: str, authors: List[str]) -> Optional[Citation]:
    if len(text) < 15 or len(text) > 1500:
        return None
    if same := SAME_AUTHOR_RE.match(text):
        citation = parse_reference(f"Fulano Sicrano. {text[same.end():]}") if authors else None
        if not citation or citation.kind not in ("full", "short") or not citation.title:
            return None
        citation.authors, citation.raw = authors, text
    else:
        citation = parse_reference(text)
        if not citation or citation.kind not in ("full", "primary"):
            return None
    citation.rule = f"bibliografia, {citation.rule}"
    return citation
