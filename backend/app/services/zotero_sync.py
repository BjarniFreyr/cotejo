"""Brings works from Zotero into the library, and keeps them equal to it.

Importing and synchronising are the same operation: each work, its files and its highlights are
compared with Zotero, and only what differs is written. So doing it twice changes nothing.
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.db import db_session, rebuild_fts, resolve_upload
from app.language import say
from app.services import codes, highlights, zotero
from app.services.citations.identify import relink
from app.services.documents import sha256
from app.services.ingestor import ensure_thinker, make_bib_key, name_tokens, slugify
from app.services.llm_provider import get_settings
from app.services.zotero import Folders, Item, Library

# Columns of `works` that come from Zotero, with the name the user knows them by.
FIELDS = {
    "title": "título", "year": "ano", "venue": "editora ou revista", "work_type": "tipo", "language": "idioma",
    "bib_key": "chave", "doi": "DOI", "url": "endereço", "abstract": "resumo", "tags_json": "etiquetas",
}


def _free(conn: sqlite3.Connection, column: str, wanted: str, item: Item, work_id: int) -> str:
    """`bib_key` and `slug` are unique; when another work has this one, the item's key makes it different."""
    taken = conn.execute(f"SELECT 1 FROM works WHERE {column} = ? AND id != ?", (wanted, work_id)).fetchone()
    return f"{wanted}-{item.key.lower()}" if taken else wanted


class _Adoptable:
    """Works that came by PDF, BibTeX or OpenAlex: an item for the same work joins it instead of duplicating it."""

    def __init__(self, conn: sqlite3.Connection):
        self.works = [
            {**dict(r), "authors": [a[0] for a in conn.execute("SELECT author_name FROM work_authors WHERE work_id = ?", (r["id"],))]}
            for r in conn.execute("SELECT id, bib_key, doi, title, year FROM works WHERE zotero_key = ''").fetchall()
        ]

    def take(self, item: Item) -> Optional[int]:
        for w in self.works:
            if self._same(w, item):
                self.works.remove(w)
                return int(w["id"])
        return None

    @staticmethod
    def _same(w: Dict[str, Any], item: Item) -> bool:
        if item.citation_key and w["bib_key"] == item.citation_key:
            return True
        if item.doi and w["doi"].lower() == item.doi.lower():
            return True
        if slugify(w["title"]) != slugify(item.title) or (w["year"] and item.year and w["year"] != item.year):
            return False
        # With the same title and year a surname is enough: given names typed by hand often differ.
        mine, theirs = ({t[-1] for n in names if (t := name_tokens(n))} for names in (w["authors"], [n for n, _ in item.creators]))
        return not mine or not theirs or bool(mine & theirs)


# --------------------------------------------------------------------------- one work


def _sync_authors(conn: sqlite3.Connection, work_id: int, item: Item) -> bool:
    before = conn.execute("SELECT thinker_id, author_name, role FROM work_authors WHERE work_id = ? ORDER BY author_order, id", (work_id,)).fetchall()
    if [(r["author_name"], r["role"]) for r in before] == item.creators:
        return False
    conn.execute("DELETE FROM work_authors WHERE work_id = ?", (work_id,))
    for order, (name, role) in enumerate(item.creators):
        conn.execute(
            "INSERT INTO work_authors (work_id, thinker_id, author_name, author_order, role) VALUES (?, ?, ?, ?, ?)",
            (work_id, ensure_thinker(conn, name), name, order, role),
        )
    drop_unused_authors(conn, [r["thinker_id"] for r in before])
    return True


def drop_unused_authors(conn: sqlite3.Connection, thinker_ids: Iterable[Optional[int]]) -> None:
    """Removes authors left with no work, citation, current or memo."""
    for thinker_id in set(thinker_ids) - {None}:
        conn.execute(
            """DELETE FROM thinkers WHERE id = :t
                 AND NOT EXISTS (SELECT 1 FROM work_authors WHERE thinker_id = :t)
                 AND NOT EXISTS (SELECT 1 FROM citation_events WHERE cited_thinker_id = :t)
                 AND NOT EXISTS (SELECT 1 FROM school_members WHERE thinker_id = :t)
                 AND NOT EXISTS (SELECT 1 FROM memos_essays WHERE :t IN (source_thinker_id, target_thinker_id))""",
            {"t": thinker_id},
        )


def _was_changed(conn: sqlite3.Connection, doc: sqlite3.Row, file: Path) -> bool:
    """Whether a file already read is different now. When only its date is, the new date is noted."""
    stat = file.stat()
    if (stat.st_size, stat.st_mtime_ns) == (doc["size"], doc["mtime"]):
        return False
    if sha256(file) != doc["sha256"]:
        return True
    conn.execute("UPDATE documents SET mtime = ? WHERE id = ?", (stat.st_mtime_ns, doc["id"]))
    return False


