"""The notes of an EPUB that has them at the end, chapter by chapter, with no number and no link to the text.

Such a section is often called “References”, and looks like a bibliography. What tells it apart is that it is divided
by the chapters of the book, that it gives the page of each thing, and that it is not in alphabetical order.

Nothing in the text calls these notes, but they follow its order and say something of what they support: who speaks,
the date of a letter, the title of a speech. `_align` finds the paragraphs that explain the most notes without ever
going back. A place found this way is a guess, and says so (`SourceNote.placed`): `sure` when the paragraph is also
the best of the chapter for that note alone, by who speaks or by the date, `likely` when it takes the order to choose it. Without either, the note
has no passage.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from app.services.citations.bibliography import HEADING_RE
from app.services.citations.notes import NOTES_TITLE_RE, SourceNote, around, clean_note
from app.services.citations.references import VIA_RE, fold
from app.services.pages import Page, Position, flow

MIN_NOTES, MIN_CHAPTERS = 10, 3
SURE, LIKELY = 5.0, 3.0
SKIPPED = 1.0  # what it costs to leave a paragraph with a quotation without a note
SHARED = 1.0  # and to give a paragraph one more note

NUMBER_WORDS = {w: n for n, words in enumerate((
    "one um uno un", "two dois dos deux", "three tres trois", "four quatro cuatro quatre", "five cinco cinq", "six seis",
    "seven sete siete sept", "eight oito ocho huit", "nine nove nueve neuf", "ten dez diez dix",
), 1) for w in words.split()}
CHAPTER_RE = re.compile(r"^(?:(?:chapter|capitulo|cap\.|chapitre|kapitel|capitolo)\s*)?(\d{1,2}|[ivxl]{1,6}|[a-z]+)\b(?!\s*[-–]\s*\d)[\s.:–—-]*")
# The page at the end of a reference: `(New York: Penguin, 1977), 215.` An article in a bibliography has `(1990): 12–45`.
PAGED_RE = re.compile(r"(?:,\s*(?:\d{1,2}:)?|\bpp?\.\s?|\bs\.\s?)\d{1,4}n?(?:[–-]\d{1,4})?(?:, \d{1,4}(?:[–-]\d{1,4})?)*\s*(?:[.;]|$)")
WITHIN_RE = re.compile(r",[”’\"]?\s+(?:in|em|en|dans)\b:?\s")
QUOTE_RE = re.compile(r"[“”«»„]|(?<!\w)\"|\"(?!\w)")
SENTENCE_RE = re.compile(r"[.!?…][”’\"»)]*\s+(?=[“\"«‘(\[]?[A-ZÀ-Ý])")


@dataclass
class _Chapter:
    title: str
    begin: Position
    end: Position
    notes: List[Tuple[Position, Position]] = field(default_factory=list)


@dataclass
class _Paragraph:
    page: int
    start: int
    end: int
    words: Set[str]
    quotes: bool


def _name(title: str) -> Tuple[int, str]:
    """The number of a chapter, or 0, and its title without it."""
    text = fold(title).strip()
    if m := CHAPTER_RE.match(text):
        word = m[1]
        number = int(word) if word.isdigit() else NUMBER_WORDS.get(word, 0) or _roman(word)
        if number:
            return number, re.sub(r"\W+", " ", text[m.end():]).strip()
    return 0, re.sub(r"\W+", " ", text).strip()


def _roman(word: str) -> int:
    if not re.fullmatch(r"x{0,3}(?:ix|iv|v?i{0,3})", word):
        return 0
    values = [{"i": 1, "v": 5, "x": 10}[c] for c in word]
    return sum(-v if v < after else v for v, after in zip(values, [*values[1:], 0]))


def _chapters(outline: Sequence[Sequence[Any]], upto: Position) -> List[_Chapter]:
    found = []
    for i, (level, title, page, offset) in enumerate(outline):
        if (page, offset) < upto:
            end = next(((p, o) for lv, _, p, o in outline[i + 1:] if lv <= level and (p, o) > (page, offset)), upto)
            found.append(_Chapter(title, (page, offset), min(end, upto)))
    return found


def _headings(page: Page) -> List[Tuple[int, int]]:
    return sorted({(a, b) for a, b, kind in page.format["marks"] if kind == "h"})


def _section(pages: Sequence[Page], outline: Sequence[Sequence[Any]], begin: Position) -> List[_Chapter]:
    """The chapters that have notes in the section that begins there, or nothing when it is not divided by them."""
    chapters = _chapters(outline, begin)
    names = [_name(c.title) for c in chapters]
    entries = {(page, title) for _, title, page, offset in outline if offset == 0}
    now, found = -1, []
    for page in pages[begin[0] - 1:]:
        headings = [h for h in _headings(page) if page.num > begin[0] or h[0] > begin[1]]
        if page.num > begin[0] and not headings and any(p == page.num for p, _ in entries):
            break  # another part of the book, whose title is not marked as one
        for m in re.finditer(r"[^\n]+", page.text):
            if (page.num, m.start()) <= begin:
                continue
            if any(a <= m.start() < b for a, b in headings):
                number, title = _name(m[0])
                same = [i for i, (n, t) in enumerate(names) if i > now and (t and t == title or number and n == number and not (t and title))]
                if not same:
                    if found:
                        return found
                    if len(m[0]) > 3 and HEADING_RE.match(m[0]) or NOTES_TITLE_RE.match(m[0]):
                        continue
                    return []
                now = same[0]
                found.append(chapters[now])
            elif found and len(m[0]) > 3:
                found[-1].notes.append(((page.num, m.start()), (page.num, m.end())))
            elif len(m[0]) > 200:
                continue  # a word about the notes, before the first of them
    return found


def _are_notes(texts: Sequence[str]) -> bool:
    """Whether they give pages, as notes do, and are not in alphabetical order, as a bibliography is."""
    if sum(bool(re.match(r"\W*\d{1,3}\W", t)) for t in texts) > 0.5 * len(texts):
        return False  # numbered: something in the text should call them
    cites = sum(bool(PAGED_RE.search(t) or VIA_RE.search(t)) for t in texts)
    firsts = [re.sub(r"\W", "", fold(t))[:4] for t in texts]
    in_order = sum(a <= b for a, b in zip(firsts, firsts[1:]))
    return cites >= 0.5 * len(texts) and in_order < 0.8 * (len(texts) - 1)


def _words(text: str) -> Set[str]:
    text = re.sub(r"['’]s\b", "", fold(text))
    return set(re.findall(r"[^\W\d_]{3,}|\d{1,4}", text))


def _clues(note: str) -> Tuple[Dict[str, float], Set[str]]:
    """
    The words of a note that may be in the text, with their weights, and which of them say what it is about: who speaks
    or writes, a title in quotation marks, a date. The other words of a title may be in any paragraph, and where it was
    read is hardly ever in the text.
    """
    weights: Dict[str, float] = {}
    telling: Set[str] = set()
    for source in re.split(r";\s+", note):
        via, within = VIA_RE.search(source), WITHIN_RE.search(source)
        cut = min((m.start() for m in (via, within) if m), default=len(source))
        what = source[:cut].split(" (")[0]
        who = what if via and via.start() == cut else what.split(",")[0]
        telling |= _words(" ".join([who, *re.findall(r"“[^”]*”?", what), *re.findall(r"\d+", what)]))
        for word in _words(what):
            weights[word] = 1.0
        for word in _words(source[cut:].split(" (")[0]):
            weights.setdefault(word, 0.3)
    return {**weights, **dict.fromkeys(telling, 2.0)}, telling


def _paragraphs(pages: Sequence[Page], chapter: _Chapter) -> List[_Paragraph]:
    found = []
    for page in pages[chapter.begin[0] - 1:chapter.end[0]]:
        titles = _headings(page)
        quoted = [(a, b) for a, b, kind in page.format["marks"] if kind == "quote"]
        for m in re.finditer(r"[^\n]+", page.text):
            if not chapter.begin <= (page.num, m.start()) < chapter.end or len(m[0]) < 40 or any(a <= m.start() < b for a, b in titles):
                continue
            quotes = bool(QUOTE_RE.search(m[0])) or m[0].rstrip().endswith(":") or any(a <= m.start() < b for a, b in quoted)
            found.append(_Paragraph(page.num, m.start(), m.end(), _words(m[0]), quotes))
    return found


def _align(notes: Sequence[str], paragraphs: Sequence[_Paragraph]) -> List[Tuple[int, float, bool]]:
    """For each note, its paragraph, how much of it is there, and whether what the note is about says so by itself."""
    n = len(paragraphs)
    common = Counter(w for p in paragraphs for w in p.words)
    rare = {w: max(0.0, math.log((n + 1) / (times + 0.5))) for w, times in common.items()}
    clues = [_clues(note) for note in notes]
    scores = [[sum(v * rare[w] for w, v in weights.items() if w in p.words) + (1 if p.quotes else -1) for p in paragraphs] for weights, _ in clues]
    skipped = [0.0]  # up to each paragraph
    for p in paragraphs:
        skipped.append(skipped[-1] + (SKIPPED if p.quotes else 0))
    total = [scores[0][j] - skipped[j] for j in range(n)]
    back: List[List[int]] = []
    for row in scores[1:]:
        now, came, best = [], [], -1
        for j in range(n):
            if j and (best < 0 or total[j - 1] + skipped[j] > total[best] + skipped[best + 1]):
                best = j - 1
            stay = total[j] - SHARED
            move = total[best] - (skipped[j] - skipped[best + 1]) if best >= 0 else -math.inf
            now.append(max(stay, move) + row[j])
            came.append(j if stay >= move else best)
        total = now
        back.append(came)
    j = max(range(n), key=lambda k: total[k] - (skipped[n] - skipped[k + 1]))
    path = [j]
    for came in reversed(back):
        j = came[j]
        path.append(j)
    return [
        (j, row[j], row[j] >= max(row) and 2 * sum(rare[w] for w in telling if w in paragraphs[j].words) >= SURE - 1)
        for j, row, (_, telling) in zip(reversed(path), scores, clues)
    ]


def _quoted_part(text: str) -> Tuple[int, int]:
    """From the first sentence of a paragraph with a quotation to the last one, or all of it."""
    cuts = [0, *(m.end() for m in SENTENCE_RE.finditer(text)), len(text)]
    marks = [m.start() for m in QUOTE_RE.finditer(text)]
    if not marks:
        return 0, len(text)
    start = max(c for c in cuts if c <= marks[0])
    return start, start + len(text[start:min(c for c in cuts if c > marks[-1])].rstrip())


def find_unlinked(pages: Sequence[Page], outline: Sequence[Sequence[Any]]) -> List[SourceNote]:
    """The notes, in order. The pages come out with them marked as holes."""
    if not pages or not pages[0].is_flow:
        return []
    chapters: Optional[List[_Chapter]] = None
    for page in pages[len(pages) // 2:]:
        for a, b in _headings(page):
            title = page.text[a:b].strip()
            if not (HEADING_RE.match(title) or NOTES_TITLE_RE.match(title)):
                continue
            found = [c for c in _section(pages, outline, (page.num, a)) if c.notes]
            texts = [pages[s[0] - 1].text[s[1]:e[1]] for c in found for s, e in c.notes]
            if len(found) >= MIN_CHAPTERS and len(texts) >= MIN_NOTES and _are_notes(texts):
                chapters = found
                break
        if chapters:
            break
    if not chapters:
        return []

    for chapter in chapters:
        for (num, a), (_, b) in chapter.notes:
            pages[num - 1].holes.append((a, b))
    for page in pages:
        page.holes.sort()
    body = flow(pages)
    notes: List[SourceNote] = []
    for chapter in chapters:
        texts = [clean_note(pages[s[0] - 1].text[s[1]:e[1]]) for s, e in chapter.notes]
        paragraphs = _paragraphs(pages, chapter)
        places = _align(texts, paragraphs) if paragraphs else [(-1, 0.0, False)] * len(texts)
        for part, text, (j, score, alone) in zip(chapter.notes, texts, places):
            note = SourceNote("?", chapter.title, text, [part], "endnote")
            if score >= LIKELY:
                p = paragraphs[j]
                a, b = _quoted_part(pages[p.page - 1].text[p.start:p.end])
                note.placed = "sure" if score >= SURE and alone else "likely"
                end = p.start + b
                if not QUOTE_RE.search(pages[p.page - 1].text[p.start:p.end]) and pages[p.page - 1].text[:end].endswith(":") and j + 1 < len(paragraphs) and paragraphs[j + 1].page == p.page:
                    end = paragraphs[j + 1].end  # the quotation is the paragraph after it
                note.passage = ((p.page, p.start + a), (p.page, end))
                note.context = around(body.text, body.index(note.passage[0]), body.index(note.passage[1]))
            notes.append(note)
    return notes
