"""Historiographical currents ("schools" in the database): a tree of named groups of authors.

An author with a work here is a member by id (`school_members`), and one who is only cited, by name (`school_names`). Who cites
them is in `crossing.py`.
"""

import sqlite3
from collections import defaultdict
from typing import Any, Dict, List, Optional, Set

from app.services.ingestor import slugify
from app.services.names import name_tokens, same_person, strip_accents

FIELDS = ("name", "description", "color", "parent_id")


def _children(conn: sqlite3.Connection) -> Dict[Optional[int], List[sqlite3.Row]]:
    children: Dict[Optional[int], List[sqlite3.Row]] = defaultdict(list)
    for r in conn.execute("SELECT * FROM schools ORDER BY name"):
        children[r["parent_id"]].append(r)
    return children


def descendants(conn: sqlite3.Connection, school_id: int) -> Set[int]:
    """The current itself and every current nested under it."""
    children, found, queue = _children(conn), set(), [school_id]
    while queue:
        current = queue.pop()
        if current not in found:
            found.add(current)
            queue += [c["id"] for c in children[current]]
    return found


def _marks(ids) -> str:
    return ",".join("?" * len(ids))


def members(conn: sqlite3.Connection, school_id: int) -> List[Dict[str, Any]]:
    """Who is in it. Without an `id` are those who are only cited. Someone who is also in a current inside it comes once for each."""
    ids = list(descendants(conn, school_id))
    rows = conn.execute(
        f"""SELECT t.id, t.name, s.id AS school_id, s.name AS school_name FROM school_members sm
            JOIN thinkers t ON t.id = sm.thinker_id JOIN schools s ON s.id = sm.school_id WHERE sm.school_id IN ({_marks(ids)})
            UNION ALL
            SELECT NULL, sn.name, s.id, s.name FROM school_names sn JOIN schools s ON s.id = sn.school_id WHERE sn.school_id IN ({_marks(ids)})""",
        ids + ids,
    )
    return sorted((dict(r) for r in rows), key=lambda m: strip_accents(m["name"]).lower())


def key_of(member: Dict[str, Any]) -> str:
    """The same for one author in two currents."""
    return f"a{member['id']}" if member["id"] else " ".join(name_tokens(member["name"])) or member["name"].lower()


def list_tree(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    children = _children(conn)

    def node(r: sqlite3.Row) -> Dict[str, Any]:
        return {
            **{k: r[k] for k in ("id", *FIELDS)},
            "authors": len({key_of(m) for m in members(conn, r["id"])}),
            "children": [node(c) for c in children[r["id"]]],
        }

    return [node(r) for r in children[None]]


def named(conn: sqlite3.Connection, school_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM schools WHERE id = ?", (school_id,)).fetchone()
    if not row:
        raise LookupError("Corrente não encontrada.")
    return row


def create(conn: sqlite3.Connection, name: str, description: str = "", color: str = "", parent_id: Optional[int] = None) -> int:
    slug, n = slugify(name), 2
    while conn.execute("SELECT 1 FROM schools WHERE slug = ?", (slug,)).fetchone():
        slug, n = f"{slugify(name)}-{n}", n + 1
    return conn.execute(
        "INSERT INTO schools (name, slug, description, color, parent_id) VALUES (?, ?, ?, ?, ?)",
        (name, slug, description, color or "#5aa0ff", parent_id),
    ).lastrowid


def update(conn: sqlite3.Connection, school_id: int, changes: Dict[str, Any]) -> None:
    if changes.get("parent_id") in descendants(conn, school_id):
        raise ValueError("Uma corrente não pode ficar dentro dela mesma.")
    for field in FIELDS:
        if field in changes:
            conn.execute(f"UPDATE schools SET {field} = ? WHERE id = ?", (changes[field], school_id))


def add(conn: sqlite3.Connection, school_id: int, name: str) -> None:
    """Puts an author in a current: the one here with this name or, when there is none, the name."""
    name = name.strip()
    here = [r["id"] for r in conn.execute("SELECT id, name FROM thinkers") if r["name"].lower() == name.lower() or same_person(r["name"], name)]
    if len(here) == 1:
        conn.execute("INSERT OR IGNORE INTO school_members (school_id, thinker_id) VALUES (?, ?)", (school_id, here[0]))
    elif not any(same_person(r["name"], name) for r in conn.execute("SELECT name FROM school_names WHERE school_id = ?", (school_id,))):
        conn.execute("INSERT OR IGNORE INTO school_names (school_id, name) VALUES (?, ?)", (school_id, name))


def remove(conn: sqlite3.Connection, school_id: int, name: str) -> None:
    conn.execute("DELETE FROM school_members WHERE school_id = ? AND thinker_id IN (SELECT id FROM thinkers WHERE name = ?)", (school_id, name))
    conn.execute("DELETE FROM school_names WHERE school_id = ? AND name = ?", (school_id, name))
