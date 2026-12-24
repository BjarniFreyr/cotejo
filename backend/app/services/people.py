"""Who is named in the text of the dissertation, chapter by chapter, and whether the reader was told who they are.

There is no AI and no list of people: a name is a run of capitalised words, and it is of a person (`_Names`) when it

  - comes after a title or an occupation: `general Osório`, `o historiador Robert Darnton`;
  - is a noble title: `visconde do Rio Branco`;
  - begins with a given name, those being the ones the authors cited in the library have;
  - is of an author the dissertation cites, also by the surname alone;
  - or was written by the user (`added`).

A surname alone is of the last one named who has it. The notes and the citations in parentheses do not count, as they name nobody to
the reader, nor the headings. The user says who is not a person (`hidden`) and who needs no introduction (`known`).
"""

import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, NamedTuple, Set, Tuple

from app.services import vocabulary
from app.services.author_names import given_names
from app.services.citations.author_date import PAREN_RE
from app.services.citations.notes import LO, UP
from app.services.dissertation import Whole, choices, choose, of_chapters, place, read
from app.services.manuscript import OPENINGS
from app.services.names import compatible, name_tokens, same_person, strip_accents

FAR = 8000  # words without a name after which the reader may not remember it

WORD = rf"(?:[{UP}][{LO}{UP}'’]*(?:-[{UP}{LO}][{LO}]+)?|[{UP}]\.)"
SMALL = r"(?:d[aeo]s?|del?|della|di|van|von|der|la|du|y|d[’'](?=[A-Z]))"
NAME_RE = re.compile(rf"(?<![\w-]){WORD}(?:\s?(?:{SMALL}\s+){{0,2}}{WORD}|\s{SMALL}\s?{WORD}|\s{WORD})*(?![\w])")
NUMERAL_RE = re.compile(r"[IVX]+")

RANKS = (
    r"almirante|vice-almirante|contra-almirante|chefe de (?:esquadra|divisão)|capit(?:ão|ães)(?:[ -]tenente|[ -]de[ -](?:mar[ -]e[ -]guerra|fragata|corveta))?|comandante|comodoro|(?:primeiro|segundo)?[ -]?tenente(?:-coronel)?|"
    r"alferes|general|brigadeiro|coronel|major|marechal|sargento|cabo|soldado|marinheiro|grumete|aprendiz|imperador|imperatriz|rei|rainha|princesa|regente|presidente|governador|ministro|conselheiro|senador|deputado|"
    r"secretário|inspetor|juiz|padre|frei|bispo|papa|cônego|dom|d\.|dona|doutora?|dra?\.|professora?|capelão|cirurgião|médico|menor|menino|órfão|liberto|escravizado|escravo|preto|pardo|contramestre|mestre|barqueiro|oficial"
)
TRADES = (
    r"historiadora?|autora?|sociólog[oa]|antropólog[oa]|filósof[oa]|jurista|escritora?|jornalista|romancista|poeta|economista|cientista|político|abolicionista|memorialista|viajante|naturalista|pesquisadora?|marxista|intelectual|"
    r"educadora?|pedagog[oa]|advogado|fotógrafo|editor|diplomata|estadista|reformador|líder|cronista|biógraf[oa]|geógraf[oa]|crític[oa]"
)
RANK_RE = re.compile(rf"(?<!\w)(?:{RANKS}|{TRADES})\s+$", re.I)
NOBLE_RE = re.compile(rf"(?<!\w)(?:bar(?:ão|onesa)|viscond(?:e|essa)|cond(?:e|essa)|marqu(?:ês|esa)|du(?:que|quesa)|príncipe)\s+(?:d[aeo]s?\s+|d[’'])$", re.I)
WHO_RE = re.compile(rf"(?<!\w)(?:{RANKS}|{TRADES}|filh[oa]|irm[ãa]o?|espos[oa]|viúva|pai|mãe|sobrinho|neto|amigo|discípulo)(?!\w)", re.I)
# What names a ship, a street or a law, and not whoever it was called after.
THING_RE = re.compile(
    r"(?<!\w)(?:navio(?:-escola)?|fragata|corveta|vapor|encouraçado|brigue(?:-barca)?|canhoneira|cruzador|monitor|patacho|iate|USS|HMS|CSS|rua|praça|avenida|largo|cidade|província|vila|estado|porto|baía|cabo|ilhas?|rio|serra|"
    r"escola|colégio|hospital|forte|fortaleza|fundação|editora|livraria|lei|decreto|reforma|gabinete|museu|arquivo|biblioteca|instituto|universidade|companhia|casa|santa casa)\s+(?:d[aeo]s?\s+)?[“\"]?$", re.I)
