"""Sends to Zotero what the user changed in the highlights, through the local API of Zotero 10, which does the saving.

This is the only module that asks Zotero to write, and only annotations and codes: nothing here opens `zotero.sqlite`
or touches a file. Zotero asks the user, once, whether Cotejo may write; until then, and while it is closed, the
changes wait in `highlight_queue`.

Before writing, each highlight is read again, and `highlights.merge` decides what goes. Zotero refuses a change made
over an old version, and a new highlight goes with a key of our own, so that sending twice does not make two.

After the highlights go the codes of items that are not highlights (`item_tag_queue`), and then the note with the
codebook: a code renamed in it before that would come back, as the plugin would find the old name still in use. If a
code that had been deleted is back, the note also waits `SETTLE` seconds: see `codebook.Book.join`.
"""

import json
import logging
import os
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from app.db import db_session
from app.services import codes, highlights
from app.services.codebook import NOTE_TAG
from app.services.highlights import State
from app.services.zotero import highlight_state

log = logging.getLogger(__name__)
URL = os.environ.get("COTEJO_ZOTERO_URL", "http://127.0.0.1:23119")  # another one only for tests
ITEMS = "/api/users/0/items"
BATCH = 50  # the most Zotero takes at a time
WAIT = 15  # seconds before trying again, while Zotero is closed
ASK_SECONDS = 180  # for the user to answer the window of Zotero
APP_NAME = "Cotejo"
TEXT_KINDS = highlights.ON_TEXT
OUR_FIELDS = {
    "kind": "annotationType", "text": "annotationText", "comment": "annotationComment", "color": "annotationColor", "page_label": "annotationPageLabel",
    "sort_index": "annotationSortIndex", "position_json": "annotationPosition",
}

if urlparse(URL).hostname not in {"127.0.0.1", "localhost"}:
    raise RuntimeError("COTEJO_ZOTERO_URL precisa ser deste computador.")


class NotNow(Exception):
    """Nothing can be sent now. `state` is `closed`, `disabled`, `permission` or `error`; the message is for the user."""

    def __init__(self, state: str, message: str):
        super().__init__(message)
        self.state = state


# --------------------------------------------------------------------------- talking to Zotero


def _client(timeout: float = 120) -> httpx.Client:
    return httpx.Client(base_url=URL, timeout=httpx.Timeout(timeout, connect=3), trust_env=False)


def _server(client: httpx.Client) -> str:
    """Which Zotero is open, as each has an id of its own and permission is given by one."""
    try:
        answer = client.get("/api/")
    except httpx.TransportError as e:
        raise NotNow("closed", "O Zotero está fechado. As mudanças são enviadas quando ele abrir.") from e
    server = answer.headers.get("Zotero-Server-ID")
    if answer.status_code == 403:
        raise NotNow("disabled", "O Zotero não está aceitando outros programas. Nele, abra Editar → Configurações → Avançado e marque a opção que permite a outros aplicativos deste computador se comunicarem com o Zotero.")
    if not server:
        raise NotNow("disabled", "Só o Zotero 10 ou mais novo recebe destaques de outros programas.")
    return server


def _setting(conn: sqlite3.Connection, key: str) -> str:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else ""


def _keep(conn: sqlite3.Connection, **values: str) -> None:
    conn.executemany("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", list(values.items()))


def ask_permission() -> None:
    """Has Zotero ask the user whether Cotejo may write. Waits for the answer."""
    with _client(ASK_SECONDS) as client:
        server = _server(client)
        try:
            answer = client.post("/api/local/authorize", json={"appName": APP_NAME}, headers={"Zotero-Server-ID": server})
        except httpx.TimeoutException as e:
            raise NotNow("permission", "O Zotero ficou sem resposta. Procure nele a janela que pergunta se o Cotejo pode gravar.") from e
        except httpx.TransportError as e:
            raise NotNow("closed", "O Zotero fechou antes de responder.") from e
    if answer.status_code == 429:
        raise NotNow("permission", "O Zotero recebeu pedidos demais. Espere um minuto e tente de novo.")
    if answer.status_code == 403:
        raise NotNow("permission", "Você não permitiu que o Cotejo gravasse no Zotero. As mudanças continuam guardadas aqui.")
    if answer.status_code != 200:
        raise NotNow("error", f"O Zotero recusou o pedido (erro {answer.status_code}).")
    with db_session() as conn:
        _keep(conn, zotero_write_key=answer.json()["key"], zotero_write_server=server)
    start_sending()


