"""Finds the notes of a PDF, wherever they are, and the marker in the text that calls each one.

A book may have notes at the foot of the page, at the end of each chapter and at the end of the book, and
nothing says which. The page does: notes are numbered lines, in smaller type, below the text or on pages of
their own. The steps are:

  1. `_blocks`       the pages that hold only notes: at the end of the book or of a chapter
  2. `_foot_zones`   on the other pages, the small lines at the bottom of each column
  3. `_best_chain`   which numbered lines begin a note: the ones whose numbers make the longest count
  4. `_markers`      the numbers in the text that may call a note, and how much each one looks like it
  5. `_align`        the pairs of note and marker, in the order of both, that explain most of the notes

The notes are taken out of the text (`Page.holes`), so that a sentence that goes on to the next page is whole.
Nothing here depends on what the notes say: that is the work of references.py.
"""

import math
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from statistics import median
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.services.digits import Raised
from app.services.pages import Flow, Page, Position, Word, flow, flow_of
from app.services.pdf import Eyes

UP = "A-ZÀ-ÖØ-Þ"
LO = "a-zß-öø-ÿ"

NOTES_TITLE_RE = re.compile(r"^\W*(?:end\s?notes|notes|notas|notes and references|notas finais|notas e refer[êe]ncias|notas do cap[íi]tulo.{0,12})\W*$", re.I)
END_TITLE_RE = re.compile(
    r"^(?:bibliography|select(?:ed)? bibliography|works cited|references|sources|index|further reading|"
    r"bibliografia|refer[êe]ncias|fontes|[íi]ndice|about the authors?|illustration credits|credits)\b",
    re.I,
)
# What comes after the text and the notes, alone in a line.
BACK_MATTER_RE = re.compile(
    r"^\W*(?:\d+(?:\.\d+)*\W+)?(?:(?:select(?:ed)? |a note on )?bibliography(?: and .{3,30})?|works cited|references(?: cited)?|index|"
    r"bibliografia(?: (?:geral|citada|consultada|b[áa]sica|selecionada|final))?|refer[êe]ncias(?: bibliogr[áa]ficas| documentais| e fontes)*|fontes(?: e bibliografia| prim[áa]rias| impressas| manuscritas)?|"
    r"[íi]ndice(?: (?:remissivo|onom[áa]stico|anal[íi]tico|geral|de .{3,30}))?|obras (?:citadas|consultadas)|agradecimentos|acknowledge?ments|about the authors?|sobre [oa]s? autora?(?:es)?|bibliograf[íi]a|bibliographie|anexos?|ap[êe]ndices?)\W*$",
    re.I,
)
START_RE = re.compile(r"^[^\w\n]{0,2}(\d{1,3})(?:\s?[.)\]–-]+\s*|\s+|(?=[^\W\d_]))(?=\S)")
# The old-style figures of some typefaces come out as these symbols, in this order.
SYMBOL_DIGITS = {c: str(n) for n, c in enumerate("≠∞≤≥∂∑∏π∫Ω")}
SYMBOLS_RE = re.compile(f"[{''.join(SYMBOL_DIGITS)}]{{1,3}}(?![^\\s\\W])")
PAGE_NUMBER_RE = re.compile(r"(?!\W*\d+.*(?:[^\W\d_]{4}|\b(?:id|cit)\b))(?=.*\d).{1,12}$", re.I)  # `12`, `p. 12`, but not `9 Ibid.`
SMALLER = 0.93  # type under this share of the size of the text is small
MIN_NOTES = 5


@dataclass
class SourceNote:
    """A note ready to be interpreted, whatever kind of file it came from."""

    number: str
    section: str
    text: str
    parts: List[Tuple[Position, Position]]  # where its text is: more than one when it goes on in the next page
    kind: str = "endnote"  # footnote | chapter | endnote | linked
    marker: Optional[Tuple[Position, Position]] = None
    passage: Optional[Tuple[Position, Position]] = None
    context: Tuple[str, str] = ("", "")
    guessed: bool = False  # the marker is not a clear number: it was found by the notes around it
    placed: str = ""  # with a passage and no marker, how sure the passage is: sure | likely (see unlinked.py)

    @property
    def start(self) -> Position:
        return self.parts[0][0]


@dataclass
class Line:
    page: int
    start: int
    end: int
    text: str
    x0: float = 0
    y0: float = 0
    x1: float = 0
    size: float = 0
    words: List[Word] = field(default_factory=list)


@dataclass
class Start:
    """A line that may begin a note."""

    number: int
    line: int  # index in the list of lines it was found in
    skip: int  # characters before the text of the note
    score: float


@dataclass
class Note:
    number: int
    kind: str
    page: int
    parts: List[Tuple[int, int, int]]  # page, start, end
    group: int = 0  # notes that share a count, such as those of a chapter
    label: str = ""


@dataclass
class Marker:
    number: int  # 0 when it cannot be read
    page: int
    start: int
    end: int
    score: float


# --------------------------------------------------------------------------- lines and sizes


def lines_of(page: Page, lo: int = 0, hi: int = 1 << 30) -> List[Line]:
    """The lines of the body of a page. Without a layout, as in the tests, they only have text."""
    words = page.words
    starts = [w.start for w in words]
    lines = []
    for m in re.finditer(r"[^\n]+", page.text):
        a, b = max(m.start(), page.body_start, lo), min(m.end(), page.body_end, hi)
        if a >= b or not page.text[a:b].strip():
            continue
        line = Line(page.num, a, b, page.text[a:b])
        line.words = words[bisect_left(starts, a):bisect_left(starts, b)]
        if line.words:
            line.x0, line.y0 = min(w.x0 for w in line.words), min(w.y0 for w in line.words)
            line.x1 = max(w.x1 for w in line.words)
            letters = sorted((w.size, w.end - w.start) for w in line.words)
            half, seen = sum(n for _, n in letters) / 2, 0
            for size, n in letters:
                seen += n
                if seen >= half:
                    line.size = size
                    break
        lines.append(line)
    return lines


