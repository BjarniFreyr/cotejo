"""What the reader shows: the pages of a file, and the citations the user reviews on them."""

import json
import sqlite3
from typing import Any, Callable, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from app.db import db_session
from app.routes._scope import Stance
from app.services import abnt, checking, codes, corrections, documents, excerpts, highlights, joining, pdf, search, translation, zotero, zotero_write
from app.services.documents import resolve_document
from app.services.ingestor import strip_accents
from app.services.llm_provider import AIError, get_settings
from app.services.pages import load_pages, passage_text

router = APIRouter(prefix="/api", tags=["reader"])


def _document(conn: sqlite3.Connection, document_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM documents WHERE id = ?", (document_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Este arquivo não está mais no acervo.")
    return row


def _pdf(conn: sqlite3.Connection, doc: sqlite3.Row) -> Any:
    file = resolve_document(conn, doc)
    if doc["format"] != "pdf" or not file:
        raise HTTPException(status_code=404, detail="O arquivo não está no caminho indicado." if not file else "Este arquivo não é um PDF.")
    return file


def _or_refuse(work: Callable[[], Any]) -> Any:
    try:
        return work()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


def _open(document_id: int) -> None:
    """Gets the text of an EPUB whose citations were not read, as it is shown as text. It takes a second, once."""
    with db_session() as conn:
        doc = _document(conn, document_id)
        unread = doc["format"] == "epub" and not conn.execute("SELECT 1 FROM pages WHERE document_id = ?", (document_id,)).fetchone()
    if unread:
        _or_refuse(lambda: documents.open_epub(document_id))


@router.get("/documents/{document_id}")
def get_document(document_id: int) -> Dict[str, Any]:
    """The size of every page and the outline: what is needed to lay the book out before showing any of it."""
    _open(document_id)
    with db_session() as conn:
        doc = _document(conn, document_id)
        rows = conn.execute("SELECT page_num, printed_page, width, height, length(text) AS length FROM pages WHERE document_id = ? ORDER BY page_num", (document_id,)).fetchall()
        if rows:
            pages = [dict(r) for r in rows]
            outline = json.loads(doc["outline_json"])
        else:  # a file whose citations were not read; it can still be seen
            file = _pdf(conn, doc)
            sizes = _or_refuse(lambda: pdf.page_sizes(file))
            pages = [{"page_num": p.num, "printed_page": p.printed, "width": p.width, "height": p.height, "length": 0} for p in sizes["pages"]]
            outline = sizes["outline"]
    return {
        "id": document_id,
        "work_id": doc["work_id"],
        "format": doc["format"],
        "is_read": bool(rows),
        "in_zotero": bool(doc["zotero_key"]),
        "profile": json.loads(doc["profile_json"]) or None,
        "pages": pages,
        "outline": [{"level": level, "title": title, "page_num": page, "offset": (rest or [0])[0]} for level, title, page, *rest in outline],
    }


class Systems(BaseModel):
    """Whether each citation system the program saw in the document counts."""

    systems: Dict[Literal["footnote", "chapter", "endnote", "linked", "author_date", "numeric"], bool]


@router.put("/documents/{document_id}/profile")
def set_profile(document_id: int, req: Systems) -> Dict[str, Any]:
    """What the user says of how a document cites. It takes effect when the document is read again."""
    with db_session() as conn:
        profile = json.loads(_document(conn, document_id)["profile_json"])
        said = json.loads(_document(conn, document_id)["profile_set_json"])
        for system, counts in req.systems.items():
            if counts != (system in profile.get("systems", {})):
                said[system] = counts
        conn.execute("UPDATE documents SET profile_set_json = ? WHERE id = ?", (json.dumps(said), document_id))
    return said


def _note(row: sqlite3.Row) -> Dict[str, Any]:
    """A note, with every stretch of text it has: one may go on in the following pages."""
    note = dict(row)
    more = json.loads(note.pop("more_json"))
    note["parts"] = [[[note["start_page"], note["start_pos"]], [note["end_page"], note["end_pos"]]], *([[p, a], [p, b]] for p, a, b in more)]
    return note


