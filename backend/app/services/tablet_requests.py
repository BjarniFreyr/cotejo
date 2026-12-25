"""What the user said of the citations while reading in the tablet: that one is right, that it is none, which work it is of, or what passage it has;
and the citations that they made there, which the program had not found.

The tablet leaves its requests in Koofr, or in a file (`src/requests.ts` of the reader has their shape), and `tablet.py` keeps the last ones it
wrote. Nothing changes until the user clicks. Then each request goes through `corrections.py`, as if it was done in the Reader, and can be undone.

A request names its citations by the reference they were extracted from and by how the package had them, never by id, as ids change with each
reading. If the citation is as it was, the request is carried out. If it changed here meanwhile, or is not here any more, the user chooses.

What is said of the work and what is said of the passage are requests apart, and neither gets in the way of the other: changing the passage, here or
there, does not make the citation another one for the first, and only the passage counts for the second.

A citation made there (`create`) has no reference to be named by. It is `made`, a number that stays the same when the user changes it there, as each
change is a new request, and the one before it is taken back: here the citation is undone and made again. If it was corrected here meanwhile, it
cannot be undone, and the user chooses between the two.

`tablet_requests` has those that were dealt with. They go in the next package of the work, and the tablet forgets them (`pack/bundle.py`
of the reader). One that the user took back there after sending it comes as `withdrawn`: what it did here is undone.
"""

import json
import sqlite3
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any, Dict, List, Literal, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field, ValidationError

from app.services import corrections
from app.services.documents import size_of

Row = Dict[str, Any]
FORMAT = 1  # of the file, which is the one of the tablet
Kind = Literal["work", "letter", "newspaper", "periodical piece", "court case", "archive", "law", "report", "parliament"]


# --------------------------------------------------------------------------- what the tablet writes


class Origin(BaseModel):
    page: int
    pos: int
    note: str
    raw: str


class Cited(BaseModel):
    author: str = Field(max_length=2000)
    title: str = Field(max_length=2000)
    year: int = Field(ge=0, le=2100)
    kind: Kind
    key: str = Field(default="", max_length=20)  # of Zotero
    work: Optional[int] = None  # here


class Passage(BaseModel):
    """Where a passage is in the text that the tablet has, what it says, and what it said before, which is nothing in a citation made there."""

    start: Tuple[int, int]
    end: Tuple[int, int]
    text: str = Field(min_length=1, max_length=corrections.MAX_PASSAGE)
    was: str
    printed: str = ""


class Name(BaseModel):
    """A citation, as the package had it."""

    origins: List[Origin] = Field(min_length=1)
    page: int
    printed: str = ""
    cited: Cited
    review: str = ""
    quote: str = ""


class About(BaseModel):
    title: str
    attachment: str = ""
    size: int = 0


class Request(BaseModel):
    id: str = Field(min_length=4, max_length=40)
    at: str
    about: About
    what: Literal["confirm", "reject", "update", "resize", "create"]
    of: List[Name] = Field(max_length=20000)  # none with `create`
    made: Optional[int] = None  # only with `create`
    cited: Optional[Cited] = None
    passage: Optional[Passage] = None
    withdrawn: bool = False


def _whole(r: Request) -> bool:
    """Whether a request has what it needs."""
    if r.what == "create":
        return bool(r.cited and r.passage and r.made) and not r.of
    return bool(r.of) and (r.what != "update" or bool(r.cited)) and (r.what != "resize" or bool(r.passage) and len(r.of) == 1)


def understood(said: Any) -> Row:
    """What came from the tablet, checked, as it is kept. A ValueError is for the user."""
    if not isinstance(said, dict) or not isinstance(said.get("requests"), list):
        raise ValueError("Este arquivo não tem correções feitas no tablet.")
    try:
        if said.get("format") != FORMAT:
            raise ValueError
        requests = [Request.model_validate(r) for r in said["requests"]]
        if not all(map(_whole, requests)):
            raise ValueError
    except (ValidationError, ValueError):
        raise ValueError("As correções do tablet são de outra versão do leitor. Atualize-o, ou o Cotejo.") from None
    return {"at": str(said.get("at", "")), "requests": [r.model_dump() for r in requests]}


