"""Reads the user's Zotero library. Nothing here writes to it: what the user changes in the highlights is
sent to Zotero itself, which saves it (see zotero_write.py).

Zotero keeps its database open, so what is read is a copy: `zotero.sqlite` and its `-wal`
(where the latest changes are) go to a temporary folder, are loaded into memory, and the
folder is deleted.
"""

import json
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import weakref
from contextlib import closing
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Tuple

from app.services.codebook import NOTE_TAG, PREFIX
from app.services.ingestor import strip_accents


class ZoteroError(ValueError):
    """The library cannot be read; the message is for the user."""


# --------------------------------------------------------------------------- folders and files


class Folders(NamedTuple):
    data: Optional[Path]  # holds zotero.sqlite and storage/
    attachments: Optional[Path]  # base of the linked files


def _preferences() -> Dict[str, str]:
    """The folders of the first Zotero profile on this computer that has any."""
    profiles = Path(os.environ.get("APPDATA", "")) / "Zotero" / "Zotero" / "Profiles"
    for file in sorted(profiles.glob("*/prefs.js")):
        found = re.findall(r'^user_pref\("extensions\.zotero\.(dataDir|baseAttachmentPath)", (".*")\);', file.read_text("utf-8", "replace"), re.M)
        if found:
            return {name: json.loads(value) for name, value in found}
    return {}


def folders(settings: Dict[str, str]) -> Folders:
    """The folders in the settings or, when those are empty, in Zotero's own preferences."""
    data, attachments = settings["zotero_dir"], settings["zotero_attachments"]
    if not data or not attachments:
        prefs = _preferences()
        data = data or prefs.get("dataDir", "") or str(Path.home() / "Zotero")
        attachments = attachments or prefs.get("baseAttachmentPath", "")
    return Folders(Path(data), Path(attachments) if attachments else None)


def attachment_path(where: Folders, key: str, stored: str) -> Optional[Path]:
    """Where an attachment should be. Zotero writes `storage:name`, `attachments:relative` or an absolute path."""
    kind, _, rest = stored.partition(":")
    if kind == "storage":
        base = where.data and where.data / "storage" / key
    elif kind == "attachments":
        base = where.attachments
    else:
        return Path(stored) if PureWindowsPath(stored).is_absolute() or Path(stored).is_absolute() else None
    if not base:
        return None
    file = (base / rest).resolve()
    return file if file.is_relative_to(base.resolve()) else None


# --------------------------------------------------------------------------- the copy


def _wal_header(wal: Path) -> bytes:
    """Changes whenever Zotero starts the -wal over, having moved its contents to the main file."""
    try:
        with wal.open("rb") as f:
            return f.read(32)
    except FileNotFoundError:
        return b""


def _load_copy(source: Path) -> sqlite3.Connection:
    wal = source.with_name(source.name + "-wal")
    with tempfile.TemporaryDirectory(prefix="cotejo_zotero_") as tmp:
        copy = Path(tmp) / source.name
        for _ in range(5):
            before = _wal_header(wal)
            shutil.copyfile(source, copy)
            copied_wal = copy.with_name(wal.name)
            copied_wal.unlink(missing_ok=True)
            if before:
                shutil.copyfile(wal, copied_wal)
            if (_wal_header(copied_wal) if before else _wal_header(wal)) == before:
                break
        else:
            raise ZoteroError("O Zotero está gravando agora. Tente de novo em alguns segundos.")
        memory = sqlite3.connect(":memory:", check_same_thread=False)
        with closing(sqlite3.connect(copy)) as disk:
            disk.backup(memory)
    memory.row_factory = sqlite3.Row
    if memory.execute("PRAGMA quick_check").fetchone()[0] != "ok":
        raise ZoteroError("A cópia do banco do Zotero saiu incompleta. Tente de novo.")
    return memory


# --------------------------------------------------------------------------- what it holds

WORK_TYPES = {
    "book": "book", "bookSection": "chapter", "encyclopediaArticle": "chapter", "dictionaryEntry": "chapter",
    "journalArticle": "article", "magazineArticle": "article", "newspaperArticle": "article", "thesis": "thesis",
}
VENUE_FIELDS = ("publicationTitle", "bookTitle", "encyclopediaTitle", "dictionaryTitle", "university", "publisher", "repository", "institution", "meetingName")
LANGUAGES = {"eng": "EN", "por": "PT", "spa": "ES", "fre": "FR", "fra": "FR", "ger": "DE", "deu": "DE", "ita": "IT"}
ANNOTATION_KINDS = {1: "highlight", 2: "note", 3: "image", 4: "ink", 5: "underline", 6: "text"}
FORMATS = {"application/pdf": "pdf", "application/epub+zip": "epub"}