def _sync_files(conn: sqlite3.Connection, work_id: int, item: Item, where: Folders) -> bool:
    def rows() -> Dict[str, sqlite3.Row]:
        return {r["zotero_key"]: r for r in conn.execute("SELECT * FROM documents WHERE work_id = ? AND source = 'zotero' ORDER BY id", (work_id,))}

    before, changed = rows(), False
    for key in before.keys() - {f.key for f in item.files}:
        conn.execute("DELETE FROM documents WHERE id = ?", (before[key]["id"],))
        changed = True
    for f in item.files:
        file = zotero.attachment_path(where, f.key, f.path)
        missing = not (file and file.is_file())
        doc = before.get(f.key)
        if not doc:
            # An attachment moved to another item in Zotero is still under the old work here.
            conn.execute("DELETE FROM documents WHERE zotero_key = ?", (f.key,))
            conn.execute(
                "INSERT INTO documents (work_id, source, zotero_key, path, format, missing) VALUES (?, 'zotero', ?, ?, ?, ?)",
                (work_id, f.key, f.path, f.format, missing),
            )
            changed = True
            continue
        status = doc["status"]
        if status == "stored" and doc["size"] and not missing and _was_changed(conn, doc, file):  # an EPUB opened without reading its citations
            conn.execute("DELETE FROM pages WHERE document_id = ?", (doc["id"],))
            conn.execute("UPDATE documents SET size = 0 WHERE id = ?", (doc["id"],))
        if status == "read" and doc["is_main"] and not missing and _was_changed(conn, doc, file):
            status = "pending"
        if (f.path, f.format, missing, status) != (doc["path"], doc["format"], doc["missing"], doc["status"]):
            conn.execute("UPDATE documents SET path = ?, format = ?, missing = ?, status = ? WHERE id = ?", (f.path, f.format, missing, status, doc["id"]))
            changed = True

    if not conn.execute("SELECT 1 FROM documents WHERE work_id = ? AND is_main = 1", (work_id,)).fetchone():
        main = conn.execute(
            "SELECT id FROM documents WHERE work_id = ? AND format IN ('pdf', 'epub') ORDER BY missing, format != 'pdf', source = 'upload', id LIMIT 1", (work_id,)
        ).fetchone()
        if main:
            conn.execute("UPDATE documents SET is_main = 1, status = 'pending' WHERE id = ?", (main["id"],))
    return changed


def _prefer_file_in_zotero(conn: sqlite3.Connection, work_id: int, item: Item, where: Folders) -> List[Path]:
    """
    An adopted work may have an uploaded copy of the very PDF that is in Zotero. Zotero's file takes its
    place, with the citations already read, and the copy (in data/pdfs) is returned to be deleted.
    If they differ, the copy stays, but the citations are read again from Zotero's file.
    """
    for up in conn.execute("SELECT * FROM documents WHERE work_id = ? AND source = 'upload'", (work_id,)).fetchall():
        copy = resolve_upload(up["path"])
        for f in item.files:
            file = zotero.attachment_path(where, f.key, f.path)
            if copy and file and file.is_file() and file.stat().st_size == copy.stat().st_size and (digest := sha256(file)) == sha256(copy):
                stat = file.stat()
                conn.execute(
                    """UPDATE documents SET source = 'zotero', zotero_key = ?, path = ?, format = ?, size = ?, mtime = ?, sha256 = ? WHERE id = ?""",
                    (f.key, f.path, f.format, stat.st_size, stat.st_mtime_ns, digest, up["id"]),
                )
                return [copy]
        if any((file := zotero.attachment_path(where, f.key, f.path)) and file.is_file() for f in item.files if f.format == "pdf"):
            conn.execute("UPDATE documents SET is_main = 0, status = 'stored' WHERE id = ?", (up["id"],))
    return []


def _sync_highlights(conn: sqlite3.Connection, work_id: int, item: Item, library: Library) -> bool:
    documents = {r["zotero_key"]: r["id"] for r in conn.execute("SELECT id, zotero_key FROM documents WHERE work_id = ? AND source = 'zotero'", (work_id,))}
    wanted = {
        key: {**a, "document_id": documents[f.key]}
        for f in item.files
        for key, a in highlights.overlay(conn, f.key, {a["zotero_key"]: a for a in library.annotations(f.item_id)}).items()
    }
    before = {
        r["zotero_key"]: dict(r)
        for r in conn.execute("SELECT h.* FROM highlights h JOIN documents d ON d.id = h.document_id WHERE d.work_id = ?", (work_id,))
    }
    changed = False
    for key in before.keys() - wanted.keys():
        conn.execute("DELETE FROM highlights WHERE id = ?", (before[key]["id"],))
        changed = True
    for key, h in wanted.items():
        if key in before:
            if any(before[key][k] != v for k, v in h.items()):
                conn.execute(f"UPDATE highlights SET {', '.join(f'{k} = ?' for k in h)} WHERE id = ?", [*h.values(), before[key]["id"]])
                changed = True
        else:
            conn.execute("DELETE FROM highlights WHERE zotero_key = ?", (key,))  # it may have been under another work
            conn.execute(f"INSERT INTO highlights ({', '.join(h)}) VALUES ({', '.join('?' * len(h))})", list(h.values()))
            changed = True
    return changed


