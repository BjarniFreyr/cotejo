"""The user's words and places, counted in the text of the works.

An entry has a name and the ways it is written, in any language. The text counted is what the author wrote: without running
heads, bibliographies and indexes, where a place is that of a publisher, and with the notes apart, as they are full of those too.

How a way of writing is taken (`_pattern`): whole words, with their plural; `*` at the end of a word is for any ending; a space
and a hyphen are the same. A small letter also finds the capital, and a letter without accent also finds the one with it, but not
the other way round: `Pará` does not find `para`.

What is counted is kept in memory, by document and reading of it, and so is the text, up to `KEEP`: the first time all the
works are read takes some seconds.
"""

import json
import re
import sqlite3
from collections import Counter, OrderedDict
from typing import Any, Dict, Iterable, List, Literal, NamedTuple, Optional, Sequence, Set, Tuple

from app.db import insert_row
from app.language import say
from app.services import maps
from app.services.citations.bibliography import _sections
from app.services.citations.notes import lines_of
from app.services.groups import groups
from app.services.pages import Flow, Page, flow, flow_of, load_pages
from app.services.search import _bare as _search_bare

Kind = Literal["term", "place"]
By = Literal["work", "collection", "current"]
Span = Tuple[int, int]
MOST = 500  # passages of one work
AROUND = 160  # characters, on each side of a word in its passage
KEEP = 150_000_000  # characters of text in memory


# --------------------------------------------------------------------------- how a word is written

LETTER = r"[^\W\d_]"
# The end of a word -> its forms, with the plural in Portuguese and in English. Without accents, as the text searched.
ENDINGS = (("man", "man|men"), ("ao", "ao|oes|aos|aes"), ("il", "il|is|eis|ils"), ("al", "al|ais|als"), ("el", "el|eis|els"), ("ol", "ol|ois|ols"), ("m", "m|ns|ms"), ("y", "y|ies|ys"))


class Pattern(NamedTuple):
    found: "re.Pattern[str]"  # with a group for the letters of each word that were written
    strict: Tuple[str, ...]  # what is in the groups, when a capital or an accent has to be there


def _pattern(way: str) -> Pattern:
    parts, written = [], []
    for word in re.split(r"[\s-]+", way.strip().strip("-")):
        open_ended, word = word.endswith("*"), word.rstrip("*")
        plain = _bare(_narrow(word))
        # A name has no plural: `Rio` is not in `Rios`.
        ending = next((e for e in ENDINGS if plain.endswith(e[0]) and len(plain) > len(e[0]) + 1), None) if not open_ended and word[:1].islower() else None
        stem = plain[:-len(ending[0])] if ending else plain
        more = f"{LETTER}*" if open_ended else f"(?:{ending[1]})" if ending else "(?:e?s)?" if word[:1].islower() and len(plain) > 2 else ""
        parts.append(f"({re.escape(stem)}){more}")
        written.append(_narrow(word)[:len(stem)])
    strict = any(c != _bare(c) for word in written for c in word)
    return Pattern(re.compile(r"[\s-]+".join(parts) + f"(?!{LETTER})"), tuple(written) if strict else ())


def _as_written(wanted: str, there: str) -> bool:
    return all((not w.isupper() or t.isupper()) and (_bare(w) == w.lower() or w.lower() == t.lower()) for w, t in zip(wanted, there))


def clean(ways: Iterable[str]) -> List[str]:
    """The ways of writing as they are kept, each once. One that would find nearly anything is refused."""
    found = list(dict.fromkeys(" ".join(w.split()) for w in ways if w.strip()))
    for way in found:
        words = re.split(r"[\s-]+", way.strip("- "))
        if any("*" in w[:-1] for w in words):
            raise ValueError(f"Em “{way}”, o * só vale no fim de uma palavra.")
        if any(w.endswith("*") and len(w) < 4 for w in words):
            raise ValueError(f"Em “{way}”, escreva ao menos três letras antes do *.")
        if len(re.findall(LETTER, way)) < 2 or any(not re.search(r"\w", w) for w in words):
            raise ValueError(f"“{way}” é curto demais para ser procurado.")
    return found