# --------------------------------------------------------------------------- one highlight, there and here


def _read(data: Dict[str, Any]) -> State:
    """An annotation as Zotero gives it."""
    state = highlight_state(
        data.get("annotationType", "highlight"), data.get("annotationText"), data.get("annotationComment"), data.get("annotationColor"),
        data.get("annotationPageLabel"), data.get("annotationSortIndex"), data.get("annotationPosition"), [t["tag"] for t in data.get("tags", [])],
    )
    return {**state, "deleted": 1} if data.get("deleted") else state


def _fields(state: State, over: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """What to send for a highlight to become this, over what is there."""
    there = _read(over) if over else None
    changed = {
        name: state[column] for column, name in OUR_FIELDS.items()
        if (column != "text" or state["kind"] in TEXT_KINDS) and (not there or not highlights._equal(state, there, [column]))
    }
    if not there or highlights._tags(state) != highlights._tags(there):
        # The list goes whole, and each tag that was there keeps the type it had.
        known = {t["tag"]: t for t in (over or {}).get("tags", [])}
        changed["tags"] = [known.get(tag, {"tag": tag}) for tag in json.loads(state["tags_json"])]
    if there and bool(there.get("deleted")) != bool(state.get("deleted")):
        changed["deleted"] = int(bool(state.get("deleted")))
    return changed


def _plan(q: sqlite3.Row, over: Optional[Dict[str, Any]]) -> Tuple[str, Optional[Dict[str, Any]], Optional[State]]:
    """What to do with a change: ("send", what, how it will be), ("done", None, how it is there) or ("clash", None, how it is there)."""
    base, mine = json.loads(q["base_json"]), json.loads(q["mine_json"])
    theirs = _read(over) if over else None
    gone = theirs is None or bool(theirs.get("deleted"))
    was_there = base is not None and not base.get("deleted")
    if mine is None or mine.get("deleted"):  # it goes to the trash, or is in it and changes there
        if theirs is None:
            return "done", None, None
        if was_there and not gone and not highlights.same(theirs, base):
            return "clash", None, theirs
        wanted = highlights.merge(base, mine, theirs)[0] if mine else {**theirs, "deleted": 1}
        fields = _fields(wanted, over)
        return ("send", fields, wanted) if fields else ("done", None, theirs)
    if was_there and gone or base is not None and theirs is None:
        return "clash", None, theirs
    if theirs is None:
        return "send", {"itemType": "annotation", "parentItem": q["attachment_key"], **_fields(mine, None)}, mine
    merged, clashes = highlights.merge(base, mine, theirs)
    if clashes:
        return "clash", None, theirs
    fields = _fields(merged, over)
    return ("send", fields, merged) if fields else ("done", None, theirs)


def _settle(q: sqlite3.Row, now: Optional[State]) -> None:
    """Zotero has it: the mirror shows what is there, plus what the user changed while it was being sent."""
    with db_session() as conn:
        conn.execute("BEGIN IMMEDIATE")
        latest = highlights._queued(conn, q["zotero_key"])
        if not latest:
            return
        if latest["mine_json"] == q["mine_json"]:
            conn.execute("DELETE FROM highlight_queue WHERE zotero_key = ?", (q["zotero_key"],))
            highlights.show(conn, q["zotero_key"], q["attachment_key"], now)
            return
        sent, mine = json.loads(q["mine_json"]), json.loads(latest["mine_json"])
        if sent and mine and now:
            mine = highlights.merge(sent, mine, now)[0]
            highlights.show(conn, q["zotero_key"], q["attachment_key"], mine)
        conn.execute(
            "UPDATE highlight_queue SET base_json = ?, mine_json = ? WHERE zotero_key = ?",
            (json.dumps(now, ensure_ascii=False), json.dumps(mine, ensure_ascii=False), q["zotero_key"]),
        )


def _mark(key: str, **columns: str) -> None:
    with db_session() as conn:
        conn.execute(f"UPDATE highlight_queue SET {', '.join(f'{c} = ?' for c in columns)} WHERE zotero_key = ?", [*columns.values(), key])


# --------------------------------------------------------------------------- sending


SETTLE = 2.0  # the plugin looks at the tags a third of a second after they change
_tagged = float("-inf")


def send_batch() -> int:
    """Sends up to fifty changes; gives how many were dealt with. Raises NotNow when Zotero cannot receive them."""
    global _tagged
    with highlights.mirror_lock:
        with db_session() as conn:
            waiting = conn.execute("SELECT * FROM highlight_queue WHERE theirs_json = '' AND problem = '' ORDER BY rowid LIMIT ?", (BATCH,)).fetchall()
            key, allowed_by = _setting(conn, "zotero_write_key"), _setting(conn, "zotero_write_server")
            items, codebook = codes.waiting(conn)
            reviving = codes.reviving(conn)
        if not (waiting or items or codebook):
            return 0
        with _client() as client:
            server = _server(client)
            if not key:
                raise NotNow("permission", "O Zotero precisa saber que o Cotejo pode gravar nele.")
            if server != allowed_by:
                raise NotNow("permission", "Este não é o Zotero em que você permitiu ao Cotejo gravar. Permita também neste, se for o certo.")
            try:
                headers = {"Zotero-Server-ID": server, "Zotero-API-Key": key}
                if waiting or items:
                    try:
                        return _send(client, headers, waiting) if waiting else _send_items(client, headers, items[:BATCH])
                    finally:
                        _tagged = time.monotonic()
                if time.monotonic() - _tagged < SETTLE and reviving:
                    return 0
                return _send_codebook(client, headers, codebook)
            except (httpx.TransportError, ValueError) as e:
                raise NotNow("closed", "O Zotero parou de responder. As mudanças são enviadas quando ele voltar.") from e


def _there(client: httpx.Client, keys: List[str]) -> Dict[str, Dict[str, Any]]:
    """How these highlights are in Zotero now. The ones in its trash only come when asked for one by one."""
    found = client.get(ITEMS, params={"itemKey": ",".join(keys), "limit": 100})
    answers = [found, *(client.get(f"{ITEMS}/{key}") for key in keys if found.status_code == 200 and key not in {i["key"] for i in found.json()})]
    if failed := [a.status_code for a in answers if a.status_code not in (200, 404)] or [404] * (found.status_code == 404):
        raise NotNow("error", f"O Zotero não me deixou ler os destaques (erro {failed[0]}).")
    return {item["key"]: item["data"] for item in [*found.json(), *(a.json() for a in answers[1:] if a.status_code == 200)]}


def _post(client: httpx.Client, headers: Dict[str, str], bodies: List[Dict[str, Any]]) -> Dict[str, Any]:
    answer = client.post(ITEMS, json=bodies, headers=headers)
    if answer.status_code in (401, 403):
        with db_session() as conn:
            _keep(conn, zotero_write_key="")
        raise NotNow("permission", "A permissão para gravar no Zotero não vale mais. Peça de novo.")
    if answer.status_code != 200:
        raise NotNow("error", f"O Zotero recusou o envio (erro {answer.status_code}): {answer.text[:200]}")
    return answer.json()


def _send(client: httpx.Client, headers: Dict[str, str], waiting: List[sqlite3.Row]) -> int:
    there = _there(client, [q["zotero_key"] for q in waiting])
    sending: List[Tuple[sqlite3.Row, Dict[str, Any], Optional[State]]] = []
    dealt = 0
    for q in waiting:
        over = there.get(q["zotero_key"])
        what, fields, state = _plan(q, over)
        if what == "send":
            sending.append((q, {"key": q["zotero_key"], "version": over["version"] if over else 0, **fields}, state))
            continue
        dealt += 1
        if what == "done":
            _settle(q, state)
        else:
            _mark(q["zotero_key"], theirs_json=json.dumps(state, ensure_ascii=False))
    if not sending:
        return dealt
    result = _post(client, headers, [body for _, body, _ in sending])
    for n, (q, body, state) in enumerate(sending):
        if done := result.get("successful", {}).get(str(n)):
            _settle(q, _read(done["data"]))
        elif str(n) in result.get("unchanged", {}):
            _settle(q, state)
        else:
            failed = result.get("failed", {}).get(str(n), {})
            if failed.get("code") == 412:  # it changed this very moment, so it is compared again
                continue
            _mark(q["zotero_key"], problem=str(failed.get("message") or "O Zotero recusou esta mudança.")[:300])
        dealt += 1
    return dealt


def _sent(result: Dict[str, Any], n: int) -> bool:
    """Whether Zotero took this one. False is to compare again, as it changed this very moment."""
    if str(n) in result.get("successful", {}) or str(n) in result.get("unchanged", {}):
        return True
    failed = result.get("failed", {}).get(str(n), {})
    if failed.get("code") == 412:
        return False
    raise NotNow("error", f"O Zotero recusou uma mudança nos códigos: {failed.get('message') or 'sem dizer por quê'}"[:300])


def _send_items(client: httpx.Client, headers: Dict[str, str], waiting: List[sqlite3.Row]) -> int:
    """The codes of items that are not highlights."""
    there = _there(client, [q["zotero_key"] for q in waiting])
    settled, sending = [], []
    for q in waiting:
        over = there.get(q["zotero_key"])
        known = {t["tag"]: t for t in over.get("tags", [])} if over else {}
        tags = codes.join_tags(json.loads(q["base_json"]), json.loads(q["mine_json"]), known)
        if tags == known.keys() or not over:
            settled.append(q)
        else:
            sending.append((q, {"key": q["zotero_key"], "version": over["version"], "tags": [known.get(t, {"tag": t}) for t in sorted(tags)]}))
    if sending:
        result = _post(client, headers, [body for _, body in sending])
        settled += [q for n, (q, _) in enumerate(sending) if _sent(result, n)]
    with db_session() as conn:
        for q in settled:
            codes.item_sent(conn, q)
    return len(settled)


def _send_codebook(client: httpx.Client, headers: Dict[str, str], number: int) -> int:
    """The note with the codebook, joined with what the other programs wrote in it meanwhile."""
    answer = client.get(ITEMS, params={"tag": NOTE_TAG, "limit": 100})
    if answer.status_code != 200:
        raise NotNow("error", f"O Zotero não me deixou ler os códigos (erro {answer.status_code}).")
    notes = sorted((i["data"] for i in answer.json() if i["data"].get("itemType") == "note"), key=lambda d: d.get("dateAdded", ""))
    with db_session() as conn:
        text = codes.note_to_send(conn, [n.get("note", "") for n in notes])
    if text is not None:
        body = {"key": notes[0]["key"], "version": notes[0]["version"]} if notes else {"key": highlights.new_key(), "version": 0, "itemType": "note", "tags": [{"tag": NOTE_TAG}]}
        if not _sent(_post(client, headers, [{**body, "note": text}]), 0):
            return 0
    with db_session() as conn:
        codes.note_sent(conn, number)
    return 1


# --------------------------------------------------------------------------- the thread

_lock = threading.Lock()
_wake = threading.Event()
_thread: Optional[threading.Thread] = None
_stopping = False
_last: Tuple[str, str] = ("ready", "")


def _has_waiting() -> bool:
    with db_session() as conn:
        return bool(conn.execute("SELECT 1 FROM highlight_queue WHERE theirs_json = '' AND problem = '' LIMIT 1").fetchone()) or any(codes.waiting(conn))


def _work() -> None:
    global _thread, _last
    while True:
        _wake.clear()
        pause = 0.0
        try:
            pause = 0 if send_batch() else 1
            _last = ("ready", "")
        except NotNow as e:
            _last, pause = (e.state, str(e)), WAIT
        except Exception as e:
            log.exception("sending to Zotero")
            _last, pause = ("error", f"O envio ao Zotero falhou: {e or type(e).__name__}"), WAIT
        with _lock:
            if _stopping or not _has_waiting():
                _thread = None
                return
        _wake.wait(pause)


def start_sending() -> None:
    """Sends what is waiting, in the background, and keeps trying while Zotero is closed."""
    global _thread, _stopping
    with _lock:
        _stopping = False
        _wake.set()
        if _thread is None and _has_waiting():
            _thread = threading.Thread(target=_work, name="highlights", daemon=True)
            _thread.start()


def stop_sending() -> None:
    global _stopping
    with _lock:
        _stopping = True
        _wake.set()


def progress(conn: sqlite3.Connection) -> Dict[str, Any]:
    q = highlights.queue(conn)
    codes_wait = any(codes.waiting(conn))
    state, message = _last if q["waiting"] or codes_wait else ("ready", "")
    return {**q, "codes": codes_wait, "state": state, "message": message}