@router.get("/documents/{document_id}/pages/{num}")
def get_page(document_id: int, num: int) -> Dict[str, Any]:
    """
    The text of a page and where each word is, or how it is formatted in an EPUB; the user's highlights on it;
    and the notes that are on it or are called from it.
    """
    _open(document_id)
    with db_session() as conn:
        doc = _document(conn, document_id)
        found = load_pages(conn, document_id, num, num)
        page = found[0] if found else None
        if not page:
            file = _pdf(conn, doc)
            page = _or_refuse(lambda: pdf.read_one_page(file, num))
        file = resolve_document(conn, doc) if page.is_flow else None
        marks = conn.execute(
            """SELECT id, kind, color, comment, text, position_json FROM highlights
               WHERE document_id = ? AND (page_num BETWEEN ? AND ? OR page_num = 0) ORDER BY sort_index""",
            (document_id, num - 1, num),
        ).fetchall()
        notes = [
            _note(r)
            for r in conn.execute(
                """SELECT * FROM notes WHERE document_id = :d AND (marker_page = :n OR start_page <= :n AND end_page >= :n
                     OR EXISTS (SELECT 1 FROM json_each(more_json) WHERE json_extract(value, '$[0]') = :n)) ORDER BY id""",
                {"d": document_id, "n": num},
            )
        ]
    return {
        "page_num": num,
        "text": page.text,
        "words": [[w.start, w.end, w.x0, w.y0, w.x1, w.y1] for w in page.words],
        "format": page.format or None,
        "body": [page.body_start, page.body_end],
        "holes": page.holes,
        "notes": notes,
        "highlights": [
            {**{k: h[k] for k in ("id", "kind", "color", "comment", "text")}, **place}
            for h in marks
            if (place := highlights.place_on(h, page, file))
        ],
    }


@router.get("/documents/{document_id}/pages/{num}/image")
def get_page_image(document_id: int, num: int, width: int = 1000) -> Response:
    with db_session() as conn:
        file = _pdf(conn, _document(conn, document_id))
    return Response(_or_refuse(lambda: pdf.draw_page(file, num, max(100, width))), media_type="image/jpeg")


@router.get("/documents/{document_id}/search")
def search_document(document_id: int, q: str) -> Dict[str, Any]:
    """Where these words are in the book, whatever the accents and the breaks between lines."""
    with db_session() as conn:
        _document(conn, document_id)
        pages = load_pages(conn, document_id)
    if not pages:
        raise HTTPException(status_code=400, detail="O texto deste arquivo ainda não foi lido. Leia as citações dele, e a busca passa a funcionar.")
    return search.in_pages(pages, q)


Place = Tuple[int, int]  # page, offset in its text


class Stretch(BaseModel):
    start: Place
    end: Place


def _pages_of(conn: sqlite3.Connection, doc: sqlite3.Row, at: Stretch, beside: int = 0) -> List[Any]:
    """The pages of a passage, with those `beside` it when the file was already read."""
    pages = load_pages(conn, doc["id"], at.start[0] - beside, at.end[0] + beside)
    if not pages and at.end[0] - at.start[0] <= 5:
        file = _pdf(conn, doc)
        pages = _or_refuse(lambda: [pdf.read_one_page(file, n) for n in range(at.start[0], at.end[0] + 1)])
    return pages


@router.post("/documents/{document_id}/quote")
def quote(document_id: int, req: Stretch) -> Dict[str, str]:
    """A passage ready to be pasted in a text, with its reference."""
    with db_session() as conn:
        doc = _document(conn, document_id)
        pages = _pages_of(conn, doc, req)
        text = passage_text(pages, req.start, req.end)
        if not text:
            raise HTTPException(status_code=400, detail="O trecho está vazio.")
        first, last = pages[0].printed_at(req.start[1]), pages[-1].printed_at(req.end[1] - 1)
        printed = f"{first}-{last}" if first != last and first and last and "§" not in first + last else first
        page = excerpts.page_label({"printed_page": printed, "page_num": req.start[0], "in_flow": doc["format"] == "epub"})
        return {"text": text, "with_reference": excerpts.quotation(text, abnt.citation(abnt.records(conn, [doc["work_id"]])[doc["work_id"]], page))}


class ToTranslate(Stretch):
    source: Optional[Literal["", "PT", "EN", "ES", "FR", "DE", "IT"]] = None


@router.post("/documents/{document_id}/translate")
def translate(document_id: int, req: ToTranslate) -> Dict[str, Any]:
    """A passage in the language of the setting `translator_target`. `source` is the language the user says it is in; empty leaves it to the translator."""
    with db_session() as conn:
        cfg = get_settings(conn)
        pages = _pages_of(conn, _document(conn, document_id), req, beside=1)
        profile = translation.language_of_work(conn, document_id)
    try:
        return translation.translate(cfg, translation.around(pages, tuple(req.start), tuple(req.end), profile), req.source)
    except (translation.TranslationError, AIError) as e:
        raise HTTPException(status_code=400, detail=str(e))