def _spans(patterns: Sequence[Pattern], text: str, bare: str) -> List[Span]:
    """Where any of the ways is. What two of them find in one place counts once, and the longest is taken."""
    found = []
    for pattern, strict in patterns:
        for m in pattern.finditer(bare):
            if m.start() and bare[m.start() - 1].isalpha():  # tested here because a pattern that begins with a letter is much faster
                continue
            if strict and not all(_as_written(w, text[slice(*m.span(n))]) for n, w in enumerate(strict, 1)):
                continue
            found.append(m.span())
    kept: List[Span] = []
    for span in sorted(found, key=lambda s: (s[0], -s[1])):
        if not kept or span[0] >= kept[-1][1]:
            kept.append(span)
    return kept


# --------------------------------------------------------------------------- the text

YEAR_RE = re.compile(r"\b(?:1[5-9]|20)\d\d\b")
NAME_RE = re.compile(r"\W{0,2}[A-ZÀ-Ý][\w'’-]+(?: [A-ZÀ-Ý][\w'’-]+)?, [A-ZÀ-Ý]")  # `Silva, Maria`, as a reference or an index begins
NUMBER_RE = re.compile(r"[,;–-] ?\d{1,4}\b")


def _is_list(page: Page) -> bool:
    """Whether a page is of a bibliography or an index, by its lines. A table or a chronology has the years and numbers, but not the names."""
    lines = [n for n in _outside(page) if n.strip()]
    if len(lines) < 8:
        return False
    named = sum(bool(NAME_RE.match(n)) for n in lines)
    if named >= max(5, 0.15 * len(lines)):
        return True
    return named >= max(2, 0.05 * len(lines)) and any(sum(bool(rx.search(n)) for n in lines) >= 0.35 * len(lines) for rx in (YEAR_RE, NUMBER_RE))


def _outside(page: Page) -> List[str]:
    """The lines of a page without its notes."""
    text, at = [], page.body_start
    for a, b in page.holes:
        text.append(page.text[at:max(at, a)])
        at = max(at, b)
    return "\n".join([*text, page.text[at:max(at, page.body_end)]]).split("\n")


def _leave_out_lists(pages: List[Page], outline: Sequence[Sequence[Any]]) -> None:
    """Marks the bibliographies and the index as holes in the text."""
    quick = [Page(p.num, p.text, p.printed, p.body_start, p.body_end) for p in pages]  # the lines without the box of each word
    lines = [n for q, p in zip(quick, pages) for n in lines_of(q) if not any(a <= n.start < b for a, b in p.holes)]
    by_num = {p.num: p for p in pages}
    for first, last in _sections(pages, outline, lines, guess=False):
        section = lines[first:last]
        # Under “Fontes” there may also be a chapter that speaks of them, and the table of contents has the same titles.
        if section[0].page < 0.8 * len(pages) and sum(bool(YEAR_RE.search(n.text)) for n in section) < 0.12 * len(section):
            continue
        for num in range(section[0].page, section[-1].page + 1):
            here = [n for n in section if n.page == num]
            if here:
                by_num[num].holes.append((here[0].start, here[-1].end))
    if not pages[0].is_flow:
        listed = {p.num for p in pages[int(0.6 * len(pages)):] if _is_list(p)}
        listed = {n for n in listed if {n - 1, n + 1} & listed}  # one alone may be a page that looks like them
        listed |= {n for a in listed for d in (2, 3) if a + d in listed for n in range(a + 1, a + d)}  # and one or two between them are the same list
        for num in listed:
            by_num[num].holes.append((by_num[num].body_start, by_num[num].body_end))
    for page in pages:
        page.holes.sort()


