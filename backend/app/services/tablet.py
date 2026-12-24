"""Taking books to the tablet, through the user's Koofr, and which works are there.

The user's own reader, `cotejo-android`, knows how: its `pack/send.py` makes the package of a work, leaves it in Koofr with its
PDF or EPUB, and reads there which books the tablet says that it has. It is used as it is, from its folder and with the Python of this program,
in another process, and it keeps the password of Koofr, which never comes here.

  status   the works that may go, and how each one is; it asks nobody, and says what was known the last time
  look     asks Koofr, and so the tablet
  start    sends works, sends again what changed, or takes works away from Koofr, in the background; `progress` follows it
  asked    the corrections that the user asked for in the tablet, which come from Koofr with the rest, or from a file (`bring`):
           `tablet_requests.py` deals with them

What was last known is in a file, `data/tablet.json`, and not in the database: it is only a copy of what is in Koofr.
"""

import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from app.db import DATA_DIR, ROOT_DIR, db_session
from app.services import tablet_requests
from app.services.documents import size_of

log = logging.getLogger(__name__)

TOOL = Path(os.environ.get("COTEJO_TABLET_DIR", ROOT_DIR.parent / "cotejo-android")) / "pack" / "send.py"
KNOWN = DATA_DIR / "tablet.json"
ACTIONS = ("send", "update", "remove")
NO_PASSWORD = "Falta a senha de aplicativo do Koofr. Na pasta cotejo-android, rode `bun run koofr 20` uma vez."

Row = Dict[str, Any]


class TabletError(ValueError):
    """It cannot be done; the message is for the user."""


# --------------------------------------------------------------------------- the reader's program

_child: Optional[subprocess.Popen] = None


