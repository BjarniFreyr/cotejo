"""Reads the small raised numbers of a page from its picture.

A scanned book often has a good picture and a bad text: the program that made the text took `38` for `^^`. The
words are right, only the note numbers are lost. Here they are found by their place, above the line and smaller
than its letters, and each digit is compared with the digits of some common fonts. `Reader.learn` then takes the
digits that fell in the count of the notes as the model for the rest of the book.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import product
from typing import Dict, Iterable, List, Sequence, Tuple

import numpy as np

Box = Tuple[float, float, float, float]
LINE = 44  # pixels the height of a line is drawn with
ROWS, COLUMNS = 20, 14  # every digit is brought to this size to be compared
TOO_DARK = 200  # raised things on one page: a picture or a table, not notes


@dataclass
class Glyph:
    shape: np.ndarray  # of length 1 and mean 0, so that a product of two tells how alike they are
    ratio: float  # width by height


@dataclass
class Raised:
    """Something small and raised, of one to three signs, that may be the number of a note."""

    box: Box  # in points, as the words of the page
    glyphs: List[Glyph] = field(default_factory=list)


def glyph(ink: np.ndarray) -> Glyph:
    h, w = ink.shape
    rows = ((np.arange(ROWS * 3) + 0.5) * h / (ROWS * 3)).astype(int)
    columns = ((np.arange(COLUMNS * 3) + 0.5) * w / (COLUMNS * 3)).astype(int)
    small = ink[rows][:, columns].reshape(ROWS, 3, COLUMNS, 3).mean((1, 3)).ravel()
    return Glyph(_unit(small - small.mean()), w / h)


def _unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v) or 1.0)


def trimmed(ink: np.ndarray, threshold: float) -> np.ndarray:
    dark = ink > threshold
    rows, columns = np.flatnonzero(dark.any(1)), np.flatnonzero(dark.any(0))
    return ink[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]


def _without_line_above(dark: np.ndarray, depth: int) -> np.ndarray:
    """The strip of a line has the feet of the letters above it: what comes down from its upper edge goes."""
    reach = dark[0].copy()
    for y in range(min(len(dark), depth)):
        reach &= dark[y]
        if not reach.any():
            break
        for _ in range(8):
            reach[1:] |= reach[:-1]
            reach[:-1] |= reach[1:]
            reach &= dark[y]
        dark[y] &= ~reach
        below = reach.copy()
        below[1:] |= reach[:-1]
        below[:-1] |= reach[1:]
        reach = below
    return dark


def _runs(dark: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """What has blank on both sides, a letter or some that touch: left, right, top and bottom of its tallest piece."""
    edges = np.diff(np.r_[0, dark.any(0).astype(np.int8), 0])
    runs = []
    for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)):
        rows = np.flatnonzero(dark[:, a:b].any(1))
        # A thin stroke, as that of a 2, may be broken, but what is farther is of the line above, or a dot.
        pieces = np.split(rows, np.flatnonzero(np.diff(rows) > 4) + 1) if rows[-1] - rows[0] > len(rows) + 3 else [rows]
        height, top = max((int(p[-1] - p[0]) + 1, int(p[0])) for p in pieces)
        columns = np.flatnonzero(dark[top:top + height, a:b].any(0))
        if height > 2 or b - a > 2:  # not a speck
            runs.append((int(a + columns[0]), int(a + columns[-1]) + 1, top, top + height))
    return runs


def find_raised(ink: np.ndarray, zoom: float, lines: Sequence[Box]) -> List[Raised]:
    """`ink` is the picture, from 0 for white to 1, `zoom` its pixels per point, and `lines` the lines of text on it."""
    paper = float(np.median(ink[::4, ::4]))  # which in a photograph may be grey
    ink = np.maximum(ink - paper, 0)
    threshold = 0.4 * float(np.percentile(ink[::2, ::2], 99))
    if threshold < 0.05:
        return []
    strips = []
    for x0, y0, x1, y1 in lines:
        height = y1 - y0
        top, left = int(max(0, (y0 - 0.35 * height) * zoom)), int(max(0, x0 * zoom - 2))
        strip = ink[top:int((y1 + 0.05 * height) * zoom), left:int((x1 + 1.6 * height) * zoom)]
        if strip.shape[0] < 12 or strip.shape[1] < 12:
            continue
        runs = _runs(_without_line_above(strip > threshold, int(0.6 * height * zoom)))
        wide = np.array([r for r in runs if r[1] - r[0] >= 3])
        if len(wide) >= 8:
            base = float(np.median(wide[:, 3]))
            strips.append((top, left, strip, runs, wide, base, base - float(np.median(wide[:, 2]))))
    usual = float(np.median([s[-1] for s in strips])) if strips else 0
    found = []
    for top, left, strip, runs, wide, base, x_height in strips:
        x_height = min(max(x_height, 0.85 * usual), 1.15 * usual)  # a short line may be all capitals
        if x_height < 5:
            continue

        def is_raised(run: Tuple[int, int, int, int]) -> bool:
            a, b, upper, lower = run
            w, h = b - a, lower - upper
            if not (0.55 * x_height < h < 1.25 * x_height and 0.18 * h < w < 1.15 * h and lower < base):
                return False
            near = wide[(abs(wide[:, 0] - a) < 14 * x_height) & (wide[:, 0] != a)][:, 3]  # a scanned line is seldom level
            local = np.median(near) if len(near) > 3 else base
            return lower < local - 0.28 * x_height and upper < local - x_height

        k = 0
        while k < len(runs):
            if not is_raised(runs[k]):
                k += 1
                continue
            end = k + 1
            while end < len(runs) and runs[end][0] - runs[end - 1][1] < 0.45 * x_height and abs(runs[end][3] - runs[k][3]) < 0.2 * x_height and is_raised(runs[end]):
                end += 1
            group = runs[k:end]
            if len(group) <= 3:
                box = (group[0][0] + left) / zoom, (min(g[2] for g in group) + top) / zoom, (group[-1][1] + left) / zoom, (max(g[3] for g in group) + top) / zoom
                found.append(Raised(box, [glyph(np.minimum(strip[u:v, a:b] / threshold, 2)) for a, b, u, v in group]))
            k = end
    return found if len(found) <= TOO_DARK else []


class Reader:
    """Tells which number a raised thing is. Several readings may be possible: the count of the notes decides."""

    def __init__(self, models: Sequence[Tuple[int, Glyph]]):
        self.models = list(models)
        self._set([], 0.0)

    def _set(self, own: List[Tuple[int, Glyph]], less: float) -> None:
        """`own` are the digits of this book, against which those of the fonts are worth a little less."""
        everything = self.models + own
        self._shapes = np.array([g.shape for _, g in everything])
        self._ratios = np.log([g.ratio for _, g in everything])
        self._less = np.array([less] * len(self.models) + [0.0] * len(own))
        self._of = [np.array([n for n, (d, _) in enumerate(everything) if d == digit]) for digit in range(10)]

    def _digit(self, seen: Glyph) -> List[Tuple[float, int]]:
        alike = self._shapes @ seen.shape - 0.35 * np.abs(self._ratios - np.log(seen.ratio)) - self._less
        return sorted(((float(alike[of].max()), digit) for digit, of in enumerate(self._of)), reverse=True)

    def read(self, seen: Raised) -> List[Tuple[int, float]]:
        """The numbers it may be, with how alike they are, from 0 to 1."""
        choices = []
        for g in seen.glyphs:
            best = self._digit(g)
            choices.append([(s, d) for s, d in best[:3] if s >= 0.35 and s > best[0][0] - 0.2])
        numbers = []
        for picked in product(*choices):
            if picked and picked[0][1]:
                numbers.append((int("".join(str(d) for _, d in picked)), min(s for s, _ in picked)))
        return sorted(numbers, key=lambda n: -n[1])[:6]

    def learn(self, known: Iterable[Tuple[Raised, int]]) -> None:
        samples: Dict[int, List[Glyph]] = defaultdict(list)
        for seen, number in known:
            if len(str(number)) == len(seen.glyphs):
                for digit, g in zip(str(number), seen.glyphs):
                    samples[int(digit)].append(g)
        self._set([
            (d, Glyph(_unit(np.mean([g.shape for g in gs], axis=0)), float(np.median([g.ratio for g in gs]))))
            for d, gs in samples.items() if len(gs) >= 4
        ], 0.1)
