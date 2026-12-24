"""Citations by the number of an entry of the bibliography: `[12]`, `[3, 7-9]`, as in Vancouver and IEEE."""

import re
from typing import Collection, List, Tuple

NUMBERS_RE = re.compile(r"\[(\d{1,3}(?:\s?[,;–-]\s?\d{1,3})*)\]")


def find(text: str, known: Collection[int]) -> List[Tuple[int, int, int]]:
    """Each number called: where it is in the text, and which entry it is."""
    found = []
    for m in NUMBERS_RE.finditer(text):
        numbers: List[int] = []
        for part in re.split(r"\s?[,;]\s?", m[1]):
            first, *last = [int(n) for n in re.split(r"\s?[–-]\s?", part)]
            numbers += range(first, last[0] + 1) if last and first < last[0] <= first + 30 else [first]
        if all(n in known for n in numbers):
            found += [(m.start(), m.end(), n) for n in numbers]
    return found
