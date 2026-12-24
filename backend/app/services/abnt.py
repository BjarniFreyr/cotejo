"""References and citations as ABNT asks: NBR 6023:2018 for the reference, NBR 10520:2023 for the citation.

A reference comes as runs of text, (text, style), where the style is '' or 'b' or 'i', to be written to a .docx or shown.
The data come from Zotero, which has much more than our `works` (place, edition, translator, pages); a work that is not
there, or a Zotero that cannot be read, gives a reference with what is known.
"""

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from app.services import zotero
from app.services.llm_provider import get_settings
from app.services.names import strip_accents

Run = Tuple[str, str]  # text, style
KIN = {"filho", "neto", "junior", "jr", "sobrinho", "segundo"}
PARTICLES = {"de", "da", "do", "das", "dos", "d", "e"}  # in Portuguese they go after the given names
MONTHS = "jan. fev. mar. abr. maio jun. jul. ago. set. out. nov. dez.".split()
ORGANIZER = {"PT": "org.", "ES": "org.", "FR": "dir.", "DE": "Hrsg."}
ORDINALS = {w: str(n) for n, words in enumerate(("first primeira 1st", "second segunda", "third terceira", "fourth quarta", "fifth quinta", "sixth sexta", "seventh sétima", "eighth oitava", "ninth nona", "tenth décima"), 1) for w in words.split()}


@dataclass
class Person:
    surname: str
    given: str = ""
    role: str = "author"

    @property
    def is_body(self) -> bool:
        """An institution, or someone known by a single name."""
        return not self.given


@dataclass
class Record:
    """What is known of a work, by the names Zotero gives the fields."""

    kind: str  # the type of the item in Zotero
    title: str
    year: int
    language: str = ""
    people: List[Person] = field(default_factory=list)
    fields: Dict[str, str] = field(default_factory=dict)
    letter: str = ""  # of the year, when the same author has two works of it: see `tell_apart`

    def get(self, *names: str) -> str:
        return next((v for n in names if (v := self.fields.get(n, "").strip())), "")

    def of(self, *roles: str) -> List[Person]:
        return [p for p in self.people if p.role in roles]


def person(name: str, role: str = "author") -> Person:
    """From a whole name, `José da Silva Filho`, which is all our own records have."""
    if "," in name:
        surname, given = (s.strip() for s in name.split(",", 1))
        return _placed(surname, given, role)
    words = name.split()
    n = 2 if len(words) > 2 and strip_accents(words[-1]).lower().strip(".") in KIN else 1
    return _placed(" ".join(words[-n:]), " ".join(words[:-n]), role)


def _placed(surname: str, given: str, role: str) -> Person:
    """`do Nascimento, Álvaro Pereira` is `Nascimento, Álvaro Pereira do`."""
    words = surname.split()
    while given and len(words) > 1 and words[0] in PARTICLES:
        given = f"{given} {words.pop(0)}"
    given = re.sub(r"(?<=\s)(?:De|Da|Do|Das|Dos|E)(?=\s|$)", lambda m: m[0].lower(), given)  # some catalogues give every word a capital
    return Person(" ".join(words), given, role)


# --------------------------------------------------------------------------- where the data come from


def records(conn: sqlite3.Connection, work_ids: Iterable[int]) -> Dict[int, Record]:
    try:
        library: Optional[zotero.Library] = zotero.open_library(get_settings(conn))
    except zotero.ZoteroError:
        library = None
    found = {}
    for work_id in set(work_ids):
        w = conn.execute("SELECT * FROM works WHERE id = ?", (work_id,)).fetchone()
        if not w:
            continue
        item = library.by_key.get(w["zotero_key"]) if library and w["zotero_key"] else None
        found[work_id] = from_zotero(library, item) if library and item else _from_work(conn, w)
    return found


def from_zotero(library: zotero.Library, item: zotero.Item) -> Record:
    kind, fields, creators = library.details(item)
    return Record(kind, item.title, item.year, item.language, [_placed(last, first, role) if last else Person(first, "", role) for first, last, role in creators], fields)


def _from_work(conn: sqlite3.Connection, w: sqlite3.Row) -> Record:
    kind, venue = {
        "article": ("journalArticle", "publicationTitle"), "chapter": ("bookSection", "bookTitle"), "thesis": ("thesis", "university"),
    }.get(w["work_type"], ("book", "publisher"))
    people = [person(r["author_name"], r["role"]) for r in conn.execute("SELECT author_name, role FROM work_authors WHERE work_id = ? ORDER BY author_order, id", (w["id"],))]
    return Record(kind, w["title"], w["year"], w["language"], people, {venue: w["venue"], "DOI": w["doi"], "url": w["url"]})


