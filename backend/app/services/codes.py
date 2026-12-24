"""Coding: the codes on the highlights, the tree they make, and what is done to a code wherever it is.

The codes of a highlight are tags, so putting and taking them is a change like any other in `highlights.py`. Changing
a code itself (`rename`, `delete`) goes further than our library: it reaches every highlight of Zotero that has it, those
in the trash, and the items that are not highlights. One left with the old name would bring the code back in the plugin.
So these read Zotero again first (`_everywhere`), and record what they did in `code_edits`, to be undone.

`codebook.py` has the rules of names and of the codebook, which we share with the plugin and the tablet. What changes
here waits, as the highlights do, until `zotero_write.py` can send it: the codes on the items first, and then the note.
"""

import json
import sqlite3
from collections import defaultdict
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.db import db_session, insert_row
from app.services import codebook, excerpts, highlights, maps, zotero
from app.services.codebook import Book, clean, is_code, key_of, path_of, under
from app.services.highlights import HighlightError
from app.services.llm_provider import get_settings
from app.services.zotero import Library

MAX_RECENT, MAX_PINNED = 8, 9
CODED = "h.tags_json LIKE '%\"cod:%'"


class CodeError(ValueError):
    """The code cannot be changed; the message is for the user."""


# --------------------------------------------------------------------------- our copy of the codebook


def load(conn: sqlite3.Connection) -> Book:
    meta = {r["key"]: {"color": r["color"], "memo": r["memo"], "updatedAt": r["updated_at"], "removed": bool(r["removed"]), "revived": r["revived"]} for r in conn.execute("SELECT * FROM code_meta")}
    return Book((r[0] for r in conn.execute("SELECT tag FROM codes")), meta)


def _save(conn: sqlite3.Connection, book: Book, tell_zotero: bool = True) -> None:
    before = load(conn)
    if (book.codes, book.meta) == (before.codes, before.meta):
        return
    conn.executemany("DELETE FROM codes WHERE tag = ?", [(t,) for t in before.codes - book.codes])
    conn.executemany("INSERT INTO codes (tag) VALUES (?)", [(t,) for t in book.codes - before.codes])
    conn.executemany(
        "INSERT OR REPLACE INTO code_meta (key, color, memo, updated_at, removed, revived) VALUES (?, ?, ?, ?, ?, ?)",
        [(k, m["color"], m["memo"], m["updatedAt"], int(m["removed"]), m["revived"]) for k, m in book.meta.items() if before.meta.get(k) != m],
    )
    if tell_zotero:
        _set(conn, "codebook_waiting", _setting(conn, "codebook_waiting", 0) + 1)