@dataclass
class File:
    item_id: int
    key: str
    path: str
    format: str


@dataclass
class Item:
    item_id: int
    key: str
    title: str
    work_type: str
    year: int
    venue: str
    language: str
    citation_key: str
    doi: str
    url: str
    abstract: str
    creators: List[Tuple[str, str]] = field(default_factory=list)  # name, role
    tags: List[str] = field(default_factory=list)
    files: List[File] = field(default_factory=list)

    @cached_property
    def search_text(self) -> str:
        names = " ".join(name for name, _ in self.creators)
        return fold(f"{self.title} {names} {self.year or ''} {' '.join(self.tags)} {self.citation_key} {self.key}")


def fold(text: str) -> str:
    return strip_accents(text).lower()


def _plain(text: str) -> str:
    """Zotero allows <i>, <b>, <sub>, <sup> and <span> in titles."""
    return re.sub(r"\s+", " ", re.sub(r"</?(?:i|b|sub|sup|span)\b[^>]*>", "", text)).strip()


def _year(date: str) -> int:
    """Dates are stored as `2017-12-00 12/2017`; an unknown part is zeros."""
    if re.match(r"[12]\d{3}-", date):
        return int(date[:4])
    written = re.search(r"\b(?:1\d|20)\d\d\b", date.partition(" ")[2])
    return int(written[0]) if written else 0


def _language(value: str) -> str:
    value = value.strip().lower()
    return LANGUAGES.get(value) or (value[:2].upper() if re.fullmatch(r"[a-z]{2}(?:[-_].*)?", value) else "")


def highlight_state(kind: str, text: Any, comment: Any, color: Any, label: Any, sort_index: Any, position: Any, tags: Iterable[str]) -> Dict[str, Any]:
    """An annotation as the columns of `highlights`, wherever it was read."""
    page = json.loads(position or "{}").get("pageIndex")
    return {
        "kind": kind, "text": text or "", "comment": comment or "", "color": color or "",
        "page_num": page + 1 if isinstance(page, int) else 0, "page_label": label or "", "sort_index": sort_index or "",
        "position_json": position or "", "tags_json": json.dumps(sorted(tags), ensure_ascii=False),
    }