# Words that begin the names of things.
HEADS = set(
    "guerra marinha armada arsenal companhia companhias escola escolas imperio republica ministerio rio sao santa santo nova novo porto ilha estados estado brasil america congresso camara senado corpo batalha tratado lei leis "
    "decreto codigo constituicao casa imperial real uniao exercito universidade arquivo biblioteca museu instituto revista jornal diario segunda primeira terceira segundo primeiro velho antigo alto baixo norte sul leste oeste atlantico "
    "pacifico europa africa asia deus igreja sociedade fundacao capitulo tabela figura grafico mapa quadro anexo apendice revolucao regencia abolicao independencia conselho comissao departamento secretaria quartel hospital academia "
    "tribunal policia guarda gabinete partido liga associacao confederacao confederados navy war civil united union south north new york royal the house history novembro dezembro janeiro fevereiro marco abril maio junho julho agosto "
    "setembro outubro jan fev mar abr mai jun jul ago set out nov dez historia colegio campanha fabrica minas armas aurora horizonte ordem secretario ajudante geral curador negocios west american academic nossa nosso senhora vossa sua excelencia ordenancas regulamento aviso relatorio relatorios annual report boy naval apprentice mar prata paraguai argentina uruguai portugal inglaterra franca espanha".split()
)
# Words that begin sentences, also in a text that never has them in small letters.
OPENERS = set("segundo conforme para sobre contra em no na nos nas o a os as um uma se que quem quando onde com sem por pelo pela ao mesmo ele ela eles elas isso isto esse essa este esta nem ou e de do da entre todavia".split())
# A capital after one of these is only the beginning of a sentence.
STARTS_RE = re.compile(r"(?:^|[.!?…:]\s+|[“\"«]\s*|[.!?…][”\"»]\s+|\)\s+(?=\S)|—\s*)$")
TOLD_AFTER_RE = re.compile(
    r"\s*,\s+(?:(?:que|cuj[oa]s?|quem|filh[oa]|nascid[oa]|conhecid[oa]|então|à época|na época|antig[oa]|futur[oa]|também)\b|(?:um|uma|o|os|as)\s|a\s(?!partir|fim|princípio|rigor|bordo|respeito|despeito)|"
    rf"(?!(?:el[ea]s?|e|mas|em|no|na|nos|nas|por|para|ao|à|às|aos|como|com|sem|segundo|ou|nem|porém|entretanto|contudo|quando|onde|embora|ambos|já|de|do|da|sobre|entre|se|assim|todavia|portanto|ainda|depois|antes|logo|pois|cf|p|ver|v)\b)[{LO}][{LO}-]+(?:\s[{LO}][{LO}-]+)*(?=[,\s]))")
TOLD_IS_RE = re.compile(r"\s+(?:foi|era|é|fora|havia sido|tornou-se|seria)\s+(?:um|uma|o|a|os|as|então)\s")
TOLD_DATES_RE = re.compile(r"\s*\((?:[^()]{0,20}\s)?(?:c\.\s*)?1[4-9]\d\d\s*[-–—]\s*(?:c\.\s*)?(?:1[4-9]|20)\d\d\)")
VERBS = re.compile(rf"\s*,\s+(?:[{LO}-]+(?:ou|ava|iu|eu|am|ia)|afirma|mostra|argumenta|defende|escreve|diz)\b")


class Said(NamedTuple):
    """A name in its place."""

    chapter: int
    paragraph: int
    start: int
    end: int
    words: int  # before it, in the whole dissertation
    text: str
    told: str  # how the reader is told who it is: role | after | dates; empty when they are not
    full: bool  # more than a surname


