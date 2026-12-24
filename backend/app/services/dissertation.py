"""The dissertation as a whole: the chapters that are in a folder of the user, read where they are.

The files are never copied nor changed. What is kept is the address of the folder, which files are chapters, and what the user said
of the people (`KEY` in `app_settings`). A file is read again only when it changes, so the screens follow what is saved in Word.

  read       the chapters, with what `manuscript.py` finds in each: citations and quotations
  people.py  who is named in each chapter, and whether they were introduced
  support.py what each chapter rests on
  words      the user's words and places (`vocabulary.py`) in each chapter

The list of references may be in each chapter or in a file of its own: the entries of all the files are taken together.
"""

import json
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from app.security import MAX_DOCX_BYTES
from app.services import docx, vocabulary
from app.services.codebook import order
from app.services.docx import Paragraph
from app.services.manuscript import Place, Quotation, Reference, Use, _is_list_heading, _quotations, _references, _uses
from app.services.names import strip_accents
from app.services.quotes import WORD_RE

KEY = "dissertation"
EXAMPLE = Path(__file__).resolve().parents[3] / "exemplo-dissertacao"
CHAPTER_RE = re.compile(r"(?:\d+\W*|[ivx]+\W+)?(?:cap[íi]tulo|introdu[çc]|conclus|considera[çc][õo]es finais)", re.I)
SHORTEST = 40  # words: under a heading with fewer there is a cover or a list, not a chapter
AROUND = 110  # characters on each side of what is shown


@dataclass
class Chapter:
    key: str  # the file, and the heading when a file has many
    name: str
    file: str
    paragraphs: List[Paragraph]  # those of the whole file: `at` are the ones of the chapter
    at: List[int]  # without the lists of references and the table of contents; the notes come last
    words: int = 0  # without the notes
    uses: List[Use] = field(default_factory=list)
    quotations: List[Quotation] = field(default_factory=list)

    @property
    def text(self) -> List[int]:
        return [i for i in self.at if not self.paragraphs[i].note]


@dataclass
class Whole:
    chapters: List[Chapter]
    references: List[Reference]


# --------------------------------------------------------------------------- what the user chose


def choices(conn: sqlite3.Connection) -> Dict[str, Any]:
    """`off` are the files that are not chapters; `order`, how they were put. Of the people: `hidden`, `known` and `added`."""
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (KEY,)).fetchone()
    return {"folder": "", "order": [], "off": [], "hidden": [], "known": [], "added": [], "divide": "", **(json.loads(row[0]) if row else {})}


def choose(conn: sqlite3.Connection, **change: Any) -> None:
    if "folder" in change:
        folder = str(change["folder"]).strip().strip('"').strip()
        if folder and not Path(folder).is_dir():
            raise ValueError("Não encontrei esta pasta. Copie o endereço dela no Explorador de Arquivos.")
        if folder and not _files(Path(folder)):
            raise ValueError("Não há nenhum documento do Word (.docx) nesta pasta.")
        now = choices(conn)["folder"]
        if folder != now:
            change = {**change, "order": [], "off": []}
        if now and Path(now) == EXAMPLE and folder != now:  # what was said of the people of the example is not about the dissertation
            change = {**change, "hidden": [], "known": [], "added": []}
        change = {**change, "folder": folder}
    conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", (KEY, json.dumps({**choices(conn), **change}, ensure_ascii=False)))


def _files(folder: Path) -> List[Path]:
    return [f for f in folder.glob("*.docx") if f.is_file() and not f.name.startswith("~$")]


def _place_of(name: str) -> List[Any]:
    """The introduction first, the conclusion after the chapters, and the references last."""
    plain = strip_accents(Path(name).stem).lower()
    first = 0 if "introdu" in plain else 2 if re.search(r"conclus|consideracoes finais", plain) else 3 if re.search(r"referencia|bibliografia", plain) else 1
    return [first if not re.match(r"\W*\d", plain) else 1, order(name)]


def files(chosen: Dict[str, Any]) -> List[Path]:
    """The documents of the folder, in the order of the chapters."""
    folder = Path(chosen["folder"]) if chosen["folder"] else None
    if not folder or not folder.is_dir():
        return []
    put = {name: n for n, name in enumerate(chosen["order"])}
    return sorted(_files(folder), key=lambda f: (put.get(f.name, len(put)), _place_of(f.name)))