# --------------------------------------------------------------------------- the user's highlights


class Look(BaseModel):
    kind: Optional[Literal["highlight", "underline"]] = None
    color: Optional[str] = Field(default=None, pattern=r"^#[0-9a-f]{6}$")
    comment: Optional[str] = Field(default=None, max_length=20000)


class NewHighlight(Look, Stretch):
    kind: Literal["highlight", "underline"] = "highlight"
    color: str = Field(pattern=r"^#[0-9a-f]{6}$")
    comment: str = Field(default="", max_length=20000)
    codes: List[str] = Field(default=[], max_length=20)


class Coding(BaseModel):
    """Codes to put, by name, and to take off, by key."""

    ids: List[int] = Field(min_length=1, max_length=5000)
    add: List[str] = Field(default=[], max_length=20)
    remove: List[str] = Field(default=[], max_length=20)


class HighlightChange(Look):
    passage: Optional[Stretch] = None


class Choice(BaseModel):
    side: Literal["mine", "theirs"]


def _mark(change: Callable[[sqlite3.Connection], Dict[str, Any]]) -> Dict[str, Any]:
    """Makes a change here, and has it sent to Zotero."""
    with db_session() as conn:
        result = _or_refuse(lambda: change(conn))
    zotero_write.start_sending()
    return result


@router.post("/documents/{document_id}/highlights")
def create_highlight(document_id: int, req: NewHighlight) -> Dict[str, Any]:
    def make(conn: sqlite3.Connection) -> Dict[str, Any]:
        highlights._begin(conn)
        tags = [codes.tag_to_apply(conn, name) for name in req.codes]
        return highlights.create(conn, document_id, req.start, req.end, req.kind, req.color, req.comment, tags)

    return _mark(make)


@router.post("/highlight-codes")
def code_highlights(req: Coding) -> Dict[str, Any]:
    """Puts codes on one or many highlights of a work, or takes them off."""
    return _mark(lambda conn: codes.apply(conn, req.ids, req.add, req.remove))


@router.patch("/highlights/{highlight_id}")
def update_highlight(highlight_id: int, req: HighlightChange) -> Dict[str, Any]:
    fields, passage = req.model_dump(include={"kind", "color", "comment"}), req.passage
    return _mark(lambda conn: highlights.update(conn, highlight_id, fields, *((passage.start, passage.end) if passage else ())))


@router.delete("/highlights/{highlight_id}")
def delete_highlight(highlight_id: int) -> Dict[str, Any]:
    """It goes to the trash of Zotero, never further."""
    return _mark(lambda conn: highlights.remove(conn, highlight_id))


@router.get("/works/{work_id}/joins")
def suggest_joins(work_id: int) -> List[Dict[str, Any]]:
    """The highlights that look like pieces of one."""
    with db_session() as conn:
        books = [r[0] for r in conn.execute("SELECT id FROM documents d WHERE work_id = ? AND format = 'epub' AND EXISTS (SELECT 1 FROM highlights WHERE document_id = d.id)", (work_id,))]
    for document_id in books:
        _open(document_id)
    with db_session() as conn:
        return joining.suggest(conn, work_id)


class Joins(BaseModel):
    groups: List[List[int]] = Field(min_length=1, max_length=5000)


@router.post("/works/{work_id}/joins")
def join_highlights(work_id: int, req: Joins) -> Dict[str, Any]:
    """Makes one highlight of each group. The first stays, with the comments and the codes of all, and the others go to the trash of Zotero."""
    return _mark(lambda conn: joining.join(conn, work_id, req.groups))


@router.post("/highlight-edits/{edit_id}/undo")
def undo_highlight(edit_id: int) -> Dict[str, Any]:
    return _mark(lambda conn: highlights.undo(conn, edit_id))


@router.get("/highlight-queue")
def highlight_queue() -> Dict[str, Any]:
    """What Zotero has not received yet, why, and what waits for the user to choose."""
    with db_session() as conn:
        return zotero_write.progress(conn)


def _then_send(change: Callable[[sqlite3.Connection], Any]) -> Dict[str, Any]:
    with db_session() as conn:
        _or_refuse(lambda: change(conn))
    zotero_write.start_sending()
    return highlight_queue()