@dataclass
class Person:
    forms: Counter = field(default_factory=Counter)
    said: List[Said] = field(default_factory=list)
    author: bool = False

    @property
    def name(self) -> str:
        """The fullest way it is in the text or, when that is only a surname, in the references."""
        return max(self.forms, key=lambda f: (len(name_tokens(f)) > 1, self.forms[f] > 0, len(name_tokens(f)), self.forms[f], f))


# --------------------------------------------------------------------------- finding the names


class _Found(NamedTuple):
    start: int
    end: int
    text: str
    why: str  # title | noble | given | author | added | surname


class _Names:
    def __init__(self, conn: sqlite3.Connection, whole: Whole, added: Iterable[str]):
        self.given = given_names(conn)
        self.added = [a for a in added if a.strip()]
        ways = [w for places in vocabulary.STARTERS["place"].values() for w in places.split(",")] + [w for e in conn.execute("SELECT * FROM vocabulary WHERE kind = 'place'") for w in vocabulary.ways_of(e)]
        self.places = {strip_accents(w.strip()).lower() for w in ways}
        self.common: Set[str] = OPENINGS | OPENERS
        for c in whole.chapters:
            for i in c.text:
                self.common.update(strip_accents(w) for w in re.findall(rf"(?<![\w-])[{LO}]{{2,}}", c.paragraphs[i].text))
        self.authors: Dict[str, List[str]] = defaultdict(list)  # by surname
        named = [a for r in whole.references if r.is_person and r.citation for a in r.citation.authors]
        named += [a for c in whole.chapters for u in c.uses if not u.primary and u.how != "explicit" for a in u.authors]
        for name in named:
            tokens = name_tokens(name)
            if tokens and not any(name_tokens(n) == tokens for n in self.authors[tokens[-1]]):
                self.authors[tokens[-1]].append(name)
        # `Silva` alone in a citation is one of those the list has in full.
        for surname, names in self.authors.items():
            self.authors[surname] = [n for n in names if len(name_tokens(n)) > 1] or names

    def in_text(self, text: str) -> List[_Found]:
        clean = PAREN_RE.sub(lambda m: "(" + " " * (len(m[0]) - 2) + ")" if re.search(r"\d{4}|ibid|idem", m[0], re.I) and not TOLD_DATES_RE.match(m[0]) else m[0], text)
        found: List[_Found] = []
        for name in self.added:
            found += [_Found(m.start(), m.end(), m[0], "added") for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", clean)]
        for m in NAME_RE.finditer(clean):
            if any(m.start() < f.end and f.start < m.end() for f in found):
                continue
            found += self._judge(clean, m.start(), m.end())
        return sorted(found)

    def _judge(self, text: str, start: int, end: int) -> List[_Found]:
        words = [(w.start() + start, w.end() + start) for w in re.finditer(WORD, text[start:end])]
        # The first word of a sentence that is common elsewhere is not part of the name: `Segundo Darnton`, `Depois Nabuco`.
        first = text[slice(*words[0])]
        if STARTS_RE.search(text[max(0, start - 8):start]) and strip_accents(first).lower() in self.common and (len(words) > 1 or not self._author(first)):
            words = words[1:]
            if not words:
                return []
            start = words[0][0]
        # `General Osório`, with a capital, is the title and the name.
        titled = re.match(rf"(?:{RANKS})(?=\s)", text[start:end], re.I)
        if titled and re.match(rf"\s+{SMALL}\s", text[start + titled.end():end]):
            return []  # `Ministro da Justiça` is an office
        if titled and len(words) > 1:
            words = [w for w in words if w[0] >= start + titled.end()]
            if not words:
                return []
            start = words[0][0]
        name = text[start:end]
        before = text[max(0, start - 40):start]
        head = strip_accents(text[slice(*words[0])]).lower().strip(".")
        noble = NOBLE_RE.search(before)
        if noble:
            return [_Found(start - len(noble[0]), end, text[start - len(noble[0]):end], "noble")]
        if THING_RE.search(before) and not (RANK_RE.search(before) and not re.search(r"(?<!\w)Cabo\s+$", before)) or head in HEADS or len(words) > 8 or name.isupper() and len(name) > 3:
            return []
        titled_before = bool(titled or RANK_RE.search(before))
        if strip_accents(name).lower() in self.places:  # `Salvador` is the city, also when someone has that surname
            return []
        if len(words) == 1 or len(words) == 2 and NUMERAL_RE.fullmatch(text[slice(*words[1])]):
            if titled_before and len(name) > 2 and (len(words) == 2 or not name.isupper()):
                return [_Found(start, end, name, "title")]
            return [_Found(start, end, name, "author" if self._author(name) else "surname")] if len(name) > 2 and len(words) == 1 else []
        if titled_before:
            return [_Found(start, end, name, "title")]
        if self._author(name):
            return [_Found(start, end, name, "author")]
        if head in self.given or len(head) == 1 and text[words[0][1] - 1] == ".":
            return [_Found(start, end, name, "given")]
        return []

    def _author(self, name: str) -> List[str]:
        tokens = name_tokens(name)
        return [a for a in self.authors.get(tokens[-1], ()) if compatible(name, a)] if tokens else []


# --------------------------------------------------------------------------- who is who


def _same(a: str, b: str) -> bool:
    """Whether two names in one dissertation are of one person: `Maria Firmina` and `Maria Firmina dos Reis`, `Darnton` and `Robert Darnton`."""
    x, y = sorted((name_tokens(a), name_tokens(b)), key=len)
    if not x:
        return False
    return x == y or same_person(a, b) or len(x) > 1 and (y[:len(x)] == x or compatible(a, b))


def _told(text: str, start: int, end: int, why: str) -> str:
    after = re.sub(r"^\s*\((?!\s*(?:c\.\s*)?1\d{3}\s*[-–—])[^()]*\d{4}[^()]*\)", "", text[end:end + 220])  # `Taunay (1869), que partiu jovem`
    if TOLD_DATES_RE.match(after):
        return "dates"
    before = re.split(r"[.!?;:,(]", text[max(0, start - 90):start])[-1]
    if why != "noble" and WHO_RE.search(before) and re.search(r"\S+\s+(?:\S+\s+){0,4}$", before) and len(before.split()) < 12 and re.search(rf"(?:{WHO_RE.pattern})(?:\s+(?:[{LO}-]+|[{UP}][\w-]+)){{0,4}}\s*$", before, re.I):
        return "role"
    if re.match(rf"(?:{RANKS})\s", text[max(0, start - 1):].lstrip()[:30], re.I) and why == "title":
        return "role"
    if re.search(r"(?:^|[.!?]\s+)(?:Segundo|Para|Conforme|Com|Como|Em|De acordo com|Sobre|Contra|Por|Sem|Depois de|Desde)\s+$", text[max(0, start - 20):start]):
        return ""  # `Segundo Nabuco, a escravidão…`: the comma ends what comes before the sentence
    if TOLD_IS_RE.match(after) or TOLD_AFTER_RE.match(after) and not VERBS.match(after):
        return "after"
    return ""


def find(conn: sqlite3.Connection, whole: Whole) -> Tuple[Dict[str, Person], Dict[str, Any]]:
    """The people, by a key made of the name, and what the user said of them."""
    chosen = choices(conn)
    names = _Names(conn, whole, chosen["added"])
    raw: List[Tuple[int, int, _Found, int]] = []
    before = 0
    for n, c in enumerate(whole.chapters):
        for i in c.text:
            p = c.paragraphs[i]
            if p.kind != "heading":
                raw += [(n, i, f, before + p.text.count(" ", 0, f.start)) for f in names.in_text(p.text)]
            before += p.text.count(" ") + 1

    people: List[Person] = []
    full = sorted({f.text for _, _, f, _ in raw if f.why != "surname"} | {a for _, _, f, _ in raw if f.why == "author" for a in names._author(f.text)[:1]}, key=lambda t: (-len(name_tokens(t)), t))
    who: Dict[str, Person] = {}
    for text in full:
        same = [p for p in people if any(_same(text, f) for f in p.forms)] if len(name_tokens(text)) > 1 else []
        if len(name_tokens(text)) == 1:
            known = names._author(text)
            same = [p for p in people if known and any(_same(known[0], f) for f in p.forms) or not known and any(name_tokens(f)[-1:] == name_tokens(text) for f in p.forms)]
        person = same[0] if len(same) == 1 else Person()
        if len(same) != 1:
            people.append(person)
        person.forms[text] += 0
        who[text] = person
    by_surname: Dict[str, List[Person]] = defaultdict(list)
    for p in people:
        for last in {t[-1] for f in p.forms if (t := name_tokens(f))}:
            by_surname[last].append(p)
    last_named: Dict[str, Person] = {}
    for n, i, f, at in raw:
        tokens = name_tokens(f.text)
        if not tokens:
            continue
        person = who.get(f.text) if f.why != "surname" else None
        if len(tokens) == 1 and f.why in ("surname", "author"):
            person = last_named.get(tokens[-1]) or person or (by_surname[tokens[-1]][0] if len(by_surname.get(tokens[-1], ())) == 1 else None)
        if not person:
            continue
        last_named[tokens[-1]] = person
        person.forms[f.text] += 1
        text = whole.chapters[n].paragraphs[i].text
        person.said.append(Said(n, i, f.start, f.end, at, f.text, _told(text, f.start, f.end, f.why), len(tokens) > 1 or f.why == "noble"))
    out: Dict[str, Person] = {}
    for p in people:
        if p.said:
            p.author = any(names._author(f) for f in p.forms)
            out[" ".join(name_tokens(p.name))] = p
    return out, chosen


# --------------------------------------------------------------------------- what is asked


def table(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Each person against the chapters. `first` is where the name first is; `told_at`, the place in `places` where the reader is told who it is,
    or -1; and `returns`, the ones after a long absence, by the surname alone.
    """
    whole, _ = read(conn)
    people, chosen = find(conn, whole)
    rows = []
    for key, p in people.items():
        told_at = next((n for n, s in enumerate(p.said) if s.told), -1)
        returns = [
            {"at": n, "words": b.words - a.words} for n, (a, b) in enumerate(zip(p.said, p.said[1:]), 1)
            if not b.full and not b.told and (b.words - a.words >= FAR or b.chapter - a.chapter > 1)
        ]
        keys = {key, *(" ".join(name_tokens(f)) for f in p.forms)}  # a fuller form that appears later must not undo what the user said
        rows.append({
            "key": key, "name": p.name, "forms": [{"form": f, "count": n} for f, n in p.forms.most_common() if n], "is_author": p.author, "known": next((k for k in chosen["known"] if k in keys), ""),
            "hidden": next((k for k in chosen["hidden"] if k in keys), ""),
            "counts": {whole.chapters[c].key: n for c, n in Counter(s.chapter for s in p.said).items()}, "total": len(p.said), "first": whole.chapters[p.said[0].chapter].key,
            "told_at": told_at, "told": p.said[told_at].told if told_at >= 0 else "", "returns": returns,
        })
    rows.sort(key=lambda r: (-len(r["counts"]), -r["total"], r["name"]))
    return {"chapters": of_chapters(whole), "people": rows, "added": chosen["added"], "far": FAR}


def places(conn: sqlite3.Connection, key: str) -> List[Dict[str, Any]]:
    """Where someone is named, in the order of the text."""
    whole, _ = read(conn)
    person = find(conn, whole)[0].get(key)
    if not person:
        raise LookupError("Não encontrei mais este nome nos capítulos.")
    return [{"chapter": whole.chapters[s.chapter].key, "told": s.told, **vars(place(whole.chapters[s.chapter].paragraphs[s.paragraph], s.start, s.end))} for s in person.said]


def say(conn: sqlite3.Connection, name: str, what: str, on: bool) -> None:
    """What the user says of a name: that it is not a person, that it needs no introduction, or that it is one the program did not see."""
    name = " ".join(name.split())
    if what == "added" and on and (len(name) < 3 or not re.match(rf"[{UP}]", name)):
        raise ValueError("Escreva o nome como está no texto, com maiúscula.")
    now = [n for n in choices(conn)[what] if n != name]
    choose(conn, **{what: [*now, name] if on else now})
