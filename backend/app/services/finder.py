"""The search of the library: which works answer to the words, why, and where in them.

What may be written (`parse`): words, all of which must be found; `"words together"`, as they are; `-word`, for what must not
be there; `autor:`, `titulo:`, `ano:1850-1870` and `codigo:`, which look in one place only, with or without a space after them,
or their names in English (`author:`, `title:`, `year:`, `code:`).
Such a field takes the words after it for as long as something in the library has them together: `autor: ana prado` is one
person, and `autor: prado atores` is what the works of Prado say of actors. Accents and capitals do not count, and a word also
finds its plural or singular and, from four letters on, those that begin with it.

A work answers in four ways, from the strongest to the weakest: by its title and authors; by a highlight of the user, or by a
page, that has all the words; and by having them all, but on different pages. What the title and the authors already say does
not have to be on the page too: `silva pagamento` finds the pages about payment in the works of Silva. However much a book
speaks of a name, the works of who has it come before (`_by_name`), and those with the whole word before those with one that
only begins with it.

Each passage is of a kind, and `where` asks for one: a highlight (`marks`), what the user wrote on one (`comments`), the running
text (`text`) and the notes in it (`notes`). Pages read before their notes were known have them in the text.

`wide` takes the other ways of writing a word that the user put in the vocabulary (`vocabulary.py`), in any language.

The words of the pages are in an index in memory, by document and reading of it, made by the first search: it takes some
seconds for a whole library, and then only what is read again. A phrase that goes from one page to the next is not found.
"""

import json
import re
import sqlite3
import threading
from difflib import SequenceMatcher
from functools import lru_cache
from math import exp, log2
from typing import Any, Callable, Dict, Iterable, List, Literal, NamedTuple, Optional, Sequence, Set, Tuple

from app.services import codebook
from app.services.epub import page_of_cfi
from app.services.pages import Flow, Page, Position, flow, flow_of, load_pages
from app.services.search import SMALL_WORDS, _bare, fts_query

Where = Literal["", "title", "marks", "comments", "text", "notes"]
SHOWN = 30  # works that come with passages; the others say only how many there are
IN_ONE = 300  # highlights, and pages, when all the passages of one work are asked for
EXCERPT = 240  # characters

# --------------------------------------------------------------------------- what was asked


class Form(NamedTuple):
    """One way of writing what is looked for: words in a row, the last of which may be only the beginning of one."""

    words: Tuple[str, ...]
    open: bool = False

    @property
    def fts(self) -> str:
        return f'"{" ".join(self.words)}"{"*" if self.open else ""}'

    @property
    def pattern(self) -> str:
        return r"[\W_]+".join(map(re.escape, self.words)) + (r"\w*" if self.open else "")


class Term(NamedTuple):
    forms: Tuple[Form, ...]
    field: str = ""  # author | title | year | code
    out: bool = False
    exact: bool = False
    span: Tuple[int, int] = (0, 0)  # where its word is in what was written

    @property
    def fts(self) -> str:
        return f"({' OR '.join(f.fts for f in self.forms)})"

    @property
    def regex(self) -> "re.Pattern[str]":
        return _regex(self.forms)

    @property
    def whole(self) -> "re.Pattern[str]":
        """The same, without the words that only begin like it."""
        return _regex(tuple(dict.fromkeys(f._replace(open=False) for f in self.forms)))


@lru_cache(maxsize=500)
def _regex(forms: Tuple[Form, ...]) -> "re.Pattern[str]":
    longest = sorted(forms, key=lambda f: -len(" ".join(f.words)))
    return re.compile(rf"(?<![^\W_])(?:{'|'.join(f.pattern for f in longest)})(?![^\W_])")


FIELDS = {
    "autor": "author", "autora": "author", "autores": "author", "titulo": "title", "titulos": "title", "ano": "year", "anos": "year",
    "codigo": "code", "codigos": "code", "cod": "code",
    "author": "author", "authors": "author", "title": "title", "titles": "title", "year": "year", "years": "year", "code": "code", "codes": "code",
}
YEARS_RE = re.compile(r"(\b(?:anos?|years?):\s*\d{1,4})\s*(?:[-–—]|\b(?:a|at[ée]|to)\b)\s*(?=\d)", re.I)  # `ano: 1850 a 1870`, `year: 1850 to 1870`
PIECE_RE = re.compile(r'(?P<out>-)?(?:(?P<field>[^\W\d_]+):)?(?:"(?P<exact>[^"]*)"?|(?P<word>[^\s"]+))')
# The end of a word in the plural and in the singular, in Portuguese and in English, without accents.
ENDINGS = (("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el"), ("ois", "ol"), ("ns", "m"), ("ies", "y"), ("men", "man"), ("es", ""), ("s", ""))
# What may come apart from the word, with or without a hyphen: `micro-história`.
PREFIXES = ("micro", "macro", "auto", "anti", "contra", "inter", "sub", "semi", "socio", "etno", "afro", "anglo", "luso", "neo", "pos", "post", "pre", "ex")