# --------------------------------------------------------------------------- finding what a request is about


def _identity(row: Row) -> Tuple[str, str, int, str]:
    return row["cited_author_name"], row["cited_title"], row["cited_year"], row["cited_kind"]


def _said(cited: Cited) -> Tuple[str, str, int, str]:
    return cited.author, cited.title, cited.year, cited.kind


def _as_it_was(name: Name, row: Row) -> bool:
    return _identity(row) == _said(name.cited) and row["review"] == name.review


def _but_for_passages(edits: Sequence[Row]) -> Tuple[Dict[int, str], List[Tuple[Row, Row]]]:
    """
    Changing a passage leaves the citation reviewed, but says nothing of its work. This gives the review that such citations had before, and
    the rows from which each correction was made, with that review.
    """
    reviews, befores = {}, []  # type: Dict[int, str], List[Tuple[Row, Row]]
    for edit in edits:
        befores += [(edit, {**r, "review": reviews.get(r["id"], r["review"])}) for r in edit["before"]]
        for r in edit["before"]:
            if edit["action"] == "resize":
                reviews.setdefault(r["id"], r["review"])
            else:
                reviews.pop(r["id"], None)
    return reviews, befores


def _likeness(name: Name, origins: Sequence[Row]) -> int:
    """How surely a citation stands for the reference that the tablet names: 4 is the very same."""
    best, claimed = 0, {"cited_author_name": name.cited.author, **corrections.NOWHERE}
    for origin in (o.model_dump() for o in name.origins):
        for own in origins:
            if own == origin:
                return 4
            if abs(own["page"] - origin["page"]) <= 1:
                best = max(best, corrections.how_alike(origin, own, claimed))
    return best


class _Work:
    """The citations of a work, to find in it those that the requests name. Each is found once."""

    def __init__(self, conn: sqlite3.Connection, work_id: int):
        self.rows = [dict(r) for r in conn.execute("SELECT * FROM citation_events WHERE citing_work_id = ? ORDER BY page_num, id", (work_id,))]
        self.origins = {r["id"]: json.loads(r["origins_json"]) for r in self.rows}
        self.reviews, self.befores = _but_for_passages(corrections.edits_of(conn, work_id))
        self.used: Dict[bool, Set[int]] = {False: set(), True: set()}

    def find(self, name: Name, passage: Optional[Passage] = None) -> Tuple[Optional[Row], bool]:
        """The citation, and whether it is as the tablet had it: its passage, if the request is about it, or its work."""
        used = self.used[bool(passage)]
        scored = [(s, r) for r in self.rows if r["id"] not in used and (s := _likeness(name, self.origins[r["id"]]))]
        top = max((s for s, _ in scored), default=0)
        near = [r for s, r in scored if s == top]
        same = [r for r in near if _as_it_was(name, {**r, "review": self.reviews.get(r["id"], r["review"])})]
        if passage:  # one reference may name several works, with the same passage
            own = [r for r in near if _identity(r) == _said(name.cited)]
            found = next((r for r in own if r["quote_passage"] in (passage.was, passage.text)), None) or (own[0] if own else self._changed(name, near, used))
            fits = bool(found) and found["quote_passage"] == passage.was
        else:
            found, fits = same[0] if same else self._changed(name, near, used), bool(same)
        if found:
            used.add(found["id"])
        return found, fits

    def _changed(self, name: Name, near: Sequence[Row], used: Set[int]) -> Optional[Row]:
        """What the citation has become. One reference may name several works, and the others are not it."""
        if edit := self._edit(name):
            ids = {r["id"] for r in edit["after"]}
            return next((r for r in self.rows if r["id"] in ids and r["id"] not in used), None)
        said = corrections.fold(f"{name.cited.author}{name.cited.title}")
        alike = [(SequenceMatcher(None, said, corrections.fold(f"{r['cited_author_name']}{r['cited_title']}"), autojunk=False).ratio(), r) for r in near]
        best = max(alike, key=lambda a: a[0], default=None)
        return best[1] if best and (len(near) == 1 or best[0] >= 0.5) else None

    def _edit(self, name: Name) -> Optional[Row]:
        """The last correction made here to the citation as the tablet had it."""
        origins = [o.model_dump() for o in name.origins]
        made = [e for e, r in self.befores if json.loads(r["origins_json"]) == origins and _as_it_was(name, r)]
        return next((e for e in reversed(made) if e["action"] != "resize"), None)

    def was_rejected(self, name: Name) -> bool:
        edit = self._edit(name)
        return bool(edit) and edit["action"] == "reject"


