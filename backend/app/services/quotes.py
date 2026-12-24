"""Compares a quotation with the work it was taken from: whether the words are those, and on which page they are.

Accents, capitals and punctuation do not count, as the text of a scan seldom keeps them. What the user left out with
[...] is not missed, and what the user put in between brackets is not looked for.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import cached_property
from typing import Dict, List, Optional, Sequence, Tuple

from app.services.names import strip_accents
from app.services.pages import Flow, Page, flow

OMISSION_RE = re.compile(r"[\[(]\s*(?:\.\s?\.\s?\.|…)\s*[\])]|\.\s?\.\s?\.|…")
ADDED_RE = re.compile(r"\[[^\[\]]*\]")
WORD_RE = re.compile(r"[^\W_]+")
FOUND = 0.6  # the part of the words that must be there, in order
SEED = 3  # words in a row that show where to look


def _fold(word: str) -> str:
    return strip_accents(word).lower().replace("ß", "ss")


@dataclass
class Difference:
    yours: str
    original: str
    slight: bool  # a letter or two, which is often the scan that is wrong


@dataclass
class Match:
    share: float  # of the words of the quotation found there
    differences: List[Difference]
    start: Tuple[int, int]  # in the document: page and offset
    end: Tuple[int, int]
    original: str


class Text:
    """The running text of a document as words, to look for many quotations in it."""

    def __init__(self, pages: Sequence[Page]):
        self.pages = {p.num: p for p in pages}
        self._pages = pages

    @cached_property
    def _bodies(self) -> List["_Words"]:
        """Without the notes, which would cut the sentences in two, and then only the notes."""
        noted = [Page(p.num, "\n".join(p.text[a:b] for a, b in p.holes), p.printed, layout=b"") for p in self._pages if p.holes]
        return [_Words(flow(self._pages, markers=False)), *([_Words(flow(noted), in_notes=True)] if noted else [])]

    def find(self, quote: str, page: str = "") -> Optional[Match]:
        """Where the quotation is; of two places as good, the one on the page cited."""
        segments = [w for part in OMISSION_RE.split(quote) if (w := WORD_RE.findall(ADDED_RE.sub(" ", part)))]
        segments = [s for s in segments if len(s) >= SEED] or segments
        if not segments:
            return None
        best: Optional[Match] = None
        for body in self._bodies:
            match = body.find(segments, lambda at: self.printed(at) in pages_of(page))
            if match and (best is None or match.share > best.share):
                best = match
            if best and best.share > 0.9:
                break
        return best

    def printed(self, at: Tuple[int, int]) -> str:
        page = self.pages.get(at[0])
        return page.printed_at(at[1]) if page else ""


def pages_of(said: str) -> List[str]:
    """The pages in `45`, `45-47` or `145-7`."""
    m = re.search(r"(\d+)(?:\s*[-–—]\s*(\d+))?", said)
    if not m:
        return []
    first, last = m[1], m[2] or m[1]
    if len(last) < len(first):
        last = first[:len(first) - len(last)] + last
    return [str(n) for n in range(int(first), min(int(last), int(first) + 60) + 1)]


@dataclass
class _Words:
    flow: Flow
    in_notes: bool = False
    words: List[str] = field(default_factory=list)
    starts: List[int] = field(default_factory=list)
    ends: List[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        folded: Dict[str, str] = {}
        for m in WORD_RE.finditer(self.flow.text):
            word = m[0]
            if word not in folded:
                folded[word] = _fold(word)
            self.words.append(folded[word])
            self.starts.append(m.start())
            self.ends.append(m.end())

    @cached_property
    def seeds(self) -> Dict[Tuple[str, ...], List[int]]:
        found: Dict[Tuple[str, ...], List[int]] = defaultdict(list)
        for i in range(len(self.words) - SEED + 1):
            found[tuple(self.words[i:i + SEED])].append(i)
        return found

    def find(self, segments: Sequence[Sequence[str]], is_cited) -> Optional[Match]:
        """The segments, one after the other. The longest says where, and the others are looked for around it."""
        folded = [[_fold(w) for w in s] for s in segments]
        main = max(range(len(folded)), key=lambda i: len(folded[i]))
        places = self._places(folded[main])
        whole: List[Tuple[Tuple[float, bool], List[Tuple[int, int, int, float]]]] = []
        for at in places[:6]:
            spans = [(main, *self._align(folded[main], at))]
            for step in (1, -1):
                i, edge = main + step, at
                while 0 <= i < len(folded):
                    near = [p for p in self._places(folded[i]) if 0 <= (p - edge) * step <= 1500]
                    spans.append((i, *(self._align(folded[i], min(near, key=lambda p: abs(p - edge))) if near else (0, 0, 0.0))))
                    edge = spans[-1][1] or edge
                    i += step
            total = sum(len(s) for s in folded)
            share = sum(share * len(folded[i]) for i, _, _, share in spans) / total
            first = next(s for s in spans if s[0] == main)
            whole.append(((round(share, 2), is_cited(self.flow.position(self.starts[first[1]]))), sorted(spans)))
        if not whole:
            return None
        (share, _), spans = max(whole, key=lambda w: w[0])
        if share < FOUND:
            return None
        there = [s for s in spans if s[3] > 0]
        differences = [d for i, a, b, found in spans for d in (self._differences(segments[i], folded[i], a, b) if found else [Difference(" ".join(segments[i]), "", False)])]
        start, end = min(s[1] for s in there), max(s[2] for s in there)
        begin, stop = self.flow.interval(self.starts[start], self.ends[end - 1])
        return Match(share, differences, begin, stop, re.sub(r"\s+", " ", self.flow.text[self.starts[start]:self.ends[end - 1]]))

    def _places(self, wanted: Sequence[str]) -> List[int]:
        """Where these words may begin, the best first: the places that most of their seeds agree on."""
        votes: Counter = Counter()
        if len(wanted) < SEED:
            return []
        for i in range(len(wanted) - SEED + 1):
            for at in self.seeds.get(tuple(wanted[i:i + SEED]), ())[:200]:
                votes[(at - i) // 8] += 1
        joined = {k: n + votes.get(k + 1, 0) for k, n in votes.items()}
        return [max(0, k * 8) for k, _ in sorted(joined.items(), key=lambda v: -v[1])]

    def _align(self, wanted: Sequence[str], at: int) -> Tuple[int, int, float]:
        """The stretch of the text that answers to the words, and how many of them it has."""
        low, high = max(0, at - 12), min(len(self.words), at + len(wanted) + len(wanted) // 4 + 28)
        blocks = [b for b in SequenceMatcher(None, wanted, self.words[low:high], autojunk=False).get_matching_blocks() if b.size]
        blocks = [b for b in blocks if b.size > 1 or len(blocks) < 3 or abs((b.b - b.a) - 12) < 25]
        if not blocks:
            return 0, 0, 0.0
        first, last = blocks[0], blocks[-1]
        # The words before the first that agrees, and after the last, are taken as many as the quotation has.
        start = max(low, low + first.b - first.a)
        end = min(high, low + last.b + last.size + len(wanted) - last.a - last.size)
        return start, max(end, start + 1), sum(b.size for b in blocks) / len(wanted)

    def _differences(self, segment: Sequence[str], wanted: Sequence[str], start: int, end: int) -> List[Difference]:
        found = []
        text = self.flow.text
        for tag, a, b, c, d in SequenceMatcher(None, wanted, self.words[start:end], autojunk=False).get_opcodes():
            if tag == "equal" or "".join(wanted[a:b]) == "".join(self.words[start + c:start + d]):  # `in fância`
                continue
            yours, original = " ".join(segment[a:b]), text[self.starts[start + c]:self.ends[start + d - 1]] if d > c else ""
            alike = SequenceMatcher(None, _fold(yours), _fold(original), autojunk=False).ratio() if yours and original else 0
            found.append(Difference(yours, re.sub(r"\s+", " ", original), alike >= 0.75))
        return found
