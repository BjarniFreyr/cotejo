"""Everything that touches PyMuPDF: reading the text of a PDF with its positions, and drawing its pages.

PyMuPDF must not be used by two threads at once, so each page is read or drawn under a lock. A file is
opened only while it is needed: on Windows an open file cannot be moved, and these are in the user's Zotero.
"""

import re
import threading
import time
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Sequence, Tuple

import numpy as np
import pymupdf

from app.services import digits
from app.services.pages import HARD_HYPHEN, SOFT_HYPHEN, Page, Word, number_pages, pack_words

pymupdf.TOOLS.mupdf_display_errors(False)  # it reports every oddity of a file on the console
pymupdf.TOOLS.mupdf_display_warnings(False)

_lock = threading.RLock()
TEXT_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP
INVISIBLE = {"\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"}
MAX_WIDTH = 3200  # pixels
LOOK_SECONDS = 240  # for a whole book: some have pictures of 100 megapixels
DIGIT_FONTS = ("times.ttf", "georgia.ttf", "GARA.TTF", "cambria.ttc", "pala.ttf", "CENTURY.TTF", "CENSCBK.TTF", "BASKVILL.TTF", "sylfaen.ttf")


@contextmanager
def _open(file: Path) -> Iterator[Any]:
    doc = None
    with _lock:
        try:
            doc = pymupdf.open(file, filetype="pdf")
            pages = 0 if doc.needs_pass else doc.page_count
        except Exception:
            pass
    if doc is None:  # raised out here, as the exception of PyMuPDF would keep the file open
        raise ValueError("Não consegui ler este PDF: está danificado.")
    try:
        if doc.needs_pass:
            raise ValueError("Não consegui ler este PDF: está protegido por senha.")
        if not pages:
            raise ValueError("Não consegui ler este PDF: está danificado.")
        yield doc
    finally:
        with _lock:
            doc.close()


def read_pdf(file: Path) -> Dict[str, Any]:
    """The pages, the outline (level, title, page number) and nothing else: no citation is looked for here."""
    with _open(file) as doc:
        with _lock:
            count = doc.page_count
            outline = [(level, re.sub(r"\s+", " ", title).strip(), page) for level, title, page in _toc(doc) if page > 0 and title.strip()]
        pages, labels = [], []
        for i in range(count):
            with _lock:
                page = doc[i]
                pages.append(_read_page(page, i + 1))
                labels.append(page.get_label() or "")
    number_pages(pages, labels)
    return {"pages": pages, "outline": outline}


def _toc(doc: Any) -> List[Any]:
    try:
        return doc.get_toc(simple=True)
    except Exception:  # a broken outline is no reason to refuse the book
        return []


def read_one_page(file: Path, num: int) -> Page:
    with _open(file) as doc, _lock:
        if not 1 <= num <= doc.page_count:
            raise ValueError("O PDF não tem essa página.")
        return _read_page(doc[num - 1], num)


def page_sizes(file: Path) -> Dict[str, Any]:
    """Enough to lay out a file that was not read: the size of each page, and the outline."""
    with _open(file) as doc, _lock:
        return {
            "pages": [Page(i + 1, "", printed=page.get_label() or "", width=page.rect.width, height=page.rect.height) for i, page in enumerate(doc)],
            "outline": [(level, title.strip(), page) for level, title, page in _toc(doc) if page > 0],
        }


def draw_page(file: Path, num: int, width: int) -> bytes:
    """A page as a JPEG of that many pixels across: a scanned page as a PNG would be ten times larger."""
    with _open(file) as doc, _lock:
        if not 1 <= num <= doc.page_count:
            raise ValueError("O PDF não tem essa página.")
        page = doc[num - 1]
        zoom = min(width, MAX_WIDTH) / page.rect.width
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("jpg", jpg_quality=88)


def picture_of(file: Path, num: int, box: Sequence[float], width: int = 1200) -> bytes:
    """A piece of a page as a PNG, for a model that reads pictures."""
    with _open(file) as doc, _lock:
        page = doc[num - 1]
        clip = pymupdf.Rect(*box) & page.rect
        zoom = min(width / max(clip.width, 1), 6)
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, alpha=False).tobytes("png")


def _read_page(page: Any, num: int) -> Page:
    rows: List[Dict[str, Any]] = []
    for block in page.get_text("rawdict", flags=TEXT_FLAGS)["blocks"]:
        for line in block.get("lines", ()):
            chars = _close_numbers([
                (c["c"], *c["bbox"], span["size"], span["flags"] & 1, c.get("synthetic"))
                for span in line["spans"]
                for c in span["chars"]
            ])
            if not any(c[0].strip() for c in chars):
                continue
            row = {"chars": chars, "box": line["bbox"], "level": abs(line["dir"][1]) < 0.01 and line["dir"][0] > 0}
            if rows and _continues(rows[-1], row):
                before = rows[-1]
                gap = row["box"][0] - before["box"][2]
                if gap > 0.15 * chars[0][5]:
                    before["chars"].append((" ", *before["chars"][-1][1:]))
                before["chars"] += chars
                a, b = before["box"], row["box"]
                before["box"] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
            else:
                rows.append(row)

    text, words = "", []
    for row in rows:
        line, found = _row_words(row["chars"], len(text) + 1 if text else 0)
        if line:
            text += ("\n" if text else "") + line
            words += found
    if page.rotation:
        turn = page.rotation_matrix
        words = [w._replace(**dict(zip(("x0", "y0", "x1", "y1"), (pymupdf.Rect(w[2:6]) * turn).normalize()))) for w in words]
    matrix = page.transformation_matrix * page.rotation_matrix
    return Page(num, text, width=page.rect.width, height=page.rect.height, matrix=[round(v, 4) for v in matrix], layout=pack_words(words))