def _target(conn: sqlite3.Connection, cited: Cited) -> Row:
    """The fields of the work, as `corrections.update` takes them. One that is here goes by its number, whoever gave it."""
    work = conn.execute("SELECT id FROM works WHERE zotero_key != '' AND zotero_key = ?", (cited.key,)).fetchone() or (
        conn.execute("SELECT id FROM works WHERE id = ? AND title = ?", (cited.work, cited.title)).fetchone() if cited.work else None
    )
    if work:
        return {"cited_work_id": work["id"]}
    return {"cited_author_name": cited.author[:300], "cited_title": cited.title[:600], "cited_year": cited.year, "cited_kind": cited.kind, "cited_zotero_key": cited.key}


def _already(request: Request, target: Row, row: Row) -> bool:
    """Whether it is already here, by the hand of the user, what the request wants."""
    if request.what == "resize":
        return row["quote_passage"] == request.passage.text
    if not row["review"]:
        return False
    if request.what == "confirm":
        return _identity(row) == _said(request.of[0].cited)
    return request.what == "update" and all(row[k] == v for k, v in target.items())


class _Plan:
    """
    What there is to do for a request: `fits` are the citations as the tablet had them, `changed` those that are not any more, `missing` how many
    are not here. `before` are the numbers here of a citation made in the tablet and changed there, if it could not be undone, and `leaving` of
    those that are about to be.
    """

    def __init__(self, conn: sqlite3.Connection, request: Request, work: _Work, before: Set[int], leaving: Set[int]):
        self.request, self.fits, self.changed, self.missing = request, [], [], 0  # type: Request, List[Row], List[Row], int
        self.target = _target(conn, request.cited) if request.cited else {}
        if request.what == "create":
            same = [r for r in work.rows if r["id"] not in leaving and r["quote_passage"] == request.passage.text and all(r[k] == v for k, v in self.target.items())]
            if not same and before:
                self.changed = [r for r in work.rows if r["id"] in before]
                self.missing = int(not self.changed)
            elif not any(r["review"] for r in same):  # the program may have found it meanwhile, and then it is only right
                self.fits = same[:1]
            self.stuck = bool(self.changed or self.missing)
            self.nothing = any(r["review"] for r in same)
            return
        for name in request.of:
            row, same = work.find(name, request.passage)
            if not row:
                self.missing += not (request.what == "reject" and work.was_rejected(name))
            elif not _already(request, self.target, row):
                (self.fits if same else self.changed).append(row)
        self.stuck = bool(self.changed or self.missing)
        self.nothing = not self.stuck and not self.fits

    def carry_out(self, conn: sqlite3.Connection, work_id: int, rows: Sequence[Row]) -> int:
        """Gives the number of the edit."""
        if self.request.what == "create":
            passage = self.request.passage
            where = passage.start, passage.end, passage.text, self.target
            if rows and self.fits:
                return corrections.confirm(conn, rows[0]["id"])["edit_id"]
            return (corrections.update_as(conn, rows[0]["id"], *where) if rows else corrections.create_as(conn, work_id, *where))["edit_id"]
        first, also = rows[0]["id"], [r["id"] for r in rows[1:]]
        if self.request.what == "reject":
            return corrections.reject(conn, first, also)["edit_id"]
        if passage := self.request.passage:
            return corrections.resize_as(conn, first, passage.start, passage.end, passage.text)["edit_id"]
        if self.request.what == "confirm" and rows[0] in self.fits:
            return corrections.confirm(conn, first)["edit_id"]
        # What was confirmed there is the citation as it was there.
        target = self.target or _target(conn, self.request.of[0].cited)
        return corrections.update(conn, first, target, also=also)["edit_id"]