class Library:
    """One moment of the Zotero library."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        weakref.finalize(self, conn.close)  # a replaced copy may still be answering another request
        self.items: Dict[int, Item] = self._load_items()
        self.by_key: Dict[str, Item] = {i.key: i for i in self.items.values()}
        self.collections: List[Dict[str, Any]] = self._load_collections()

    def _load_items(self) -> Dict[int, Item]:
        kinds = {
            r["itemID"]: r
            for r in self.conn.execute(
                """SELECT i.itemID, i.key, t.typeName FROM items i JOIN itemTypesCombined t USING (itemTypeID)
                   JOIN libraries l USING (libraryID)
                   WHERE l.type = 'user' AND t.typeName NOT IN ('attachment', 'note', 'annotation')
                     AND i.itemID NOT IN (SELECT itemID FROM deletedItems) ORDER BY i.itemID"""
            )
        }
        values: Dict[int, Dict[str, str]] = {item_id: {} for item_id in kinds}
        for r in self.conn.execute(
            "SELECT d.itemID, f.fieldName, v.value FROM itemData d JOIN fieldsCombined f USING (fieldID) JOIN itemDataValues v USING (valueID)"
        ):
            if r["itemID"] in values:
                values[r["itemID"]][r["fieldName"]] = str(r["value"])
        items = {
            item_id: Item(
                item_id=item_id,
                key=kinds[item_id]["key"],
                title=_plain(v.get("title", "")) or "Sem título",
                work_type=WORK_TYPES.get(kinds[item_id]["typeName"], "other"),
                year=_year(v.get("date", "")),
                venue=next((v[f].strip() for f in VENUE_FIELDS if v.get(f, "").strip()), ""),
                language=_language(v.get("language", "")),
                citation_key=v.get("citationKey", "").strip(),
                doi=re.sub(r"^https?://(?:dx\.)?doi\.org/", "", v.get("DOI", "").strip()),
                url=v.get("url", "").strip(),
                abstract=v.get("abstractNote", "").strip(),
            )
            for item_id, v in values.items()
        }
        self._load_creators(items)
        for r in self.conn.execute("SELECT it.itemID, t.name FROM itemTags it JOIN tags t USING (tagID) ORDER BY t.name"):
            if r["itemID"] in items:
                items[r["itemID"]].tags.append(r["name"])
        for r in self.conn.execute(
            """SELECT a.itemID, a.parentItemID, i.key, a.path, a.contentType FROM itemAttachments a JOIN items i USING (itemID)
               WHERE a.path IS NOT NULL AND a.itemID NOT IN (SELECT itemID FROM deletedItems) ORDER BY a.itemID"""
        ):
            if r["parentItemID"] in items:
                suffix = PureWindowsPath(r["path"]).suffix.lower().lstrip(".")
                items[r["parentItemID"]].files.append(File(r["itemID"], r["key"], r["path"], FORMATS.get(r["contentType"]) or suffix or "arquivo"))
        return items

    def _load_creators(self, items: Dict[int, Item]) -> None:
        """The authors or, in a work without any, its editors; failing that, whoever is there."""
        found: Dict[int, List[Tuple[str, str, bool]]] = {}
        for r in self.conn.execute(
            """SELECT ic.itemID, c.firstName, c.lastName, ct.creatorType, COALESCE(tc.primaryField, 0) AS main
               FROM itemCreators ic JOIN creators c USING (creatorID) JOIN creatorTypes ct USING (creatorTypeID)
               JOIN items i ON i.itemID = ic.itemID
               LEFT JOIN itemTypeCreatorTypes tc ON tc.itemTypeID = i.itemTypeID AND tc.creatorTypeID = ic.creatorTypeID
               ORDER BY ic.itemID, ic.orderIndex"""
        ):
            name = f"{r['firstName'] or ''} {r['lastName'] or ''}".strip()
            if name:
                found.setdefault(r["itemID"], []).append((name, r["creatorType"], bool(r["main"])))
        for item_id, people in found.items():
            if item_id in items:
                chosen = [p for p in people if p[2]] or [p for p in people if p[1] == "editor"] or people
                items[item_id].creators = [(name, "editor" if kind == "editor" else "author") for name, kind, _ in chosen]

    def _load_collections(self) -> List[Dict[str, Any]]:
        rows = {
            r["collectionID"]: r
            for r in self.conn.execute(
                """SELECT collectionID, parentCollectionID, key, collectionName FROM collections JOIN libraries USING (libraryID)
                   WHERE type = 'user' AND collectionID NOT IN (SELECT collectionID FROM deletedCollections)"""
            )
        }
        inside: Dict[int, set] = {c: set() for c in rows}
        self._direct: Dict[int, List[str]] = {}  # item -> the collections it was put in
        for r in self.conn.execute("SELECT collectionID, itemID FROM collectionItems"):
            if r["itemID"] in self.items:
                c = r["collectionID"]
                if c in rows:
                    self._direct.setdefault(r["itemID"], []).append(rows[c]["key"])
                while c in rows:  # an item of a collection counts for all those above it
                    inside[c].add(r["itemID"])
                    c = rows[c]["parentCollectionID"]
        self._inside = {rows[c]["key"]: ids for c, ids in inside.items()}
        return [
            {
                "key": r["key"],
                "name": r["collectionName"],
                "parent_key": rows[r["parentCollectionID"]]["key"] if r["parentCollectionID"] in rows else None,
                "items": len(inside[c]),
            }
            for c, r in sorted(rows.items(), key=lambda x: fold(x[1]["collectionName"]))
        ]

    def collections_of(self, item: Item) -> List[str]:
        """The keys of the collections the item was put in, without those above them."""
        return sorted(self._direct.get(item.item_id, ()))

    def details(self, item: Item) -> Tuple[str, Dict[str, str], List[Tuple[str, str, str]]]:
        """What a reference needs and `Item` leaves out: the type, every field, and everybody, as (given names, surname, role)."""
        kind = self.conn.execute("SELECT typeName FROM items JOIN itemTypesCombined USING (itemTypeID) WHERE itemID = ?", (item.item_id,)).fetchone()[0]
        fields = {
            r["fieldName"]: _plain(str(r["value"]))
            for r in self.conn.execute("SELECT f.fieldName, v.value FROM itemData d JOIN fieldsCombined f USING (fieldID) JOIN itemDataValues v USING (valueID) WHERE d.itemID = ?", (item.item_id,))
        }
        people = [
            ((r["firstName"] or "").strip(), (r["lastName"] or "").strip(), r["creatorType"])
            for r in self.conn.execute(
                """SELECT c.firstName, c.lastName, ct.creatorType FROM itemCreators ic JOIN creators c USING (creatorID) JOIN creatorTypes ct USING (creatorTypeID)
                   WHERE ic.itemID = ? ORDER BY ic.orderIndex""",
                (item.item_id,),
            )
        ]
        return kind, fields, people

    def in_collection(self, key: str) -> List[Item]:
        """The items of a collection and of everything below it."""
        return [self.items[i] for i in sorted(self._inside.get(key, ()))]

    def search(self, words: str, collection: str = "") -> List[Item]:
        wanted = fold(words).split()
        pool: Iterable[Item] = self.in_collection(collection) if collection else self.items.values()
        return sorted((i for i in pool if all(w in i.search_text for w in wanted)), key=lambda i: fold(i.title))

    def annotations(self, attachment_id: int) -> List[Dict[str, Any]]:
        tags: Dict[int, List[str]] = {}
        for r in self.conn.execute(
            """SELECT an.itemID, t.name FROM itemAnnotations an JOIN itemTags USING (itemID) JOIN tags t USING (tagID)
               WHERE an.parentItemID = ? ORDER BY t.name""",
            (attachment_id,),
        ):
            tags.setdefault(r["itemID"], []).append(r["name"])
        found = []
        for r in self.conn.execute(
            """SELECT an.*, i.key FROM itemAnnotations an JOIN items i USING (itemID)
               WHERE an.parentItemID = ? AND an.itemID NOT IN (SELECT itemID FROM deletedItems) ORDER BY an.sortIndex, an.itemID""",
            (attachment_id,),
        ):
            state = highlight_state(
                ANNOTATION_KINDS.get(r["type"], "highlight"), r["text"], r["comment"], r["color"], r["pageLabel"], r["sortIndex"], r["position"], tags.get(r["itemID"], [])
            )
            found.append({"zotero_key": r["key"], **state, "embedded": int(bool(r["isExternal"]))})
        return found

    def coded(self, keys: Iterable[str] = ()) -> List[Dict[str, Any]]:
        """Everything that has a code, whatever it is and also in the trash, and the items with these keys. `state` is for an annotation."""
        found = []
        for r in self.conn.execute(
            """SELECT i.itemID, i.key, an.*, p.key AS attachment, i.itemID IN (SELECT itemID FROM deletedItems) AS trashed,
                      (SELECT json_group_array(name) FROM itemTags JOIN tags USING (tagID) WHERE itemID = i.itemID) AS names
               FROM items i JOIN libraries l USING (libraryID) LEFT JOIN itemAnnotations an ON an.itemID = i.itemID LEFT JOIN items p ON p.itemID = an.parentItemID
               WHERE l.type = 'user' AND (i.key IN (SELECT value FROM json_each(:keys))
                 OR i.itemID IN (SELECT itemID FROM itemTags JOIN tags USING (tagID) WHERE name LIKE :code)) ORDER BY i.itemID""",
            {"keys": json.dumps(list(keys)), "code": f"{PREFIX}%"},
        ):
            tags = json.loads(r["names"])
            state = r["attachment"] and highlight_state(
                ANNOTATION_KINDS.get(r["type"], "highlight"), r["text"], r["comment"], r["color"], r["pageLabel"], r["sortIndex"], r["position"], tags
            )
            if state and r["trashed"]:
                state["deleted"] = 1
            found.append({"key": r["key"], "attachment": r["attachment"] or "", "state": state, "tags": tags, "trashed": bool(r["trashed"]), "embedded": bool(r["isExternal"])})
        return found

    def codebook_notes(self) -> List[str]:
        """The notes where the QDA Codes plugin keeps the codebook; usually one."""
        return [
            r[0] or ""
            for r in self.conn.execute(
                """SELECT n.note FROM itemNotes n JOIN items i USING (itemID) JOIN libraries l USING (libraryID) JOIN itemTags USING (itemID) JOIN tags t USING (tagID)
                   WHERE l.type = 'user' AND t.name = ? AND n.itemID NOT IN (SELECT itemID FROM deletedItems) ORDER BY i.itemID""",
                (NOTE_TAG,),
            )
        ]


_lock = threading.Lock()
_cached: Tuple[Any, Optional[Library]] = (None, None)


def open_library(settings: Dict[str, str], fresh: bool = False) -> Library:
    """The library as it is now. Without `fresh`, the last copy is used again while the files look unchanged."""
    global _cached
    data = folders(settings).data
    source = data / "zotero.sqlite" if data else None
    if not source or not source.is_file():
        raise ZoteroError(f"Não encontrei o zotero.sqlite em {data}. Informe a pasta de dados do Zotero em Configurações.")
    files = (source, source.with_name("zotero.sqlite-wal"))
    with _lock:
        try:
            state = [str(source)] + [(f.stat().st_size, f.stat().st_mtime_ns) for f in files if f.is_file()]
            if fresh or _cached[0] != state:
                _cached = (state, Library(_load_copy(source)))
        except (OSError, sqlite3.Error) as e:
            raise ZoteroError(f"Não consegui ler o banco do Zotero: {e}") from e
        return _cached[1]