# --------------------------------------------------------------------------- the pieces of a reference


def _names(people: Sequence[Person], mark: str = "") -> List[Run]:
    shown = [p.surname.upper() if p.is_body else f"{p.surname.upper()}, {p.given}" for p in (people[:1] if len(people) > 3 else people)]
    runs: List[Run] = [("; ".join(shown), "")]
    if len(people) > 3:
        runs += [(" ", ""), ("et al.", "i")]
    return runs + ([(f" ({mark})", "")] if mark else [])


def _split_title(title: str) -> Tuple[str, str]:
    main, colon, rest = re.sub(r"\s+:\s", ": ", title).partition(": ")
    return (main, f": {rest}") if colon else (title, "")


def _stop(runs: List[Run]) -> List[Run]:
    """One full stop at the end, whatever was there."""
    runs = _joined(runs)
    last, style = runs[-1]
    return runs if re.search(r"[.?!…]$", last) else [*runs[:-1], (last, style), (".", "")] if style else [*runs[:-1], (f"{last}.", "")]


def _first_word_up(title: str) -> str:
    """Without an author, the reference goes by its title, whose first word is in capitals, with the article before it."""
    m = re.match(r"(?:(?:[OA]s?|Uma?|The|An?|El|L[aeo]s?|Une?|Der|Die|Das)\s+)?\S+", title)
    return title[:m.end()].upper() + title[m.end():] if m else title


def _edition(text: str, language: str) -> str:
    """`Second edition`, `2nd ed` and `2`, all in the language of the work. The first is not said."""
    words = text.lower()
    number = (re.findall(r"\d+", words) or [next((n for w, n in ORDINALS.items() if re.search(rf"\b{w}\b", words)), "")])[0]
    if not number or int(number) < 2 or int(number) > 200:
        return ""
    if language == "EN":
        ending = "th" if number[-2:] in ("11", "12", "13") else {"1": "st", "2": "nd", "3": "rd"}.get(number[-1], "th")
        said = f"{number}{ending} ed."
    else:
        said = {"FR": f"{number}e éd.", "DE": f"{number}. Aufl."}.get(language, f"{number}. ed.")
    return said + (" rev." if re.search(r"\brev", words) else "")


def _imprint(r: Record) -> List[Run]:
    # `London ; New York` and `São Paulo, SP`: the first place, without the state.
    place = re.split(r"\s*[;/&]\s*|,\s", r.get("place"), maxsplit=1)[0].strip(" []")
    publisher = r.get("publisher")
    runs: List[Run] = [(place, "")] if place else [("[", ""), ("S. l.", "i"), ("]", "")]
    runs += [(f": {publisher}", "")] if publisher else [(": [", ""), ("s. n.", "i"), ("]", "")]
    return [*runs, (", ", ""), *_year(r), (".", "")]


def _year(r: Record) -> List[Run]:
    return [(f"{r.year}{r.letter}", "")] if r.year else [("[", ""), ("s. d.", "i"), ("]", "")]


def _online(r: Record, needed: bool) -> List[Run]:
    """Where it is on the internet: of a book, only when it has no publisher, as the address is that of a catalogue."""
    runs: List[Run] = []
    doi, url = r.get("DOI"), r.get("url")
    if doi and needed:
        runs.append((f" DOI: {re.sub(r'^https?://(?:dx.)?doi.org/', '', doi)}.", ""))
    if url and needed and "doi.org" not in url:
        runs.append((f" Disponível em: {url}.", ""))
        if m := re.match(r"(\d{4})-(\d\d)-(\d\d)", r.get("accessDate")):
            runs.append((f" Acesso em: {int(m[3])} {MONTHS[int(m[2]) - 1]} {m[1]}.", ""))
    return runs


def _pages(text: str) -> str:
    return re.sub(r"\s*[-–—]+\s*", "-", text.strip())


def _thesis(r: Record) -> List[Run]:
    said = r.get("thesisType")
    kind = said
    if "(" not in said:
        plain = strip_accents(said).lower()
        kind = (
            "Dissertação (Mestrado)" if re.search(r"dissertacao|mestrado|master", plain) else
            "Trabalho de Conclusão de Curso (Graduação)" if re.search(r"conclusao|tcc|monografia", plain) else
            "Tese (Doutorado)" if re.search(r"tese|doutorado|ph\.? ?d|doctor|dissertation|^$", plain) else said
        )
    leaves = r.get("numPages")
    where = ", ".join(x for x in (r.get("university", "publisher"), re.split(r",\s", r.get("place"))[0]) if x)
    return [(" ", ""), *_year(r), (".", ""), (f" {leaves} f." if leaves.isdigit() and int(leaves) > 10 else "", ""), (f" {kind}{f' – {where}' if where else ''}, ", ""), *_year(r), (".", "")]