# --------------------------------------------------------------------------- what there is to do


def _works(conn: sqlite3.Connection) -> List[Row]:
    return [{"work_id": d["work_id"], "zotero_key": d["zotero_key"], "size": size_of(d)} for d in conn.execute("SELECT * FROM documents WHERE is_main = 1 AND format IN ('pdf', 'epub')")]


def _work_of(works: Sequence[Row], about: About) -> Optional[int]:
    """The work whose file it is, by its key in Zotero or, if it did not come from there, by its size."""
    if about.attachment:
        return next((w["work_id"] for w in works if w["zotero_key"] == about.attachment), None)
    return next((w["work_id"] for w in works if not w["zotero_key"] and w["size"] == about.size), None)


def _kept(conn: sqlite3.Connection) -> Dict[str, Row]:
    return {r["id"]: dict(r) for r in conn.execute("SELECT t.*, e.undone FROM tablet_requests t LEFT JOIN citation_edits e ON e.id = t.edit_id")}


def _keep(conn: sqlite3.Connection, request: Request, work_id: int, outcome: str, edit_id: Optional[int] = None, problem: str = "") -> None:
    conn.execute(
        """INSERT INTO tablet_requests (id, work_id, outcome, edit_id, problem, at) VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT (id) DO UPDATE SET outcome = excluded.outcome, edit_id = COALESCE(excluded.edit_id, edit_id), problem = excluded.problem, at = excluded.at""",
        (request.id, work_id, outcome, edit_id, problem, f"{datetime.now():%Y-%m-%d %H:%M:%S}"),
    )


def _made_by(conn: sqlite3.Connection, old: Optional[Row]) -> Set[int]:
    """The numbers of the citations that a request left here, if it is still in force; they may have been corrected or rejected later."""
    if not old or not old["edit_id"] or old["undone"]:
        return set()
    return {r["id"] for r in json.loads(conn.execute("SELECT after_json FROM citation_edits WHERE id = ?", (old["edit_id"],)).fetchone()[0])}


Pending = Tuple[Request, Optional[int], str, Optional[_Plan], str]


def _pending(conn: sqlite3.Connection, said: Sequence[Row]) -> List[Pending]:
    """The requests not dealt with, in the order to carry them out: what was taken back goes first, as something else may have been said of the same citation."""
    kept, works, open_, found = _kept(conn), _works(conn), {}, []  # type: Dict[str, Row], List[Row], Dict[int, _Work], List[Pending]
    again = {r["made"] for r in said if r["what"] == "create" and not r["withdrawn"] and not kept.get(r["id"], {}).get("outcome")}
    before: Dict[int, Set[int]] = {}  # by `made`
    leaving: Set[int] = set()
    for request in sorted((Request.model_validate(r) for r in said), key=lambda r: (not r.withdrawn, r.what != "resize", r.at)):  # a passage before its citation is rejected
        old = kept.get(request.id)
        problem = old["problem"] if old else ""
        if request.withdrawn:
            ids = _made_by(conn, old) if request.what == "create" else set()
            if ids and request.made in again and (problem or old["outcome"] != "applied"):  # it could not be undone: the user chooses in the other request
                before.setdefault(request.made, set()).update(ids)
                continue
            leaving |= ids
            if old and old["outcome"] == "applied" and not old["undone"]:
                found.append((request, old["work_id"], "undo", None, problem))
            elif not old or old["outcome"] != "withdrawn":
                if work_id := _work_of(works, request.about):
                    found.append((request, work_id, "forget", None, ""))
            continue
        if old and old["outcome"]:
            continue
        work_id = _work_of(works, request.about)
        if not work_id:
            found.append((request, None, "nowhere", None, ""))
            continue
        if work_id not in open_:
            open_[work_id] = _Work(conn, work_id)
        plan = _Plan(conn, request, open_[work_id], before.get(request.made, set()), leaving)
        found.append((request, work_id, "forget" if plan.nothing else "choose" if plan.stuck else "ready", plan, problem))
    return found


