import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import db_session, json_loads
from app.services import excerpts

router = APIRouter(prefix="/api/hypotheses", tags=["hypotheses"])

EVIDENCE = {"supports": "supporting_evidence_json", "contradicts": "contradicting_evidence_json"}


class HypothesisCreate(BaseModel):
    title: str = Field(min_length=1, pattern=r"\S")
    claim: str = ""
    falsification_criterion: str = ""


class HypothesisUpdate(BaseModel):
    title: str = Field(default="", min_length=1, pattern=r"\S")
    claim: str = ""
    falsification_criterion: str = ""
    competing_explanations: str = ""
    status: Literal["active", "sharpened", "contested", "killed", "proven"] = "active"
    kill_reason: str = ""


class EvidenceSet(BaseModel):
    event_id: int
    side: Optional[Literal["supports", "contradicts"]]  # None takes the passage off the hypothesis


class HighlightsSet(BaseModel):
    ids: List[int] = Field(min_length=1, max_length=excerpts.MOST)
    side: Literal["supports", "contradicts"]
    origin: str = Field(default="", max_length=600)  # the code, or codes, they were found by


class HighlightsGone(BaseModel):
    highlights: List[str] = Field(min_length=1)


def _get(conn: sqlite3.Connection, hypothesis_id: int) -> Dict[str, Any]:
    r = conn.execute("SELECT * FROM hypotheses WHERE id = ?", (hypothesis_id,)).fetchone()
    if not r:
        raise HTTPException(status_code=404, detail="Hipótese não encontrada.")
    keys = ("id", "code", "title", "claim", "falsification_criterion", "competing_explanations", "status", "kill_reason", "updated_at")
    sides = {side: json_loads(r[col], []) for side, col in EVIDENCE.items()}
    marks = json.dumps([e["highlight"] for items in sides.values() for e in items if e.get("highlight")])
    now = dict(conn.execute("SELECT zotero_key, id FROM highlights WHERE zotero_key IN (SELECT value FROM json_each(?))", (marks,)))
    for items in sides.values():
        for e in items:
            if e.get("highlight"):
                e["highlight_id"] = now.get(e["highlight"])  # its id changes, and it may be gone from Zotero: the copy stays
    return {**{k: r[k] for k in keys}, **sides}


def _save(conn: sqlite3.Connection, hypothesis_id: int, changes: Dict[str, Any]) -> Dict[str, Any]:
    changes = {**changes, "updated_at": datetime.now().strftime("%Y-%m-%d")}
    conn.execute(
        f"UPDATE hypotheses SET {', '.join(f'{k} = ?' for k in changes)} WHERE id = ?", [*changes.values(), hypothesis_id]
    )
    return _get(conn, hypothesis_id)


@router.get("")
def list_all() -> List[Dict[str, Any]]:
    with db_session() as conn:
        return [_get(conn, r["id"]) for r in conn.execute("SELECT id FROM hypotheses ORDER BY id")]


@router.post("")
def create(req: HypothesisCreate) -> Dict[str, Any]:
    with db_session() as conn:
        n = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS n FROM hypotheses").fetchone()["n"]
        while conn.execute("SELECT 1 FROM hypotheses WHERE code = ?", (f"H{n}",)).fetchone():
            n += 1
        now = datetime.now().strftime("%Y-%m-%d")
        cur = conn.execute(
            "INSERT INTO hypotheses (code, title, claim, falsification_criterion, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (f"H{n}", req.title.strip(), req.claim, req.falsification_criterion, now, now),
        )
        return _get(conn, cur.lastrowid)


@router.patch("/{hypothesis_id}")
def update(hypothesis_id: int, req: HypothesisUpdate) -> Dict[str, Any]:
    with db_session() as conn:
        _get(conn, hypothesis_id)
        return _save(conn, hypothesis_id, req.model_dump(exclude_unset=True))


@router.delete("/{hypothesis_id}")
def delete(hypothesis_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        _get(conn, hypothesis_id)
        conn.execute("DELETE FROM hypotheses WHERE id = ?", (hypothesis_id,))
        return {"deleted": hypothesis_id}


@router.post("/{hypothesis_id}/evidence")
def set_evidence(hypothesis_id: int, req: EvidenceSet) -> Dict[str, Any]:
    """Files a cited passage for or against the hypothesis. A copy is kept, so re-reading a work does not lose it."""
    with db_session() as conn:
        h = _get(conn, hypothesis_id)
        lists = {side: [e for e in h[side] if e.get("event_id") != req.event_id] for side in EVIDENCE}
        if req.side:
            row = conn.execute(
                """SELECT ce.id AS event_id, w.id AS work_id, w.title, w.year, ce.page_num, ce.printed_page, ce.quote_passage AS quote
                   FROM citation_events ce JOIN works w ON w.id = ce.citing_work_id WHERE ce.id = ?""",
                (req.event_id,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Trecho não encontrado.")
            lists[req.side].append(dict(row))
        return _save(conn, hypothesis_id, {EVIDENCE[side]: json.dumps(items) for side, items in lists.items()})


@router.post("/{hypothesis_id}/highlights")
def add_highlights(hypothesis_id: int, req: HighlightsSet) -> Dict[str, Any]:
    """
    Files many highlights at once, with a copy of each. Those already in the hypothesis stay where they are, even on the other
    side, as the user put them there one by one. `added` are the keys of the new ones, to take them back.
    """
    with db_session() as conn:
        h = _get(conn, hypothesis_id)
        there = {e.get("highlight") for side in EVIDENCE for e in h[side]}
        found = excerpts.of_highlights(conn, f"{excerpts.SAYS} AND h.id IN (SELECT value FROM json_each(:ids))", {"ids": json.dumps(req.ids)})
        keys = dict(conn.execute("SELECT id, zotero_key FROM highlights WHERE id IN (SELECT value FROM json_each(?))", (json.dumps(req.ids),)))
        new = [
            {
                "event_id": None, "highlight": key, "origin": req.origin, "work_id": g["work"]["id"], "title": g["work"]["title"], "year": g["work"]["year"],
                "page_num": i["page_num"], "printed_page": i["printed_page"], "quote": i["text"], "comment": i["comment"],
            }
            for g in excerpts.by_work(conn, found) for i in g["items"] if (key := keys[int(i["id"][1:])]) not in there
        ]
        if not found:
            raise HTTPException(status_code=404, detail="Estes destaques não existem mais. Recarregue a página.")
        saved = _save(conn, hypothesis_id, {EVIDENCE[req.side]: json.dumps(h[req.side] + new)}) if new else h
        return {"hypothesis": saved, "added": [e["highlight"] for e in new], "already": len(found) - len(new)}


@router.post("/{hypothesis_id}/highlights/remove")
def remove_highlights(hypothesis_id: int, req: HighlightsGone) -> Dict[str, Any]:
    with db_session() as conn:
        h, gone = _get(conn, hypothesis_id), set(req.highlights)
        return _save(conn, hypothesis_id, {EVIDENCE[side]: json.dumps([e for e in h[side] if e.get("highlight") not in gone]) for side in EVIDENCE})