def _sync_collections(conn: sqlite3.Connection, work_id: int, item: Item, library: Library) -> bool:
    wanted = library.collections_of(item)
    if [r[0] for r in conn.execute("SELECT collection_key FROM collection_works WHERE work_id = ? ORDER BY collection_key", (work_id,))] == wanted:
        return False
    conn.execute("DELETE FROM collection_works WHERE work_id = ?", (work_id,))
    conn.executemany("INSERT INTO collection_works (collection_key, work_id) VALUES (?, ?)", [(key, work_id) for key in wanted])
    return True


def _sync_collection_tree(conn: sqlite3.Connection, library: Library) -> None:
    """The collections that hold our works, and those above them."""
    by_key = {c["key"]: c for c in library.collections}
    wanted: Dict[str, Any] = {}
    for (key,) in conn.execute("SELECT DISTINCT collection_key FROM collection_works").fetchall():
        while key in by_key and key not in wanted:
            wanted[key] = (by_key[key]["name"], by_key[key]["parent_key"])
            key = by_key[key]["parent_key"]
    if {r["key"]: (r["name"], r["parent_key"]) for r in conn.execute("SELECT * FROM collections")} != wanted:
        conn.execute("DELETE FROM collections")
        conn.executemany("INSERT INTO collections (key, name, parent_key) VALUES (?, ?, ?)", [(k, *v) for k, v in wanted.items()])


# --------------------------------------------------------------------------- many works


class _Run:
    def __init__(self, conn: sqlite3.Connection, library: Library):
        self.conn = conn
        self.library = library
        self.where = zotero.folders(get_settings(conn))
        self.adoptable = _Adoptable(conn)
        self.added: List[Dict[str, Any]] = []
        self.updated: List[Dict[str, Any]] = []
        self.unchanged = 0
        self.copies_to_delete: List[Path] = []

    def work(self, item: Item, reading_only: bool = False) -> None:
        """`reading_only` is for a work that has no file here yet: of the others the user has already said, or changed, what is wanted."""
        conn = self.conn
        columns = f"id, held, {', '.join(FIELDS)}"  # not the full text, which is large
        # Repeating `!= ''` is what lets SQLite use the index, which leaves the empty keys out.
        row = conn.execute(f"SELECT {columns} FROM works WHERE zotero_key = ? AND zotero_key != ''", (item.key,)).fetchone()
        changes: List[str] = []
        if not row and (adopted := self.adoptable.take(item)):
            conn.execute("UPDATE works SET zotero_key = ? WHERE id = ?", (item.key, adopted))
            self.copies_to_delete += _prefer_file_in_zotero(conn, adopted, item, self.where)
            row = conn.execute(f"SELECT {columns} FROM works WHERE id = ?", (adopted,)).fetchone()
            changes.append("ligação com o Zotero")

        work_id = row["id"] if row else 0
        author = item.creators[0][0] if item.creators else ""
        values = {
            **{f: getattr(item, f) for f in ("title", "year", "venue", "work_type", "language", "doi", "url", "abstract")},
            "bib_key": _free(conn, "bib_key", item.citation_key or make_bib_key(author, item.year, item.title), item, work_id),
            "tags_json": json.dumps(item.tags, ensure_ascii=False),
        }
        if row:
            different = {k: v for k, v in values.items() if row[k] != v}
            changes += [FIELDS[k] for k in different]
        else:
            different = {
                **values,
                "zotero_key": item.key,
                "slug": _free(conn, "slug", slugify(f"{item.title}-{item.year}"), item, 0),
                "read_status": "unread",
                "added_at": f"{datetime.now():%Y-%m-%d}",
            }
        held = int(bool(item.files) or bool(work_id and conn.execute("SELECT 1 FROM documents WHERE work_id = ?", (work_id,)).fetchone()))
        if not row or row["held"] != held:
            different["held"] = held
        if row:
            if different:
                conn.execute(f"UPDATE works SET {', '.join(f'{k} = ?' for k in different)} WHERE id = ?", (*different.values(), work_id))
        else:
            work_id = conn.execute(
                f"INSERT INTO works ({', '.join(different)}) VALUES ({', '.join('?' * len(different))})", list(different.values())
            ).lastrowid

        if reading_only and not conn.execute("SELECT 1 FROM documents WHERE work_id = ?", (work_id,)).fetchone():
            conn.execute("UPDATE works SET reading_only = 1 WHERE id = ?", (work_id,))

        if _sync_authors(conn, work_id, item):
            changes.append("autores")
        if _sync_files(conn, work_id, item, self.where):
            changes.append("arquivos")
        if _sync_highlights(conn, work_id, item, self.library):
            changes.append("destaques")
        if _sync_collections(conn, work_id, item, self.library):
            changes.append("coleções")

        entry = {"work_id": work_id, "title": item.title}
        if not row:
            self.added.append(entry)
        elif changes:
            self.updated.append({**entry, "changes": [say(c) for c in changes]})
        else:
            self.unchanged += 1
            return
        rebuild_fts(conn, work_id)

    def result(self) -> Dict[str, Any]:
        """The works no longer in Zotero are only reported: here they may have citations, hypotheses and notes."""
        gone = [
            dict(r)
            for r in self.conn.execute("SELECT id AS work_id, title, zotero_key FROM works WHERE zotero_key != '' ORDER BY title COLLATE NOCASE")
            if r["zotero_key"] not in self.library.by_key
        ]
        self.conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('zotero_synced_at', ?)", (f"{datetime.now():%Y-%m-%d %H:%M}",))
        return {"added": self.added, "updated": self.updated, "unchanged": self.unchanged, "gone": gone}