_SMALL = {_bare(w) for w in SMALL_WORDS}


def _words(text: str) -> Tuple[str, ...]:
    return tuple(re.findall(r"[^\W_]+", _bare(text)))


def _alike(word: str) -> Set[str]:
    """The plural of a word, or its singular."""
    if len(word) < 3 or word.isdigit():
        return set()
    found = {word[:-len(many)] + one for many, one in ENDINGS if word.endswith(many) and len(word) > len(many) + 1 and not word.endswith("ss")}
    return found | {word[:-len(one)] + many for many, one in ENDINGS if one and word.endswith(one)} | {word + "s", word + "es"}


def _forms(words: Tuple[str, ...], exact: bool = False, opened: bool = False) -> Tuple[Form, ...]:
    if exact:
        return (Form(words, opened),)
    if len(words) > 1:
        joined = [Form(("".join(words),), True)] if words[0] in PREFIXES else []
        return (Form(words, True), *joined)
    word = words[0]
    apart = [Form((p, word[len(p):]), True) for p in PREFIXES if word.startswith(p) and len(word) >= len(p) + 5]
    return (Form(words, opened or len(word) > 3), *(Form((w,)) for w in sorted(_alike(word))), *apart)


def _years(written: str) -> Tuple[str, ...]:
    """The first and the last of `1850`, `1850-1870`, `1850-` and `-1870`. One still being written, `18`, is all those it begins."""
    m = re.fullmatch(r"(\d{0,4})(?:([-–—])(\d{0,4}))?", written.strip())
    if not m or not (m[1] or m[3]):
        return ()
    last = m[3] if m[2] else m[1]
    return m[1].ljust(4, "0") if m[1] else "0001", last.ljust(4, "9")


def _clean(q: str) -> str:
    return YEARS_RE.sub(r"\1-", re.sub("[“”„«»]", '"', q))


def _is_small(term: Term) -> bool:
    words = term.forms[0].words
    return not term.exact and len(words) == 1 and (words[0] in _SMALL or len(words[0]) == 1)


def _read(field: str, written: str, exact: bool, last: bool) -> Tuple[Form, ...]:
    if field == "year":
        words = _years(written)
    elif field == "code":
        words = (_bare(codebook.clean(written)),)
    else:
        words = _words(written)
    if not any(words):
        return ()
    if field in ("year", "code"):
        return (Form(words),)
    return _forms(words, exact, written.endswith("*") or last and bool(field) and not exact)  # a name still being written


def parse(q: str, reach: Callable[[str, List[Term]], bool] = lambda field, terms: False) -> List[Term]:
    """`reach` says whether something in the library has all these terms in the field, so that a word may be taken by it."""
    q = _clean(q)
    pieces = [*PIECE_RE.finditer(q)]
    terms: List[Term] = []
    field, out, taken = "", False, []  # the field that is open, and the terms it has
    for m in pieces:
        exact = m["exact"] is not None
        group = "exact" if exact else "word"
        written, span, last = m[group], m.span(group), m is pieces[-1]
        if not m["field"] and not exact and written.endswith(":") and (named := FIELDS.get(_bare(written[:-1]))):
            field, out, taken = named, bool(m["out"]), []
            continue
        if m["field"]:
            field, out, taken = FIELDS.get(_bare(m["field"]), ""), bool(m["out"]), []
            if not field:  # a colon like any other
                written = f"{m['field']} {written}"
        elif m["out"]:
            field, out, taken = "", True, []
        elif field and taken:
            if field == "year":
                field, out, taken = "", False, []
            elif field == "code" and not exact:  # a code is one name, which may have many words
                span = (taken[0].span[0], span[1])
                whole = Term(_read(field, q[slice(*span)], False, last), field, out, False, span)
                if reach(field, [whole]):
                    terms[-1], taken = whole, [whole]
                    continue
                field, out, taken = "", False, []
            elif forms := _read(field, written, exact, last):
                term = Term(forms, field, out, exact, span)
                if not exact and (all(map(_is_small, taken)) or reach(field, [*taken, term])):
                    terms.append(term)
                    taken.append(term)
                    continue
                field, out, taken = "", False, []
        if forms := _read(field, written, exact, last):
            terms.append(Term(forms, field, out, exact, span))
            taken.append(terms[-1])
            if not field:
                out = False
    # `história do teatro`: the small words are everywhere, and only count when there is nothing else.
    small = [t for t in terms if t.field in ("", "author", "title") and _is_small(t) and any(o.field == t.field and not _is_small(o) for o in terms)]
    free = [t for t in terms if t not in small]
    return [t for t in free if t.field or not _is_small(t)] or free