def _run(args: Sequence[str], heard: Callable[[Row], None]) -> Row:
    """Runs it and gives the last thing it said; the others go to `heard`."""
    global _child
    if not TOOL.is_file():
        raise TabletError("Não encontrei a pasta cotejo-android, ao lado da pasta do Cotejo. É o programa que prepara os livros para o tablet.")
    child = subprocess.Popen(
        [sys.executable, str(TOOL), "--program", *args], cwd=TOOL.parents[1], env={**os.environ, "COTEJO_DIR": str(ROOT_DIR), "PYTHONUTF8": "1"},
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    problems: List[str] = []
    last: Row = {}
    with child:
        _child = child
        listening = threading.Thread(target=lambda: problems.extend(child.stderr), daemon=True)  # or it would stop when nobody reads what it says
        listening.start()
        for line in child.stdout:
            if last:
                heard(last)
            last = json.loads(line)
        listening.join()
    _child = None
    if last.get("unknown"):
        raise TabletError(NO_PASSWORD)
    if "error" in last:
        raise TabletError(last["error"])
    if "koofr" not in last:
        log.error("send.py ended without an answer: %s", "".join(problems)[-2000:])
        raise TabletError("O programa que fala com o Koofr parou no meio. Tente de novo.")
    return last


def stop() -> None:
    if _child:
        _child.terminate()


# --------------------------------------------------------------------------- what is known


def _known() -> Row:
    try:
        return json.loads(KNOWN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"koofr": [], "tablet": None, "looked_at": ""}


def _write(known: Row) -> None:
    new = KNOWN.with_suffix(".new")
    new.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")
    new.replace(KNOWN)


def _keep(said: Row) -> None:
    _write({**_known(), "koofr": said["koofr"], "tablet": said["tablet"], "looked_at": f"{datetime.now():%Y-%m-%d %H:%M}"})
    if said.get("requests"):
        bring(said["requests"])


def asked() -> Row:
    return _known().get("requests") or {"at": "", "requests": []}


def bring(said: Any) -> None:
    """Takes what the tablet asked for, unless it is older than what is here: each time it says all that it was not answered."""
    try:
        new = tablet_requests.understood(said)
    except ValueError as e:
        raise TabletError(str(e))
    if new["at"] >= asked()["at"]:
        _write({**_known(), "requests": new})
    with db_session() as conn:
        tablet_requests.forget(conn, asked())


def _of(books: Sequence[Row], doc: Row) -> Optional[Row]:
    """The book that is this file: the same attachment of Zotero or, in one that did not come from there, one of the same size."""
    if doc["zotero_key"]:
        return next((b for b in books if b["attachment"] == doc["zotero_key"]), None)
    return next((b for b in books if not b["attachment"] and b["size"] == doc["size"]), None)


def status(conn: sqlite3.Connection) -> Row:
    """`state` is `here` (in the tablet), `behind` (there, but Koofr has something newer), `waiting` (only in Koofr) or empty."""
    known = _known()
    there = (known["tablet"] or {}).get("books", [])
    works = []
    for r in conn.execute(
        """SELECT w.id, w.title, w.year, (SELECT group_concat(author_name, '; ') FROM work_authors WHERE work_id = w.id) AS author, d.zotero_key, d.size, d.source, d.path
           FROM works w JOIN documents d ON d.work_id = w.id AND d.is_main = 1 WHERE d.format IN ('pdf', 'epub') AND d.status = 'read' ORDER BY w.title COLLATE NOCASE"""
    ):
        r = {**r, "size": size_of(r)}
        sent, have = _of(known["koofr"], r), _of(there, r)
        state = "" if not sent and not have else "waiting" if not have else "behind" if sent and have["made"] < sent["made"] else "here"
        works.append({**{k: r[k] for k in ("id", "title", "author", "year")}, "size": r["size"], "state": state, "sent_at": _local(sent["made"]) if sent else ""})
    return {
        "tool": TOOL.is_file(), "looked_at": known["looked_at"], "told_at": _local(known["tablet"]["at"]) if known["tablet"] else "",
        "works": works, "used": sum(b["bytes"] for b in known["koofr"]), "progress": progress(),
        "asked": tablet_requests.waiting(conn, asked()),
    }


def _local(at: str) -> str:
    return f"{datetime.fromisoformat(at.replace('Z', '+00:00')).astimezone():%Y-%m-%d %H:%M}"


# --------------------------------------------------------------------------- doing

_lock = threading.Lock()
_nothing: Row = {"running": False, "action": "", "work": 0, "title": "", "done": 0, "total": 0, "part": 0, "error": "", "sent": [], "failed": []}
_progress: Row = dict(_nothing)


def progress() -> Row:
    return dict(_progress)


def look() -> None:
    """If something is being sent, what is known then comes at the end of it."""
    if not _lock.acquire(blocking=False):
        return
    try:
        _keep(_run(["look"], lambda said: None))
    finally:
        _lock.release()


def start(action: str, works: Sequence[int]) -> Row:
    global _progress
    if action not in ACTIONS or (action != "update" and not works):
        raise TabletError("Escolha as obras.")
    if not _lock.acquire(timeout=30):  # a `look` takes some seconds
        raise TabletError("Já há livros sendo enviados. Espere terminar.")
    _progress = {**_nothing, "running": True, "action": action, "total": len(works)}
    threading.Thread(target=_work, args=(action, [str(w) for w in works]), daemon=True).start()
    return progress()


def _work(action: str, works: List[str]) -> None:
    global _progress

    def heard(said: Row) -> None:
        global _progress
        _progress = {**_progress, **said}

    end: Row = {}
    try:
        said = _run([action, *works], heard)
        _keep(said)
        end = {"sent": said["sent"], "failed": [{k: f[k] for k in ("work", "title", "what")} for f in said["failed"]]}
    except TabletError as e:
        end = {"error": str(e)}
    except Exception:
        log.exception("taking works to the tablet")
        end = {"error": "Algo falhou ao falar com o programa do tablet. Tente de novo."}
    finally:
        _lock.release()
        _progress = {**_nothing, "action": action, **end}