def _run(choose: Any) -> Dict[str, Any]:
    with highlights.mirror_lock:
        with db_session() as conn:
            run = _Run(conn, zotero.open_library(get_settings(conn), fresh=True))
            for item, reading_only in choose(conn, run.library):
                run.work(item, reading_only)
            _sync_collection_tree(conn, run.library)
            codes.absorb(conn, run.library)
            relink(conn)
            result = run.result()
        for copy in run.copies_to_delete:  # only now that the change is saved
            try:
                copy.unlink(missing_ok=True)
            except OSError:  # open in another program
                pass
        return result


def import_from_zotero(item_keys: List[str], collection_keys: List[str], reading_only: bool = False) -> Dict[str, Any]:
    """
    Brings the chosen items, and every item of the chosen collections, which from now on are followed. With `reading_only`, the
    citations of the new works are not read, nor those of what comes later to these collections.
    """

    def choose(conn: sqlite3.Connection, library: Library) -> List[Tuple[Item, bool]]:
        names = {c["key"]: c["name"] for c in library.collections}
        unknown = [k for k in collection_keys if k not in names] + [k for k in item_keys if k not in library.by_key]
        if unknown:
            raise zotero.ZoteroError("O que você escolheu não está mais no Zotero. Atualize a página.")
        chosen = {i.key: i for k in collection_keys for i in library.in_collection(k)}
        chosen.update((k, library.by_key[k]) for k in item_keys)
        for key in collection_keys:
            conn.execute("INSERT OR REPLACE INTO zotero_collections (key, name, reading_only) VALUES (?, ?, ?)", (key, names[key], reading_only))
        for key in chosen:
            conn.execute("DELETE FROM zotero_ignored WHERE item_key = ?", (key,))
        return [(item, reading_only) for item in chosen.values()]

    return _run(choose)


def synchronise() -> Dict[str, Any]:
    """Updates every work that came from Zotero, and brings what was added to the followed collections."""

    def choose(conn: sqlite3.Connection, library: Library) -> List[Tuple[Item, bool]]:
        for c in library.collections:
            conn.execute("UPDATE zotero_collections SET name = ? WHERE key = ? AND name != ?", (c["name"], c["key"], c["name"]))
        ignored = {r[0] for r in conn.execute("SELECT item_key FROM zotero_ignored")}
        followed = conn.execute("SELECT key, reading_only FROM zotero_collections ORDER BY key").fetchall()
        inside = [(i, r["reading_only"]) for r in followed for i in library.in_collection(r["key"]) if i.key not in ignored]
        cited = {i.key for i, reading_only in inside if not reading_only}  # one collection that wants the citations is enough
        chosen = {i.key: (i, i.key not in cited) for i, _ in inside}
        for r in conn.execute("SELECT zotero_key FROM works WHERE zotero_key != ''"):
            if r[0] in library.by_key:
                chosen[r[0]] = (library.by_key[r[0]], False)  # it is here: what is wanted of it was said when it came
        return list(chosen.values())

    return _run(choose)