def _close_numbers(chars: List[Tuple]) -> List[Tuple]:
    """MuPDF sees a space where a narrow 1 leaves a gap, as in `1 780`; the last field tells that it was not in the file."""
    return [
        c[:7]
        for n, c in enumerate(chars)
        if not (
            c[0] == " " and c[7] and 0 < n < len(chars) - 1 and chars[n - 1][0].isdigit() and (chars[n + 1][0].isdigit() or chars[n + 1][0] in ".,")
            and chars[n + 1][1] - chars[n - 1][3] < 0.22 * c[5]
        )
    ]


def _continues(before: Dict[str, Any], row: Dict[str, Any]) -> bool:
    """MuPDF breaks a line at wide gaps: between a note and its number, or a running head and the page number."""
    if not before["level"] or not row["level"]:
        return False
    (_, y0, x1, y1), (n0, m0, _, m1) = before["box"], row["box"]
    overlap = min(y1, m1) - max(y0, m0)
    return overlap > 0.5 * min(y1 - y0, m1 - m0) and n0 >= x1 - 1


def _ink(page: Any, zoom: float) -> np.ndarray:
    """The page as numbers from 0, white, to 1."""
    picture = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY, alpha=False)
    return 1 - np.frombuffer(picture.samples, np.uint8).reshape(picture.h, picture.stride)[:, :picture.w].astype(np.float32) / 255


class Eyes:
    """Looks at the pictures of the pages for what their text does not have. It is slow: a quarter of a second a page."""

    def __init__(self, file: Path):
        self.file = file
        self._seen: Dict[int, List[digits.Raised]] = {}
        self._spent = 0.0

    def reader(self) -> digits.Reader:
        return digits.Reader(_digit_models())

    def raised(self, lines: Mapping[int, Sequence[digits.Box]]) -> Dict[int, List[digits.Raised]]:
        """What is small and raised on the pages asked for, given the lines of text on each."""
        with _open(self.file) as doc:
            for num, boxes in lines.items():
                heights = sorted(b[3] - b[1] for b in boxes if b[3] > b[1])
                if num in self._seen or not heights or self._spent > LOOK_SECONDS:
                    continue
                started = time.monotonic()
                with _lock:
                    page = doc[num - 1]
                    zoom = min(digits.LINE / heights[len(heights) // 2], MAX_WIDTH / page.rect.width)
                    ink = _ink(page, zoom)
                self._seen[num] = digits.find_raised(ink, zoom, boxes)
                self._spent += time.monotonic() - started
        return {num: self._seen.get(num, []) for num in lines}


@lru_cache(maxsize=1)
def _digit_models() -> Tuple[Tuple[int, digits.Glyph], ...]:
    """The ten digits in the fonts books are most often printed in: those of PyMuPDF, and those this computer has."""
    models = []
    folder = Path("C:/Windows/Fonts")
    with _lock:
        fonts = [pymupdf.Font(name) for name in ("tiro", "tibo", "helv")] + [pymupdf.Font(fontfile=str(folder / f)) for f in DIGIT_FONTS if (folder / f).is_file()]
        for font in fonts:
            with pymupdf.open() as doc:
                page = doc.new_page(width=600, height=100)
                writer = pymupdf.TextWriter(page.rect)
                for d in range(10):
                    writer.append((20 + 55 * d, 70), str(d), font=font, fontsize=50)
                writer.write_text(page)
                ink = _ink(page, 1.4)
            for d in range(10):
                models.append((d, digits.glyph(digits.trimmed(ink[:, int((10 + 55 * d) * 1.4):int((60 + 55 * d) * 1.4)], 0.4))))
    return tuple(models)


def _row_words(chars: List[Tuple], offset: int) -> Tuple[str, List[Word]]:
    """The text of a line, with single spaces, and its words; `offset` is where it begins in the page."""
    while chars and (not chars[-1][0].strip() or chars[-1][0] in INVISIBLE):
        if chars[-1][0] == "\u200b" and len(chars) > 1 and chars[-2][0] == "-":
            chars[-2] = (HARD_HYPHEN, *chars[-2][1:])  # typesetters mark this way a hyphen that is not a word break
        chars.pop()
    text: List[str] = []
    words: List[Word] = []
    current: List[Any] = []
    for n, (c, x0, y0, x1, y1, size, sup) in enumerate(chars):
        if c in INVISIBLE:
            continue
        if c == SOFT_HYPHEN and n < len(chars) - 1:
            if x1 - x0 < 0.1:
                continue
            c = "-"
        if not c.strip():
            if current:
                words.append(Word(*current))
                current = []
            if text and text[-1] != " ":
                text.append(" ")
            continue
        at = offset + len(text)
        if current and (current[7] != sup or abs(current[6] - size) > 0.3):
            words.append(Word(*current))
            current = []
        if current:
            current[1] = at + len(c)
            current[2:6] = min(current[2], x0), min(current[3], y0), max(current[4], x1), max(current[5], y1)
        else:
            current = [at, at + len(c), x0, y0, x1, y1, size, sup]
        text.extend(c)
    if current:
        words.append(Word(*current))
    return "".join(text), words