def _flows(pages: List[Page], outline: Sequence[Sequence[Any]]) -> Tuple[Flow, Flow]:
    """What the author wrote, and the notes."""
    notes = flow_of(pages, [((p.num, a), (p.num, b)) for p in pages for a, b in p.holes])
    _leave_out_lists(pages, outline)
    return flow(pages), notes


_ALIKE = [(a, b) for signs, b in (("‘’‛′`´", "'"), ("“”„″", '"'), ("‐‑‒–—―−", "-")) for a in signs]


def _narrow(text: str) -> str:
    """The same characters in the same places, but only those that take one byte: half the memory, and one kind of quote and dash."""
    for sign, one in _ALIKE:
        text = text.replace(sign, one)
    return text.encode("latin-1", "replace").decode("latin-1")


_BARE = _search_bare("".join(map(chr, range(256)))).encode("latin-1")


def _bare(narrow: str) -> str:
    """Lower case and without accents, in the same places. As `search._bare`, but for a whole library at once."""
    return narrow.encode("latin-1").translate(_BARE).decode("latin-1")


class Text(NamedTuple):
    body: str
    body_bare: str
    notes: str
    notes_bare: str

    @property
    def words(self) -> Tuple[int, int]:
        return tuple(t.count(" ") + 1 if t.strip() else 0 for t in (self.body, self.notes))  # type: ignore[return-value]


class Found(NamedTuple):
    count: Tuple[int, int]  # in the text and in the notes
    forms: Tuple[Counter, Counter]


Document = Tuple[int, int]  # its id and reading
_texts: "OrderedDict[Document, Text]" = OrderedDict()
_words: Dict[Document, Tuple[int, int]] = {}
_found: Dict[Tuple[Document, Tuple[str, ...]], Found] = {}


def _light_pages(conn: sqlite3.Connection, document_id: int) -> List[Page]:
    """The pages without the box of each word, which takes most of the time to load. An EPUB is told by its format."""
    return [
        Page(r["page_num"], r["text"], "", r["body_start"], r["body_end"], holes=[(a, b) for a, b in json.loads(r["holes_json"])], layout=b"{" if r["flowing"] else b"")
        for r in conn.execute(
            "SELECT page_num, text, body_start, body_end, holes_json, substr(layout, 1, 1) = X'7B' AS flowing FROM pages WHERE document_id = ? ORDER BY page_num", (document_id,)
        )
    ]


def _text(conn: sqlite3.Connection, doc: sqlite3.Row) -> Text:
    key = (doc["id"], doc["readings"])
    if known := _texts.get(key):
        _texts.move_to_end(key)
        return known
    pages = _light_pages(conn, doc["id"])
    body, notes = (_narrow(f.text) for f in _flows(pages, json.loads(doc["outline_json"] or "[]"))) if pages else ("", "")
    text = Text(body, _bare(body), notes, _bare(notes))
    for old in [k for k in [*_texts] if k[0] == doc["id"]]:
        _texts.pop(old, None)
    _texts[key], _words[key] = text, text.words
    while len(_texts) > 1 and sum(len(t.body) + len(t.notes) for t in [*_texts.values()]) * 2 > KEEP:
        _texts.popitem(last=False)
    return text


def _count(conn: sqlite3.Connection, doc: sqlite3.Row, ways: Sequence[str]) -> Found:
    key = ((doc["id"], doc["readings"]), tuple(ways))
    if key not in _found:
        text, patterns = _text(conn, doc), [_pattern(w) for w in ways]
        parts = [(there, _spans(patterns, there, bare)) for there, bare in ((text.body, text.body_bare), (text.notes, text.notes_bare))]
        if len(_found) > 50_000:
            _found.clear()
        counts = tuple(len(spans) for _, spans in parts)
        forms = tuple(Counter(" ".join(there[a:b].split()) for a, b in spans) for there, spans in parts)
        _found[key] = Found(counts, forms)  # type: ignore[arg-type]
    return _found[key]