# --------------------------------------------------------------------------- reading

Stamp = Tuple[str, int, int]
_paragraphs: Dict[Stamp, List[Paragraph]] = {}
_whole: Optional[Tuple[Tuple[Stamp, ...], Whole]] = None


def _stamp(file: Path) -> Stamp:
    stat = file.stat()
    return str(file), stat.st_mtime_ns, stat.st_size


def _load(stamp: Stamp) -> List[Paragraph]:
    if stamp not in _paragraphs:
        if stamp[2] > MAX_DOCX_BYTES:
            raise ValueError(f"Passa de {MAX_DOCX_BYTES // (1024 * 1024)} MB.")
        try:
            content = Path(stamp[0]).read_bytes()
        except OSError as e:
            raise ValueError("Não consegui abrir. Se ele está aberto em outro programa, feche-o.") from e
        found = docx.read(content)
        for old in [s for s in [*_paragraphs] if s[0] == stamp[0]]:
            _paragraphs.pop(old, None)
        _paragraphs[stamp] = found
    return _paragraphs[stamp]


def _count(paragraphs: Sequence[Paragraph], at: Sequence[int]) -> int:
    return sum(len(WORD_RE.findall(paragraphs[i].text)) for i in at if not paragraphs[i].note)


def _divide(paragraphs: Sequence[Paragraph], skip: Set[int], alone: bool) -> List[Tuple[str, List[int]]]:
    """
    The chapters of a file, each with its heading. A file is one chapter, unless its main headings are those of chapters (`Capítulo 1`,
    `Introdução`) or it is the only file and has many.
    """
    text = [i for i, p in enumerate(paragraphs) if not p.note and i not in skip and p.kind != "contents"]
    top = min((paragraphs[i].level for i in text if paragraphs[i].kind == "heading"), default=0)
    parts: List[Tuple[str, List[int]]] = [("", [])]
    for i in text:
        p = paragraphs[i]
        if p.kind == "heading" and p.level == top and not _is_list_heading(p):
            parts.append((re.sub(r"\s+", " ", p.text).strip(), []))
        parts[-1][1].append(i)
    if _count(paragraphs, text) < SHORTEST:
        return []
    long = [p for p in parts if _count(paragraphs, p[1]) >= SHORTEST]
    if len(long) > 1 and (alone or sum(bool(CHAPTER_RE.match(name)) for name, _ in long) > 1):
        parts = long
    else:
        parts = [(next((name for name, _ in parts if name), ""), text)]
    # The notes go with the paragraph that calls them.
    called = {number: n for n, (_, at) in enumerate(parts) for i in at for _, number in paragraphs[i].calls}
    for i, p in enumerate(paragraphs):
        if p.note in called and p.note:
            parts[called[p.note]][1].append(i)
    return parts


def read(conn: sqlite3.Connection) -> Tuple[Whole, List[Dict[str, Any]]]:
    """The chapters, and what became of each file."""
    global _whole
    chosen = choices(conn)
    told: List[Dict[str, Any]] = []
    good: List[Tuple[Path, Stamp]] = []
    for file in files(chosen):
        row = {"name": file.name, "on": file.name not in chosen["off"], "error": "", "chapters": 0}
        told.append(row)
        if row["on"]:
            try:
                stamp = _stamp(file)
                _load(stamp)
                good.append((file, stamp))
            except (ValueError, OSError) as e:
                row["error"] = str(e) if isinstance(e, ValueError) else "Não consegui abrir."
    stamps = tuple(s for _, s in good)
    if not _whole or _whole[0] != stamps:
        _whole = stamps, _read(good)
    for row in told:
        row["chapters"] = sum(c.file == row["name"] for c in _whole[1].chapters)
    return _whole[1], told