def text_size(lines: Iterable[Line]) -> float:
    """
    The size of the text. Sizes vary a little in a scanned book, so near ones count together. The notes may take
    as much room as the text, so of the sizes that are common it is the largest.
    """
    weight: Counter = Counter()
    for line in lines:
        if line.size:
            weight[round(math.log(line.size) / 0.02)] += len(line.text)
    if not weight:
        return 0
    around = {k: sum(weight[k + d] for d in range(-2, 3)) for k in weight}
    most = max(around.values())
    peaks = [k for k in around if around[k] >= 0.4 * most and all(around[k] >= around.get(k + d, 0) for d in range(-2, 3))]
    best = max(peaks)
    near = range(best - 2, best + 3)
    return math.exp(0.02 * sum(k * weight[k] for k in near) / sum(weight[k] for k in near))


def _columns(lines: List[Line]) -> List[Tuple[int, int]]:
    """Stretches of lines, as intervals of indexes, in which the text only goes down the page."""
    cuts = [0]
    for i in range(1, len(lines)):
        before, line = lines[i - 1], lines[i]
        if line.size and line.y0 < before.y0 - 3 * max(line.size, before.size):
            cuts.append(i)
    return list(zip(cuts, cuts[1:] + [len(lines)]))


def _smooth(sizes: Sequence[float]) -> List[float]:
    return [median(sizes[max(0, i - 1):i + 2]) if 0 < i < len(sizes) - 1 else s for i, s in enumerate(sizes)]


# --------------------------------------------------------------------------- where notes begin


def _start(line: Line, index: int) -> Optional[Start]:
    m = START_RE.match(line.text)
    if not m or not 0 < int(m[1]) < 1000:
        return None
    after = line.text[m.end():]
    score = 1.0
    if line.words and len(line.words) > 1 and (line.words[0].sup or line.words[0].size < 0.8 * line.size):
        score += 0.5
    if re.match(rf"[{LO}]", after):
        score -= 0.4
    elif not re.match(rf"[{UP}“\"‘'«(\[]", after):
        score -= 0.8
    return Start(int(m[1]), index, m.end(), score)


def _best_chain(starts: List[Start], pages: List[int], restarts: float = 0.0) -> List[Start]:
    """
    Among the lines that begin with a number, the ones that count notes: 1, 2, 3 and so on, starting again at a
    new chapter. A year or a quantity that happens to begin a line breaks the count, and so is left out.
    """
    best: List[float] = []
    previous: List[int] = []
    for i, s in enumerate(starts):
        value, before = (0.0 if s.number == 1 else -1.0 if s.number <= 3 else -2.0), -1
        for j in range(i - 1, max(-1, i - 40), -1):
            step = s.number - starts[j].number
            if step == 1:
                gain = 2.0
            elif 2 <= step <= 8:
                gain = 1.2 - 0.3 * step
            elif s.number == 1 and starts[j].number > 1:
                gain = restarts
            elif s.number <= 3 and step < 0 and pages[i] != pages[j]:
                gain = restarts - 0.7 * (s.number - 1) - 0.5
            else:
                gain = -3.0
            if best[j] + gain > value:
                value, before = best[j] + gain, j
        best.append(value + s.score)
        previous.append(before)
    chain, i = [], max(range(len(best)), key=best.__getitem__) if best else -1
    while i >= 0:
        chain.append(starts[i])
        i = previous[i]
    return chain[::-1]


def _groups(chain: Sequence[Start]) -> List[int]:
    """Which count each start belongs to."""
    group, found = 0, []
    for i, s in enumerate(chain):
        group += i > 0 and s.number <= chain[i - 1].number
        found.append(group)
    return found


def _unread_starts(chain: List[Start], lines: List[Line]) -> List[Start]:
    """
    Notes whose number the scan read as something else (`’ Croix, Alain` for note 8). They are taken only when the
    lines that look like the beginning of a note are as many as the numbers that are missing.
    """
    if not lines or not lines[0].size:
        return chain
    found = list(chain)
    taken = {s.line for s in chain}
    for a, b in zip(chain, chain[1:]):
        missing = b.number - a.number - 1
        if not 1 <= missing <= 6 or b.line - a.line < 2:
            continue
        likely = []
        for i in range(a.line + 1, b.line):
            line, before = lines[i], lines[i - 1]
            token = re.match(r"\s*(\S{1,4}?)[.\s]\s*(?=\S)", line.text)
            odd = token and not re.fullmatch(rf"[{LO}]{{1,4}}|[{UP}]|[{UP}][{LO}]{{1,3}}|\d{{4}}|[{UP}]{{2,4}}", token[1])
            if i not in taken and odd and (re.search(r"[.!?)\]”\"»]\W{0,2}$", before.text) or before.page != line.page):
                likely.append(Start(0, i, token.end(), 0.5))
        if len(likely) == missing:
            for n, s in enumerate(likely, a.number + 1):
                s.number = n
            found += likely
    return sorted(found, key=lambda s: s.line)


# --------------------------------------------------------------------------- pages of notes