@router.post("/highlight-queue/permission")
def ask_zotero() -> Dict[str, Any]:
    """Opens the window of Zotero that asks whether Cotejo may write in it, and waits for the answer."""
    try:
        zotero_write.ask_permission()
    except zotero_write.NotNow as e:
        raise HTTPException(status_code=409, detail=str(e))
    return highlight_queue()


@router.post("/highlight-queue/retry")
def retry_highlights() -> Dict[str, Any]:
    return _then_send(highlights.try_again)


@router.post("/highlight-queue/{key}/choose")
def choose_highlight(key: str, req: Choice) -> Dict[str, Any]:
    return _then_send(lambda conn: highlights.choose(conn, key, req.side))


@router.delete("/highlight-queue/{key}")
def give_up_highlight(key: str) -> Dict[str, Any]:
    return _then_send(lambda conn: highlights.give_up(conn, key))


@router.get("/notes/{note_id}")
def get_note(note_id: int) -> Dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM notes WHERE id = ?", (note_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Esta nota não existe mais. Recarregue a página.")
    return _note(row)


# --------------------------------------------------------------------------- corrections


class Cited(BaseModel):
    cited_work_id: Optional[int] = None
    cited_author_name: Optional[str] = Field(default=None, max_length=300)
    cited_title: Optional[str] = Field(default=None, max_length=600)
    cited_year: Optional[int] = Field(default=None, ge=0, le=2100)
    cited_zotero_key: Optional[str] = Field(default=None, max_length=20)
    cited_kind: Optional[Literal["work", "letter", "newspaper", "periodical piece", "court case", "archive", "law", "report", "parliament"]] = None
    stance: Optional[Stance] = None
    engagement_depth: Optional[Literal["central", "substantive", "supporting", "passing", "undetermined"]] = None


class Update(Cited):
    everywhere: bool = False


class Passage(BaseModel):
    document_id: int
    start: Place
    end: Place


class Create(Cited, Passage):
    pass


class Split(BaseModel):
    at: Optional[Place] = None


class Merge(BaseModel):
    other_id: int


def _correct(change: Callable[[sqlite3.Connection], Dict[str, Any]]) -> Dict[str, Any]:
    with db_session() as conn:
        return _or_refuse(lambda: change(conn))


@router.post("/citations/{event_id}/confirm")
def confirm(event_id: int) -> Dict[str, Any]:
    return _correct(lambda conn: corrections.confirm(conn, event_id))


@router.post("/citations/{event_id}/reject")
def reject(event_id: int) -> Dict[str, Any]:
    return _correct(lambda conn: corrections.reject(conn, event_id))


@router.patch("/citations/{event_id}")
def update(event_id: int, req: Update) -> Dict[str, Any]:
    return _correct(lambda conn: corrections.update(conn, event_id, req.model_dump(exclude={"everywhere"}), req.everywhere))


@router.put("/citations/{event_id}/passage")
def resize(event_id: int, req: Passage) -> Dict[str, Any]:
    return _correct(lambda conn: corrections.resize(conn, event_id, req.document_id, req.start, req.end))


@router.post("/citations/{event_id}/split")
def split(event_id: int, req: Split) -> Dict[str, Any]:
    return _correct(lambda conn: corrections.split(conn, event_id, req.at))


@router.post("/citations/{event_id}/merge")
def merge(event_id: int, req: Merge) -> Dict[str, Any]:
    return _correct(lambda conn: corrections.merge(conn, event_id, req.other_id))


@router.post("/works/{work_id}/citations")
def create(work_id: int, req: Create) -> Dict[str, Any]:
    fields = req.model_dump(exclude={"document_id", "start", "end"})
    return _correct(lambda conn: corrections.create(conn, work_id, req.document_id, req.start, req.end, fields))


@router.post("/notes/{note_id}/citations")
def create_from_note(note_id: int, req: Cited) -> Dict[str, Any]:
    """A citation in a note where the program found none. Its passage is the one the note supports."""
    def make(conn: sqlite3.Connection) -> Dict[str, Any]:
        found = conn.execute("SELECT d.work_id, n.text FROM notes n JOIN documents d ON d.id = n.document_id WHERE n.id = ?", (note_id,)).fetchone()
        return corrections.create_from_note(conn, found["work_id"] if found else 0, note_id, found["text"] if found else "", req.model_dump())

    return _correct(make)


@router.post("/corrections/{edit_id}/undo")
def undo(edit_id: int) -> Dict[str, Any]:
    return _correct(lambda conn: corrections.undo(conn, edit_id))


# --------------------------------------------------------------------------- checking while reading


