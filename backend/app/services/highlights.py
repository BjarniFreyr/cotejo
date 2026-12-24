"""The user's highlights: making, changing and undoing them here, while Zotero is where they are kept.

`highlights` is a mirror of Zotero. A change made here is seen in it at once and waits in `highlight_queue` until
Zotero receives it (`zotero_write.py`). The queue keeps how the highlight was in Zotero before the change and how
it is now, not what was done to it, so however many changes there are, a single one is sent.

Zotero may have changed the same highlight meanwhile, there or on the tablet. `merge` puts the three together: the
base, mine and theirs. Tags are added up; what else only one side changed is kept; and when both changed the
passage, the colour or the comment, nothing is sent until the user chooses.

A state is the columns of `STATE`; None is a highlight that is not there. One in the trash of Zotero has `deleted`: it
still has its codes, which must follow when they are renamed, or the plugin would take the old name for a code in use.
"""

import json
import random
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.db import insert_row
from app.services import epub_address, pdf, zotero
from app.services.corrections import Searchable
from app.services.documents import resolve_document
from app.services.epub import page_of_cfi
from app.services.pages import Page, Position, flow, load_pages, passage_text

State = Dict[str, Any]
UNITS = {"passage": ("text", "page_num", "page_label", "sort_index", "position_json"), "kind": ("kind",), "color": ("color",), "comment": ("comment",)}
STATE = [*(c for columns in UNITS.values() for c in columns), "tags_json"]
ON_TEXT = ("highlight", "underline")
COLORS = ("#ffd400", "#ff6666", "#5fb236", "#2ea8e5", "#a28ae5", "#e56eee", "#f19837", "#aaaaaa")  # those of Zotero
KEY_LETTERS = "23456789ABCDEFGHIJKLMNPQRSTUVWXYZ"
MAX_POSITION = 65000  # characters, a limit of Zotero

mirror_lock = threading.RLock()  # synchronising and sending both write in the mirror what they read in Zotero some time before


class HighlightError(ValueError):
    """The highlight cannot be changed; the message is for the user."""


# --------------------------------------------------------------------------- where it is


def _in_pdf(pages: Sequence[Page], start: Position, end: Position) -> State:
    """The boxes of a passage in the coordinates of the PDF file, one per line, without running heads and notes."""
    if end[0] - start[0] > 1:
        raise HighlightError("O Zotero só aceita um destaque em duas páginas seguidas. Divida o trecho.")
    boxes: Dict[int, List[List[float]]] = {p.num: [] for p in pages}
    by_num = {p.num: p for p in pages}
    for num, a, b in flow(pages, start, end).pieces():
        page, lines = by_num[num], boxes[num]
        if page.text[b:b + 1] in ("-", "\xad"):  # it splits a word at the end of the line, and the running text drops it
            b += 1
        for w in page.words:
            if w.end <= a or w.start >= b:
                continue
            letter = (w.x1 - w.x0) / (w.end - w.start)
            box = [w.x0 + letter * max(0, a - w.start), w.y0, w.x0 + letter * min(w.end - w.start, b - w.start), w.y1]
            last = lines[-1] if lines else None
            if last and min(last[3], box[3]) - max(last[1], box[1]) > 0.4 * min(last[3] - last[1], box[3] - box[1]) and box[0] >= last[0]:
                lines[-1] = [last[0], min(last[1], box[1]), max(last[2], box[2]), max(last[3], box[3])]
            else:
                lines.append(box)
    placed = [(by_num[num], [_to_file(by_num[num], box) for box in lines]) for num, lines in boxes.items() if lines]
    if not placed:
        raise HighlightError("O trecho está vazio.")
    page, rects = placed[0]
    position: Dict[str, Any] = {"pageIndex": page.num - 1, "rects": rects}
    if len(placed) > 1:
        position["nextPageRects"] = placed[1][1]
    before = len(re.sub(r"\s", "", page.text[:start[1] if page.num == start[0] else page.body_start]))
    height = page.width if abs(page.matrix[0]) < abs(page.matrix[1]) else page.height  # that of the file, before it is turned
    return {
        "page_num": page.num, "page_label": page.printed or str(page.num), "position_json": json.dumps(position, separators=(",", ":")),
        "sort_index": f"{page.num - 1:05}|{before:06}|{max(0, int(height - max(r[3] for r in rects))):05}",
    }