# --------------------------------------------------------------------------- the user's other ways of writing


def _ways(conn: sqlite3.Connection) -> List[List[Tuple[str, Form]]]:
    """The entries of the vocabulary, each with its ways of writing."""
    entries = []
    for r in conn.execute("SELECT variants FROM vocabulary"):
        ways = [(way, Form(words, way.rstrip().endswith("*"))) for way in r["variants"].split("\n") if (words := _words(way))]
        if len(ways) > 1:
            entries.append(ways)
    return entries


def _same(asked: Tuple[str, ...], way: Form) -> bool:
    if len(asked) != len(way.words) or asked[:-1] != way.words[:-1]:
        return False
    return asked[-1] == way.words[-1] or asked[-1] in _alike(way.words[-1]) or way.open and asked[-1].startswith(way.words[-1])


def _widen(conn: sqlite3.Connection, q: str, terms: List[Term]) -> Tuple[List[Term], List[str]]:
    """The terms with the other ways of writing them, and which those are."""
    entries = _ways(conn)
    others: Dict[str, None] = {}

    def wider(term: Term, asked: Tuple[str, ...]) -> Optional[Term]:
        more: List[Form] = []
        for ways in entries:
            if any(_same(asked, form) for _, form in ways):
                for way, form in ways:
                    if not _same(asked, form):
                        others[way.rstrip("*")] = None
                        more += [form] if form.open or len(form.words) > 1 else _forms(form.words, exact=True) + tuple(Form((w,)) for w in _alike(form.words[0]))
        return term._replace(forms=tuple(dict.fromkeys([*term.forms, *more]))) if more else None

    free = [t for t in terms if not t.field and not t.out]
    if len(free) > 1 and len(free) == len(terms) and not any(t.exact for t in free):  # `stage hand`, without the quotation marks
        words = _words(q)
        if whole := wider(Term((Form(words, True),), span=(0, len(q))), words):
            return [whole], [*others]
    widened = [(wider(t, t.forms[0].words) or t) if t in free else t for t in terms]
    return widened, [*others]


# --------------------------------------------------------------------------- the words of the pages

SLOT = 1_000_000  # a row of the index is a slot, which is one reading of a document, and a page


def _flows(page: Page) -> Tuple[Flow, Flow]:
    """The running text of a page, and its notes. Their positions are of a page 1."""
    alone = Page(1, page.text, page.printed, page.body_start, page.body_end, holes=page.holes)
    return flow([alone]), flow_of([alone], [((1, a), (1, b)) for a, b in page.holes])