@router.get("/works/{work_id}/checking")
def get_checking(work_id: int) -> Dict[str, Any]:
    """The citations in what the user highlighted, and what is missing to close the work."""
    with db_session() as conn:
        return checking.within(conn, work_id)


class Closed(BaseModel):
    closed: bool


@router.put("/works/{work_id}/closed")
def set_closed(work_id: int, req: Closed) -> Dict[str, Any]:
    return _correct(lambda conn: (checking.close if req.closed else checking.reopen)(conn, work_id) or checking.within(conn, work_id))


class Comment(BaseModel):
    is_comment: bool


@router.put("/works/{work_id}/notes/{note_id}/comment")
def set_comment(work_id: int, note_id: int, req: Comment) -> Dict[str, Any]:
    """Whether a note in which no citation was read is only a comment."""
    return _correct(lambda conn: checking.set_comment(conn, work_id, note_id, req.is_comment) or checking.within(conn, work_id))


@router.get("/closed")
def get_closed() -> Dict[int, Any]:
    with db_session() as conn:
        return checking.closed(conn)


@router.get("/cited")
def most_cited(q: str = "") -> Dict[str, Any]:
    with db_session() as conn:
        return checking.most_cited(conn, q)


@router.get("/cited/{event_id}")
def cited_work(event_id: int) -> Dict[str, Any]:
    """The work a citation is of, with the ways it was written in every work."""
    with db_session() as conn:
        try:
            return checking.cited_work(conn, event_id)
        except LookupError as e:
            raise HTTPException(status_code=404, detail=str(e))


class Everywhere(Cited):
    ids: List[int] = Field(min_length=1, max_length=20000)


@router.post("/cited")
def correct_everywhere(req: Everywhere) -> Dict[str, Any]:
    """Says which work many citations are of, in all the works they are in, as one correction."""
    return _correct(lambda conn: corrections.update_all(conn, req.ids, req.model_dump(exclude={"ids"})))


MAX_SUGGESTIONS = 12


@router.get("/works/{work_id}/suggestions")
def suggest_cited(work_id: int, q: str) -> List[Dict[str, Any]]:
    """
    Works that may be the one cited: those this book already cites, those in the library, and those in Zotero.
    The words need not all match, as they usually come from a reference that was read badly.
    """
    def words_of(text: str) -> List[str]:
        return "".join(c if c.isalnum() else " " for c in strip_accents(text).lower()).split()

    wanted = {w for w in words_of(q) if len(w) > 2}
    if not wanted:
        return []
    with db_session() as conn:
        options = [
            {**dict(r), "source": "acervo"}
            for r in conn.execute(
                """SELECT w.id AS work_id, w.zotero_key, w.title, w.year, COALESCE((SELECT GROUP_CONCAT(author_name, '; ') FROM work_authors WHERE work_id = w.id), '') AS author
                   FROM works w WHERE w.id != ?""",
                (work_id,),
            )
        ]
        options += [
            {**dict(r), "source": "obra"}
            for r in conn.execute(
                """SELECT NULL AS work_id, cited_zotero_key AS zotero_key, cited_title AS title, cited_year AS year, cited_author_name AS author
                   FROM citation_events WHERE citing_work_id = ? AND cited_work_id IS NULL AND resolved = 1 GROUP BY 2, 3, 4, 5""",
                (work_id,),
            )
        ]
        here = {o["zotero_key"] for o in options if o["zotero_key"]}
        settings = get_settings(conn)
    try:
        options += [
            {"work_id": None, "zotero_key": i.key, "title": i.title, "year": i.year, "author": "; ".join(n for n, _ in i.creators), "source": "zotero"}
            for i in zotero.open_library(settings).items.values()
            if i.key not in here
        ]
    except zotero.ZoteroError:
        pass  # without Zotero, the library still helps

    def score(option: Dict[str, Any]) -> float:
        text = words_of(f"{option['author']} {option['title']} {option['year'] or ''}")
        whole = wanted & set(text)
        part = {w for w in wanted - whole if any(t.startswith(w) for t in text)}  # still being typed
        return sum(map(len, whole)) + 0.7 * sum(map(len, part)) - 0.02 * len(text)

    ranked = sorted(((score(o), n) for n, o in enumerate(options)), key=lambda s: (-s[0], s[1]))
    best = ranked[0][0] if ranked else 0
    return [options[n] for s, n in ranked[:MAX_SUGGESTIONS] if s >= max(2, best * 0.4)]