def _row(r: Row) -> Row:
    return {**{k: r[k] for k in ("id", "page_num", "printed_page", "review", "quote_passage")}, "author": r["cited_author_name"], "title": r["cited_title"], "year": r["cited_year"], "kind": r["cited_kind"]}


def _take_back(conn: sqlite3.Connection, request: Request, edit_id: int) -> None:
    """Undoes what a request did. A passage goes back also when something else was corrected later in the citation."""
    try:
        corrections.undo(conn, edit_id)
    except corrections.CorrectionError:
        edit = conn.execute("SELECT before_json, undone FROM citation_edits WHERE id = ?", (edit_id,)).fetchone()
        was = next(iter(json.loads(edit["before_json"])), {"id": 0})
        row = conn.execute("SELECT quote_passage FROM citation_events WHERE id = ?", (was["id"],)).fetchone()
        if edit["undone"] or request.what != "resize" or not row or row["quote_passage"] != request.passage.text or not was["start_page"]:
            raise
        corrections.resize_as(conn, was["id"], (was["start_page"], was["start_pos"]), (was["end_page"], was["end_pos"]), was["quote_passage"])


SHOWN = 5


def status(conn: sqlite3.Connection, said: Row) -> Row:
    """
    `items` are the requests to deal with, each `ready` to be carried out, to `undo` as the user took it back, to `choose` as the citation is not
    as it was, or of a work that is `nowhere` here. `done` are the last ones carried out and still in force.
    """
    items = []
    for request, work_id, state, plan, problem in _pending(conn, said["requests"]):
        if state == "forget":
            continue
        if request.what == "create":
            of = {"page_num": request.passage.end[0], "printed_page": request.passage.printed, "review": "", "quote_passage": request.passage.text}
        else:
            name = request.of[0]
            of = {"page_num": name.page, "printed_page": name.printed, "review": name.review, "quote_passage": name.quote}
        items.append({
            "id": request.id, "state": "choose" if problem else state, "problem": problem, "withdrawn": request.withdrawn, "what": request.what, "work_id": work_id, "book": request.about.title, "count": len(request.of) or 1,
            "was": {**(request.cited if request.what == "create" else name.cited).model_dump(include={"author", "title", "year", "kind"}), **of},
            "cited": request.cited.model_dump(include={"author", "title", "year", "kind"}) if request.cited else None,
            "passage": request.passage.model_dump(include={"was", "text"}) if request.passage else None,
            "fits": len(plan.fits) if plan else 0, "missing": plan.missing if plan else 0,
            "changed": [_row(r) for r in plan.changed[:SHOWN]] if plan else [], "changed_count": len(plan.changed) if plan else 0,
            "event_id": next((r["id"] for r in [*plan.fits, *plan.changed]), None) if plan else None,
        })
    done = []
    for r in conn.execute(
        """SELECT t.id, t.at, t.edit_id, e.action, e.before_json, e.after_json, w.id AS work_id, w.title AS book FROM tablet_requests t
           JOIN citation_edits e ON e.id = t.edit_id JOIN works w ON w.id = t.work_id WHERE t.outcome = 'applied' AND e.undone = 0 ORDER BY t.at DESC, e.id DESC LIMIT 50"""
    ):
        before, after = json.loads(r["before_json"]), json.loads(r["after_json"])
        done.append({
            **{k: r[k] for k in ("id", "at", "edit_id", "work_id", "book")}, "what": r["action"], "count": len(before) or 1,
            "event_id": after[0]["id"] if after else None, "was": _row((before or after)[0]), "now": _row(after[0]) if after else None,
        })
    return {"at": said["at"], "items": items, "done": done}


