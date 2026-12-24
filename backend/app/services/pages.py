"""A document as pages of text, where every character has a place.

A position is a pair (page number, offset in the text of that page). Whatever the program finds in
a document, or the user marks in it, is an interval between two positions, so finding, highlighting
and correcting all speak of the same thing.

In a PDF, a page is a page. In an EPUB, it is one of the files the book is made of, usually a chapter.
"""

import json
import re
import zlib
from array import array
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Dict, Iterable, Iterator, List, Mapping, NamedTuple, Optional, Sequence, Tuple

Position = Tuple[int, int]

SOFT_HYPHEN = "\xad"  # kept only at the end of a line, where it splits a word
HARD_HYPHEN = "\u2010"  # at the end of a line, a hyphen that belongs to the word


class Word(NamedTuple):
    """A run of characters without spaces, in one size. A note marker is a word of its own."""

    start: int  # in the text of the page
    end: int
    x0: float  # in points, from the top left corner of the page as it is seen
    y0: float
    x1: float
    y1: float
    size: float
    sup: int  # 1 when superscript


def pack_words(words: Sequence[Word]) -> bytes:
    """Kept by column and as differences, which compresses to about 5 bytes per word."""
    columns: List[int] = []
    last = [0, 0, 0]
    rows = []
    for w in words:
        x, y = round(w.x0 * 10), round(w.y0 * 10)
        rows.append((w.start - last[0], w.end - w.start, x - last[1], y - last[2], round(w.x1 * 10) - x, round(w.y1 * 10) - y, round(w.size * 10), w.sup))
        last = [w.start, x, y]
    for column in zip(*rows):
        columns.extend(column)
    return zlib.compress(array("i", columns).tobytes())


def unpack_words(packed: bytes) -> List[Word]:
    values = array("i")
    values.frombytes(zlib.decompress(packed))
    n = len(values) // 8
    start = x = y = 0
    words = []
    for d_start, length, dx, dy, w, h, size, sup in zip(*(values[i * n:(i + 1) * n] for i in range(8))):
        start, x, y = start + d_start, x + dx, y + dy
        words.append(Word(start, start + length, x / 10, y / 10, (x + w) / 10, (y + h) / 10, size / 10, sup))
    return words


@dataclass
class Page:
    num: int  # from 1
    text: str
    printed: str = ""  # the number printed on it
    body_start: int = 0  # the text without the running head and foot
    body_end: int = -1
    width: float = 0
    height: float = 0
    matrix: List[float] = field(default_factory=list)  # from the coordinates of the PDF file, which Zotero uses, to ours
    holes: List[Tuple[int, int]] = field(default_factory=list)  # the notes on it, which the running text goes around
    layout: bytes = b""  # the words of a PDF page (`pack_words`), or the JSON of an EPUB page: see epub.py

    def __post_init__(self) -> None:
        if self.body_end < 0:
            self.body_end = len(self.text)

    @property
    def is_flow(self) -> bool:
        """An EPUB: text that has no fixed place on a page."""
        return self.layout[:1] == b"{"

    @cached_property
    def words(self) -> List[Word]:
        return unpack_words(self.layout) if self.layout and not self.is_flow else []

    @cached_property
    def format(self) -> Dict[str, Any]:
        return json.loads(self.layout) if self.is_flow else {}

    @cached_property
    def markers(self) -> List[Tuple[int, int]]:
        """The note numbers in the text, which are not part of what it says."""
        if self.is_flow:
            return [(m[0], m[1]) for m in self.format["marks"] if m[2] == "note"]
        return [(w.start, w.end) for w in self.words if w.sup and re.fullmatch(r"\d{1,3}", self.text[w.start:w.end])]

    def printed_at(self, offset: int) -> str:
        """The page to cite; in an EPUB that does not tell its pages, chapter and paragraph (`“Title”, § 12`)."""
        if not self.is_flow:
            return self.printed
        breaks = [b for b in self.format["breaks"] if b[0] <= offset]
        if breaks:
            return breaks[-1][1]
        if self.printed:  # the page that began in an earlier file
            return self.printed
        return f"“{self.format['title'][:60] or self.num}”, § {self.text.count(chr(10), 0, offset) + 1}"


def page_ref(row: Mapping[str, Any]) -> str:
    """How to cite the page of a passage. In an EPUB without page numbers, the printed page is a chapter and a paragraph."""
    label = str(row["printed_page"] or row["page_num"])
    return label if "§" in label else f"p. {label}"