class _Index:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.db = sqlite3.connect(":memory:", check_same_thread=False)
        # Without the text itself, which takes four times the memory. So nothing can be deleted from it: the slot of an old reading is only forgotten.
        self.db.execute("CREATE VIRTUAL TABLE pages USING fts5(body, notes, content='', tokenize='unicode61 remove_diacritics 2')")
        self.db.execute("CREATE VIRTUAL TABLE words USING fts5vocab(pages, row)")
        self.slots: Dict[int, int] = {}  # slot -> document
        self.known: Dict[int, Tuple[int, int, int]] = {}  # document -> its reading, slot and number of pages
        self.last = 0

    def follow(self, conn: sqlite3.Connection) -> None:
        """Brings it up to date with what was read since."""
        there = {r["id"]: r["readings"] for r in conn.execute("SELECT id, readings FROM documents d WHERE EXISTS (SELECT 1 FROM pages WHERE document_id = d.id)")}
        for doc in [d for d, (reading, *_) in self.known.items() if there.get(d) != reading]:
            del self.slots[self.known.pop(doc)[1]]
        for doc in there.keys() - self.known.keys():
            self.last += 1
            pages = [
                (self.last * SLOT + r["page_num"], *(f.text for f in _flows(Page(r["page_num"], r["text"], "", r["body_start"], r["body_end"], holes=[(a, b) for a, b in json.loads(r["holes_json"])]))))
                for r in conn.execute("SELECT page_num, text, body_start, body_end, holes_json FROM pages WHERE document_id = ?", (doc,))
            ]
            self.db.executemany("INSERT INTO pages (rowid, body, notes) VALUES (?, ?, ?)", pages)
            self.slots[self.last] = doc
            self.known[doc] = there[doc], self.last, len(pages)
        self.db.commit()

    def find(self, query: str) -> Dict[int, List[int]]:
        """The pages of each document that answer, the best first."""
        found: Dict[int, List[int]] = {}
        for (row,) in self.db.execute("SELECT rowid FROM pages WHERE pages MATCH ? ORDER BY rank", (query,)):
            if doc := self.slots.get(row // SLOT):
                found.setdefault(doc, []).append(row % SLOT)
        return found

    def common(self, first: str) -> List[Tuple[str, int]]:
        """The words with this letter, and on how many pages. One on a page or two may itself be a mistake of the OCR."""
        return self.db.execute("SELECT term, doc FROM words WHERE term >= ? AND term < ? AND doc > 2", (first, first + "\uffff")).fetchall()


def _nearest(word: str, there: Iterable[Tuple[str, int]]) -> str:
    """Of these words, the one most like one found nowhere."""
    best, score = "", 0.78
    matcher = SequenceMatcher(b=word, autojunk=False)
    for other, n in there:
        if abs(len(other) - len(word)) > 2:
            continue
        matcher.set_seq1(other)
        if matcher.real_quick_ratio() < score or matcher.quick_ratio() < score:
            continue
        here = matcher.ratio() + min(0.04, log2(1 + n) / 250)  # of two as near, the commoner
        if here > score:
            best, score = other, here
    return best


_index = _Index()


def prepare(conn: sqlite3.Connection) -> None:
    """Makes the index, so that who begins to write does not wait for it."""
    with _index.lock:
        _index.follow(conn)


# --------------------------------------------------------------------------- the highlights


class Mark(NamedTuple):
    row: sqlite3.Row
    keys: Tuple[str, ...]  # its codes
    said: str  # everything in it, to look for words
    comment: str  # what the user wrote


@lru_cache(maxsize=60_000)
def _plain(text: str) -> str:
    return _bare(text)


@lru_cache(maxsize=20_000)
def _tags(tags_json: str) -> Tuple[Tuple[str, ...], str]:
    tags = json.loads(tags_json)
    return tuple(codebook.key_of(t) for t in tags if codebook.is_code(t)), " ".join(codebook.path_of(t) if codebook.is_code(t) else t for t in tags)


def _marks(conn: sqlite3.Connection, work_id: Optional[int]) -> Dict[int, List[Mark]]:
    found: Dict[int, List[Mark]] = {}
    for r in conn.execute(
        """SELECT h.*, d.work_id FROM highlights h JOIN documents d ON d.id = h.document_id WHERE :w IS NULL OR d.work_id = :w
           ORDER BY d.is_main DESC, d.id, h.page_num, h.sort_index, h.id""",
        {"w": work_id},
    ):
        keys, tags = _tags(r["tags_json"])
        found.setdefault(r["work_id"], []).append(Mark(r, keys, f"{_plain(r['text'])}\n{_plain(r['comment'])}\n{_plain(tags)}", _plain(r["comment"])))
    return found


def _in_code(keys: Iterable[str], term: Term) -> bool:
    """By the beginning of any part of its path, as a code is being written: `formação` or `ofício/form`."""
    return any(f"/{_plain(k)}".find(f"/{term.forms[0].words[0]}") >= 0 for k in keys)


# --------------------------------------------------------------------------- the search


class Spot(NamedTuple):
    """A page that answers, and with what: its text, its notes, or some words in each."""

    document: int
    page: int
    kind: Literal["text", "notes", "both"]


class Answer(NamedTuple):
    """How a work answers."""

    work: int
    score: float
    named: List[str]  # title | author | other (journal, tags, abstract)
    marks: List[Mark]
    spots: List[Spot]  # the best first
    apart: bool  # the words are there, but on different pages
    rest: Tuple[Term, ...]  # what was looked for in the text
    titled: Tuple[Term, ...]  # what was looked for in the title, and in the names of the authors
    signed: Tuple[Term, ...]

    @property
    def pages(self) -> int:
        return len({(s.document, s.page) for s in self.spots})


class Found(NamedTuple):
    answers: Dict[int, Answer]  # the best first
    also: List[str]  # other ways of writing what was asked
    suggestion: str
    where: Where
    broader: str = ""  # when nothing answers, the same without one word, with which something does


class _Work(NamedTuple):
    row: sqlite3.Row
    title: str
    names: Tuple[str, ...]
    authors: str


def _works(conn: sqlite3.Connection) -> List[_Work]:
    names: Dict[int, List[str]] = {}
    for r in conn.execute("SELECT work_id, author_name FROM work_authors ORDER BY work_id, author_order"):
        names.setdefault(r["work_id"], []).append(_plain(r["author_name"]))
    return [_Work(w, _plain(w["title"]), tuple(names.get(w["id"], ())), " ; ".join(names.get(w["id"], ()))) for w in conn.execute("SELECT id, title, year, bib_key, venue, abstract, tags_json FROM works")]


def find(conn: sqlite3.Connection, q: str, where: Where = "", wide: bool = False, work_id: Optional[int] = None) -> Optional[Found]:
    """None when nothing was asked."""
    q = _clean(q)
    if not parse(q):
        return None
    works = _works(conn)

    def reach(field: str, terms: List[Term]) -> bool:
        if field == "code":
            return any(_in_code((codebook.key_of(t),), terms[0]) for r in conn.execute("SELECT DISTINCT t.value FROM highlights, json_each(tags_json) t") if codebook.is_code(t := r[0]))
        there = (n for w in works for n in w.names) if field == "author" else (w.title for w in works)
        return any(all(t.regex.search(x) for t in terms) for x in there)

    terms = parse(q, reach)
    widened, also = _widen(conn, q, terms)
    if wide:
        terms = widened
    with _index.lock:
        _index.follow(conn)
        found = _find(conn, q, terms, works, where, also, work_id)
        if not found.answers and not found.suggestion and work_id is None and len(terms) > 1:
            for t in reversed([t for t in terms if not t.field]):
                if _find(conn, q, [o for o in terms if o != t], works, where, also, None).answers:
                    piece = next((m for m in PIECE_RE.finditer(q) if m.start() <= t.span[0] and t.span[1] <= m.end()), None)
                    if piece:
                        return found._replace(broader=" ".join((q[:piece.start()] + q[piece.end():]).split()))
        return found


def _signed(work: _Work, terms: Sequence[Term]) -> int:
    """How surely it is by who was asked for: 3, one author has every word; 2, all of them together have; 1, words that begin so; 0, no."""
    if any(all(t.whole.search(n) for t in terms) for n in work.names):
        return 3
    if all(t.whole.search(work.authors) for t in terms):
        return 2
    return int(all(t.regex.search(work.authors) for t in terms))


def _by_name(work: _Work, terms: Sequence[Term], titled: Set[Term]) -> float:
    """How well the title and the authors answer, when they have everything that was asked."""
    year = str(work.row["year"])
    whole = sum(bool(t.whole.search(work.title) or t.whole.search(work.authors) or t.forms[0].words == (year,)) for t in terms) == len(terms)
    score = 200.0 if whole else 100.0
    signed = [t for t in terms if t not in titled and t.whole.search(work.authors)]
    if signed and _signed(work, signed) == 3:
        score += 20
    words = [w for t in terms if t in titled for w in t.forms[0].words]
    if words:  # `a casa do ponto` is first of all the work with this title, then those that have these words in theirs
        plain = [w for w in _words(work.title) if w not in _SMALL]
        main = [w for w in _words(re.split(r"[:.?!]", work.title)[0]) if w not in _SMALL]
        row = any(plain[n:n + len(words)] == words for n in range(len(plain)))
        score += 60 if words in (plain, main) else 30 * row
        score += 20 * min(1, len(words) / max(1, len(plain)))
    return score


def _find(conn: sqlite3.Connection, q: str, terms: List[Term], works: List[_Work], where: Where, also: List[str], work_id: Optional[int]) -> Found:
    fields = [t for t in terms if t.field and t.field != "code"]
    by_author = tuple(t for t in fields if t.field == "author" and not t.out)
    by_title = tuple(t for t in fields if t.field == "title" and not t.out)
    codes = [t for t in terms if t.field == "code"]
    free = [t for t in terms if not t.field and not t.out]
    out = [t for t in terms if not t.field and t.out]
    without = "".join(f" NOT {t.fts}" for t in out)
    in_marks, in_pages = where in ("", "marks", "comments"), where in ("", "text", "notes")
    marks = _marks(conn, work_id) if in_marks else {}
    documents: Dict[int, List[int]] = {}
    for r in conn.execute("SELECT id, work_id FROM documents ORDER BY is_main DESC, id"):
        if r["id"] in _index.known:
            documents.setdefault(r["work_id"], []).append(r["id"])
    # `autor:brito` is De Brito, and not also Britosa; if there is no Brito, it may be the beginning of a name.
    surely = max((_signed(w, by_author) for w in works), default=0) if by_author else 0

    asked: Dict[str, Dict[int, List[int]]] = {}

    def pages_with(query: str, column: str = "") -> Dict[int, List[int]]:
        query = f"{{{column}}} : ({query})" if column else query
        if query not in asked:
            asked[query] = _index.find(query)
        return asked[query]

    def spots_with(query: str, docs: List[int]) -> List[Spot]:
        kinds: Dict[str, Dict[int, List[int]]] = {"text": pages_with(query, "body") if where != "notes" else {}, "notes": pages_with(query, "notes") if where != "text" else {}}
        found = [Spot(d, n, kind) for d in docs for kind, there in kinds.items() for n in there.get(d, ())]  # type: ignore[arg-type]
        if not where and len(rest) > 1:
            known = {(s.document, s.page) for s in found}
            found += [Spot(d, n, "both") for d in docs for n in pages_with(query).get(d, ()) if (d, n) not in known]
        return found

    only = {"text": "body", "notes": "notes"}.get(where, "")
    unread: Optional[Set[int]] = None  # works whose text answers, for those that have it without pages
    answers = []
    used: Set[Term] = set()  # the terms found somewhere
    for work in works:
        w, title, authors = work.row, work.title, work.authors
        if work_id not in (None, w["id"]):
            continue
        said: Dict[str, Callable[[Term], bool]] = {
            "author": lambda t: bool(t.regex.search(authors)),
            "title": lambda t: bool(t.regex.search(title)),
            "year": lambda t: int(t.forms[0].words[0]) <= w["year"] <= int(t.forms[0].words[1]),
        }
        passed = {t for t in fields if said[t.field](t) != t.out}
        used |= passed
        if len(passed) < len(fields) or any(t.regex.search(title) or t.regex.search(authors) for t in out):
            continue
        if by_author and _signed(work, by_author) < min(surely, 3):
            continue
        other = _plain(" \n ".join([w["bib_key"], w["venue"], w["abstract"], *map(str, json.loads(w["tags_json"] or "[]"))]))
        in_title = {t for t in free if t.regex.search(title)}
        in_author = {t for t in free if t.regex.search(authors)}
        in_year = {t for t in free if t.forms[0].words == (str(w["year"]),)}
        in_other = {t for t in free if t.regex.search(other)}
        used |= in_title | in_author | in_year | in_other
        by_name = in_title | in_author | in_year
        # With only fields asked, whatever passed them answers. With a code, it is a highlight that has to.
        named = not codes and by_name | in_other >= set(free)
        rest = tuple(t for t in free if t not in by_name) or (() if codes else tuple(free))

        mine: List[Mark] = []
        if in_marks and (rest or codes or where):
            comments = where == "comments"
            mine = [
                m for m in marks.get(w["id"], [])
                if (m.comment or not comments) and all(_in_code(m.keys, t) != t.out for t in codes)
                and all(t.regex.search(m.comment if comments else m.said) for t in rest) and not any(t.regex.search(m.said) for t in out)
            ]
        here: List[Spot] = []
        apart = False
        if rest and not codes and in_pages:
            docs = documents.get(w["id"], [])
            here = spots_with(" AND ".join(t.fts for t in rest) + without, docs)
            if not here and len(rest) > 1:
                apart = any(all(d in pages_with(t.fts, only) for t in rest) for d in docs)
            if not docs and where != "notes":
                if unread is None:
                    query = fts_query(" ".join(" ".join(t.forms[0].words) for t in free), every=True)
                    unread = {r[0] for r in conn.execute("SELECT work_id FROM works_fts WHERE works_fts MATCH ?", (query,))} if query else set()
                apart = w["id"] in unread
        if where in ("marks", "comments"):
            named = False
        elif where in ("text", "notes"):
            named = named and not free
        if not (named or mine or here or apart):
            continue

        said_there = 0.0
        if mine:
            said_there += 20 + 5 * log2(1 + len(mine))
        if here:  # how much of the book it takes says more than how many pages
            n = len({(s.document, s.page) for s in here})
            said_there += 5 * log2(1 + n) + 40 * n / sum(_index.known[d][2] for d in {s.document for s in here})
        score = 90 * (1 - exp(-said_there / 60)) + 10 * len(by_name) / max(1, len(free))
        about = [*by_author, *by_title, *free]
        if about and by_name >= set(free):
            score += _by_name(work, about, {*by_title, *in_title})
        elif in_author and all(t.whole.search(authors) for t in in_author):
            score += 40  # `silva pagamento`: the works of Silva that speak of it, before those that speak of both
        elif named:
            score += 5
        by = [name for name, there in (("title", in_title), ("author", in_author), ("other", in_other - by_name if named else set())) if there]
        answers.append(Answer(w["id"], score, by, mine, here, apart and not mine, rest, (*by_title, *in_title), (*by_author, *in_author)))

    suggestion = ""
    if not answers and work_id is None:
        in_names = {"author": {x for w in works for x in _words(w.authors)}, "title": {x for w in works for x in _words(w.title)}}
        for t in reversed([t for t in terms if t.field in ("", "author", "title") and not t.out and not t.exact and len(t.forms[0].words) == 1 and len(t.forms[0].words[0]) > 3 and t not in used]):
            word = t.forms[0].words[0]
            if t.span[1] > len(q) or not t.field and pages_with(t.fts):
                continue
            there = [(x, 50) for x in (in_names[t.field] if t.field else in_names["author"] | in_names["title"]) if len(x) > 3]
            if near := _nearest(word, there if t.field else [*there, *_index.common(word[0])]):
                q = q[:t.span[0]] + near + q[t.span[1]:]
                suggestion = q
    answers.sort(key=lambda a: -a.score)
    return Found({a.work: a for a in answers}, also, suggestion, where)


# --------------------------------------------------------------------------- what is shown

Parts = List[Tuple[str, bool]]  # pieces of a text, and whether each is what was looked for


Hit = Tuple[int, int, int]  # start, end and which term


def _hits(text: str, terms: Sequence[Term]) -> List[Hit]:
    bare = _plain(text) if len(text) < 2000 else _bare(text)
    return sorted((m.start(), m.end(), i) for i, t in enumerate(terms) for m in t.regex.finditer(bare))


def _stretches(hits: Sequence[Hit], size: int = EXCERPT) -> List[List[Hit]]:
    """The hits that fit in one passage, together. Only those with as many of the terms as the best one."""
    groups, n = [], 0
    close = [[h for h in hits[i:i + 60] if h[1] <= hits[i][0] + size] or [hits[i]] for i in range(len(hits))]
    most = max((len({i for *_, i in g}) for g in close), default=0)
    while n < len(close):
        if len({i for *_, i in close[n]}) == most:
            groups.append(close[n])
            n += len(close[n])
        else:
            n += 1
    return groups


def _pieces(text: str, hits: Sequence[Hit], start: int, end: int) -> Parts:
    parts: Parts = []
    at = start
    for a, b, _ in hits:
        if a < at:
            continue
        if a > at:
            parts.append((text[at:a], False))
        parts.append((text[a:b], True))
        at = b
    return [*parts, (text[at:end], False)] if at < end else parts


def _excerpt(text: str, hits: Sequence[Hit], size: int = EXCERPT) -> Parts:
    """The stretch around these hits, or the beginning of the text without any."""
    if not hits:
        return [(text[:size] + ("…" if len(text) > size else ""), False)]
    first, last = hits[0][0], max(b for _, b, _ in hits)
    room = max(0, size - (last - first))
    start = max(0, first - room // 2)
    end = min(len(text), max(last, start + size))
    start = text.find(" ", start, first) + 1 or start if start else 0
    end = end if end == len(text) else max(last, text.rfind(" ", last, end))
    return [*([("…", False)] if start else []), *_pieces(text, hits, start, end), *([("…", False)] if end < len(text) else [])]


def _best(groups: List[List[Hit]]) -> List[Hit]:
    return max(groups, key=len, default=[])


def _of_mark(mark: Mark, rest: Sequence[Term], where: Where = "") -> Dict[str, Any]:
    r = mark.row
    in_text, in_comment = (_best(_stretches(_hits(r[k], rest))) for k in ("text", "comment"))
    said = bool(r["comment"]) and (where == "comments" or not r["text"] or len({i for *_, i in in_comment}) > len({i for *_, i in in_text}))
    return {
        "kind": "mark", "id": r["id"], "color": r["color"], "parts": _excerpt(r["comment"], in_comment) if said else _excerpt(r["text"], in_text), "in_comment": said,
        "codes": [codebook.path_of(t) for t in json.loads(r["tags_json"]) if codebook.is_code(t)],
        "page_num": r["page_num"] or page_of_cfi(r["position_json"]), "printed_page": r["page_label"],
    }


def _of_spot(conn: sqlite3.Connection, spot: Spot, rest: Sequence[Term]) -> List[Dict[str, Any]]:
    """The passages of a page, which in an EPUB is a whole chapter."""
    pages = load_pages(conn, spot.document, spot.page, spot.page)
    if not pages:
        return []
    page = pages[0]
    text, notes = _flows(page)
    running = text if spot.kind == "text" else notes if spot.kind == "notes" else flow([Page(1, page.text, page.printed, page.body_start, page.body_end)], notes=True)

    def place(p: Position) -> Position:
        return spot.page, p[1]

    found = []
    for hits in _stretches(_hits(running.text, rest)):
        start, end = map(place, running.interval(hits[0][0], max(b for _, b, _ in hits)))
        found.append({
            "kind": "page", "document_id": spot.document, "parts": _excerpt(running.text, hits), "start": start, "end": end, "page_num": spot.page,
            "printed_page": page.printed_at(start[1]), "in_note": spot.kind == "notes", "_hits": len(hits),
        })
    return found


def _reads_well(hit: Dict[str, Any]) -> bool:
    """Whether a passage says something: not an index, a list of references or a title page, which have many of the words."""
    text = "".join(piece for piece, _ in hit["parts"])
    return sum(c.isdigit() for c in text) <= 0.05 * len(text) and sum(c.isupper() for c in text) <= 0.12 * len(text)


def _shown(hit: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in hit.items() if k != "_hits"}


def _samples(conn: sqlite3.Connection, a: Answer, where: Where) -> List[Dict[str, Any]]:
    """A passage or two, those that say more."""
    coded_first = sorted(a.marks, key=lambda m: not m.keys)
    best = [max(hits, key=lambda h: h["_hits"]) for s in a.spots[:4] if (hits := _of_spot(conn, s, a.rest))]
    best.sort(key=lambda h: not _reads_well(h))
    marks = [_of_mark(m, a.rest, where) for m in coded_first[:1 if best else 2]]
    return [*marks, *map(_shown, best[:2 - len(marks)])]


def _marked(text: str, terms: Sequence[Term]) -> Optional[Parts]:
    """A title or the names of the authors, with what was looked for."""
    hits = _hits(text, terms)
    return _pieces(text, hits, 0, len(text)) if hits else None


def brief(conn: sqlite3.Connection, found: Found, works: Sequence[Dict[str, Any]], samples: bool = True) -> Dict[int, Dict[str, Any]]:
    """Why each of these works is here, with a passage or two of the first ones, if `samples` are wanted."""
    said = {}
    epubs = {r[0] for r in conn.execute("SELECT id FROM documents WHERE lower(path) LIKE '%.epub'")}
    for n, w in enumerate(works):
        a = found.answers[w["id"]]
        said[w["id"]] = {
            "named": a.named, "marks": len(a.marks), "pages": a.pages, "chapters": bool(a.spots) and a.spots[0].document in epubs, "apart": a.apart, "title": _marked(w["title"], a.titled), "authors": _marked(w["authors"], a.signed),
            "hits": _samples(conn, a, found.where) if samples and n < SHOWN else [],
        }
    return said


def within(conn: sqlite3.Connection, work_id: int, q: str, where: Where = "", wide: bool = False) -> Dict[str, Any]:
    """The passages of one work, in the order of the book, and how many highlights and pages were left out."""
    found = find(conn, q, where, wide, work_id)
    a = found.answers.get(work_id) if found else None
    if not a:
        return {"marks": [], "pages": [], "left_out": 0}
    order = {d: n for n, d in enumerate(dict.fromkeys(s.document for s in a.spots))}
    spots = sorted(a.spots, key=lambda s: (order[s.document], s.page, s.kind == "notes"))
    return {
        "marks": [_of_mark(m, a.rest, where) for m in a.marks[:IN_ONE]], "pages": [_shown(h) for s in spots[:IN_ONE] for h in _of_spot(conn, s, a.rest)],
        "left_out": max(0, len(a.marks) - IN_ONE) + max(0, len(spots) - IN_ONE),
    }
