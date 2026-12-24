"""The files of each work: where they are, and the queue that reads their citations.

The queue is the `status` column of `documents`, so it survives closing the program: what was
pending, or half read, is picked up again when it opens. Of a work that is only to be read (`works.reading_only`)
the queue takes the text, which the search and the tablet need, and leaves the citations.
"""

import hashlib
import json
import logging
import multiprocessing
import signal
import sqlite3
import threading
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from app.db import db_session, resolve_upload
from app.services import zotero
from app.services.citations.identify import zotero_index
from app.services.epub import read_epub
from app.services.ingestor import READABLE, parse_document, store_reading
from app.services.llm_provider import get_settings
from app.services.pages import save_pages

log = logging.getLogger(__name__)
PARSE_SECONDS = 600  # a book of 400 pages takes from 2 to 5


def resolve_document(conn: sqlite3.Connection, doc: sqlite3.Row) -> Optional[Path]:
    """The file to read, or None when it is not there. To delete a file, use `resolve_upload`."""
    if doc["source"] == "upload":
        return resolve_upload(doc["path"])
    file = zotero.attachment_path(zotero.folders(get_settings(conn)), doc["zotero_key"], doc["path"])
    return file if file and file.is_file() else None


def size_of(doc: sqlite3.Row) -> int:
    """The size of a file. The database does not say it of one that did not come from Zotero and was never read here."""
    file = None if doc["size"] or doc["source"] != "upload" else resolve_upload(doc["path"])
    return file.stat().st_size if file else doc["size"]


def sha256(file: Path) -> str:
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_document(document_id: int, parse: Callable[[Path, bool], Dict[str, Any]] = parse_document, cites: bool = True) -> Dict[str, Any]:
    """
    Reads a PDF or an EPUB and replaces the citations of its work with the ones found in it. It becomes the main file. Without
    `cites`, only its text is read, and the work stays as one that is only to be read.
    """
    with db_session() as conn:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        if not doc:
            raise ValueError("Este arquivo não está mais no acervo.")
        file = resolve_document(conn, doc)
    if not file:
        raise ValueError("O arquivo não está no caminho indicado.")
    if doc["format"] not in READABLE:
        raise ValueError("Só leio citações de PDF e de EPUB.")
    # Nothing is locked while the file is read, which can take several seconds.
    stat = file.stat()
    digest = sha256(file)
    try:
        parsed = parse(file, cites)
    except ValueError:
        raise
    except Exception as e:  # a damaged file can fail in many ways
        raise ValueError(f"Não consegui ler o arquivo: {e}") from e

    with db_session() as conn:
        zotero_index(conn)  # opening Zotero takes a while, so it happens before the database is locked to write
    with db_session() as conn:
        work_id = doc["work_id"]
        done = conn.execute(
            "UPDATE documents SET status = 'read', error = '', missing = 0, size = ?, mtime = ?, sha256 = ? WHERE id = ?",
            (stat.st_size, stat.st_mtime_ns, digest, document_id),
        )
        if not done.rowcount:
            raise ValueError("A obra foi excluída durante a leitura.")
        conn.execute(
            """UPDATE documents SET is_main = (id = :d), status = CASE WHEN id != :d AND status IN ('pending', 'error') THEN 'stored' ELSE status END
               WHERE work_id = :w""",
            {"d": document_id, "w": work_id},
        )
        stats = store_reading(conn, work_id, document_id, parsed)
    from app.services import ai_queue  # which imports this module

    ai_queue.start()
    return stats


def open_epub(document_id: int) -> None:
    """Keeps the text of an EPUB whose citations were not read, which is all the reader needs to show it."""
    with db_session() as conn:
        doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
        file = resolve_document(conn, doc)
    if not file:
        raise ValueError("O arquivo não está no caminho indicado.")
    stat, digest, parsed = file.stat(), sha256(file), read_epub(file)
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM pages WHERE document_id = ?", (document_id,)).fetchone():
            return  # it was read meanwhile
        save_pages(conn, document_id, parsed["pages"])
        conn.execute(
            "UPDATE documents SET outline_json = ?, size = ?, mtime = ?, sha256 = ? WHERE id = ?",
            (json.dumps(parsed["outline"], ensure_ascii=False), stat.st_size, stat.st_mtime_ns, digest, document_id),
        )


# --------------------------------------------------------------------------- the queue

_lock = threading.Lock()
_thread: Optional[threading.Thread] = None
_pool: Any = None  # one process that parses files, alive while there is a queue


def _ignore_ctrl_c() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the server closes this process itself


