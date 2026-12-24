"""A second reading of the notes, by a language model, made without knowing what the citation engine read.

A model that is shown the engine's answer repeats it, right or wrong, so it only gets the note, and
`ai_review` compares the two. What it answers is not trusted either: a name or a title that is not in the
note is thrown away here, as models complete references from memory. Where the text of a scan is damaged,
a model that sees gets the picture of the note.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any, Dict, List, Sequence

from app.services.citations.references import fold
from app.services.citations.resolve import title_words
from app.services.names import name_tokens

VERSION = 1  # part of the key of each answer kept: raise it when the request changes, and the notes are read again
MAX_NOTE = 5000  # characters
KINDS = {
    "publication": "work", "letter": "letter", "newspaper": "newspaper", "archival document": "archive", "law": "law",
    "government report": "report", "court case": "court case", "parliamentary debate": "parliament",
}
SCHEMA = {
    "type": "object",
    "properties": {"sources": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "begins": {"type": "string"}, "kind": {"type": "string", "enum": list(KINDS)}, "form": {"type": "string", "enum": ["full", "short", "ibid"]},
            "author": {"type": "string"}, "title": {"type": "string"}, "year": {"type": "integer"},
        },
        "required": ["begins", "kind", "form", "author", "title", "year"],
    }}},
    "required": ["sources"],
}
SYSTEM = """You read one note of a history book and list every source it cites, from the first to the last, in the order of the note. The books are in Portuguese, English, Spanish, French or Italian.

For each source:
- begins: the first words of its reference, copied from the note (3 to 8 words)
- kind: "publication" for a book, article, chapter or thesis; "letter" for a letter or dispatch from someone to someone; "newspaper" for an issue of a newspaper; "archival document" for a manuscript, register or file of an archive; "law", "government report", "court case", "parliamentary debate"
- form: "full" when the note gives the author and the whole title; "short" when it gives only a surname, a shortened title or op. cit.; "ibid" when it says only ibid., idem or the like
- author: who wrote it, given name first and surname last. For a chapter, the author of the chapter, not the editor of the book. "" when the note names nobody
- title: the title of the book, article, chapter or thesis, with its subtitle. "" when the note gives no title. For a source that is not a publication, a short description
- year: the year it was published or written, 0 when the note does not say. A page is not a year