def _to_file(page: Page, box: Sequence[float]) -> List[float]:
    a, b, c, d, e, f = page.matrix
    det = a * d - b * c
    xs, ys = zip(*(((d * (x - e) - c * (y - f)) / det, (a * (y - f) - b * (x - e)) / det) for x, y in (box[:2], box[2:])))
    return [round(v, 3) for v in (min(xs), min(ys), max(xs), max(ys))]


def _in_epub(file: Path, page: Page, start: int, end: int) -> State:
    address = epub_address.section(file, page.num).address(page.text, start, end)
    label = page.printed_at(start)
    position = {"type": "FragmentSelector", "conformsTo": "http://www.idpf.org/epub/linking/cfi/epub-cfi.html", "value": address.cfi}
    return {
        "page_num": 0, "page_label": "" if "§" in label else label, "sort_index": address.sort_index,
        "position_json": json.dumps(position, separators=(",", ":")),
    }


def _passage(conn: sqlite3.Connection, doc: sqlite3.Row, start: Position, end: Position) -> State:
    """The columns that follow from where a highlight begins and ends."""
    if start >= end:
        raise HighlightError("O trecho está vazio.")
    file = resolve_document(conn, doc)
    pages = load_pages(conn, doc["id"], start[0], end[0])
    if not pages and file and doc["format"] == "pdf" and end[0] - start[0] <= 1:  # its citations were not read
        pages = [pdf.read_one_page(file, n) for n in range(start[0], end[0] + 1)]
    if not pages or (pages[0].num, pages[-1].num) != (start[0], end[0]):
        raise HighlightError("O texto deste arquivo ainda não foi lido.")
    text = passage_text(pages, start, end)
    if not text:
        raise HighlightError("O trecho está vazio.")
    if pages[0].is_flow:
        if not file:
            raise HighlightError("O EPUB não está no caminho indicado, e preciso dele para dizer ao Zotero onde fica o trecho.")
        if len(pages) > 1:
            raise HighlightError("Um destaque não pode passar de um capítulo a outro.")
        found = _in_epub(file, pages[0], start[1], end[1])
    else:
        found = _in_pdf(pages, start, end)
    if len(found["position_json"]) > MAX_POSITION:
        raise HighlightError("O trecho é grande demais para um destaque só.")
    return {"text": text, **found}


def place_on(highlight: Any, page: Page, file: Optional[Path]) -> Optional[Dict[str, Any]]:
    """The part of a highlight that is on a page: its interval in the text and, in a PDF, its boxes on the page as it is seen."""
    where = json.loads(highlight["position_json"] or "{}")
    if page.is_flow:
        if page_of_cfi(highlight["position_json"]) != page.num:
            return None
        found = None
        try:
            found = epub_address.section(file, page.num).find(page.text, where.get("value", "")) if file else None
        except epub_address.AddressError:
            pass
        if not found and (near := Searchable([page]).find(highlight["text"])):  # without the file, by its text
            found = near[0][1], near[1][1]
        return {"start": found[0], "end": found[1]} if found else None
    if not page.matrix:
        return None
    a, b, c, d, e, f = page.matrix
    boxes = []
    for x0, y0, x1, y1 in where.get("rects", []) if where.get("pageIndex") == page.num - 1 else where.get("nextPageRects", []) if where.get("pageIndex") == page.num - 2 else []:
        xs, ys = (x0 * a + y0 * c + e, x1 * a + y1 * c + e), (x0 * b + y0 * d + f, x1 * b + y1 * d + f)
        boxes.append([round(v, 1) for v in (min(xs), min(ys), max(xs), max(ys))])
    if not boxes:
        return None
    if highlight["kind"] not in ON_TEXT:
        return {"boxes": boxes}
    under = [w for w in page.words if any(min(w.x1, x1) - max(w.x0, x0) > min(4, (w.x1 - w.x0) / 2) and y0 - 1 <= (w.y0 + w.y1) / 2 <= y1 + 1 for x0, y0, x1, y1 in boxes)]
    if not under:
        return {"boxes": boxes}
    start, end = _trimmed(page.text, min(w.start for w in under), max(w.end for w in under), highlight["text"])
    return {"boxes": boxes, "start": start, "end": end}