def _setting(conn: sqlite3.Connection, key: str, default: Any) -> Any:
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def _set(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", (key, json.dumps(value, ensure_ascii=False)))


def used(conn: sqlite3.Connection) -> Set[str]:
    """Every code on something, here or elsewhere in Zotero."""
    here = conn.execute(f"SELECT DISTINCT value FROM highlights h, json_each(h.tags_json) WHERE {CODED}").fetchall()
    return {r[0] for r in [*here, *conn.execute("SELECT DISTINCT tag FROM coded_elsewhere")] if is_code(r[0])}


def codes_in(tags: Iterable[str]) -> Set[str]:
    return {t for t in tags if is_code(t)}


# --------------------------------------------------------------------------- everything in Zotero that has a code

Thing = Dict[str, Any]  # attachment ("" when it is not an annotation), tags, state (of an annotation), trashed, embedded


def _everywhere(conn: sqlite3.Connection, library: Library, keys: Iterable[str] = ()) -> Dict[str, Thing]:
    """What has a code, or one of these keys, as it is with the changes that wait here. Takes the codebook of Zotero into ours."""
    keys = set(keys)
    things: Dict[str, Thing] = {}
    for t in library.coded(keys):
        if t["state"] and not t["embedded"]:
            t["state"] = highlights.refresh(conn, t["key"], t["attachment"], t["state"])
            t["tags"], t["trashed"] = json.loads(t["state"]["tags_json"]), bool(t["state"].get("deleted"))
        elif waiting := conn.execute("SELECT * FROM item_tag_queue WHERE zotero_key = ?", (t["key"],)).fetchone():
            t["tags"] = sorted(join_tags(json.loads(waiting["base_json"]), json.loads(waiting["mine_json"]), t["tags"]))
        things[t["key"]] = t
    for r in conn.execute(
        f"""SELECT h.*, d.zotero_key AS attachment FROM highlights h JOIN documents d ON d.id = h.document_id
            WHERE {CODED} OR h.zotero_key IN (SELECT value FROM json_each(?))""", (json.dumps(sorted(keys)),)
    ):
        if r["zotero_key"] not in things:  # made here, and Zotero does not have it yet
            things[r["zotero_key"]] = {"attachment": r["attachment"], "tags": json.loads(r["tags_json"]), "state": highlights.state_of(r), "trashed": False, "embedded": bool(r["embedded"])}
    _note_elsewhere(conn, things)
    book, now = load(conn), used(conn)
    # the note first: a code it says was deleted and came back has there its colour and memo
    again = [book.join(codebook.read_note(note).get(codebook.PREFIX), now) for note in library.codebook_notes()]
    book.remember(now)
    _save(conn, book, tell_zotero=any(again))
    return things


def join_tags(base: Iterable[str], mine: Iterable[str], theirs: Iterable[str]) -> Set[str]:
    base, mine = set(base), set(mine)
    return set(theirs) - (base - mine) | (mine - base)


def _note_elsewhere(conn: sqlite3.Connection, things: Dict[str, Thing]) -> None:
    here = {r[0] for r in conn.execute("SELECT zotero_key FROM highlights")}
    wanted = {
        (key, tag): "trash" if t["trashed"] else "highlight" if t["attachment"] else "item"
        for key, t in things.items() if key not in here for tag in codes_in(t["tags"])
    }
    if {(r["zotero_key"], r["tag"]): r["kind"] for r in conn.execute("SELECT * FROM coded_elsewhere")} != wanted:
        conn.execute("DELETE FROM coded_elsewhere")
        conn.executemany("INSERT INTO coded_elsewhere (zotero_key, tag, kind) VALUES (?, ?, ?)", [(*k, kind) for k, kind in wanted.items()])


def first_look() -> None:
    """Brings the codes the first time they are asked for, in a library synchronised before there were codes here."""
    with db_session() as conn:
        if _setting(conn, "codes_synced", 0) or not conn.execute("SELECT 1 FROM documents WHERE zotero_key != '' LIMIT 1").fetchone():
            return
    try:
        _with_zotero(absorb)
    except zotero.ZoteroError:  # it comes with the next synchronisation
        pass


def absorb(conn: sqlite3.Connection, library: Library) -> None:
    """Brings the codes and the codebook of Zotero. Part of synchronising."""
    _everywhere(conn, library)
    _set(conn, "codes_synced", 1)


def _retag(conn: sqlite3.Connection, things: Dict[str, Thing], change: Callable[[str, Set[str]], Set[str]]) -> Dict[str, Any]:
    """Changes the tags of things, and gives what was done as `code_edits` keeps it."""
    from app.services import checking  # which imports this module

    done: Dict[str, Any] = {"highlights": {}, "items": {}}
    for key, t in things.items():
        before, after = sorted(t["tags"]), sorted(change(key, set(t["tags"])))
        if before == after or t["embedded"]:
            continue
        if t["attachment"]:
            state = {**t["state"], "tags_json": json.dumps(after, ensure_ascii=False)}
            highlights._put(conn, key, t["attachment"], state, t["state"])
            done["highlights"][key] = {"before": before, "after": after}
            t["state"] = state
        else:
            waiting = conn.execute("SELECT base_json FROM item_tag_queue WHERE zotero_key = ?", (key,)).fetchone()
            base = json.loads(waiting[0]) if waiting else before
            conn.execute("DELETE FROM item_tag_queue WHERE zotero_key = ?", (key,))
            if set(base) != set(after):
                conn.execute("INSERT INTO item_tag_queue (zotero_key, base_json, mine_json) VALUES (?, ?, ?)", (key, json.dumps(base, ensure_ascii=False), json.dumps(after, ensure_ascii=False)))
            done["items"][key] = {"before": before, "after": after}
        t["tags"] = after
    _note_elsewhere(conn, things)
    checking.follow_codes(conn, done["highlights"])
    return done


# --------------------------------------------------------------------------- what the user does to a code


def _record(conn: sqlite3.Connection, action: str, label: str, before: Book, after: Book, renames: Optional[Dict[str, Optional[str]]] = None, done: Optional[Dict[str, Any]] = None) -> None:
    touched = {k for k in before.meta.keys() | after.meta.keys() if before.meta.get(k) != after.meta.get(k)}
    if not touched and before.codes == after.codes and not done:
        return
    book = {
        "added": sorted(after.codes - before.codes), "dropped": sorted(before.codes - after.codes),
        "meta": {k: [before.meta.get(k), after.meta.get(k)] for k in touched},
    }
    insert_row(conn, "code_edits", {
        "action": action, "label": label, "renames_json": json.dumps(renames or {}, ensure_ascii=False), "changes_json": json.dumps({"book": book, **(done or {})}, ensure_ascii=False),
        "after_edit": conn.execute("SELECT COALESCE(MAX(id), 0) FROM highlight_edits").fetchone()[0], "created_at": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
    })


def create(conn: sqlite3.Connection, name: str, color: str = "", memo: str = "") -> str:
    highlights._begin(conn)
    before, book, now = load(conn), load(conn), used(conn)
    tag = book.tag_for(name, now)
    if tag in book.all(now):
        raise CodeError("Já existe um código com esse nome.")
    book.remember([tag])
    book.describe(key_of(tag), color, memo, now)
    _save(conn, book)
    _record(conn, "create", path_of(tag), before, book)
    return key_of(tag)


def _tag_of(book: Book, key: str, now: Set[str]) -> str:
    tag = next((t for t in book.all(now) if key_of(t) == key), None)
    if not tag:
        raise CodeError("Este código não existe mais. Recarregue a página.")
    return tag


def describe(conn: sqlite3.Connection, key: str, color: Optional[str] = None, memo: Optional[str] = None, children: bool = False) -> None:
    """Changes the colour and the memo of a code. With `children`, the colour goes also to every code under it, as one change to undo."""
    highlights._begin(conn)
    before, book, now = load(conn), load(conn), used(conn)
    tag = _tag_of(book, key, now)
    book.describe(key, color, memo, now)
    if children and color is not None:
        for k in [key_of(t) for t in book.all(now)]:
            if k != key and under(k, key):
                book.describe(k, color, used=now)
    _save(conn, book)
    _record(conn, "describe", path_of(tag), before, book)


def _with_zotero(change: Callable[[sqlite3.Connection, Library], Any]) -> Any:
    """Runs a change that must reach everything in Zotero, over what is there at this moment."""
    with highlights.mirror_lock:
        with db_session() as conn:
            settings = get_settings(conn)
        library = zotero.open_library(settings, fresh=True)
        with db_session() as conn:
            highlights._begin(conn)
            return change(conn, library)


def rename(key: str, to: str) -> str:
    """Gives a code, and those under it, another name or place. If there is a code with that name, the two become one."""
    return _rename([key], lambda path: clean(to))[0]


def move(keys: Sequence[str], to: str, join: bool = False) -> None:
    """
    Puts codes, with those under them, inside another or, with no `to`, at the first level; with `join`, they become one
    with it. The codes they were under stay in the tree, even when it was all they had. One change to undo, however many.
    """
    to = clean(to)

    def place(path: str) -> str:
        name = path[len(codebook.above(path)[-1]) + 1:] if codebook.above(path) else path
        return to if join else f"{to}/{name}" if to else name

    moved = [k for k in _tops(keys) if place(k).lower() != k]
    if moved:
        _rename(moved, place, keep_parents=True)


def _tops(keys: Sequence[str]) -> List[str]:
    """These codes without the ones that go along with another of them."""
    return [k for k in dict.fromkeys(keys) if not any(k != other and under(k, other) for other in keys)]


def _rename(keys: Sequence[str], place: Callable[[str], str], keep_parents: bool = False) -> List[str]:
    """Gives each of these codes the path that `place` makes of the one it has, one after the other, as one change. Gives their new keys."""
    for key in keys:
        wanted = place(key).lower()
        if not wanted:
            raise CodeError("Escreva o nome do código.")
        if any(wanted != k and under(wanted, k) for k in keys):
            raise CodeError("Um código não pode ficar dentro dele mesmo.")

    def change(conn: sqlite3.Connection, library: Library) -> List[str]:
        things = _everywhere(conn, library)
        before, book = load(conn), load(conn)
        labels, new_keys, joins = [], [], False
        every: Dict[str, str] = {}
        done: Dict[str, Any] = {"highlights": {}, "items": {}}
        for key in keys:
            now = used(conn)
            old = path_of(_tag_of(book, key, now))
            known = {key_of(t): t for t in book.all(now)}
            path = codebook.spelled(place(old), [t for k, t in known.items() if not under(k, key)])
            head = codebook.head(known.values())
            renames = {}
            for tag in {*book.codes, *now, *known.values()}:
                if under(key_of(tag), key):
                    new = path + path_of(tag)[len(old):]
                    same_code = new.lower() == key_of(tag)  # only capitals change
                    target = known.get(new.lower())
                    renames[tag] = head + new if same_code or not target or under(key_of(target), key) else target
            renames = {a: b for a, b in renames.items() if a != b}
            joins = joins or (path.lower() != key and path.lower() in known)
            for kind, changed in _retag(conn, things, lambda _, tags: {renames.get(t, t) for t in tags}).items():
                for k, c in changed.items():  # what an earlier code changed is still as it was before that
                    done[kind][k] = {"before": done[kind].get(k, c)["before"], "after": c["after"]}
            if keep_parents:
                book.keep_parents(codebook.above(key), now)
            book.rename(renames, now)
            every.update(renames)
            labels.append(old)
            new_keys.append(path.lower())
        _save(conn, book)
        _move_lists(conn, {key_of(a): key_of(b) for a, b in every.items()})
        _record(conn, "join" if joins else "rename", ", ".join(labels), before, book, every, done)
        return new_keys

    return _with_zotero(change)


def delete(keys: Sequence[str]) -> None:
    """Takes codes, and those under them, off everything that has them. One change to undo, however many they are."""
    tops = _tops(keys)

    def change(conn: sqlite3.Connection, library: Library) -> None:
        things = _everywhere(conn, library)
        before, book, now = load(conn), load(conn), used(conn)
        old = ", ".join(path_of(_tag_of(book, key, now)) for key in tops)
        gone = {t for t in {*book.codes, *now, *book.all(now)} if any(under(key_of(t), key) for key in tops)}
        done = _retag(conn, things, lambda _, tags: tags - gone)
        book.delete(gone, used(conn))
        _save(conn, book)
        _record(conn, "delete", old, before, book, dict.fromkeys(gone), done)

    _with_zotero(change)


def undoable(conn: sqlite3.Connection) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT id, action, label, created_at AS at FROM code_edits WHERE undone = 0 ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def undo(edit_id: int) -> None:
    """Takes back the latest change to a code. What was coded meanwhile stays."""

    def back(conn: sqlite3.Connection, library: Optional[Library]) -> None:
        last = undoable(conn)
        if not last or last["id"] != edit_id:
            raise CodeError("Desfaça primeiro a mudança mais recente.")
        if library:
            changed = {**changes["highlights"], **changes["items"]}
            _retag(conn, _everywhere(conn, library, changed), lambda key, tags: join_tags(changed[key]["after"], changed[key]["before"], tags) if key in changed else tags)
        book, was = load(conn), changes["book"]
        book.codes = book.codes - set(was["added"]) | set(was["dropped"])
        left = {key_of(t) for t in book.all(used(conn))}
        for key, (before, after) in was["meta"].items():
            if codebook.alike(book.meta.get(key), after):  # not changed again, here or in another program
                live = before and not before["removed"]
                book._put(key, before["color"] if live else "", before["memo"] if live else "", removed=not live and key not in left)
        for key in {key_of(t) for t in was["added"]} - left - was["meta"].keys():
            book._put(key, removed=True)  # or the note of Zotero, which may have it, would bring it back
        _save(conn, book)
        conn.execute("UPDATE code_edits SET undone = 1 WHERE id = ?", (edit_id,))
        _move_lists(conn, {key_of(new): key_of(old) for old, new in json.loads(row["renames_json"]).items() if new and row["action"] == "rename"})

    with db_session() as conn:
        row = conn.execute("SELECT * FROM code_edits WHERE id = ? AND undone = 0", (edit_id,)).fetchone()
        if not row:
            raise CodeError("Esta mudança já foi desfeita.")
        changes = json.loads(row["changes_json"])
        if "highlights" not in changes:  # only the codebook changed, and that needs nothing from Zotero
            highlights._begin(conn)
            return back(conn, None)
    _with_zotero(back)


# --------------------------------------------------------------------------- pinned and recent codes


def _move_lists(conn: sqlite3.Connection, moves: Dict[str, str]) -> None:
    for name in ("codes_recent", "codes_pinned"):
        _set(conn, name, list(dict.fromkeys(moves.get(k, k) for k in _setting(conn, name, []))))


def pin(conn: sqlite3.Connection, key: str, pinned: bool) -> None:
    highlights._begin(conn)
    book, now = load(conn), used(conn)
    _tag_of(book, key, now)
    known = {key_of(t) for t in book.all(now)}
    keys = [k for k in _setting(conn, "codes_pinned", []) if k != key and k in known]
    if pinned and len(keys) >= MAX_PINNED:
        raise CodeError(f"Já há {MAX_PINNED} códigos fixados. Solte um antes.")
    _set(conn, "codes_pinned", [*keys, key] if pinned else keys)
    if pinned:
        book.keep_parents([key], now)
        _save(conn, book)


# --------------------------------------------------------------------------- coding


def tag_to_apply(conn: sqlite3.Connection, name: str) -> str:
    """The tag for a code the user is putting on something, which makes the code if it is new."""
    book = load(conn)
    try:
        tag = book.tag_for(name, used(conn))
    except ValueError as e:
        raise CodeError(str(e)) from e
    book.remember([tag])
    _save(conn, book)
    _set(conn, "codes_recent", [key_of(tag), *(k for k in _setting(conn, "codes_recent", []) if k != key_of(tag))][:MAX_RECENT])
    return tag


def apply(conn: sqlite3.Connection, highlight_ids: Sequence[int], add: Sequence[str] = (), remove: Sequence[str] = ()) -> Dict[str, Any]:
    """Puts codes on highlights of one work, by name, and takes others off, by key. One change to undo, however many they are."""
    highlights._begin(conn)
    rows = [highlights.get(conn, i) for i in dict.fromkeys(highlight_ids)]
    if not rows or len({r["work_id"] for r in rows}) > 1:
        raise HighlightError("Escolha destaques de uma obra só.")
    free = [r for r in rows if not r["embedded"]]
    if not free:
        highlights._editable(conn, rows[0]["id"])
    tags = [tag_to_apply(conn, name) for name in add]
    gone = set(remove)
    changes = {}
    for r in free:
        before = highlights.state_of(r)
        now = {t for t in json.loads(r["tags_json"]) if not (is_code(t) and key_of(t) in gone)}
        now |= {t for t in tags if key_of(t) not in {key_of(n) for n in codes_in(now)}}
        after = {**before, "tags_json": json.dumps(sorted(now), ensure_ascii=False)}
        if not highlights.same(before, after):
            changes[r["zotero_key"]] = {"attachment": r["attachment_key"], "before": before, "after": after}
    if not changes:
        return highlights._result(conn, rows[0]["work_id"], [r["zotero_key"] for r in free])
    return highlights._record(conn, rows[0]["work_id"], "code", changes)


# --------------------------------------------------------------------------- the tree, and what has a code


def tree(conn: sqlite3.Connection) -> Dict[str, Any]:
    """
    Every code in order, each after the one it is under. `own` are the highlights with that very code, `total` those with it
    or with one under it, and `elsewhere` the ones in works of Zotero that are not here.
    """
    book, now = load(conn), used(conn)
    own: Dict[str, int] = defaultdict(int)
    total: Dict[str, int] = defaultdict(int)
    elsewhere: Dict[str, int] = defaultdict(int)

    def branch(tags: Iterable[str]) -> Set[str]:
        return {k for t in codes_in(tags) for k in (key_of(t), *codebook.above(key_of(t)))}

    for (tags,) in conn.execute(f"SELECT tags_json FROM highlights h WHERE {CODED}"):
        tags = json.loads(tags)
        for key in {key_of(t) for t in codes_in(tags)}:
            own[key] += 1
        for key in branch(tags):
            total[key] += 1
    for (tags,) in conn.execute("SELECT json_group_array(tag) FROM coded_elsewhere WHERE kind = 'highlight' GROUP BY zotero_key"):
        for key in branch(json.loads(tags)):
            elsewhere[key] += 1
    codes = []
    for tag in book.all(now):
        key = key_of(tag)
        meta = book.live(key) or {"color": "", "memo": ""}
        codes.append({"key": key, "path": path_of(tag), "color": meta["color"], "memo": meta["memo"], "own": own[key], "total": total[key], "elsewhere": elsewhere[key]})
    known = {c["key"] for c in codes}
    return {
        "codes": codes, "undoable": undoable(conn), "synced": bool(_setting(conn, "codes_synced", 0)),
        **{name: [k for k in _setting(conn, f"codes_{name}", []) if k in known] for name in ("pinned", "recent")},
    }


def find(conn: sqlite3.Connection, every: Sequence[str] = (), some: Sequence[str] = (), none: Sequence[str] = (), branch: bool = True, only: Optional[Set[int]] = None) -> Dict[str, Any]:
    """The coded highlights with all of these codes, at least one of those, and none of the last ones, by work. With `branch`, a code stands also for those under it."""
    def has(keys: Set[str], wanted: str) -> bool:
        return codebook.has_codes(keys, [wanted]) if branch else wanted in keys

    ids = []
    for r in conn.execute(f"SELECT h.id, h.tags_json FROM highlights h JOIN documents d ON d.id = h.document_id WHERE {CODED} AND {ONLY}", _only(only)):
        keys = {key_of(t) for t in codes_in(json.loads(r["tags_json"]))}
        if keys and all(has(keys, k) for k in every) and (not some or any(has(keys, k) for k in some)) and not any(has(keys, k) for k in none):
            ids.append(r["id"])
    return passages(conn, ids)


def passages(conn: sqlite3.Connection, ids: Sequence[int]) -> Dict[str, Any]:
    """These highlights with their codes and what they cite, by work."""
    items = excerpts.of_highlights(conn, "h.id IN (SELECT value FROM json_each(:ids))", {"ids": json.dumps(list(ids))})
    for i in items:
        i["codes"] = sorted((path_of(t) for t in codes_in(i.pop("tags"))), key=codebook.order)
    groups = excerpts.by_work(conn, items)
    left = excerpts.MOST
    for g in groups:
        g["total"] = len(g["items"])
        g["items"], left = g["items"][:left], max(0, left - g["total"])
    excerpts.say_cited(conn, [i for g in groups for i in g["items"]])
    return {"total": len(items), "groups": groups}


ONLY = "(:only IS NULL OR d.work_id IN (SELECT value FROM json_each(:only)))"


def _only(only: Optional[Set[int]]) -> Dict[str, Any]:
    return {"only": maps._ids(only)}


# --------------------------------------------------------------------------- what goes to Zotero: see zotero_write.py


def waiting(conn: sqlite3.Connection) -> Tuple[List[sqlite3.Row], int]:
    """The items whose codes Zotero must receive, and whether the codebook must go too: a number that grows with each change."""
    return conn.execute("SELECT * FROM item_tag_queue ORDER BY rowid").fetchall(), _setting(conn, "codebook_waiting", 0)


def item_sent(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    """An item has the codes it had here when they were sent; what was changed meanwhile still goes."""
    conn.execute("DELETE FROM item_tag_queue WHERE zotero_key = ? AND mine_json = ?", (row["zotero_key"], row["mine_json"]))
    conn.execute("UPDATE item_tag_queue SET base_json = ? WHERE zotero_key = ?", (row["mine_json"], row["zotero_key"]))


def note_to_send(conn: sqlite3.Connection, notes: Sequence[str]) -> Optional[str]:
    """The codebook joined with that of the notes Zotero has now, the first being the one to rewrite. None when it already says the same."""
    highlights._begin(conn)
    book, now = load(conn), used(conn)
    for note in notes:
        book.join(codebook.read_note(note).get(codebook.PREFIX), now)
    book.renew()
    _save(conn, book, tell_zotero=False)
    prefixes = codebook.read_note(notes[0]) if notes else {}
    if codebook.same_section(prefixes.get(codebook.PREFIX), book.section()):
        return None
    return codebook.write_note(book, prefixes, sorted(now))


def reviving(conn: sqlite3.Connection) -> bool:
    """Whether the note has the colour or memo of a code that came back, and so must wait for the plugin to see the code."""
    return bool(load(conn).reviving())


def note_sent(conn: sqlite3.Connection, number: int) -> None:
    conn.execute("DELETE FROM app_settings WHERE key = 'codebook_waiting' AND value = ?", (json.dumps(number),))