Rules:
- Use only what is written in the note. Never complete anything from memory.
- One source for each work. A note may cite many, separated by ; or by sentences: list them all, the first one too.
- A publisher, a city, a journal, a series or a person who is only mentioned is not a source.
- The text was read by a machine and may have wrong letters: write names and titles with those letters corrected.
- A note that only comments or explains cites nothing: answer with an empty list."""


def _source(begins: str, kind: str, form: str, author: str, title: str, year: int) -> Dict[str, Any]:
    return {"begins": begins, "kind": kind, "form": form, "author": author, "title": title, "year": year}


EXAMPLES = [
    ("Ver VIANNA, Hélio. História do Brasil. 5. ed. São Paulo: Melhoramentos, 1967. p. 88; Costa, op. cit., p. 12; Ofício do presidente da província ao ministro da Guerra, 3 mar. 1866, AN, IG1 208; Jornal do Commercio, 7/2/1865.", [
        _source("VIANNA, Hélio. História do Brasil", "publication", "full", "Hélio Vianna", "História do Brasil", 1967),
        _source("Costa, op. cit.", "publication", "short", "Costa", "", 0),
        _source("Ofício do presidente da província", "letter", "full", "presidente da província", "Ofício ao ministro da Guerra", 1866),
        _source("Jornal do Commercio, 7/2/1865", "newspaper", "full", "Jornal do Commercio", "", 1865),
    ]),
    ("Many officers disagreed, and the clerks knew it well.", []),
    ("Baker, Players at Rest, 41–43; Ruth Ames, “Wages on Tour,” in Work and the Stage, ed. Paul Dunn (London: Verso, 1988), 210; logbook of the Perseverance, RG 24, NARA.", [
        _source("Baker, Players at Rest", "publication", "short", "Baker", "Players at Rest", 0),
        _source("Ruth Ames, “Wages on Tour,”", "publication", "full", "Ruth Ames", "Wages on Tour", 1988),
        _source("logbook of the Perseverance, RG 24", "archival document", "full", "", "Logbook of the Perseverance", 0),
    ]),
]


@dataclass
class Source:
    """What the model says that a note cites."""

    begins: str
    kind: str  # as in `citation_events.cited_kind`
    form: str  # full | short | ibid
    author: str
    title: str
    year: int


def is_damaged(text: str) -> bool:
    """Whether the text layer of a scan has too many broken words to be read: `Tire Powlratan brdia11s ofVirginia`."""
    words = re.findall(r"\S+", text)
    broken = sum(bool(re.search(r"[^\W\d_]\d+[^\W\d_]|[^\W\d_]{2}\d|\d[^\W\d_]{3}|[^\W\d_][•■\ufffd^*_~<>|\\][^\W\d_]|[a-zà-ÿ][;:][a-zà-ÿ]|[a-zà-ÿ]{2}[A-Z]{1,2}[a-zà-ÿ]", w)) for w in words)
    return broken >= 2 or broken == 1 and len(words) < 30


def messages(note: str, pictures: Sequence[str] = ()) -> List[Dict[str, Any]]:
    said: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM}]
    for example, sources in EXAMPLES:
        said += [{"role": "user", "content": example}, {"role": "assistant", "content": json.dumps({"sources": sources}, ensure_ascii=False)}]
    if pictures:
        return [*said, {"role": "user", "content": f"The note is in the picture: read it there. A machine read it like this, with many wrong letters:\n{note[:MAX_NOTE]}", "images": list(pictures)}]
    return [*said, {"role": "user", "content": note[:MAX_NOTE]}]


def fuller(from_text: str, from_picture: str, note: str) -> str:
    """The better of two answers on a damaged note: the picture shows the right letters, but the model skips more references in it."""
    try:
        seen = json.dumps({**json.loads(from_picture), "seen": True}, ensure_ascii=False)
    except (ValueError, TypeError):
        return from_text
    return seen if len(understood(seen, note)) >= len(understood(from_text, note)) else from_text


def key_of(note: str) -> str:
    return hashlib.sha1(f"{VERSION}|{note}".encode()).hexdigest()


def _is_there(word: str, words: Sequence[str], text: str) -> bool:
    """Whether a word is in the note, or one that a machine may have read in its place."""
    if len(word) < 5:
        return word in words or len(word) > 2 and word in text
    return word in text or any(abs(len(w) - len(word)) <= 3 and SequenceMatcher(None, word, w, autojunk=False).ratio() >= 0.7 for w in words)


def share_in(wanted: Sequence[str], note: str) -> float:
    """How much of some words is in a note, from 0 to 1."""
    if not wanted:
        return 0
    text = fold(note)
    words = re.findall(r"[^\W_]+", text)
    return sum(_is_there(w, words, text) for w in wanted) / len(wanted)


def understood(answer: str, note: str) -> List[Source]:
    """The sources in an answer, without what is not in the note."""
    try:
        said = json.loads(answer)
        given = [s for s in said["sources"] if isinstance(s, dict)]
    except (ValueError, KeyError, TypeError):
        return []
    enough = 0.4 if said.get("seen") else 0.6  # what was read in the picture is there because the text is bad
    found: List[Source] = []
    for s in given:
        author, title = (re.sub(r"\s+", " ", str(s.get(k) or "")).strip(" ,.;:“”\"") for k in ("author", "title"))
        if author and share_in(name_tokens(author)[-1:], note) < 1:
            author = ""
        title = re.sub(r"\s*[,.(]\s*\d{1,2}\W{0,3}[ªaº]?\s*(?:ed|edi[çc][ãa]o|edition)\b\W*$", "", title)
        if title and share_in(title_words(title), note) < enough:
            title = ""
        year = s.get("year") if isinstance(s.get("year"), int) else 0
        if year and not (1400 <= year <= 2100 and str(year) in note):
            year = 0
        source = Source(str(s.get("begins") or "")[:200], KINDS.get(str(s.get("kind")), "work"), str(s.get("form")), author[:200], title[:300], year)
        if (author or title or source.form == "ibid") and source not in found:
            found.append(source)
    return found