def _trimmed(text: str, start: int, end: int, said: str) -> Tuple[int, int]:
    """Whole words cut to where the highlight begins and ends inside them, as in “rights” of “rights—can”."""
    letters = re.sub(r"\s", "", said)
    first, last = re.match(r"\S*", text[start:end])[0], re.search(r"\S*$", text[start:end])[0]
    for k in range(len(first)):
        if first[k:k + 6] and letters.startswith(first[k:k + 6]):
            start += k
            break
    for k in range(len(last)):
        piece = last[:len(last) - k][-6:]
        if end - k > start and letters.endswith(piece):
            end -= k
            break
    return start, end


# --------------------------------------------------------------------------- three versions into one


def _tags(state: State) -> set:
    return set(json.loads(state["tags_json"]))


def _equal(a: State, b: State, columns: Sequence[str]) -> bool:
    return all(json.loads(a[c] or "{}") == json.loads(b[c] or "{}") if c == "position_json" else a[c] == b[c] for c in columns)


def same(a: Optional[State], b: Optional[State]) -> bool:
    if a is None or b is None:
        return a is b
    return bool(a.get("deleted")) == bool(b.get("deleted")) and _equal(a, b, [c for u in UNITS.values() for c in u]) and _tags(a) == _tags(b)


def merge(base: Optional[State], mine: State, theirs: State, prefer: str = "mine") -> Tuple[State, List[str]]:
    """What a highlight becomes, and what both sides changed in different ways, where the preferred one was taken."""
    base = base or theirs
    merged, clashes = {}, []
    for unit, columns in UNITS.items():
        source = mine
        if _equal(mine, base, columns):
            source = theirs
        elif not _equal(theirs, base, columns) and not _equal(mine, theirs, columns):
            clashes.append(unit)
            source = mine if prefer == "mine" else theirs
        merged.update({c: source[c] for c in columns})
    before, here, there = _tags(base), _tags(mine), _tags(theirs)
    merged["tags_json"] = json.dumps(sorted((there - (before - here)) | (here - before)), ensure_ascii=False)
    was, is_here, is_there = (bool(s.get("deleted")) for s in (base, mine, theirs))
    if is_there if is_here == was else is_here:
        merged["deleted"] = 1
    return merged, clashes


# --------------------------------------------------------------------------- the mirror and the queue


def state_of(row: Any) -> State:
    return {c: row[c] for c in STATE}


def _queued(conn: sqlite3.Connection, key: str) -> Optional[sqlite3.Row]:
    return conn.execute("SELECT * FROM highlight_queue WHERE zotero_key = ?", (key,)).fetchone()


def show(conn: sqlite3.Connection, key: str, attachment: str, state: Optional[State]) -> None:
    """Makes the mirror show this. Nothing to do when the file is not of our library any more."""
    if state is None or state.get("deleted"):
        conn.execute("DELETE FROM highlights WHERE zotero_key = ?", (key,))
        return
    values = {c: state[c] for c in STATE}
    if conn.execute(f"UPDATE highlights SET {', '.join(f'{c} = ?' for c in values)} WHERE zotero_key = ?", [*values.values(), key]).rowcount:
        return
    doc = conn.execute("SELECT id FROM documents WHERE zotero_key = ? AND zotero_key != ''", (attachment,)).fetchone()
    if doc:
        insert_row(conn, "highlights", {"zotero_key": key, "document_id": doc["id"], **values})


def refresh(conn: sqlite3.Connection, key: str, attachment: str, theirs: State) -> State:
    """Takes what a highlight is in Zotero, just read, into the mirror and into the change that waits. Gives how it is here."""
    q = _queued(conn, key)
    if not q:
        show(conn, key, attachment, theirs)
        return theirs
    base, mine = json.loads(q["base_json"]), json.loads(q["mine_json"])
    if mine is None:
        return {**theirs, "deleted": 1}
    merged, clashes = merge(base, mine, theirs)
    if q["theirs_json"] or clashes or theirs.get("deleted") and not (base or theirs).get("deleted"):
        return mine  # the user is to choose, now or when it is sent
    conn.execute("UPDATE highlight_queue SET base_json = ?, mine_json = ? WHERE zotero_key = ?", (json.dumps(theirs, ensure_ascii=False), json.dumps(merged, ensure_ascii=False), key))
    show(conn, key, attachment, merged)
    return merged