def _forms(counted: Iterable[Counter]) -> List[Dict[str, Any]]:
    """The forms that were found, most common first. Those that differ only by capitals are one, written in its commonest way."""
    every: Counter = Counter()
    for c in counted:
        every.update(c)
    together: Dict[str, List[Tuple[str, int]]] = {}
    for form, n in every.most_common():
        together.setdefault(form.lower(), []).append((form, n))
    return sorted(({"form": same[0][0], "count": sum(n for _, n in same)} for same in together.values()), key=lambda f: -f["count"])


# --------------------------------------------------------------------------- the entries


def ways_of(entry: sqlite3.Row) -> List[str]:
    return entry["variants"].split("\n")


def get(conn: sqlite3.Connection, entry_id: int) -> sqlite3.Row:
    entry = conn.execute("SELECT * FROM vocabulary WHERE id = ?", (entry_id,)).fetchone()
    if not entry:
        raise LookupError("Este item não está mais no vocabulário.")
    return entry


def save(conn: sqlite3.Connection, kind: Kind, name: str, variants: Sequence[str], entry_id: int = 0) -> int:
    """Without ways of writing it, it is looked for by its name."""
    name = " ".join(name.split())
    ways = clean(variants) or clean([name])
    if any(r["name"].lower() == name.lower() and r["id"] != entry_id for r in conn.execute("SELECT id, name FROM vocabulary WHERE kind = ?", (kind,))):
        raise ValueError(f"Já existe “{name}” nesta lista.")
    if entry_id:
        get(conn, entry_id)
        conn.execute("UPDATE vocabulary SET kind = ?, name = ?, variants = ? WHERE id = ?", (kind, name, "\n".join(ways), entry_id))
        return entry_id
    return insert_row(conn, "vocabulary", {"kind": kind, "name": name, "variants": "\n".join(ways)})


# What the list may begin with. Each is the user's to change.
STARTERS: Dict[Kind, Dict[str, str]] = {
    "term": {
        "Trabalho": "trabalho, labor, labour",
        "Operário": "operário, operária, factory hand, workman, worker",
        "Greve": "greve, grevista, strike, striker",
        "Escravizados": "escravo, escrava, escravizado, slave, enslaved",
        "Mulheres": "mulher, woman, women",
        "Imigrantes": "imigrante, immigrant",
        "Propriedade": "propriedade, proprietário, property",
        "Cidadania": "cidadania, cidadão, cidadã, citizenship, citizen",
        "Revolta": "revolta, rebelião, motim, revolt, rebellion, riot",
        "Família": "família, family",
        "Imprensa": "imprensa, jornal, press, newspaper",
    },
    "place": {
        "Brasil": "Brasil, Brazil",
        "Portugal": "Portugal",
        "Angola": "Angola, Luanda",
        "Estados Unidos": "Estados Unidos, United States",
        "Inglaterra": "Inglaterra, England",
        "França": "França, France",
        "Argentina": "Argentina, Buenos Aires",
        "Rio de Janeiro": "Rio de Janeiro",
        "São Paulo": "São Paulo",
        "Minas Gerais": "Minas Gerais, Ouro Preto, Belo Horizonte",
        "Bahia": "Bahia, Salvador",
        "Pernambuco": "Pernambuco, Recife",
        "Rio Grande do Sul": "Rio Grande do Sul, Porto Alegre",
        "Lisboa": "Lisboa, Lisbon",
        "Londres": "Londres, London",
        "Paris": "Paris",
    },
}


def start(conn: sqlite3.Connection, kind: Kind) -> None:
    """Puts in the list the suggestions it does not have."""
    there = {r["name"].lower() for r in conn.execute("SELECT name FROM vocabulary WHERE kind = ?", (kind,))}
    for name, variants in STARTERS[kind].items():
        if not there & {name.lower(), say(name).lower()}:
            save(conn, kind, say(name), variants.split(","))


# --------------------------------------------------------------------------- what is asked