def _blocks(pages: Sequence[Page], outline: Sequence[Sequence[Any]], lines: Dict[int, List[Line]], size: float) -> List[Tuple[Position, Position, str]]:
    """The stretches of the book that hold only notes: (start, end, kind)."""
    blocks = _blocks_in_outline(pages, outline, lines)
    if not blocks and (last := _notes_range(pages)):
        blocks = [((last[0] + 1, 0), (last[1], len(pages[last[1] - 1].text)), "endnote")]
    known = {num for a, b, _ in blocks for num in range(a[0], b[0] + 1)}
    limit = next((a[0] - 1 for a, _, kind in blocks if kind == "endnote"), len(pages))

    # The numbers that begin the lines of each page, when they count.
    counts: List[List[Start]] = []
    for p in pages:
        starts = [s for i, line in enumerate(lines[p.num]) if (s := _start(line, i))]
        counts.append([s for s in _best_chain(starts, [p.num] * len(starts))])

    def is_small(i: int, upto: int) -> bool:
        sizes = [line.size for line in lines[pages[i].num][:upto]]
        return bool(sizes) and median(sizes) < SMALLER * size

    def all_small(i: int) -> bool:
        on_page = lines[pages[i].num]
        return len(on_page) > 8 and sum(line.size < SMALLER * size for line in on_page) >= 0.9 * len(on_page)

    def is_full(i: int, expected: int) -> bool:
        """Whether a page has notes from top to bottom, going on from the one before it."""
        chain, on_page = counts[i], lines[pages[i].num]
        if not chain or not on_page:
            return False
        first = chain[0]
        if not (expected < first.number <= expected + 4 or first.number == 1):
            return False
        above = first.line
        if all_small(i):
            return True
        if above <= max(3, 0.12 * len(on_page)):
            return len(chain) >= 3 or first.number == expected + 1
        return above <= 0.6 * len(on_page) and is_small(i, above) and first.number == expected + 1

    i = 0
    while i < limit:
        if pages[i].num in known:
            i += 1
            continue
        chain, on_page = counts[i], lines[pages[i].num]
        heading = next((k for k, line in enumerate(on_page) if NOTES_TITLE_RE.match(_unspaced(line.text))), None)
        begin = None
        if heading is not None and i > 2:
            after = [s for s in chain if s.line > heading]
            if after and after[0].number <= 3 and after[0].line - heading <= 8 or not after and i + 1 < limit and is_full(i + 1, 0):
                begin = on_page[heading].start
        if begin is None:
            ones = [s for s in chain if s.number == 1]
            follows = i + 1 < limit and chain and is_full(i + 1, chain[-1].number) and (len(counts[i + 1]) >= 4 or all_small(i + 1))
            if ones and follows and counts[i + 1][0].number > 1:
                first = ones[-1].line
                small = on_page[first].size < SMALLER * size
                # The foot of a page before another full of notes looks the same, but there the text comes back.
                if not small or i + 1 < limit and not _has_text(lines[pages[i + 1].num], size):
                    begin = on_page[first].start
        if begin is None:
            i += 1
            continue
        end, number = i, chain[-1].number if chain else 0
        while end + 1 < limit and not _has_text(lines[pages[end + 1].num], size):
            if is_full(end + 1, number):
                end += 1
            elif end + 2 < limit and not counts[end + 1] and all_small(end + 1) and is_full(end + 2, number):
                end += 2  # a page with nothing but the middle of a long note
            else:
                break
            number = counts[end][-1].number
        blocks.append(((pages[i].num, begin), (pages[end].num, _end_of_notes(lines[pages[end].num], counts[end], pages[end], size)), "chapter"))
        i = end + 1
    return _merged(sorted(blocks), pages)


def _numberless(pages: Sequence[Page], lines: Dict[int, List[Line]], size: float, taken: Set[int]) -> List[List[Note]]:
    """
    Notes of a scanned book whose numbers did not come out: whole pages in small type under a title such as `NorTAs`.
    Each paragraph is a note without a number, so nobody knows what calls it, but what it cites is known.
    """
    systems: List[List[Note]] = []
    i = 2
    while i < len(pages):
        on_page = lines[pages[i].num]
        title = next((k for k, line in enumerate(on_page[:3]) if 4 <= len(line.text.strip()) <= 8 and max(
            SequenceMatcher(None, re.sub(r"\W", "", line.text).lower(), w).ratio() for w in ("notas", "notes")) >= 0.7 and re.match(r"\W*[Nn]", line.text)), None)

        def small(n: int) -> bool:
            here = lines[pages[n].num]
            return len(here) > 8 and pages[n].num not in taken and sum(line.size < SMALLER * size for line in here) >= 0.85 * len(here)

        if title is None or not small(i):
            i += 1
            continue
        end = i
        while end + 1 < len(pages) and small(end + 1):
            end += 1
        notes: List[Note] = []
        before: Optional[Line] = None
        for n in range(i, end + 1):
            here = [line for line in lines[pages[n].num][title + 1 if n == i else 0:] if len(line.text.strip()) > 3]
            right = max((line.x1 for line in here), default=0)
            for line in here:
                over = before is None or re.search(r"[.!?)”\"\d]\s*$", before.text) and (before.x1 < right - 12 * line.size / 5 or re.match(rf"[{UP}“\"]", line.text) and before.x1 < right - line.size)
                if over or not notes:
                    notes.append(Note(0, "chapter", line.page, [(line.page, line.start, line.end)], len(systems)))
                elif notes[-1].parts[-1][0] == line.page:
                    notes[-1].parts[-1] = (line.page, notes[-1].parts[-1][1], line.end)
                else:
                    notes[-1].parts.append((line.page, line.start, line.end))
                before = line
        systems.append(notes)
        i = end + 1
    return systems


def _merged(blocks: List[Tuple[Position, Position, str]], pages: Sequence[Page]) -> List[Tuple[Position, Position, str]]:
    """Notes of several chapters one after the other are a section at the end of the book, even if nothing says so."""
    merged: List[Tuple[Position, Position, str]] = []
    for a, b, kind in blocks:
        if merged and kind == merged[-1][2] == "chapter" and a[0] - merged[-1][1][0] <= 1:
            merged[-1] = (merged[-1][0], b, kind)
        else:
            merged.append((a, b, kind))
    if len(merged) == 1 and merged[0][0][0] > 0.5 * len(pages):
        merged = [(*merged[0][:2], "endnote")]
    return merged


def _back_matter(pages: Sequence[Page], outline: Sequence[Sequence[Any]], lines: Dict[int, List[Line]]) -> List[Tuple[Position, Position]]:
    """The bibliographies, indexes and the like, in the second half of the book, whose numbered lines are not notes."""
    begins = {(p.num, line.start) for p in pages if p.num > len(pages) / 2 for line in lines[p.num] if len(line.text) < 60 and BACK_MATTER_RE.match(_unspaced(line.text))}
    begins |= {(entry[2], 0) for entry in outline if entry[2] > len(pages) / 2 and BACK_MATTER_RE.match(_unspaced(entry[1])) and not any(b[0] == entry[2] for b in begins)}
    others = sorted((entry[2], 0) for entry in outline if not BACK_MATTER_RE.match(_unspaced(entry[1])))
    others += sorted((p.num, line.start) for p in pages for line in lines[p.num] if len(line.text) < 40 and NOTES_TITLE_RE.match(_unspaced(line.text)))
    return [(b, min((o for o in others if o > b and (o[0] > b[0] or o[1])), default=(pages[-1].num + 1, 0))) for b in sorted(begins)]