def _put(conn: sqlite3.Connection, key: str, attachment: str, state: Optional[State], in_zotero: Optional[State] = None) -> None:
    """Changes a highlight here, and leaves the change in the queue. `in_zotero` is how it is there, when the mirror does not have it."""
    row = conn.execute("SELECT * FROM highlights WHERE zotero_key = ?", (key,)).fetchone()
    waiting = _queued(conn, key)
    base = json.loads(waiting["base_json"]) if waiting else state_of(row) if row else in_zotero
    show(conn, key, attachment, state)
    if same(state, base) or state is None and (base is None or base.get("deleted")):
        if not waiting or not waiting["theirs_json"]:
            conn.execute("DELETE FROM highlight_queue WHERE zotero_key = ?", (key,))
            return
    conn.execute(
        """INSERT INTO highlight_queue (zotero_key, attachment_key, base_json, mine_json) VALUES (?, ?, ?, ?)
           ON CONFLICT (zotero_key) DO UPDATE SET mine_json = excluded.mine_json, problem = ''""",
        (key, attachment, json.dumps(base, ensure_ascii=False), json.dumps(state, ensure_ascii=False)),
    )


def overlay(conn: sqlite3.Connection, attachment: str, found: Dict[str, State]) -> Dict[str, State]:
    """The highlights of a file as Zotero has them, with the changes made here that it has not received."""
    found = dict(found)
    for q in conn.execute("SELECT * FROM highlight_queue WHERE attachment_key = ?", (attachment,)):
        base, mine, theirs = json.loads(q["base_json"]), json.loads(q["mine_json"]), found.get(q["zotero_key"])
        now = mine and (merge(base, mine, theirs)[0] if theirs else mine)
        if now is None or now.get("deleted"):
            found.pop(q["zotero_key"], None)
        else:
            found[q["zotero_key"]] = {"embedded": 0, **(theirs or {}), "zotero_key": q["zotero_key"], **state_of(now)}
    return found


# --------------------------------------------------------------------------- what the user does


def _begin(conn: sqlite3.Connection) -> None:
    """Nobody else writes between what is read here and what is written."""
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


def get(conn: sqlite3.Connection, highlight_id: int) -> sqlite3.Row:
    row = conn.execute(
        "SELECT h.*, d.zotero_key AS attachment_key, d.work_id FROM highlights h JOIN documents d ON d.id = h.document_id WHERE h.id = ?", (highlight_id,)
    ).fetchone()
    if not row:
        raise HighlightError("Este destaque não existe mais. Recarregue a página.")
    return row


def _editable(conn: sqlite3.Connection, highlight_id: int) -> sqlite3.Row:
    row = get(conn, highlight_id)
    if row["embedded"]:
        raise HighlightError("Este destaque está dentro do arquivo PDF, feito em outro programa. No Zotero, abra o PDF e use Arquivo → Importar anotações; depois sincronize, e ele poderá ser mudado aqui.")
    return row


