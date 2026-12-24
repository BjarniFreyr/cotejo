"""The notes the language model has yet to read, one at a time, in the background.

What is left is in the database (`notes.ai_read = 0`), so closing the program loses nothing. It runs while the
setting `ai_review` is on, from the notes with doubtful citations to the others. When the model stops
answering, it waits for the user, and says why. It also waits while the user is translating.
"""

import base64
import logging
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.db import db_session
from app.services import ai_reader, ai_review, pdf, translation
from app.services.citations.identify import zotero_index
from app.services.citations.references import IBID_RE
from app.services.documents import resolve_document
from app.services.llm_provider import AIError, AIUnavailable, ai_enabled, ask_json, get_settings, installed_models, wake
from app.services.pages import load_pages

log = logging.getLogger(__name__)
GIVE_UP = 3  # failures in a row
MAX_PICTURES = 3

_lock = threading.Lock()
_thread: Optional[threading.Thread] = None
_stopping = threading.Event()
_problem = ""  # why it stopped, for the user
_sight: Dict[str, bool] = {}  # whether each model sees pictures
_first = 0  # the work the user asked for before the others

WAITING = """FROM notes n JOIN documents d ON d.id = n.document_id JOIN works w ON w.id = d.work_id WHERE n.ai_read = 0 AND d.is_main = 1 AND d.status = 'read'"""


def is_on(conn: sqlite3.Connection) -> bool:
    cfg = get_settings(conn)
    return ai_enabled(cfg) and cfg["ai_review"] == "1"


def _sees(cfg: Dict[str, str]) -> bool:
    name = cfg["llm_model"]
    if name not in _sight and (models := installed_models(cfg["ollama_base_url"])):
        _sight[name] = any(m["sees"] for m in models if m["name"] in (name, f"{name}:latest"))
    return _sight.get(name, False)


def _pictures(note: sqlite3.Row, file: Path) -> List[str]:
    """The note as it is on the paper: one picture for each page it is on."""
    parts = [(note["start_page"], note["start_pos"], note["end_pos"])] if note["start_page"] == note["end_page"] else [
        (n, note["start_pos"] if n == note["start_page"] else None, note["end_pos"] if n == note["end_page"] else None) for n in range(note["start_page"], note["end_page"] + 1)
    ]
    found = []
    for num, start, end in parts[:MAX_PICTURES]:
        with db_session() as conn:
            page = load_pages(conn, note["document_id"], num, num)[0]
        words = [w for w in page.words if w.end > (page.body_start if start is None else start) and w.start < (page.body_end if end is None else end)]
        if words:
            margin = max(w.y1 - w.y0 for w in words) * 0.4
            box = (min(w.x0 for w in words) - margin, min(w.y0 for w in words) - margin, max(w.x1 for w in words) + margin, max(w.y1 for w in words) + margin)
            found.append(base64.b64encode(pdf.picture_of(file, num, box)).decode())
    return found


def _next() -> Optional[Dict[str, Any]]:
    """The next note to read; None ends the thread, under the lock so that `start` cannot miss it."""
    global _thread
    with _lock:
        with db_session() as conn:
            row = None if _stopping.is_set() or not is_on(conn) else conn.execute(
                f"""SELECT n.*, d.work_id, d.format {WAITING}
                    ORDER BY d.work_id = ? DESC, EXISTS (SELECT 1 FROM citation_events WHERE note_id = n.id AND confidence = 'low' AND review = '') DESC, d.id, n.id LIMIT 1""",
                (_first,),
            ).fetchone()
            if row:
                doc = conn.execute("SELECT * FROM documents WHERE id = ?", (row["document_id"],)).fetchone()
                return {"note": row, "cfg": get_settings(conn), "file": resolve_document(conn, doc) if row["format"] == "pdf" else None}
        _thread = None
        return None


def _says_nothing(text: str) -> bool:
    """`Ibid., p. 5.`: what it is depends on other notes, and there is nothing to ask."""
    text = text.strip()
    ibid = IBID_RE.match(text)
    return sum(c.isalpha() for c in text[ibid.end() if ibid else 0:]) < (12 if ibid else 4)


def _read(job: Dict[str, Any]) -> None:
    note, cfg, answer = job["note"], job["cfg"], '{"sources": [{"form": "ibid"}]}'
    if not _says_nothing(note["text"]):
        answer = ask_json(cfg, ai_reader.messages(note["text"]), ai_reader.SCHEMA)
        pictures: List[str] = []
        if job["file"] and ai_reader.is_damaged(note["text"]) and _sees(cfg):
            try:
                pictures = _pictures(note, job["file"])
            except Exception:  # the file may have changed since it was read; the text is still here
                log.exception("picture of note %s", note["id"])
        if pictures:
            answer = ai_reader.fuller(answer, ask_json(cfg, ai_reader.messages(note["text"], pictures), ai_reader.SCHEMA), note["text"])
    with db_session() as conn:
        zotero_index(conn)  # opening Zotero takes a while, so it happens before the database is locked to write
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO ai_answers (key, answer, model, created_at) VALUES (?, ?, ?, ?)",
            (ai_reader.key_of(note["text"]), answer, cfg["llm_model"], f"{datetime.now():%Y-%m-%d %H:%M:%S}"),
        )
        if conn.execute("UPDATE notes SET ai_read = 1 WHERE id = ?", (note["id"],)).rowcount:  # the work may have been read again meanwhile
            ai_review.update_opinions(conn, note["work_id"], [note["id"]])


def _work_through_queue() -> None:
    global _problem, _thread
    failures = 0
    with db_session() as conn:
        cfg = get_settings(conn)
    wake(cfg)  # here and not at each note: one the user closes meanwhile stays closed
    while job := _next():
        while translation.resting() and not _stopping.wait(1):
            pass
        if _stopping.is_set():
            continue  # `_next` ends it
        try:
            _read(job)
            failures = 0
            continue
        except AIUnavailable as e:
            _problem = str(e)
        except Exception as e:
            if not isinstance(e, AIError):
                log.exception("note %s", job["note"]["id"])
            failures += 1
            with db_session() as conn:
                conn.execute("UPDATE notes SET ai_read = -1 WHERE id = ?", (job["note"]["id"],))
            if failures < GIVE_UP:
                continue
            _problem = str(e) or type(e).__name__
            with db_session() as conn:  # it was not the notes that were wrong
                conn.execute("UPDATE notes SET ai_read = 0 WHERE ai_read = -1")
        with _lock:
            _thread = None
        return


def start(first_work: int = 0) -> None:
    """Reads what is waiting, in the background. Does nothing if that is already happening, or if it is off."""
    global _thread, _problem, _first
    with db_session() as conn:
        if not is_on(conn):
            return
    with _lock:
        _first = first_work or _first
        if _thread is None or not _thread.is_alive():
            _problem = ""
            _stopping.clear()
            _thread = threading.Thread(target=_work_through_queue, name="ai", daemon=True)
            _thread.start()


def stop() -> None:
    """When the program closes: the note being read goes back to the queue."""
    _stopping.set()


def progress(conn: sqlite3.Connection) -> Dict[str, Any]:
    on = is_on(conn)
    row = conn.execute(f"SELECT COUNT(*) AS waiting, COUNT(DISTINCT d.work_id) AS works {WAITING}").fetchone() if on else {"waiting": 0, "works": 0}
    return {"on": on, "waiting": row["waiting"], "works": row["works"], "problem": _problem if on else "", "running": bool(on and _thread and _thread.is_alive())}