def _documents(conn: sqlite3.Connection, only: Optional[Set[int]]) -> List[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM documents WHERE is_main = 1 AND status = 'read' AND (:only IS NULL OR work_id IN (SELECT value FROM json_each(:only))) ORDER BY work_id", {"only": maps._ids(only)}
    ).fetchall()


def table(conn: sqlite3.Connection, kind: Kind, by: By = "work", notes: bool = False, only: Optional[Set[int]] = None, inside: str = "") -> Dict[str, Any]:
    """
    Each entry against the works: `counts` has how many times it is in each, by the id of the work, and the works have how many
    words were counted. The columns are the works or groups of them, inside `inside`; adding up is left to the screen.
    """
    docs = _documents(conn, only)
    entries = conn.execute("SELECT * FROM vocabulary WHERE kind = ? ORDER BY name COLLATE NOCASE", (kind,)).fetchall()

    def of(pair: Tuple[Any, Any]) -> List[Any]:
        return list(pair) if notes else [pair[0]]

    rows = []
    for entry in entries:
        found = {d["work_id"]: _count(conn, d, ways_of(entry)) for d in docs}
        rows.append({
            "id": entry["id"], "name": entry["name"], "variants": ways_of(entry), "counts": {w: n for w, f in found.items() if (n := sum(of(f.count)))},
            "forms": _forms(c for f in found.values() for c in of(f.forms)),
        })
    words = {d["work_id"]: sum(of(_words.get((d["id"], d["readings"])) or _text(conn, d).words)) for d in docs} if entries else {}
    works = [{**w, "words": words[w["id"]]} for w in maps._works(conn, words)]
    columns = [{"key": str(w["id"]), "label": w["title"], "works": [w["id"]], "more": False} for w in works] if by == "work" else groups(conn, by, inside, set(words))
    unread = conn.execute("SELECT COUNT(*) FROM works WHERE :only IS NULL OR id IN (SELECT value FROM json_each(:only))", {"only": maps._ids(only)}).fetchone()[0] - len(docs)
    return {"works": works, "columns": columns, "rows": rows, "unread": unread}


def attempt(conn: sqlite3.Connection, variants: Sequence[str], notes: bool = False) -> Dict[str, Any]:
    """What these ways of writing would find in all the works, before they are saved."""
    ways = clean(variants)
    found = [_count(conn, d, ways) for d in _documents(conn, None)] if ways else []
    forms = _forms(c for f in found for c in f.forms[: 1 + notes])
    return {"total": sum(f["count"] for f in forms), "works": sum(any(f.count[: 1 + notes]) for f in found), "forms": forms[:40], "all_forms": len(forms)}


def passages(conn: sqlite3.Connection, entry_id: int, work_id: int, notes: bool = False) -> Dict[str, Any]:
    """Where an entry is in a work, in the order of the text."""
    patterns = [_pattern(w) for w in ways_of(get(conn, entry_id))]
    doc = next(iter(_documents(conn, {work_id})), None)
    if not doc:
        raise LookupError("O texto desta obra não foi lido.")
    pages = load_pages(conn, doc["id"])
    by_num = {p.num: p for p in pages}
    hits = []
    for whole, noted in zip(_flows(pages, json.loads(doc["outline_json"] or "[]")), (False, True)):
        if noted and not notes:
            break
        text = _narrow(whole.text)
        for a, b in _spans(patterns, text, _bare(text)):
            start, end = whole.interval(a, b)
            hits.append({
                "start": start, "end": end, "page_num": start[0], "printed_page": by_num[start[0]].printed_at(start[1]), "in_note": noted,
                "before": _tail(whole.text[max(0, a - AROUND):a]), "match": whole.text[a:b], "after": _head(whole.text[b:b + AROUND]),
            })
    hits.sort(key=lambda h: h["start"])
    return {"total": len(hits), "hits": hits[:MOST]}


def _tail(text: str) -> str:
    return "…" + text.split(" ", 1)[-1] if len(text) == AROUND else text


def _head(text: str) -> str:
    return text.rsplit(" ", 1)[0] + "…" if len(text) == AROUND else text