def waiting(conn: sqlite3.Connection, said: Row) -> int:
    """How many there are to deal with, without looking at each one."""
    kept = _kept(conn)
    old = [(r, kept.get(r["id"])) for r in said["requests"]]
    return sum(bool(k and k["outcome"] == "applied" and not k["undone"]) if r["withdrawn"] else not (k and k["outcome"]) for r, k in old)


# --------------------------------------------------------------------------- doing


def _try(conn: sqlite3.Connection, pending: Pending, rows: Sequence[Row]) -> bool:
    """Carries out one of them, or keeps why it could not be."""
    request, work_id, state, plan, _ = pending
    conn.execute("SAVEPOINT request")
    try:
        if state == "undo":
            _take_back(conn, request, conn.execute("SELECT edit_id FROM tablet_requests WHERE id = ?", (request.id,)).fetchone()[0])
            _keep(conn, request, work_id, "withdrawn")
        else:
            _keep(conn, request, work_id, "applied", plan.carry_out(conn, work_id, rows))
    except corrections.CorrectionError as e:
        conn.execute("ROLLBACK TO request")
        _keep(conn, request, work_id, "applied" if state == "undo" else "", problem=str(e))
        return False
    finally:
        conn.execute("RELEASE request")
    return True


def forget(conn: sqlite3.Connection, said: Row) -> None:
    """Closes those with nothing to do: what they want is already so here, or the user took them back before anything was done."""
    for request, work_id, state, _, _ in _pending(conn, said["requests"]):
        if state == "forget":
            _keep(conn, request, work_id, "withdrawn" if request.withdrawn else "same")


def apply(conn: sqlite3.Connection, said: Row) -> int:
    """Carries out all that the user does not have to choose. Gives how many."""
    # What is undone gives back the citations of which the others speak.
    done = sum(_try(conn, p, []) for p in _pending(conn, said["requests"]) if p[2] == "undo" and not p[4])
    done += sum(_try(conn, p, p[3].fits) for p in _pending(conn, said["requests"]) if p[2] == "ready" and not p[4])
    forget(conn, said)
    return done


def choose(conn: sqlite3.Connection, said: Row, request_id: str, side: str) -> None:
    """`tablet` does what was asked there to every citation that is here, changed or not; `here` leaves those that changed as they are."""
    pending = next((p for p in _pending(conn, said["requests"]) if p[0].id == request_id), None)
    if not pending or pending[2] == "forget":
        raise corrections.CorrectionError("Esta correção já foi resolvida. Recarregue a página.")
    request, work_id, state, plan, _ = pending
    if state == "nowhere":
        raise corrections.CorrectionError("O livro desta correção não está no acervo.")
    rows = plan.fits + (plan.changed if side == "tablet" else []) if plan else []
    if side == "here" and (state != "choose" or not rows):
        _keep(conn, request, work_id, "withdrawn" if state == "undo" else "refused")
    elif state != "undo" and not rows and request.what != "create":
        raise corrections.CorrectionError("A citação não está mais aqui: não há o que corrigir.")
    elif not _try(conn, pending, rows):
        raise corrections.CorrectionError(conn.execute("SELECT problem FROM tablet_requests WHERE id = ?", (request.id,)).fetchone()[0])
    if request.what == "create" and not request.withdrawn:  # what it was before is settled with it
        for other in map(Request.model_validate, said["requests"]):
            if other.withdrawn and other.what == "create" and other.made == request.made and (old := _kept(conn).get(other.id)) and old["outcome"] == "applied" and not old["undone"]:
                _keep(conn, other, work_id, "withdrawn")
