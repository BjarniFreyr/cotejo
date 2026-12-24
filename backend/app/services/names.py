"""People's names: when two spellings are one author."""

import re
import unicodedata
from typing import List


def strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))


def name_tokens(name: str) -> List[str]:
    """Lower-case words of a name, given names first, without accents or particles such as `da`."""
    if "," in name:
        last, first = name.split(",", 1)
        name = f"{first} {last}"
    particles = {"de", "da", "do", "das", "dos", "del", "di", "van", "von"}
    words = re.findall(r"[^\W\d_]+", strip_accents(name))
    return [w.lower() for w in words if w != "e" and w.lower() not in particles]


def same_person(a: str, b: str) -> bool:
    """
    Whether two spellings are surely one author: `Zipf, Karen` and `Karen L. Zipf`, `E. P. Thompson`
    and `Edward Palmer Thompson`. A whole extra name (`José Santos`, `José Carlos dos Santos`) or a
    single initial (`J. Silva`) is not enough, because in Portuguese those are often other people.
    """
    x, y = sorted((name_tokens(a), name_tokens(b)), key=len)
    if not x or x[-1] != y[-1]:
        return False
    short, long = x[:-1], y[:-1]
    if short == long:
        return True
    if not short or not all(s == g or (1 in (len(s), len(g)) and s[0] == g[0]) for s, g in zip(short, long)):
        return False
    if len(short) == len(long):
        return len(short) > 1
    return short[0] == long[0] and len(short[0]) > 1 and all(len(g) == 1 for g in long[len(short):])


def compatible(a: str, b: str) -> bool:
    """Whether two spellings may be one author, which is enough inside a single book: `J. Silva` and `José da Silva`."""
    x, y = sorted((name_tokens(a), name_tokens(b)), key=len)
    if not x or x[-1] != y[-1]:
        return False
    given, others = x[:-1], y[:-1]
    at = 0
    for g in given:  # each name of the shorter one is in the longer, in the same order
        at = next((i + 1 for i in range(at, len(others)) if others[i] == g or 1 in (len(g), len(others[i])) and others[i][0] == g[0]), 0)
        if not at:
            return False
    return not given or not others or given[0][0] == others[0][0]