def _unspaced(text: str) -> str:
    text = text.strip()
    return text.replace(" ", "") if re.fullmatch(r"\w(?: \w){3,}", text) else text


def _has_text(lines: List[Line], size: float) -> bool:
    """Whether a page has lines in the size of the text above smaller ones, as one with footnotes has."""
    small = [line.size < SMALLER * size for line in lines]
    return bool(lines) and any(small) and sum(not s for s in small[:max(4, len(small) // 4)]) >= 3 and small[-1]


def _end_of_notes(lines: List[Line], chain: List[Start], page: Page, size: float) -> int:
    """Where the notes stop on their last page: at a heading, as a chapter may begin on the same page."""
    if chain:
        usual = median(line.size for line in lines[chain[0].line:chain[-1].line + 1])
        for line in lines[chain[-1].line + 1:]:
            if END_TITLE_RE.match(line.text.strip()) and len(line.text) < 40 or usual and line.size > 1.15 * usual:
                return max(0, line.start - 1)
    return len(page.text)


def _blocks_in_outline(pages: Sequence[Page], outline: Sequence[Sequence[Any]], lines: Dict[int, List[Line]]) -> List[Tuple[Position, Position, str]]:
    """The sections the outline calls notes: one at the end of the book, or one for each chapter."""
    n = len(pages)
    titled = [i for i, (_, title, *_) in enumerate(outline) if NOTES_TITLE_RE.match(title)]
    if len(titled) == 1 and outline[titled[0]][2] - 1 <= n * 0.5:
        return []
    blocks = []
    for i in titled:
        level, _, page, *_ = outline[i]
        if page > n:
            continue
        # Entries below it are the notes of each chapter.
        following = next((q for lv, _, q, *_ in outline[i + 1:] if q > page and lv <= level), n + 1)
        heading = next((line.start for line in lines[page] if NOTES_TITLE_RE.match(_unspaced(line.text))), 0)
        last = max(page, min(following - 1, n))
        if len(titled) == 1:
            heading = 0
        blocks.append(((page, heading), (last, len(pages[last - 1].text)), "endnote" if len(titled) == 1 else "chapter"))
    return blocks


def _notes_range(pages: Sequence[Page]) -> Optional[Tuple[int, int]]:
    """Without an outline: the pages of the notes at the end of the book, as indexes, or None."""
    n = len(pages)

    def first_lines(p: int, count: int) -> List[str]:
        return [_unspaced(line) for line in pages[p].text.split("\n") if line.strip()][:count]

    # A heading in the back half of the book, with the notes of more than one page after it.
    titled = [p for p in range(int(n * 0.4), n) if any(NOTES_TITLE_RE.match(line) for line in first_lines(p, 3))]
    if not titled:
        return None
    start = titled[0]
    end = next((p for p in range(start + 1, n) if any(END_TITLE_RE.match(line) and len(line) < 40 for line in first_lines(p, 2))), n)
    # Several such headings are those of each chapter, unless they are the running head of the same section.
    if len(titled) > 1 and any(b - a > 3 for a, b in zip(titled, titled[1:])):
        return None
    numbered = sum(1 for p in range(start, end) if len(re.findall(r"(?m)^\W{0,2}\d{1,3}[.\s]", pages[p].text)) >= 2)
    return (start, end) if numbered >= 0.5 * (end - start) else None


# --------------------------------------------------------------------------- the foot of the page


def _foot_zones(lines: List[Line], size: float) -> List[Tuple[int, int]]:
    """The small lines that close each column of a page, as intervals of indexes."""
    zones = []
    for a, b in _columns(lines):
        sizes = _smooth([line.size for line in lines[a:b]])
        end = b
        while end > a and end > b - 2 and PAGE_NUMBER_RE.match(lines[end - 1].text):
            end -= 1
        begin = end
        while begin > a and sizes[begin - 1 - a] < SMALLER * size:
            begin -= 1
        if begin < end:
            zones.append((begin, end))
    return zones


def _pitch(lines: List[Line]) -> float:
    steps = [b.y0 - a.y0 for a, b in zip(lines, lines[1:]) if a.page == b.page and b.y0 > a.y0]
    return median(steps) if steps else 0


STAR_RE = re.compile(r"\W?[*†‡]{1,3}\s?(?=[^\W\d_]|[“\"‘'(])")


def may_be_starred(page: Page) -> bool:
    """Whether a page may have a note called by an asterisk that is still in its text, as in the works read before they were known."""
    if not re.search(rf"(?m)^{STAR_RE.pattern}", page.text):
        return False
    lines = lines_of(page)
    found = _starred([page], {page.num: lines}, text_size(lines))
    return any(not any(a <= start < b for a, b in page.holes) for start, _ in found[page.num])


def _starred(pages: Sequence[Page], lines: Dict[int, List[Line]], size: float) -> Dict[int, List[Tuple[int, int]]]:
    """
    The notes called by an asterisk, as those of thanks or of a translator, by page. They have no number to be counted, and are
    only taken out of the text: a sentence that goes on to the next page must not go through them.
    """
    found: Dict[int, List[Tuple[int, int]]] = defaultdict(list)
    for p in pages:
        on_page = lines[p.num]
        for a, b in _foot_zones(on_page, size):
            first = next((i for i in range(a, b) if STAR_RE.match(on_page[i].text)), None)
            if first is not None and any(re.search(r"[^\W_]\W{0,2}[*†‡]", line.text) for line in on_page[:first]):
                found[p.num].append((on_page[first].start, on_page[b - 1].end))
    return found


def _footnotes(pages: Sequence[Page], lines: Dict[int, List[Line]], size: float) -> List[Note]:
    zoned: List[Line] = []
    zones: List[Tuple[int, int]] = []  # intervals of `zoned`
    for p in pages:
        for a, b in _foot_zones(lines[p.num], size):
            zones.append((len(zoned), len(zoned) + b - a))
            zoned += lines[p.num][a:b]
    starts = [s for i, line in enumerate(zoned) if (s := _start(line, i))]
    chain = _best_chain(starts, [zoned[s.line].page for s in starts], restarts=0.5)
    if len(chain) < MIN_NOTES:
        return []
    usual = median(zoned[s.line].size for s in chain)
    chain = _unread_starts([s for s in chain if abs(zoned[s.line].size / usual - 1) < 0.12], zoned)
    group_of = dict(zip((s.line for s in chain), _groups(chain)))
    by_line = {s.line: s for s in chain}

    notes: List[Note] = []
    for a, b in zones:
        first = next((i for i in range(a, b) if i in by_line), None)
        page = zoned[a].page
        # What is above the first note of the page is the end of the one before, if nothing separates them.
        if notes and page - notes[-1].parts[-1][0] <= 1:
            begin = a if first is None else first
            pitch = _pitch(zoned[a:b]) or usual * 1.2
            if first is None:
                last_page, _, last_end = notes[-1].parts[-1]
                said = pages[last_page - 1].text[:last_end].rstrip()
                alike = abs(median(line.size for line in zoned[a:b]) / usual - 1) < 0.05
                if alike and (not re.search(r"[.!?)\]”\"»]$", said) or re.match(rf"\s*[{LO}]", zoned[a].text)):
                    notes[-1].parts.append((page, zoned[a].start, zoned[b - 1].end))
                continue
            while begin > a and zoned[begin].y0 - zoned[begin - 1].y0 < 1.6 * pitch and zoned[begin - 1].size > 0.85 * usual:
                begin -= 1
            if begin < first:
                notes[-1].parts.append((page, zoned[begin].start, zoned[first - 1].end))
        if first is None:
            continue
        for i in range(first, b):
            if s := by_line.get(i):
                notes.append(Note(s.number, "footnote", page, [(page, zoned[i].start + s.skip, zoned[i].end)], group_of[i]))
            else:
                p, start, _ = notes[-1].parts[-1]
                notes[-1].parts[-1] = (p, start, zoned[i].end)
    return notes


def _block_notes(pages: Sequence[Page], lines: Dict[int, List[Line]], block: Tuple[Position, Position, str]) -> List[Note]:
    (first, begin), (last, end), kind = block
    here: List[Line] = []
    for num in range(first, last + 1):
        found = [line for line in lines[num] if (first, begin) <= (num, line.start) < (last, end)]
        if found:
            head = found[0].text.strip()
            if head.isdigit() or (re.search(r"\d", head) and re.search(r"(?i)\bnot(?:es|as)\b", head) and len(head) < 90):
                found = found[1:]
        here += found
    starts = [s for i, line in enumerate(here) if (s := _start(line, i))]
    chain = _best_chain(starts, [here[s.line].page for s in starts], restarts=1.0)
    chain = _unread_starts(chain, here)
    by_line = {s.line: s for s in chain}
    groups = dict(zip((s.line for s in chain), _groups(chain)))
    notes: List[Note] = []
    label = ""
    for i, line in enumerate(here):
        if s := by_line.get(i):
            if not notes or notes[-1].group != groups[i]:
                # The short line before note 1 is the name of the chapter, not the end of the note before.
                before = here[i - 1].text.strip() if i and i - 1 not in by_line else ""
                label = ""
                if before and len(before) <= 100 and not before.endswith((".", ",", ";", ":")) and not NOTES_TITLE_RE.match(before):
                    label = before
                    if notes:
                        _shorten(notes[-1], here[i - 1])
            notes.append(Note(s.number, kind, line.page, [(line.page, line.start + s.skip, line.end)], groups[i], label))
        elif notes:
            page, start, _ = notes[-1].parts[-1]
            if page == line.page:
                notes[-1].parts[-1] = (page, start, line.end)
            else:
                notes[-1].parts.append((line.page, line.start, line.end))
    return notes


def _shorten(note: Note, line: Line) -> None:
    page, start, end = note.parts[-1]
    if page == line.page and end == line.end:
        if start >= line.start:
            if len(note.parts) > 1:
                note.parts.pop()
        else:
            note.parts[-1] = (page, start, max(start + 1, line.start - 1))


# --------------------------------------------------------------------------- markers


def _markers(page: Page, lines: List[Line], symbols: bool, trust_sup: bool) -> List[Marker]:
    """Every number of the text that could call a note, scored by how much it looks like a marker."""
    found = []
    text = page.text
    for line in lines:
        clear = set()  # small or raised numbers, which may be glued to a year: 1862¹³
        for w in line.words:
            m = re.match(r"\d{1,3}(?!\d)", text[w.start:w.end])
            if m and w.start > line.start and w.end - w.start - len(m[0]) <= 2 and (w.size < 0.8 * line.size or trust_sup and w.sup):
                clear.add(w.start)
                found.append(Marker(int(m[0]), page.num, w.start, w.start + len(m[0]), 3.0))
        for m in re.finditer(r"(?<!\d)(?:1[5-9]|20)\d\d(\d{1,3})(?!\d)", line.text):
            if line.start + m.start(1) not in clear:
                found.append(Marker(int(m[1]), page.num, line.start + m.start(1), line.start + m.end(1), 0.9))
        for m in re.finditer(r"[(\[](\d{1,3})[)\]]", line.text):
            found.append(Marker(int(m[1]), page.num, line.start + m.start(1), line.start + m.end(1), 2.4 if m[0][0] == "[" else 1.6))
        for m in re.finditer(r"(?<=[^\W\d_.,;:!?”’\"»)])[.,;:!?”\"»)]{0,3}([‘’'lI](\d{1,2})|(\d{1,2})[°oO])(?=\s|$)", line.text):  # 14 read as ‘4, 70 as 7°
            found.append(Marker(int(f"1{m[2]}" if m[2] else f"{m[3]}0"), page.num, line.start + m.start(1), line.start + m.end(1), 0.7))
        for m in re.finditer(r"\d{1,3}(?!\d)", line.text):
            a, b = line.start + m.start(), line.start + m.end()
            before, after = text[a - 1:a] if m.start() else "", text[b:b + 1]
            if a in clear or before.isdigit() or after.isalpha():
                continue
            if not before or before in "/-–—$£§":
                continue
            elif before.isspace():
                said = line.text[:m.start()].rstrip()
                if re.search(r"[.,;:?!)”\"’»]$", said) and not re.search(r"\b(?:p|pp|n|no|nº|vol|v|cap|art|ed|fl|cx|doc|t|nos|[A-Z])\.$", said):
                    score = 1.2 if re.match(rf"\s*$|\s+[{UP}“\"‘(—–]", line.text[m.end():]) else 0.5
                else:
                    score = 0.3
            elif before.isalpha() or before in ".,;:?!)]”’\"'»…*":
                if re.search(r"\d[.,:]$|\b[IVXL]+[.,]$|(?<![^\W\d_])[^\W\d_]$|\b(?:p|pp|n|no|vol|v|cap|fl)\.$", line.text[:m.start()]):
                    continue  # a decimal, a biblical or archival reference, `M16`, `p.12`
                score = 2.2 if not after or after.isspace() or after in "—–.,;:)" else 0.8
            else:
                continue
            found.append(Marker(int(m[0]), page.num, a, b, score))
        if symbols:
            for m in SYMBOLS_RE.finditer(line.text):
                found.append(Marker(int("".join(SYMBOL_DIGITS[c] for c in m[0])), page.num, line.start + m.start(), line.start + m.end(), 3.0))
    return sorted(found, key=lambda m: m.start)


def _unreadable(page: Page, lines: List[Line]) -> List[Marker]:
    """Raised or odd signs after a word, which may be markers the scan did not recognise."""
    found = []
    for line in lines:
        for m in re.finditer(r"(?<=[^\W\d_.])(?<!\s)[.,;:”’\"]{0,3}([*°^®™º•\"'’]{1,3}[*°^®™º]|[*°^®™º]{1,3}|\?(?=[”\"]))(?=\s|$)", line.text):
            found.append(Marker(0, page.num, line.start + m.start(1), line.start + m.end(1), 0.5))
        for w in line.words:
            said = page.text[w.start:w.end]
            if w.start > line.start and w.size < 0.8 * line.size and len(said) <= 3 and not said.isdigit():
                found.append(Marker(0, page.num, w.start, w.end, 0.5))
    unique = {m.start: m for m in found}
    return [unique[k] for k in sorted(unique)]


class _PrefixMax:
    """The best total among the markers up to one, updated as pairs are added."""

    def __init__(self, n: int):
        self.best: List[Tuple[float, int]] = [(0.0, -1)] * (n + 1)

    def add(self, i: int, value: Tuple[float, int]) -> None:
        i += 1
        while i < len(self.best):
            if value[0] > self.best[i][0]:
                self.best[i] = value
            i += i & -i

    def upto(self, i: int) -> Tuple[float, int]:
        """Among the first `i`."""
        found = (0.0, -1)
        while i > 0:
            if self.best[i][0] > found[0]:
                found = self.best[i]
            i -= i & -i
        return found


def _align(notes: Sequence[Note], windows: Sequence[Tuple[Position, Position]], markers: Sequence[Marker]) -> Dict[int, Marker]:
    """
    Which marker calls each note. Both are in reading order, so a pairing never crosses another; of all the
    pairings that respect this, the best is the one with the highest total score.
    """
    places = [(m.page, m.start) for m in markers]
    before_place = [bisect_left(places, p) for p in places]  # one place may have several readings, but calls one note
    by_number: Dict[int, List[int]] = defaultdict(list)
    for k, m in enumerate(markers):
        by_number[m.number].append(k)
    pairs: List[Tuple[int, int, int, float]] = []  # note, marker, pair before it, total
    tree = _PrefixMax(len(markers))
    for n, note in enumerate(notes):
        options = by_number.get(note.number, [])
        lo, hi = bisect_left(places, windows[n][0]), bisect_left(places, windows[n][1])
        new = []
        for k in options[bisect_left(options, lo):bisect_left(options, hi)]:
            total, before = tree.upto(before_place[k])
            score = markers[k].score
            # Two markers in a row for two notes in a row are worth more than the same markers apart.
            if before >= 0 and pairs[before][0] == n - 1:
                score += 0.4
            new.append((n, k, before, total + score))
        for pair in new:  # only now, so that a note has a single marker
            pairs.append(pair)
            tree.add(pair[1], (pair[3], len(pairs) - 1))
    found: Dict[int, Marker] = {}
    i = tree.upto(len(markers))[1]
    while i >= 0:
        n, k, i, _ = pairs[i]
        found[n] = markers[k]
    return found


SIGN_RE = re.compile(r"[‘’'\"“”«»*°^®™º•■~|<>/\\!]*[*°^®™º•■~|<>/\\]\S{0,3}$|\d{1,3}$|[‘’'\"“”*]{2,}$")  # what the text has in place of a number


def _place_of(seen: Raised, lines: Sequence[Line]) -> Optional[Tuple[int, int]]:
    """Where in the text a raised thing is: the end of the word it follows."""
    x0, y0, _, y1 = seen.box
    middle = (y0 + y1) / 2
    near = [w for line in lines for w in line.words if w.y0 - 0.35 * (w.y1 - w.y0) <= middle <= w.y1 and w.x0 < x0]
    if not near:
        return None
    word = min(near, key=lambda w: (x0 - w.x0) + 3 * abs((w.y0 + w.y1) / 2 - middle))
    line = next(line for line in lines if line.start <= word.start < line.end)
    said = line.text[word.start - line.start:word.end - line.start]
    sign = SIGN_RE.search(said)
    return word.start + (sign.start() if sign else len(said)), word.end


def _look(eyes: Eyes, notes: Sequence[Note], windows: Sequence[Tuple[Position, Position]], lines: Dict[int, List[Line]], markers: Sequence[Marker]) -> Tuple[List[Marker], List[Marker]]:
    """The markers as the pictures of the pages show them, and every place where there seems to be one."""
    wanted = sorted({num for (a, _), (b, end) in set(windows) for num in range(max(a, 1), b + (end > 0)) if lines.get(num)})
    seen = [
        (num, place, r)
        for num, found in eyes.raised({num: [(x.x0, min(w.y0 for w in x.words), x.x1, max(w.y1 for w in x.words)) for x in lines[num] if x.words] for num in wanted}).items()
        for r in found if (place := _place_of(r, lines[num]))
    ]
    reader = eyes.reader()
    known = {n.number for n in notes}

    def read() -> List[Marker]:
        return [Marker(number, num, a, b, 3 * alike) for num, (a, b), r in seen for number, alike in reader.read(r) if number in known]

    first = read()
    by_place = {(num, place[0]): r for num, place, r in seen}
    aligned = _align(notes, windows, sorted(first, key=lambda m: (m.page, m.start)))
    reader.learn((by_place[m.page, m.start], m.number) for m in aligned.values())
    again = read()
    likely = {(m.page, m.start) for m in again if m.score > 1.8}
    return (
        sorted([*markers, *again], key=lambda m: (m.page, m.start)),
        [Marker(0, num, a, b, 0.5) for num, (a, b), _ in seen if (num, a) in likely],
    )


def _fill(notes: Sequence[Note], windows: Sequence[Tuple[Position, Position]], found: Dict[int, Marker], unreadable: Sequence[Marker]) -> Set[int]:
    """Notes without a marker, between two that have one, take the unreadable signs there if they are as many."""
    places = [(m.page, m.start) for m in unreadable]
    guessed: Set[int] = set()
    n = 0
    while n < len(notes):
        if n in found:
            n += 1
            continue
        last = n
        while last + 1 < len(notes) and last + 1 not in found and notes[last + 1].group == notes[n].group and windows[last + 1] == windows[n]:
            last += 1
        lo, hi = windows[n][0], windows[last][1]
        if n - 1 in found:
            lo = max(lo, (found[n - 1].page, found[n - 1].end))
        if last + 1 in found:
            hi = min(hi, (found[last + 1].page, found[last + 1].start))
        here = unreadable[bisect_left(places, lo):bisect_left(places, hi)]
        bounded = notes[n].kind == "footnote" or (n - 1 in found and last + 1 in found)
        if bounded and len(here) == last - n + 1:
            for k, marker in enumerate(here):
                found[n + k] = marker
                guessed.add(n + k)
        n = last + 1
    return guessed


# --------------------------------------------------------------------------- all together


def sentence_before(text: str, offset: int, earliest: int = 0) -> Tuple[int, int]:
    """The sentence a marker closes, as an interval of the text; it does not begin before `earliest`."""
    window_start = max(earliest, offset - 900)
    before = text[window_start:offset]
    # Start of the sentence: last sentence end that is not the punctuation right before the marker
    cut = 0
    for m in re.finditer(rf"[.!?][”’\"]?(?:\d{{0,3}}|[*°^®™º•‘’'\"]{{1,5}})\s+(?=[“\"‘]?[{UP}])", before[:-2]):
        cut = m.end()
    if len(before) - cut > 700:
        cut = before.find(" ", len(before) - 700) + 1
    end = window_start + len(before.rstrip())
    return min(window_start + cut, end), end


def squeeze(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


def around(text: str, start: int, end: int) -> Tuple[str, str]:
    """What comes just before and just after an interval."""
    return squeeze(text[max(0, start - 300):start]), re.sub(r"^\d{1,3}(?!\d)", "", squeeze(text[end:end + 300])).strip()


def clean_note(s: str) -> str:
    """Closes the gaps some PDFs leave: '1813- 1814' -> '1813-1814', '77– 84' -> '77–84'."""
    s = re.sub(r"(?:\b[A-Z]+ ){0,3}\S+\.indd\s+\d+(?:\s+\d+/\d+/\d+\s+[\d:]+(?:\s*[AP]M)?)?", "", squeeze(s)).strip()  # the printer's file name, at the foot of the page
    s = re.sub(r"(\d)\s*([–\-])\s+(\d)", r"\1\2\3", s)
    return re.sub(rf"([{LO}])- ([{LO}])", r"\1-\2", s)


def section_at(outline: Sequence[Sequence[Any]], position: Position, fallback: str = "") -> str:
    """The title of the outline that a position falls under. Entries are (level, title, page, offset)."""
    best = ""
    for _, title, page, *offset in outline:
        if (page, *offset) <= position[:1 + len(offset)]:
            best = title
    return best or fallback


def find_notes(pages: Sequence[Page], outline: Sequence[Sequence[Any]], eyes: Optional[Eyes] = None) -> List[SourceNote]:
    """The notes of a PDF with their markers. The pages come out with the notes marked as holes in the text."""
    if not pages or pages[0].is_flow:
        return []
    lines = {p.num: lines_of(p) for p in pages}
    # The upper part of the pages, as in some books the notes take more room than the text.
    size = text_size(line for on_page in lines.values() for line in on_page[:max(4, len(on_page) * 2 // 5)])
    back = _back_matter(pages, outline, lines)
    blocks = [(a, min([b, *(start for start, end in back if a < start < b <= end)]), kind) for a, b, kind in _blocks(pages, outline, lines, size)]

    def in_block(line: Line) -> bool:
        return any(a <= (line.page, line.start) < b for a, b, _ in blocks)

    # A stretch with hardly a readable number, in a badly scanned book, is left to `_numberless`.
    blocks = [b for b in blocks if b[2] != "chapter" or len(_block_notes(pages, lines, b)) >= 1.5 * (b[1][0] - b[0][0])]
    body = {num: [line for line in on_page if not in_block(line)] for num, on_page in lines.items()}
    text_of = {num: [line for line in on_page if not any(a <= (line.page, line.start) < b for a, b in back)] for num, on_page in body.items()}
    systems = [_footnotes(pages, text_of, size)] if size else []
    systems += [_block_notes(pages, lines, b) for b in blocks]

    unnumbered = _numberless(pages, text_of, size, {num for a, b, _ in blocks for num in range(a[0], b[0] + 1)} | {n.page for n in systems[0]}) if size and not any(len(x) >= 40 for x in systems) else []
    for system in systems + unnumbered:
        _cut_overlong(pages, system)
    for page, start, end in (part for system in unnumbered for note in system for part in note.parts):
        pages[page - 1].holes.append((start, end))
    for a, b, _ in blocks:
        for p in pages[a[0] - 1:b[0]]:
            p.holes.append((a[1] if p.num == a[0] else 0, b[1] if p.num == b[0] else len(p.text)))
    for note in systems[0] if size else []:
        for page, start, end in note.parts:
            begin = pages[page - 1].text.rfind("\n", 0, start) + 1  # with its number
            pages[page - 1].holes.append((begin, end))
    starred = _starred(pages, text_of, size) if size else {}
    for p in pages:
        p.holes = _joined([*p.holes, *starred.get(p.num, [])])

    text_lines = {p.num: [line for line in body[p.num] if not any(a <= line.start < b for a, b in p.holes)] for p in pages}
    symbols = sum(len(SYMBOLS_RE.findall(line.text)) for on_page in text_lines.values() for line in on_page) >= 20
    words = [w for on_page in text_lines.values() for line in on_page for w in line.words]
    trust_sup = sum(w.sup for w in words if w.end - w.start > 3) < 0.02 * max(1, len(words))
    markers = [m for p in pages for m in _markers(p, text_lines[p.num], symbols, trust_sup)]
    unreadable = [m for p in pages for m in _unreadable(p, text_lines[p.num])]

    notes: List[SourceNote] = []
    running: Optional[Flow] = None
    ends = [(0, 0)] + [b for _, b, _ in blocks]
    for system in systems:
        if not system:
            continue
        if system[0].kind == "footnote":
            windows = [((n.page, 0), (n.page + 1, 0)) for n in system]
        else:  # the text since the notes before these ones
            begin = system[0].parts[0][:2]
            windows = [(max(e for e in ends if e <= begin) if system[0].kind == "chapter" else (0, 0), begin)] * len(system)
        found = _align(system, windows, markers)
        if system[0].kind == "footnote":  # one called in the last line of a page may be on the next
            for n, note in enumerate(system):
                if n not in found and note.page > 1:
                    after = (found[n - 1].page, found[n - 1].end) if n - 1 in found else (0, 0)
                    late = [m for m in markers if m.page == note.page - 1 and m.number == note.number and m.score >= 1 and (m.page, m.start) >= after]
                    if late:
                        found[n] = late[-1]
        guessed = _fill(system, windows, found, unreadable)
        if eyes and len(system) >= MIN_NOTES and len(found) - len(guessed) < 0.93 * len(system):
            read, signs = _look(eyes, system, windows, text_lines, markers)
            better = _align(system, windows, read)
            if len(better) > len(found) - len(guessed):
                found, guessed = better, _fill(system, windows, better, signs or unreadable)
        if not _convincing(system, found, len(pages)):
            if system[0].kind == "footnote":
                for p in pages:  # it was not a note after all, so it goes back to the text
                    p.holes = _joined([h for h in p.holes if any(a[0] <= p.num <= b[0] for a, b, _ in blocks)] + starred.get(p.num, []))
            continue
        running = running or flow(pages)
        for n, note in enumerate(system):
            parts = [((p, a), (p, b)) for p, a, b in note.parts]
            source = SourceNote(str(note.number), "", clean_note(flow_of(pages, parts).text), parts, note.kind)
            if marker := found.get(n):
                source.marker = ((marker.page, marker.start), (marker.page, marker.end))
                source.guessed = n in guessed or marker.score < 1
                offset = running.index(source.marker[0])
                a, b = sentence_before(running.text, offset)
                if b > a:
                    source.passage = running.interval(a, b)
                    source.context = around(running.text, a, b)
            where = source.marker[0] if source.marker else source.start if note.kind != "endnote" else None
            source.section = (section_at(outline, where, note.label) if where else note.label) or (f"Notas {note.group + 1}" if note.kind == "endnote" else "")
            notes.append(source)
    for system in unnumbered:
        for note in system:
            parts = [((p, a), (p, b)) for p, a, b in note.parts]
            where = (system[0].page - 1, 1 << 30)  # the chapter that ends before them
            notes.append(SourceNote("?", section_at(outline, where), clean_note(flow_of(pages, parts).text), parts, note.kind))
    return notes


def _cut_overlong(pages: Sequence[Page], notes: Sequence[Note]) -> None:
    """The last note of a stretch takes what comes after it, such as an index nothing announces."""
    lengths = [sum(b - a for _, a, b in n.parts) for n in notes]
    for n, note in enumerate(notes):
        near = lengths[max(0, n - 40):n] + lengths[n + 1:n + 40]
        room = max(4000, 2 * max(near, default=0) if max(near, default=0) < 6000 else 0)
        if lengths[n] <= room:
            continue
        kept = []
        for page, a, b in note.parts:
            if room <= 0:
                break
            if b - a > room:
                b = a + (pages[page - 1].text[a:a + room].rfind("\n") if "\n" in pages[page - 1].text[a:a + room] else room)
            kept.append((page, a, max(a + 1, b)))
            room -= b - a
        note.parts = kept


def _convincing(notes: Sequence[Note], found: Dict[int, Marker], pages: int) -> bool:
    """Numbered lines that nothing in the text calls are a list or a table, unless there are a great many of them."""
    if len(notes) < MIN_NOTES:
        return len(notes) >= 2 and len(found) >= 0.7 * len(notes)
    if len(found) >= (0.3 if notes[0].kind != "chapter" or len(notes) >= 15 else 0.6) * len(notes):
        return True
    return len(notes) >= 10 and (notes[0].kind != "footnote" or len({n.page for n in notes}) >= 0.15 * pages)


def _joined(holes: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    joined: List[Tuple[int, int]] = []
    for a, b in sorted(holes):
        if joined and a <= joined[-1][1] + 1:
            joined[-1] = (joined[-1][0], max(b, joined[-1][1]))
        else:
            joined.append((a, b))
    return joined