def _read(good: Sequence[Tuple[Path, Stamp]]) -> Whole:
    listed = [(file, _load(stamp), _references(_load(stamp))) for file, stamp in good]
    references: List[Reference] = []
    seen = set()
    for _, _, (found, _) in listed:
        for r in found:  # the same work may be in the list of each chapter
            key = re.sub(r"\W+", " ", strip_accents(r.text)).lower().strip()
            if key not in seen:
                seen.add(key)
                references.append(r)
    texts = [_divide(paragraphs, skip, len(good) == 1) for _, paragraphs, (_, skip) in listed]
    chapters: List[Chapter] = []
    for (file, paragraphs, (_, skip)), parts in zip(listed, texts):
        uses = _uses(paragraphs, skip, references) if parts else []
        quotations = _quotations(paragraphs, skip, uses) if parts else []
        for name, at in parts:
            here = set(at)
            chapters.append(Chapter(
                f"{file.name}|{name}" if len(parts) > 1 else file.name, name or file.stem, file.name, paragraphs, at, _count(paragraphs, at),
                [u for u in uses if u.paragraph in here], [q for q in quotations if q.paragraph in here],
            ))
    return Whole(chapters, references)


def of_chapters(whole: Whole) -> List[Dict[str, Any]]:
    return [{"key": c.key, "name": c.name, "file": c.file, "words": c.words, "citations": len(c.uses)} for c in whole.chapters]


def told(conn: sqlite3.Connection) -> Dict[str, Any]:
    """What the screens say of the folder."""
    chosen = choices(conn)
    whole, listed = read(conn)
    return {
        "folder": chosen["folder"], "missing": bool(chosen["folder"]) and not Path(chosen["folder"]).is_dir(), "files": listed, "chapters": of_chapters(whole), "references": len(whole.references),
        "version": f"{hash(_whole[0]) if _whole else 0:x}",
        "is_example": bool(chosen["folder"]) and Path(chosen["folder"]) == EXAMPLE, "example": str(EXAMPLE) if EXAMPLE.is_dir() else "",
    }


def place(p: Paragraph, start: int, end: int) -> Place:
    """Some text with what is around it, cut between words."""
    a, b = max(0, start - AROUND), min(len(p.text), end + AROUND)
    a = p.text.find(" ", a, start) + 1 or a if a else 0
    b = p.text.rfind(" ", end, b) if b < len(p.text) and p.text.rfind(" ", end, b) > 0 else b
    return Place("" if p.section == p.text else p.section, p.note, ("…" if a else "") + p.text[a:start], p.text[start:end], p.text[end:b] + ("…" if b < len(p.text) else ""))


# --------------------------------------------------------------------------- words and places


def _hits(chapter: Chapter, patterns: Sequence[vocabulary.Pattern], notes: bool) -> List[Tuple[int, int, int]]:
    found = []
    for i in chapter.at if notes else chapter.text:
        text = vocabulary._narrow(chapter.paragraphs[i].text)
        found += [(i, a, b) for a, b in vocabulary._spans(patterns, text, vocabulary._bare(text))]
    return found


def words(conn: sqlite3.Connection, kind: vocabulary.Kind, notes: bool = False) -> Dict[str, Any]:
    """Each entry of the vocabulary against the chapters."""
    whole, _ = read(conn)
    rows = []
    for entry in conn.execute("SELECT * FROM vocabulary WHERE kind = ? ORDER BY name COLLATE NOCASE", (kind,)).fetchall():
        patterns = [vocabulary._pattern(w) for w in vocabulary.ways_of(entry)]
        counts = {c.key: n for c in whole.chapters if (n := len(_hits(c, patterns, notes)))}
        rows.append({"id": entry["id"], "name": entry["name"], "variants": vocabulary.ways_of(entry), "counts": counts})
    noted = {c.key: sum(len(WORD_RE.findall(c.paragraphs[i].text)) for i in c.at if c.paragraphs[i].note) if notes else 0 for c in whole.chapters}
    return {"chapters": [{**c, "words": c["words"] + noted[c["key"]]} for c in of_chapters(whole)], "rows": rows}


def word_places(conn: sqlite3.Connection, entry_id: int, chapter: str = "", notes: bool = False) -> List[Dict[str, Any]]:
    """Where an entry is, in the order of the text."""
    patterns = [vocabulary._pattern(w) for w in vocabulary.ways_of(vocabulary.get(conn, entry_id))]
    whole, _ = read(conn)
    return [
        {"chapter": c.key, "places": [vars(place(c.paragraphs[i], a, b)) for i, a, b in hits]}
        for c in whole.chapters if not chapter or c.key == chapter for hits in [_hits(c, patterns, notes)] if hits
    ]