def reference(r: Record) -> List[Run]:
    """The whole reference, as it goes in the list at the end."""
    mark = ORGANIZER.get(r.language, "ed.")
    authors, editors = r.of("author", "cartographer", "presenter", "director", "contributor"), r.of("editor")
    runs: List[Run] = []
    if authors:
        runs = _stop(_names(authors))
    elif editors and r.kind != "bookSection":
        runs = _stop(_names(editors, mark))
    headed = bool(runs)
    title = r.title.strip().rstrip(".")

    def named(text: str, bold: bool = True) -> List[Run]:
        main, rest = _split_title(text)
        return [(main, "b" if bold else ""), (rest, "")]

    def entry(bold: bool) -> List[Run]:
        if headed:
            return [(" ", ""), *named(title, bold)]
        main, rest = _split_title(title)
        return [(_first_word_up(main), ""), (rest, "")]

    if r.kind in ("journalArticle", "magazineArticle", "newspaperArticle"):
        runs += _stop(entry(False))
        parts = [
            re.split(r",\s", r.get("place"))[0], f"v. {r.get('volume')}" if r.get("volume") else "", f"n. {r.get('issue')}" if r.get("issue") else "",
            f"p. {_pages(r.get('pages'))}" if r.get("pages") else "",
        ]
        runs += [(" ", ""), (r.get("publicationTitle") or "[Periódico não informado]", "b"), ("".join(f", {p}" for p in parts if p) + ", ", ""), *_year(r), (".", "")]
        runs += _online(r, True)
    elif r.kind == "bookSection":
        runs += _stop(entry(False))
        runs += [(" ", ""), ("In", "i"), (": ", "")]
        owners = r.of("bookAuthor")
        if owners or editors:
            runs += [*_stop(_names(owners or editors, "" if owners else mark)), (" ", "")]
        runs += _stop(named(r.get("bookTitle") or "[Livro não informado]"))
        if edition := _edition(r.get("edition"), r.language):
            runs.append((f" {edition}", ""))
        runs += [(" ", ""), *_imprint(r)]
        if r.get("pages"):
            runs.append((f" p. {_pages(r.get('pages'))}.", ""))
    elif r.kind == "thesis":
        runs += _stop(entry(True))
        runs += _thesis(r)
        runs += _online(r, True)
    else:
        runs += _stop(entry(True))
        if translators := r.of("translator"):
            runs.append((f" Tradução: {', '.join(f'{p.given} {p.surname}'.strip() for p in translators)}.", ""))
        if edition := _edition(r.get("edition"), r.language):
            runs.append((f" {edition}", ""))
        runs += [(" ", ""), *_imprint(r)]
        if r.get("volume"):
            runs.append((f" v. {r.get('volume')}.", ""))
        runs += _online(r, not r.get("publisher"))
    return _joined(runs)


def _joined(runs: Iterable[Run]) -> List[Run]:
    out: List[Run] = []
    for text, style in runs:
        if text and out and out[-1][1] == style:
            out[-1] = (out[-1][0] + text, style)
        elif text:
            out.append((text, style))
    return out


def plain(runs: Iterable[Run]) -> str:
    return "".join(text for text, _ in runs)


def sort_key(runs: Sequence[Run]) -> str:
    return re.sub(r"[^\w\s]", "", strip_accents(plain(runs))).lower()


def _who(r: Record) -> str:
    people = r.of("author", "cartographer", "presenter", "director", "contributor") or r.of("editor")
    if not people:
        return f"{' '.join(_split_title(r.title)[0].split()[:3])} […]"
    return "; ".join(p.surname for p in people) if len(people) <= 3 else f"{people[0].surname} et al."


def tell_apart(records: Iterable[Record]) -> None:
    """Gives a letter to the year of the works that would be cited in the same way: 2019a and 2019b, in the order of the list."""
    alike: Dict[Tuple[str, int], List[Record]] = {}
    for r in records:
        r.letter = ""
        alike.setdefault((_who(r), r.year), []).append(r)
    for (_, year), same in alike.items():
        if year and len(same) > 1:
            for r, letter in zip(sorted(same, key=lambda r: sort_key(reference(r))), "abcdefghijklmnopqrstuvwxyz"):
                r.letter = letter


def citation(r: Record, page: str = "") -> str:
    """The citation in the text: (Silva; Souza, 2010, p. 45). `page` comes as it is to be shown."""
    return f"({', '.join(x for x in (_who(r), f'{r.year}{r.letter}' if r.year else '[s. d.]', page) if x)})"