def save_pages(conn: Any, document_id: int, pages: Sequence[Page]) -> None:
    conn.execute("DELETE FROM pages WHERE document_id = ?", (document_id,))
    conn.execute("UPDATE documents SET readings = readings + 1 WHERE id = ?", (document_id,))
    conn.executemany(
        """INSERT INTO pages (document_id, page_num, text, printed_page, body_start, body_end, width, height, matrix_json, holes_json, layout)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (document_id, p.num, p.text, p.printed, p.body_start, p.body_end, p.width, p.height, json.dumps(p.matrix), json.dumps(p.holes), p.layout)
            for p in pages
        ],
    )


def load_pages(conn: Any, document_id: int, first: int = 1, last: int = 1 << 30) -> List[Page]:
    return [
        Page(
            r["page_num"], r["text"], r["printed_page"], r["body_start"], r["body_end"], r["width"], r["height"], json.loads(r["matrix_json"]),
            [(a, b) for a, b in json.loads(r["holes_json"])], r["layout"],
        )
        for r in conn.execute("SELECT * FROM pages WHERE document_id = ? AND page_num BETWEEN ? AND ? ORDER BY page_num", (document_id, first, last))
    ]


# --------------------------------------------------------------------------- running text


class Flow:
    """
    The text of several pages as a reader takes it: lines joined, words split at the end of a line made
    whole, running heads left out. It remembers which position each character came from.
    """

    def __init__(self) -> None:
        self.text = ""
        self._starts: List[int] = []  # where each piece begins in `text`
        self._from: List[Position] = []  # and where it was taken from
        self._parts: List[str] = []
        self._length = 0

    def _add(self, piece: str, source: Position) -> None:
        if piece:
            self._starts.append(self._length)
            self._from.append(source)
            self._parts.append(piece)
            self._length += len(piece)

    def _drop_last_character(self) -> None:
        self._parts[-1] = self._parts[-1][:-1]
        self._length -= 1
        if not self._parts[-1]:
            for pieces in (self._parts, self._starts, self._from):
                pieces.pop()

    def position(self, index: int) -> Position:
        """Where a character is in the document."""
        if not self._starts:
            return (0, 0)
        i = max(0, bisect_right(self._starts, index) - 1)
        page, offset = self._from[i]
        return page, offset + max(0, index - self._starts[i])

    def interval(self, start: int, end: int) -> Tuple[Position, Position]:
        """The positions around `text[start:end]`."""
        page, offset = self.position(max(start, end - 1))
        return self.position(start), (page, offset + 1)

    def pieces(self) -> Iterator[Tuple[int, int, int]]:
        """The stretches of the document it is made of, as (page, start, end)."""
        for (page, offset), part in zip(self._from, self._parts):
            if part.strip():
                yield page, offset, offset + len(part)

    def index(self, position: Position) -> int:
        """Where a position of the document is in `text`: the opposite of `position`."""
        if not self._starts:
            return 0
        i = max(0, bisect_right(self._from, position) - 1)
        page, offset = self._from[i]
        length = len(self._parts[i])
        return self._starts[i] + (min(max(0, position[1] - offset), length) if position[0] == page else length if position > (page, offset) else 0)


def flow(pages: Iterable[Page], start: Optional[Position] = None, end: Optional[Position] = None, markers: bool = True, notes: bool = False) -> Flow:
    """
    The text between two positions, or all of it, without the notes unless `notes` or one of the positions is
    inside them; `markers=False` leaves out the numbers that call the notes.
    """
    f = Flow()
    for page in pages:
        lo, hi = page.body_start, page.body_end
        # What was asked for inside a running head is still given.
        if start and page.num == start[0]:
            lo = start[1]
        if end and page.num == end[0]:
            hi = end[1] if end[1] < hi or not start or start[0] == end[0] else hi
        asked = [p[1] for p in (start, end and (end[0], end[1] - 1)) if p and p[0] == page.num]
        skip = [] if notes else [h for h in page.holes if not any(h[0] <= at < h[1] for at in asked)]
        if not markers:
            skip = sorted(skip + [m for m in page.markers if m[1] > lo and m[0] < hi])
        _add_text(f, page, lo, hi, skip)
    return _finished(f)


def flow_of(pages: Sequence[Page], parts: Iterable[Tuple[Position, Position]]) -> Flow:
    """The text of several stretches, one after the other, such as a note that goes on in the next page."""
    f = Flow()
    for start, end in parts:
        for page in pages[start[0] - 1:end[0]]:
            _add_text(f, page, start[1] if page.num == start[0] else page.body_start, end[1] if page.num == end[0] else page.body_end, [])
    return _finished(f)


def _finished(f: Flow) -> Flow:
    f.text = "".join(f._parts).replace(HARD_HYPHEN, "-").replace(SOFT_HYPHEN, "-")
    return f


def _add_text(f: Flow, page: Page, lo: int, hi: int, skip: Sequence[Tuple[int, int]]) -> None:
    """Adds the lines of a page between two offsets, joining them to what is there."""
    for m in re.finditer(r"[^\n]+", page.text[:max(hi, 0)]):
        a, b = max(m.start(), lo), m.end()
        kept = [(x, y) for x, y in _without(a, b, skip) if page.text[x:y].strip()] if a < b else []
        if not kept:
            continue
        begins = page.text[slice(*kept[0])].lstrip()[:1]
        last = f._parts[-1][-1] if f._parts else ""
        if last:
            if last == SOFT_HYPHEN or (last == "-" and begins.islower() and f._parts[-1][-2:-1].islower()):
                f._drop_last_character()
            elif not (last == HARD_HYPHEN or (last in "-–" and begins.isdigit() and f._parts[-1][-2:-1].isdigit())):
                page_before, offset = f._from[-1]
                f._add(" ", (page_before, offset + len(f._parts[-1])))
        for x, y in kept:
            f._add(page.text[x:y], (page.num, x))


def _without(a: int, b: int, holes: Sequence[Tuple[int, int]]) -> List[Tuple[int, int]]:
    kept = []
    for x, y in holes:
        if x < b and y > a:
            kept.append((a, max(a, x)))
            a = max(a, y)
    return kept + [(a, max(a, b))]


def passage_text(pages: Sequence[Page], start: Position, end: Position) -> str:
    """What an interval says, ready to be quoted."""
    return re.sub(r"\s+", " ", flow([p for p in pages if start[0] <= p.num <= end[0]], start, end, markers=False).text).strip()


# --------------------------------------------------------------------------- printed numbers, running heads


HEAD_LINES = 5  # a running head or foot may have so many; the number of the page is in the two outer ones

SIDE_LINES = 3


def _runs_sideways(page: Page, start: int, end: int) -> bool:
    """Whether a line goes up or down the page, as the mark a site leaves on the side of what is downloaded."""
    long = [w for w in page.words if start <= w.start < end and w.end - w.start > 3]
    return bool(long) and sum(w.y1 - w.y0 > 1.5 * (w.x1 - w.x0) for w in long) > 0.6 * len(long)


def _edges(page: Page) -> Tuple[List[Tuple[int, int]], List[Tuple[int, int]]]:
    """The first lines and the last ones, from the edge inwards, as intervals: the same ones in a page of a few lines. What is written on the side of the page is not among them."""
    every = [m.span() for m in re.finditer(r"[^\n]+", page.text)]
    lines = [line for line in every if not _runs_sideways(page, *line)]
    if len(every) - len(lines) > SIDE_LINES or len(lines) < 0.5 * len(every):  # a wide table, or the names in a chart
        lines = every
    return lines[:HEAD_LINES], lines[::-1][:HEAD_LINES] if len(lines) <= 4 else lines[:1:-1][:HEAD_LINES]


def _numbers(line: str) -> List[int]:
    if len(line) > 90:
        return []
    return [int(n) for n in {*re.findall(r"^\W*(\d{1,4})\b", line), *re.findall(r"\b(\d{1,4})\W*$", line)}]


def number_pages(pages: Sequence[Page], labels: Sequence[str] = ()) -> None:
    """
    Finds the number printed on each page, and the running heads and feet around it.

    A number at the edge of a page is its number only if those of the pages near it follow the same count.
    Pages without a number, such as the first of a chapter, get theirs from the count. `labels` are the ones
    written in the PDF file, used where nothing is printed and they do not contradict what is.
    """
    edges = [_edges(p) for p in pages]
    counts: Dict[int, List[int]] = defaultdict(list)  # printed number - index -> pages that agree
    for i, p in enumerate(pages):
        for difference in {n - i for side in (edges[i] if len(edges[i][0]) > 4 else edges[i][:1]) for a, b in side[:2] for n in _numbers(p.text[a:b])}:
            counts[difference].append(i)
    found: Dict[int, int] = {}
    support: Dict[int, int] = {}
    for difference, where in counts.items():
        for i in where:
            near = sum(1 for j in where if 0 < abs(i - j) <= 5)
            if near >= 2 and near > support.get(i, 0):
                found[i], support[i] = difference, near
    known = sorted(found)
    for a, b in zip(known, known[1:]):
        if found[a] == found[b] and b - a <= 12:
            found.update({i: found[a] for i in range(a + 1, b)})
    if known:
        for edge, outside in ((known[0], known[0] - 1), (known[-1], known[-1] + 1)):
            if 0 <= outside < len(pages) and found[edge] + outside >= 1:
                found[outside] = found[edge]
    for i, difference in found.items():
        pages[i].printed = str(i + difference)

    labels = [label if re.fullmatch(r"\d{1,4}|[ivxlcdm]{1,8}", label, re.I) else "" for label in labels]
    if any(label and label != str(i + 1) for i, label in enumerate(labels)):
        agree = sum(1 for i in found if labels[i] == pages[i].printed)
        if agree >= len(found) / 2:
            for i, p in enumerate(pages):
                p.printed = p.printed or labels[i]

    _find_running_heads(pages, edges)


# `20 Ibidem, p. 4` may close many pages, but it is a note. So is `20 Arquivo Nacional` before `23 Arquivo Nacional`.
NOTE_LINE_RE = re.compile(r"^\W*\d{1,3}\W{1,3}.*(?:\bibid|\bidem\b|\bop\.? ?cit|\bpp?\. ?\d)", re.I)


def _is_note(line: str, printed: str, alike: Sequence[str]) -> bool:
    if NOTE_LINE_RE.match(line):
        return True
    number = re.match(r"\W*(\d{1,3})\b\W*[^\W\d_]", line)
    if not number or number[1] == printed:
        return False
    # The number of a chapter is the same on all its pages; that of a note never comes back.
    return all(not (m := re.match(r"\W*(\d{1,3})\b", other)) or m[1] != number[1] for other in alike)


# What a journal prints once, at the foot of the first page of an article.
COLOPHON_RE = re.compile(r"creative ?commons|open[ -]access|acesso aberto|acceso abierto|all rights reserved|todos os direitos reservados|©|\bISSN\b", re.I)


def _colophon(page: Page, end: int) -> int:
    """Where the text ends, if what closes the page, after a gap, is the licence of the article and the like; or else `end`."""
    boxes = []
    for m in re.finditer(r"[^\n]+", page.text[:end]):
        words = [w for w in page.words if m.start() <= w.start < m.end()]
        if words and not _runs_sideways(page, *m.span()):
            boxes.append((m.start(), min(w.y0 for w in words), max(w.y1 for w in words)))
    for n in range(len(boxes) - 1, max(4, len(boxes) - 9), -1):
        start, top, bottom = boxes[n]
        if top - boxes[n - 1][2] > 0.8 * (bottom - top):  # the first gap from the foot up
            return start - 1 if COLOPHON_RE.search(page.text[start:end]) else end
    return end


def _find_running_heads(pages: Sequence[Page], edges: Sequence[Any]) -> None:
    def words(i: int, line: Tuple[int, int]) -> str:
        return re.sub(r"[\W\d_]+", "", pages[i].text[slice(*line)]).lower()

    said = [[{words(i, line): pages[i].text[slice(*line)] for line in side} for side in edges[i]] for i in range(len(pages))]
    often = [Counter(key for sides in said for key in sides[side]) for side in (0, 1)]
    for i, p in enumerate(pages):
        lines = [m.span() for m in re.finditer(r"[^\n]+", p.text)]
        level = {line for side in edges[i] for line in side}
        # What is on the side of the page comes before or after everything else in the text.
        while lines and lines[-1] not in level and _runs_sideways(p, *lines[-1]) and edges[i][0]:
            p.body_end = max(lines.pop()[0] - 1, 0)
        while lines and lines[0] not in level and _runs_sideways(p, *lines[0]) and edges[i][0]:
            p.body_start = min(lines.pop(0)[1] + 1, len(p.text))
        for side in (0, 1):
            # In a page of a few lines, such as the last one of a chapter, the last ones are hardly at its foot, and must be in much of the book.
            for depth, (a, b) in enumerate(edges[i][side], 2 if side and len(edges[i][0]) <= 4 else 0):
                if b <= p.body_start or a >= p.body_end:
                    continue
                line = p.text[a:b].strip()
                key = words(i, (a, b))
                numbered = p.printed and (line == p.printed or depth < 2 and len(line) <= 90 and re.search(rf"^{re.escape(p.printed)}\b|\b{re.escape(p.printed)}$", line))
                near = [j for j in range(max(0, i - 4), min(len(pages), i + 5)) if j != i]
                alike = [said[j][side][key] for j in near if key in said[j][side]]
                # Further in, a line that comes back on a few pages may be of the text: the day in a diary, `Ibid.`, the title of a table.
                outer = depth < 2 and sum(any(words(j, at) == key for at in edges[j][side][:2]) for j in near) >= 2
                # One the book has everywhere needs less, but at the foot it may be a note: `222 Ibidem`.
                outer = outer or depth < 2 and len(alike) >= 1 and often[side][key] >= 0.1 * len(pages) and not (side == 1 and re.match(r"\W*\d", line))
                repeated = key and len(line) <= 200 and (outer or len(alike) >= 2 and often[side][key] >= 0.3 * len(pages))
                if not numbered and not repeated or side == 1 and _is_note(line, p.printed, alike):
                    break
                if side == 0:
                    p.body_start = min(b + 1, len(p.text))
                else:
                    p.body_end = max(a - 1, p.body_start)
        if i < 3 and p.words:
            p.body_end = max(_colophon(p, p.body_end), p.body_start)