def _parse_apart(file: Path, cites: bool = True) -> Dict[str, Any]:
    """Parses in another process: in this one it would make every screen slow."""
    global _pool
    if _pool is None:
        _pool = multiprocessing.get_context("spawn").Pool(1, _ignore_ctrl_c)
    try:
        return _pool.apply_async(parse_document, (file, cites)).get(PARSE_SECONDS)
    except multiprocessing.TimeoutError as e:
        stop_parsing()
        raise ValueError("A leitura deste arquivo demorou demais e foi interrompida.") from e


def stop_parsing() -> None:
    global _pool
    pool, _pool = _pool, None
    if pool:
        pool.terminate()


def is_paused(conn: sqlite3.Connection) -> bool:
    return bool(conn.execute("SELECT 1 FROM app_settings WHERE key = 'reading_paused' AND value = '1'").fetchone())


def _next() -> Optional[Tuple[int, bool]]:
    """Takes a document from the queue, and whether its citations are wanted. Those without them come first, as each takes a moment. None ends the thread, under the lock so that `start_reading` cannot miss it."""
    global _thread
    with _lock:
        with db_session() as conn:
            row = None if is_paused(conn) else conn.execute(
                """SELECT d.id, w.reading_only FROM documents d JOIN works w ON w.id = d.work_id
                   WHERE d.status = 'pending' AND d.missing = 0 ORDER BY w.reading_only DESC, d.id LIMIT 1"""
            ).fetchone()
            if row:
                conn.execute("UPDATE documents SET status = 'reading' WHERE id = ?", (row["id"],))
                return int(row["id"]), not row["reading_only"]
        stop_parsing()
        _thread = None
        return None


def _work_through_queue() -> None:
    while (taken := _next()) is not None:
        document_id, cites = taken
        try:
            read_document(document_id, _parse_apart, cites)
        except Exception as e:
            if not isinstance(e, ValueError):
                log.exception("reading document %s", document_id)
            with db_session() as conn:
                conn.execute("UPDATE documents SET status = 'error', error = ? WHERE id = ?", (str(e) or type(e).__name__, document_id))


def start_reading() -> None:
    """Reads what is in the queue, in the background. Does nothing if that is already happening."""
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_work_through_queue, name="reading", daemon=True)
            _thread.start()


def resume_reading() -> None:
    """When the program opens: whatever was being read when it closed goes back to the queue."""
    with db_session() as conn:
        conn.execute("UPDATE documents SET status = 'pending' WHERE status = 'reading'")
    start_reading()


def set_paused(paused: bool) -> None:
    with db_session() as conn:
        conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('reading_paused', ?)", ("1" if paused else "0",))
    if not paused:
        start_reading()


def retry_errors() -> None:
    with db_session() as conn:
        conn.execute("UPDATE documents SET status = 'pending', error = '' WHERE status = 'error'")
    start_reading()


def read_again(work_ids: Sequence[int]) -> int:
    """Puts the main files of these works in the queue, to have their citations read, and says how many went. Those whose file is not there stay as they are."""
    with db_session() as conn:
        docs = conn.execute(
            "SELECT * FROM documents WHERE is_main = 1 AND status != 'reading' AND work_id IN (SELECT value FROM json_each(?))", (json.dumps(list(work_ids)),)
        ).fetchall()
        docs = [d for d in docs if d["format"] in READABLE and resolve_document(conn, d)]
        conn.executemany("UPDATE documents SET status = 'pending', error = '', missing = 0 WHERE id = ?", [(d["id"],) for d in docs])
        conn.executemany("UPDATE works SET reading_only = 0 WHERE id = ?", [(d["work_id"],) for d in docs])
    start_reading()
    return len(docs)


def progress(conn: sqlite3.Connection) -> Dict[str, Any]:
    counts = dict(conn.execute("SELECT status, COUNT(*) FROM documents WHERE is_main = 1 AND missing = 0 GROUP BY status").fetchall())
    reading = conn.execute("SELECT w.title FROM documents d JOIN works w ON w.id = d.work_id WHERE d.status = 'reading'").fetchone()

    def files(condition: str) -> list:
        return [
            dict(r)
            for r in conn.execute(
                f"""SELECT d.id, d.work_id, w.title, d.path, d.error FROM documents d JOIN works w ON w.id = d.work_id
                    WHERE {condition} ORDER BY w.title COLLATE NOCASE"""
            )
        ]

    return {
        "paused": is_paused(conn),
        "reading": reading["title"] if reading else "",
        "waiting": counts.get("pending", 0) + counts.get("reading", 0),
        "read": counts.get("read", 0),
        "errors": files("d.status = 'error'"),
        "missing": files("d.missing = 1"),
    }