def _record(conn: sqlite3.Connection, work_id: int, action: str, changes: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Makes the changes, `{key: {attachment, before, after}}`, and records them."""
    for key, c in changes.items():
        _put(conn, key, c["attachment"], c["after"])
    insert_row(conn, "highlight_edits", {
        "work_id": work_id, "action": action, "changes_json": json.dumps(changes, ensure_ascii=False), "created_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
    })
    return _result(conn, work_id, list(changes))


def _result(conn: sqlite3.Connection, work_id: int, keys: Sequence[str]) -> Dict[str, Any]:
    return {"changed": of_work(conn, work_id, keys), "keys": list(keys), "undoable": undoable(conn, work_id)}


def new_key() -> str:
    return "".join(random.SystemRandom().choices(KEY_LETTERS, k=8))


def create(conn: sqlite3.Connection, document_id: int, start: Position, end: Position, kind: str, color: str, comment: str = "", tags: Sequence[str] = ()) -> Dict[str, Any]:
    _begin(conn)
    doc = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    if not doc:
        raise HighlightError("Este arquivo não está mais no acervo.")
    if not doc["zotero_key"]:
        raise HighlightError("Os destaques ficam guardados no Zotero, e este arquivo não veio de lá. Ponha a obra no Zotero e importe-a para destacar.")
    state = {"kind": kind, "color": color, "comment": comment, "tags_json": json.dumps(sorted(tags), ensure_ascii=False), **_passage(conn, doc, start, end)}
    return _record(conn, doc["work_id"], "create", {new_key(): {"attachment": doc["zotero_key"], "before": None, "after": state}})


def update(conn: sqlite3.Connection, highlight_id: int, fields: Dict[str, Any], start: Optional[Position] = None, end: Optional[Position] = None) -> Dict[str, Any]:
    _begin(conn)
    row = _editable(conn, highlight_id)
    before = state_of(row)
    after = {**before, **{k: v for k, v in fields.items() if v is not None}}
    if row["kind"] not in ON_TEXT and (start or after["kind"] != before["kind"]):
        raise HighlightError("Só mudo o trecho e o tipo de destaques e sublinhados.")
    if start and end:
        after.update(_passage(conn, conn.execute("SELECT * FROM documents WHERE id = ?", (row["document_id"],)).fetchone(), start, end))
    if same(before, after):
        return _result(conn, row["work_id"], [row["zotero_key"]])
    return _record(conn, row["work_id"], "update", {row["zotero_key"]: {"attachment": row["attachment_key"], "before": before, "after": after}})


def remove(conn: sqlite3.Connection, highlight_id: int) -> Dict[str, Any]:
    _begin(conn)
    row = _editable(conn, highlight_id)
    return _record(conn, row["work_id"], "delete", {row["zotero_key"]: {"attachment": row["attachment_key"], "before": state_of(row), "after": None}})


def undoable(conn: sqlite3.Connection, work_id: int) -> Optional[Dict[str, Any]]:
    """The latest change to the highlights of a work still in force."""
    row = conn.execute("SELECT id, action, created_at AS at FROM highlight_edits WHERE work_id = ? AND undone = 0 ORDER BY id DESC LIMIT 1", (work_id,)).fetchone()
    return dict(row) if row else None


def _renamed_since(conn: sqlite3.Connection, edit_id: int, state: Optional[State]) -> Optional[State]:
    """A state from before some codes were renamed or deleted, with the codes as they are called now."""
    if state is None:
        return None
    tags = _tags(state)
    for (renames,) in conn.execute("SELECT renames_json FROM code_edits WHERE after_edit >= ? AND undone = 0 AND renames_json != '{}' ORDER BY id", (edit_id,)).fetchall():
        renames = json.loads(renames)
        tags = {renames.get(t, t) for t in tags} - {None}
    return {**state, "tags_json": json.dumps(sorted(tags), ensure_ascii=False)}


def undo(conn: sqlite3.Connection, edit_id: int) -> Dict[str, Any]:
    """Takes back what a change did, and only that: what came later from Zotero to the same highlight stays."""
    _begin(conn)
    edit = conn.execute("SELECT * FROM highlight_edits WHERE id = ?", (edit_id,)).fetchone()
    if not edit or edit["undone"]:
        raise HighlightError("Esta mudança já foi desfeita.")
    if undoable(conn, edit["work_id"])["id"] != edit_id:
        raise HighlightError("Desfaça primeiro a mudança mais recente.")
    changes = {
        key: {"attachment": c["attachment"], **{side: _renamed_since(conn, edit_id, c[side]) for side in ("before", "after")}}
        for key, c in json.loads(edit["changes_json"]).items()
    }
    for key, c in changes.items():
        now = conn.execute("SELECT * FROM highlights WHERE zotero_key = ?", (key,)).fetchone()
        if c["before"] is None:
            _put(conn, key, c["attachment"], None, {**c["after"], "deleted": 1})
        elif now is None:
            _put(conn, key, c["attachment"], c["before"], {**c["before"], "deleted": 1})
        else:
            _put(conn, key, c["attachment"], merge(c["after"], c["before"], state_of(now))[0] if c["after"] else c["before"])
    conn.execute("UPDATE highlight_edits SET undone = 1 WHERE id = ?", (edit_id,))
    return _result(conn, edit["work_id"], list(changes))


def of_work(conn: sqlite3.Connection, work_id: int, keys: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """The highlights in every file of a work, or some of them, in reading order."""
    rows = conn.execute(
        """SELECT h.id, h.document_id, h.zotero_key, h.kind, h.text, h.comment, h.color, h.page_num, h.page_label, h.position_json, h.tags_json, h.sort_index, h.embedded,
                  EXISTS (SELECT 1 FROM highlight_queue WHERE zotero_key = h.zotero_key) AS waiting
           FROM highlights h JOIN documents d ON d.id = h.document_id
           WHERE d.work_id = :w AND (:k IS NULL OR h.zotero_key IN (SELECT value FROM json_each(:k)))
           ORDER BY d.is_main DESC, d.id, h.page_num, h.sort_index, h.id""",
        {"w": work_id, "k": None if keys is None else json.dumps(list(keys))},
    ).fetchall()
    return [
        {**{k: r[k] for k in r.keys() if k not in ("position_json", "tags_json")}, "tags": json.loads(r["tags_json"]), "page_num": r["page_num"] or page_of_cfi(r["position_json"])}
        for r in rows
    ]


# --------------------------------------------------------------------------- what the user must choose


def queue(conn: sqlite3.Connection) -> Dict[str, Any]:
    """What waits to be sent, with what needs the user: both sides changed it, or Zotero refused it."""
    rows = conn.execute(
        """SELECT q.*, d.work_id, w.title, h.id FROM highlight_queue q LEFT JOIN documents d ON d.zotero_key = q.attachment_key AND d.zotero_key != ''
           LEFT JOIN works w ON w.id = d.work_id LEFT JOIN highlights h ON h.zotero_key = q.zotero_key ORDER BY w.title COLLATE NOCASE, q.rowid"""
    ).fetchall()
    stuck = []
    for r in rows:
        if not r["theirs_json"] and not r["problem"]:
            continue
        base, mine, theirs = json.loads(r["base_json"]), json.loads(r["mine_json"]), json.loads(r["theirs_json"] or "null")
        mine = None if mine and mine.get("deleted") else mine
        both = r["theirs_json"] != ""
        gone = both and (theirs is None or bool(theirs.get("deleted")))
        shown = lambda s: s and {"text": s["text"], "comment": s["comment"], "color": s["color"], "kind": s["kind"], "tags": json.loads(s["tags_json"])}
        stuck.append({
            "key": r["zotero_key"], "highlight_id": r["id"], "work_id": r["work_id"], "title": r["title"] or "", "problem": r["problem"],
            "text": (mine or base or theirs or {}).get("text", ""), "both": both, "mine": shown(mine), "theirs": None if gone else shown(theirs),
            "clashes": merge(base, mine, theirs)[1] if both and mine and theirs and not gone else [],
        })
    return {"waiting": sum(1 for r in rows if not r["theirs_json"] and not r["problem"]), "stuck": stuck}


def choose(conn: sqlite3.Connection, key: str, side: str) -> None:
    """Settles a highlight that both sides changed. The tags of both stay, whichever is chosen."""
    _begin(conn)
    q = _queued(conn, key)
    if not q or not q["theirs_json"]:
        raise HighlightError("Este destaque já foi resolvido.")
    base, mine, theirs = json.loads(q["base_json"]), json.loads(q["mine_json"]), json.loads(q["theirs_json"])
    gone = theirs is None or bool(theirs.get("deleted"))
    if side == "theirs":
        chosen = None if gone else theirs if mine is None else {**merge(base, mine, theirs, "theirs")[0], "deleted": 0}
    else:
        chosen = mine if mine is None or gone else merge(base, mine, theirs)[0]
    conn.execute("DELETE FROM highlight_queue WHERE zotero_key = ?", (key,))
    show(conn, key, q["attachment_key"], None if gone else theirs)  # from here on, a change like any other
    if theirs is None and chosen:  # it is not even in the trash: a new one takes its place, as Zotero remembers the key it erased
        key = new_key()
    _put(conn, key, q["attachment_key"], chosen, theirs)


def give_up(conn: sqlite3.Connection, key: str) -> None:
    """Drops a change that Zotero refused. The highlight goes back to how it was there."""
    _begin(conn)
    q = _queued(conn, key)
    if q:
        conn.execute("DELETE FROM highlight_queue WHERE zotero_key = ?", (key,))
        show(conn, key, q["attachment_key"], json.loads(q["base_json"]))


def try_again(conn: sqlite3.Connection) -> None:
    conn.execute("UPDATE highlight_queue SET problem = ''")
