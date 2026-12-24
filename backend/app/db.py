import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Dict, Generator, Iterable, List, Optional

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = Path(os.environ.get("COTEJO_DATA_DIR", str(ROOT_DIR / "data")))
PDF_DIR = DATA_DIR / "pdfs"
DB_PATH = Path(os.environ.get("COTEJO_DB_PATH", str(DATA_DIR / "meu_acervo.db")))

DATA_DIR.mkdir(parents=True, exist_ok=True)
PDF_DIR.mkdir(parents=True, exist_ok=True)


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=30)  # the reading queue writes in the background
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


@contextmanager
def db_session() -> Generator[sqlite3.Connection, None, None]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS thinkers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    entity_type TEXT NOT NULL DEFAULT 'author', -- always author
    years_active TEXT DEFAULT '',
    affiliation TEXT DEFAULT '',
    bio TEXT DEFAULT '',
    aliases_json TEXT DEFAULT '[]',
    tags_json TEXT DEFAULT '[]',
    works_expected INTEGER DEFAULT 0,
    works_harvested INTEGER DEFAULT 0,
    citations_expected INTEGER DEFAULT 0,
    citations_harvested INTEGER DEFAULT 0,
    openalex_id TEXT DEFAULT '',
    semantic_scholar_id TEXT DEFAULT '',
    watching INTEGER DEFAULT 0,
    verified_ok INTEGER DEFAULT 1,
    last_audited_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS schools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    color TEXT DEFAULT '#6366f1',
    discipline TEXT DEFAULT '',
    tradition TEXT DEFAULT '',
    description TEXT DEFAULT '',
    parent_id INTEGER REFERENCES schools(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS school_members (
    school_id INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    thinker_id INTEGER NOT NULL REFERENCES thinkers(id) ON DELETE CASCADE,
    circle TEXT DEFAULT 'member', -- founder | core | major | member | associate
    PRIMARY KEY (school_id, thinker_id)
);

-- Members of a current who are only cited: no work here is theirs, so they are not among the `thinkers`. `ingestor.ensure_thinker` moves them there when one arrives.
CREATE TABLE IF NOT EXISTS school_names (
    school_id INTEGER NOT NULL REFERENCES schools(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    PRIMARY KEY (school_id, name)
);

CREATE TABLE IF NOT EXISTS works (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bib_key TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    year INTEGER NOT NULL,
    venue TEXT DEFAULT '',
    venue_tier TEXT DEFAULT '',
    work_type TEXT DEFAULT 'other', -- book | chapter | article | thesis | other
    kind TEXT DEFAULT 'primary', -- primary | analysis | review | press
    arxiv_id TEXT DEFAULT '',
    doi TEXT DEFAULT '',
    openalex_id TEXT DEFAULT '',
    url TEXT DEFAULT '',
    pdf_path TEXT DEFAULT '', -- moved to documents by migration 4
    abstract TEXT DEFAULT '',
    full_text TEXT DEFAULT '',
    sections_json TEXT DEFAULT '[]',
    language TEXT DEFAULT 'EN',
    held INTEGER DEFAULT 1,
    read_status TEXT DEFAULT 'parsed', -- unread | parsed | verified
    opened_count INTEGER DEFAULT 0,
    starred INTEGER DEFAULT 0,
    citation_count INTEGER DEFAULT 0,
    declared_ref_count INTEGER DEFAULT 0,
    extracted_ref_count INTEGER DEFAULT 0,
    unresolved_ref_count INTEGER DEFAULT 0,
    verification_status TEXT DEFAULT 'ok', -- ok | warning | pending
    referee_status TEXT DEFAULT 'accepted', -- accepted | uncertain | rejected
    editions_count INTEGER DEFAULT 1,
    added_at TEXT DEFAULT '',
    tags_json TEXT DEFAULT '[]',
    collections_json TEXT DEFAULT '[]',
    tldr TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS work_authors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    thinker_id INTEGER REFERENCES thinkers(id) ON DELETE SET NULL,
    author_name TEXT NOT NULL,
    author_order INTEGER DEFAULT 0,
    role TEXT DEFAULT 'author'
);

CREATE INDEX IF NOT EXISTS idx_work_authors_work ON work_authors(work_id);
CREATE INDEX IF NOT EXISTS idx_work_authors_thinker ON work_authors(thinker_id);

-- The files of a work. The main one is the PDF or EPUB its citations are read from.
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    source TEXT NOT NULL, -- upload (a copy of ours, in data/pdfs) | zotero (the user's own file: never change or delete it)
    zotero_key TEXT DEFAULT '', -- of the attachment
    path TEXT NOT NULL, -- relative to the data folder, or as Zotero writes it (attachments: | storage: | absolute)
    format TEXT NOT NULL, -- pdf | epub | any other file extension
    is_main INTEGER DEFAULT 0,
    status TEXT DEFAULT 'stored', -- pending (in the reading queue) | reading | read | error | stored (kept, citations not read)
    error TEXT DEFAULT '',
    missing INTEGER DEFAULT 0, -- the file was not there at the last synchronisation
    size INTEGER DEFAULT 0, -- size, mtime and sha256 are of the file as it was when read
    mtime INTEGER DEFAULT 0,
    sha256 TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_documents_work ON documents(work_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_documents_zotero ON documents(zotero_key) WHERE zotero_key != '';

-- What was read from a document: see services/pages.py. A position is a page_num and an offset in its text.
CREATE TABLE IF NOT EXISTS pages (
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_num INTEGER NOT NULL, -- from 1; in an EPUB, one of the files inside it
    printed_page TEXT DEFAULT '', -- the number printed on it
    text TEXT NOT NULL,
    body_start INTEGER DEFAULT 0, -- the text without the running head and foot
    body_end INTEGER DEFAULT 0,
    width REAL DEFAULT 0, -- in points; 0 in an EPUB
    height REAL DEFAULT 0,
    matrix_json TEXT DEFAULT '[]', -- from the coordinates of the PDF, used by Zotero, to those of the page as seen
    layout BLOB, -- the box of each word or, in an EPUB, its formatting
    PRIMARY KEY (document_id, page_num)
);

-- The notes of a document, footnotes or endnotes, each with the marker that calls it in the text.
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    number TEXT NOT NULL,
    section TEXT DEFAULT '', -- the chapter, as numbering often starts again
    text TEXT NOT NULL,
    start_page INTEGER DEFAULT 0, -- where its text is
    start_pos INTEGER DEFAULT 0,
    end_page INTEGER DEFAULT 0,
    end_pos INTEGER DEFAULT 0,
    marker_page INTEGER DEFAULT 0, -- 0 when the marker was not found
    marker_start INTEGER DEFAULT 0,
    marker_end INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_notes_document ON notes(document_id, start_page);
CREATE INDEX IF NOT EXISTS idx_notes_marker ON notes(document_id, marker_page);

-- The user's corrections, each with the whole rows before and after it: see services/corrections.py.
CREATE TABLE IF NOT EXISTS citation_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    action TEXT NOT NULL, -- confirm | update | resize | split | merge | reject | create
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    undone INTEGER DEFAULT 0,
    created_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_edits_work ON citation_edits(work_id, undone);

-- The corrections asked in the tablet that were dealt with: see services/tablet_requests.py. The tablet gives the id.
CREATE TABLE IF NOT EXISTS tablet_requests (
    id TEXT PRIMARY KEY,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    outcome TEXT NOT NULL, -- applied | same (it was already so) | refused (the user left it as it is here) | withdrawn (taken back there); empty when it failed
    edit_id INTEGER REFERENCES citation_edits(id) ON DELETE SET NULL, -- what it did
    problem TEXT DEFAULT '', -- why it could not be carried out, or undone
    at TEXT DEFAULT ''
);

-- A mirror of the user's Zotero annotations, rewritten by each synchronisation, with what `highlight_queue` changes in it.
CREATE TABLE IF NOT EXISTS highlights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    zotero_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL, -- highlight | underline | note | image | ink | text
    text TEXT DEFAULT '',
    comment TEXT DEFAULT '',
    color TEXT DEFAULT '',
    page_num INTEGER DEFAULT 0, -- page of the PDF file; 0 in an EPUB
    page_label TEXT DEFAULT '',
    sort_index TEXT DEFAULT '', -- reading order within the file
    position_json TEXT DEFAULT '',
    tags_json TEXT DEFAULT '[]'
);

CREATE INDEX IF NOT EXISTS idx_highlights_document ON highlights(document_id);

-- What was changed here in the highlights and Zotero has not received yet: see services/highlights.py.
CREATE TABLE IF NOT EXISTS highlight_queue (
    zotero_key TEXT PRIMARY KEY,
    attachment_key TEXT NOT NULL,
    base_json TEXT NOT NULL, -- the highlight in Zotero when the first of these changes was made; `null` when it was not there
    mine_json TEXT NOT NULL, -- as it is here; `null` when it goes to the trash
    theirs_json TEXT DEFAULT '', -- as it is in Zotero, when both sides changed the same thing and the user must choose
    problem TEXT DEFAULT '' -- why Zotero refused it
);

-- Every change the user made to a highlight, to undo it.
CREATE TABLE IF NOT EXISTS highlight_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    action TEXT NOT NULL, -- create | update | delete | code | join
    changes_json TEXT NOT NULL, -- {key: {attachment, before, after}}, where `null` is not being there
    undone INTEGER DEFAULT 0,
    created_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_highlight_edits_work ON highlight_edits(work_id, undone);

-- Our copy of the codebook that the QDA Codes plugin and the tablet keep too: see services/codebook.py.
CREATE TABLE IF NOT EXISTS codes (
    tag TEXT PRIMARY KEY -- as it is in Zotero: `cod: theme/subtheme`
);

CREATE TABLE IF NOT EXISTS code_meta (
    key TEXT PRIMARY KEY, -- the path in small letters: `theme/subtheme`
    color TEXT DEFAULT '',
    memo TEXT DEFAULT '',
    updated_at INTEGER DEFAULT 0, -- milliseconds; between two copies, the latest counts
    removed INTEGER DEFAULT 0, -- a deleted code, kept so that the deletion reaches the other programs
    revived INTEGER DEFAULT 0 -- it had been deleted and exists again: 2 until the note goes, then 1. See `Book.join`
);

-- Codes on what is in Zotero and not among our `highlights`. A mirror, rewritten by each synchronisation.
CREATE TABLE IF NOT EXISTS coded_elsewhere (
    zotero_key TEXT NOT NULL,
    tag TEXT NOT NULL,
    kind TEXT NOT NULL, -- highlight | item | trash
    PRIMARY KEY (zotero_key, tag)
);

-- Changes in the codes of items that are not highlights, which Zotero has not received yet.
CREATE TABLE IF NOT EXISTS item_tag_queue (
    zotero_key TEXT PRIMARY KEY,
    base_json TEXT NOT NULL, -- its tags in Zotero when the first of these changes was made
    mine_json TEXT NOT NULL
);

-- What was done to the codes themselves, in every highlight that has them, to undo it.
CREATE TABLE IF NOT EXISTS code_edits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL, -- create | describe | rename | join | delete
    label TEXT NOT NULL, -- the code
    renames_json TEXT DEFAULT '{}', -- {tag: new tag}, `null` when it was deleted
    changes_json TEXT NOT NULL, -- {book: {before, after}, highlights: as in highlight_edits, items: {key: {before, after}}}
    after_edit INTEGER DEFAULT 0, -- the latest of `highlight_edits` at the time: undoing an older one must know the new names
    undone INTEGER DEFAULT 0,
    created_at TEXT DEFAULT ''
);

-- Collections imported whole: synchronising also brings what was added to them.
CREATE TABLE IF NOT EXISTS zotero_collections (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL
);

-- The Zotero collections that hold works of the library, with those above them, and the works directly in each.
-- A mirror too, for the filters of the maps.
CREATE TABLE IF NOT EXISTS collections (
    key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    parent_key TEXT -- NULL at the top
);

CREATE TABLE IF NOT EXISTS collection_works (
    collection_key TEXT NOT NULL,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    PRIMARY KEY (collection_key, work_id)
);

-- Items the user deleted here, which synchronising must not bring back.
CREATE TABLE IF NOT EXISTS zotero_ignored (
    item_key TEXT PRIMARY KEY
);

-- Every work or primary source cited, once, whoever cites it: see services/citations/identify.py.
CREATE TABLE IF NOT EXISTS cited_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE, -- what tells it from the others
    kind TEXT NOT NULL, -- work | letter | newspaper | periodical piece | court case | archive | law | report | parliament
    author TEXT DEFAULT '', -- of a primary source, the archive, newspaper or body it comes from
    title TEXT DEFAULT '',
    year INTEGER DEFAULT 0,
    work_id INTEGER REFERENCES works(id) ON DELETE SET NULL,
    zotero_key TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS citation_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    citing_work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    cited_work_id INTEGER REFERENCES works(id) ON DELETE SET NULL,
    cited_thinker_id INTEGER REFERENCES thinkers(id) ON DELETE SET NULL,
    cited_author_name TEXT NOT NULL,
    cited_title TEXT NOT NULL,
    cited_year INTEGER DEFAULT 0,
    where_loc TEXT DEFAULT 'in_text', -- in_text | footnotes | reference_list
    how_cited TEXT DEFAULT 'explicit', -- explicit | parenthetical | not_named
    stance TEXT DEFAULT 'cites', -- builds_on | criticizes | evidence | comparison | cites
    engagement_depth TEXT DEFAULT 'supporting', -- central | substantive | supporting | passing | undetermined
    page_num INTEGER DEFAULT 1, -- page of the PDF file
    printed_page TEXT DEFAULT '', -- number printed on that page, the one to cite; `“Chapter”, § 12` in an EPUB without them
    section_name TEXT DEFAULT '',
    quote_passage TEXT DEFAULT '',
    context_before TEXT DEFAULT '',
    context_after TEXT DEFAULT '',
    note_text TEXT DEFAULT '',
    explanation TEXT DEFAULT '',
    resolved INTEGER DEFAULT 1,
    verified INTEGER DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_ce_citing ON citation_events(citing_work_id);
CREATE INDEX IF NOT EXISTS idx_ce_cited_work ON citation_events(cited_work_id);
CREATE INDEX IF NOT EXISTS idx_ce_cited_thinker ON citation_events(cited_thinker_id);

CREATE TABLE IF NOT EXISTS hypotheses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    claim TEXT NOT NULL,
    falsification_criterion TEXT NOT NULL,
    assumptions_json TEXT DEFAULT '[]',
    competing_explanations TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active', -- active | sharpened | contested | killed | proven
    kill_reason TEXT DEFAULT '',
    confidence REAL DEFAULT 0.5,
    supporting_evidence_json TEXT DEFAULT '[]',
    contradicting_evidence_json TEXT DEFAULT '[]',
    scoop_risk_json TEXT DEFAULT '[]',
    linked_draft_section TEXT DEFAULT '',
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS bundles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    color TEXT DEFAULT '#6366f1',
    description TEXT DEFAULT '',
    stale INTEGER DEFAULT 0,
    wanted_json TEXT DEFAULT '[]',
    updated_at TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS bundle_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bundle_id INTEGER NOT NULL REFERENCES bundles(id) ON DELETE CASCADE,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    section_group TEXT DEFAULT '',
    section_order INTEGER DEFAULT 1,
    item_order INTEGER DEFAULT 1,
    note TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS memos_essays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL, -- universe_essay | shared_essay | citation_memo
    source_thinker_id INTEGER REFERENCES thinkers(id) ON DELETE CASCADE,
    target_thinker_id INTEGER REFERENCES thinkers(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    content_markdown TEXT NOT NULL,
    versions_count INTEGER DEFAULT 1,
    model_used TEXT DEFAULT '',
    updated_at TEXT DEFAULT ''
);

-- What a language model read in each note, by the text of the note, so that reading a work again does not ask it again.
CREATE TABLE IF NOT EXISTS ai_answers (
    key TEXT PRIMARY KEY,
    answer TEXT NOT NULL,
    model TEXT NOT NULL,
    created_at TEXT DEFAULT ''
);

-- What that says of the citations: see services/ai_review.py. Made again whenever they change.
CREATE TABLE IF NOT EXISTS ai_opinions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    event_id INTEGER, -- the citation it is about; none for `add`
    kind TEXT NOT NULL, -- agrees | fix | reject | add
    cited_json TEXT DEFAULT '{}' -- the columns `cited_*` it suggests, and `begins`: how the reference begins in the note
);

CREATE INDEX IF NOT EXISTS idx_opinions_work ON ai_opinions(work_id);
CREATE INDEX IF NOT EXISTS idx_opinions_note ON ai_opinions(note_id);

CREATE TABLE IF NOT EXISTS ai_dismissed ( -- the additions the user did not want
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    key TEXT NOT NULL,
    PRIMARY KEY (work_id, key)
);

-- Notes in which the program read no citation, and the user says there is none: see services/checking.py.
CREATE TABLE IF NOT EXISTS comment_notes (
    work_id INTEGER NOT NULL REFERENCES works(id) ON DELETE CASCADE,
    key TEXT NOT NULL, -- its number and how it begins, as reading the work again makes other rows of `notes`
    PRIMARY KEY (work_id, key)
);

-- The works whose highlights are coded and checked. Whether one still is comes from comparing it with how it was.
CREATE TABLE IF NOT EXISTS closings (
    work_id INTEGER PRIMARY KEY REFERENCES works(id) ON DELETE CASCADE,
    closed_at TEXT NOT NULL,
    state_json TEXT NOT NULL -- its highlights and the citations in them: see services/checking.py
);

-- The folders of PDFs made for MAXQDA, in data/maxqda: see services/maxqda.py.
CREATE TABLE IF NOT EXISTS maxqda_exports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder TEXT NOT NULL,
    made_at TEXT NOT NULL,
    result_json TEXT NOT NULL, -- the documents, the problems, and those of MAXQDA that they replace
    applied_json TEXT DEFAULT '' -- what happened when its codes were last given to a project
);

-- How each work was when it was last taken to MAXQDA, and the names of its documents there.
CREATE TABLE IF NOT EXISTS maxqda_works (
    work_id INTEGER PRIMARY KEY REFERENCES works(id) ON DELETE CASCADE,
    taken_at TEXT NOT NULL,
    documents_json TEXT NOT NULL,
    state_json TEXT NOT NULL
);

-- What the review of each chapter found, by the name of its file, which is not kept: see services/manuscript.py.
CREATE TABLE IF NOT EXISTS manuscripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    review_json TEXT NOT NULL,
    dismissed_json TEXT DEFAULT '[]', -- the keys of the findings the user did not want
    reviewed_at TEXT DEFAULT ''
);

-- The words and places the user counts in the text of the works: see services/vocabulary.py.
CREATE TABLE IF NOT EXISTS vocabulary (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL, -- term | place
    name TEXT NOT NULL,
    variants TEXT NOT NULL, -- the ways it is written, in any language, one in each line
    UNIQUE (kind, name)
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL DEFAULT 'default',
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    thoughts TEXT DEFAULT '',
    tools_used_json TEXT DEFAULT '[]',
    evidence_json TEXT DEFAULT '{}',
    model_used TEXT DEFAULT '',
    created_at TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_chat_session ON chat_messages(session_id, id);

CREATE VIRTUAL TABLE IF NOT EXISTS works_fts USING fts5(
    work_id UNINDEXED,
    title,
    abstract,
    full_text,
    authors,
    venue,
    tags,
    tokenize = 'porter unicode61'
);

CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
    event_id UNINDEXED,
    citing_work_id UNINDEXED,
    cited_author_name,
    cited_title,
    quote_passage,
    context_before,
    context_after,
    note_text,
    tokenize = 'porter unicode61'
);
"""


def stored_pdf_path(pdf: Path) -> str:
    """How a PDF kept in PDF_DIR is written to documents.path: relative to DATA_DIR."""
    return pdf.resolve().relative_to(DATA_DIR.resolve()).as_posix()


def resolve_upload(stored: Optional[str]) -> Optional[Path]:
    """
    An uploaded PDF, or None when it is missing or outside PDF_DIR. Deleting a file must always
    go through here: it is what keeps the user's Zotero files out of reach.
    """
    if not stored:
        return None
    p = (DATA_DIR / stored).resolve()
    return p if p.is_relative_to(PDF_DIR.resolve()) and p.is_file() else None


# ---------------------------------------------------------------------------
# Migrations
#
# SCHEMA_SQL creates missing tables; anything else (new columns, data fixes) is a
# migration. Append to MIGRATIONS and never reorder or edit one that has already run:
# PRAGMA user_version records how many of them a database has had.
# ---------------------------------------------------------------------------

def _m1_relative_pdf_paths(conn: sqlite3.Connection) -> None:
    """Absolute paths broke when the project folder moved; keep them relative to DATA_DIR."""
    for r in conn.execute("SELECT id, pdf_path FROM works WHERE pdf_path != ''").fetchall():
        candidate = PDF_DIR / PureWindowsPath(r["pdf_path"]).name
        if candidate.is_file():
            conn.execute("UPDATE works SET pdf_path = ? WHERE id = ?", (stored_pdf_path(candidate), r["id"]))


def _m2_printed_page(conn: sqlite3.Connection) -> None:
    """The printed page was buried in an English sentence in `explanation`; give it a column."""
    if "printed_page" not in {r["name"] for r in conn.execute("PRAGMA table_info(citation_events)")}:
        conn.execute("ALTER TABLE citation_events ADD COLUMN printed_page TEXT DEFAULT ''")
    sources = {"letter": "carta", "newspaper": "jornal", "periodical piece": "periódico", "court case": "processo judicial", "archive": "arquivo"}
    for r in conn.execute("SELECT id, explanation FROM citation_events WHERE explanation LIKE 'Endnote %'").fetchall():
        text = r["explanation"]
        page = re.search(r" · (?:p\. (\d+)|PDF p\. \d+)(?= · )", text)
        if page:
            text = text[: page.start()] + text[page.end():]
        text = re.sub(r"primary source \(([^)]*)\)", lambda m: f"fonte primária ({sources.get(m[1], m[1])})", text)
        for english, portuguese in (
            ("Endnote ", "Nota "),
            ("secondary literature", "bibliografia"),
            ("note marker not found in body text", "chamada não encontrada no texto"),
            ("short form not matched to a full reference", "forma curta sem referência completa"),
        ):
            text = text.replace(english, portuguese)
        conn.execute(
            "UPDATE citation_events SET explanation = ?, printed_page = ? WHERE id = ?", (text, (page and page[1]) or "", r["id"])
        )


def _m3_drop_unused_tables(conn: sqlite3.Connection) -> None:
    """Tables of removed features. One that holds anything the user wrote is left alone."""
    existing = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "iclr_drafts" in existing:  # the app itself used to insert this empty draft
        conn.execute("DELETE FROM iclr_drafts WHERE title = 'Untitled manuscript' AND abstract = '' AND sections_json IN ('', '[]')")
    for table in (
        "cohort_members", "cohorts", "triage_items", "iclr_claims", "iclr_reviews", "iclr_drafts",
        "engagement_assessments", "epistemic_relations", "debates_positions", "saved_views",
    ):
        if table in existing and not conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            conn.execute(f"DROP TABLE {table}")


def _m4_documents(conn: sqlite3.Connection) -> None:
    """A work may have several files, some of them in Zotero, so they get a table of their own."""
    conn.execute("ALTER TABLE works ADD COLUMN zotero_key TEXT DEFAULT ''")
    conn.execute("CREATE UNIQUE INDEX idx_works_zotero ON works(zotero_key) WHERE zotero_key != ''")
    conn.execute(
        """INSERT INTO documents (work_id, source, path, format, is_main, status)
           SELECT id, 'upload', pdf_path, 'pdf', 1, 'read' FROM works WHERE pdf_path != ''"""
    )
    conn.execute("ALTER TABLE works DROP COLUMN pdf_path")


def _m5_positions(conn: sqlite3.Connection) -> None:
    """Citations gain their place in the text, a degree of confidence and the user's review of them."""
    conn.execute("ALTER TABLE documents ADD COLUMN outline_json TEXT DEFAULT '[]'")  # [level, title, page_num, offset]
    for column in (
        "document_id INTEGER REFERENCES documents(id) ON DELETE SET NULL",  # where the positions are
        "start_page INTEGER DEFAULT 0",  # the passage; 0 when it has no position
        "start_pos INTEGER DEFAULT 0",
        "end_page INTEGER DEFAULT 0",
        "end_pos INTEGER DEFAULT 0",
        "note_id INTEGER REFERENCES notes(id) ON DELETE SET NULL",
        "confidence TEXT DEFAULT 'medium'",  # high | medium | low: the low ones are offered for review
        "review TEXT DEFAULT ''",  # '' (as extracted) | confirmed | corrected | created: only '' is replaced by a new reading
        "origins_json TEXT DEFAULT '[]'",  # the extracted citations it stands for: see corrections.py
        "cited_zotero_key TEXT DEFAULT ''",  # the cited work, when the user chose it in Zotero
    ):
        conn.execute(f"ALTER TABLE citation_events ADD COLUMN {column}")
    conn.execute("CREATE INDEX idx_ce_note ON citation_events(note_id)")
    # Positions come only from reading the files again. A work with only an EPUB can now be read too.
    conn.execute("UPDATE documents SET status = 'pending', error = '' WHERE is_main = 1 AND status IN ('read', 'error')")
    conn.execute(
        """UPDATE documents SET is_main = 1, status = 'pending' WHERE id IN (
             SELECT MIN(id) FROM documents d WHERE format = 'epub' AND NOT EXISTS (SELECT 1 FROM documents WHERE work_id = d.work_id AND is_main = 1)
             GROUP BY work_id)"""
    )


def _m6_citation_engine(conn: sqlite3.Connection) -> None:
    """Footnotes and notes of a chapter join those at the end of the book, so the text of a page may go around them."""
    conn.execute("ALTER TABLE pages ADD COLUMN holes_json TEXT DEFAULT '[]'")  # [start, end] of the notes on it
    conn.execute("ALTER TABLE notes ADD COLUMN kind TEXT DEFAULT 'endnote'")  # footnote | chapter | endnote | linked
    conn.execute("ALTER TABLE notes ADD COLUMN more_json TEXT DEFAULT '[]'")  # [page, start, end] of what goes on in other pages
    conn.execute("ALTER TABLE documents ADD COLUMN profile_json TEXT DEFAULT '{}'")  # language and citation systems: see citations/engine.py
    conn.execute("ALTER TABLE documents ADD COLUMN profile_set_json TEXT DEFAULT '{}'")  # what the user corrected in it
    conn.execute("ALTER TABLE citation_events ADD COLUMN cited_kind TEXT DEFAULT 'work'")  # work, or the kind of primary source
    conn.execute("ALTER TABLE citation_events ADD COLUMN cited_source_id INTEGER REFERENCES cited_sources(id) ON DELETE SET NULL")
    conn.execute("ALTER TABLE citation_events ADD COLUMN via_source_id INTEGER REFERENCES cited_sources(id) ON DELETE SET NULL")  # apud: where it was read
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ce_source ON citation_events(cited_source_id)")
    conn.execute("UPDATE documents SET status = 'pending', error = '' WHERE is_main = 1 AND status IN ('read', 'error')")


def _m7_read_the_pictures(conn: sqlite3.Connection) -> None:
    """The works where many notes had no marker are read again, now that the numbers are also looked for in the pictures."""
    conn.execute(
        """UPDATE documents SET status = 'pending', error = '' WHERE is_main = 1 AND format = 'pdf' AND status = 'read' AND id IN (
             SELECT document_id FROM notes GROUP BY document_id HAVING COUNT(*) >= 5 AND SUM(marker_page > 0) < 0.93 * COUNT(*))"""
    )


def _m8_second_reading(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE notes ADD COLUMN ai_read INTEGER DEFAULT 0")  # whether the language model read it: 1 yes, -1 it failed


def _m9_editable_highlights(conn: sqlite3.Connection) -> None:
    """Highlights can be changed here, except those that are inside the PDF file, made in another program."""
    conn.execute("ALTER TABLE highlights ADD COLUMN embedded INTEGER DEFAULT 0")
    # The printed pages of an EPUB are now also found by ids such as `page_83`.
    conn.execute("UPDATE documents SET status = 'pending', error = '' WHERE is_main = 1 AND format = 'epub' AND status = 'read'")


def _m10_corrections_in_many_works(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE citation_edits ADD COLUMN batch INTEGER DEFAULT 0")  # the first edit of a correction made in several works at once


def _m11_readings(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE documents ADD COLUMN readings INTEGER DEFAULT 0")  # how many times its pages were stored: places found in them are good for one


def _m12_reading_only(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE works ADD COLUMN reading_only INTEGER DEFAULT 0")  # the user wants its text and not its citations, until asking for them
    conn.execute("ALTER TABLE zotero_collections ADD COLUMN reading_only INTEGER DEFAULT 0")  # the same, of what is still to come from it


def _m13_heads_and_starred_notes(conn: sqlite3.Connection) -> None:
    """
    The rule of the running heads and feet got better, and the notes with an asterisk are taken out of the text. The works
    where it makes a difference are read again; what the user corrected in them stays, as in any new reading.
    """
    from app.services.citations.notes import may_be_starred
    from app.services.pages import Page, load_pages, number_pages

    for (doc,) in conn.execute("SELECT id FROM documents WHERE is_main = 1 AND format = 'pdf' AND status = 'read'").fetchall():
        before = load_pages(conn, doc)
        now = [Page(p.num, p.text, width=p.width, height=p.height, layout=p.layout) for p in before]
        number_pages(now, [p.printed for p in before])
        if any((a.body_start, a.body_end) != (b.body_start, b.body_end) or may_be_starred(a) for a, b in zip(before, now)):
            conn.execute("UPDATE documents SET status = 'pending', error = '' WHERE id = ?", (doc,))


MIGRATIONS: List[Callable[[sqlite3.Connection], None]] = [
    _m1_relative_pdf_paths,
    _m2_printed_page,
    _m3_drop_unused_tables,
    _m4_documents,
    _m5_positions,
    _m6_citation_engine,
    _m7_read_the_pictures,
    _m8_second_reading,
    _m9_editable_highlights,
    _m10_corrections_in_many_works,
    _m11_readings,
    _m12_reading_only,
    _m13_heads_and_starred_notes,
]


def _backup_before_migrating(conn: sqlite3.Connection, version: int) -> None:
    folder = DB_PATH.parent / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = sqlite3.connect(str(folder / f"{DB_PATH.stem}_v{version}_{datetime.now():%Y%m%d_%H%M%S}.db"))
    try:
        conn.backup(target)
    finally:
        target.close()


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(SCHEMA_SQL)
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version >= len(MIGRATIONS):
            return
        if conn.execute("SELECT 1 FROM works LIMIT 1").fetchone():
            _backup_before_migrating(conn, version)
        for migrate in MIGRATIONS[version:]:
            migrate(conn)
        conn.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")


PASSAGE_COLUMNS = "event_id, citing_work_id, cited_author_name, cited_title, quote_passage, context_before, context_after, note_text"


def rebuild_fts(conn: sqlite3.Connection, work_id: Optional[int] = None) -> None:
    """Brings the search index up to date: all of it or, much faster, what belongs to one work."""
    only = {"id": work_id}
    conn.execute("DELETE FROM works_fts WHERE :id IS NULL OR work_id = :id", only)
    conn.execute(
        """INSERT INTO works_fts (work_id, title, abstract, full_text, authors, venue, tags)
           SELECT w.id, w.title, w.abstract, w.full_text,
                  COALESCE((SELECT GROUP_CONCAT(author_name, ', ') FROM work_authors WHERE work_id = w.id), ''), w.venue,
                  COALESCE((SELECT GROUP_CONCAT(value, ' ') FROM json_each(NULLIF(w.tags_json, ''))), '')
           FROM works w WHERE :id IS NULL OR w.id = :id""",
        only,
    )
    conn.execute("DELETE FROM passages_fts WHERE :id IS NULL OR citing_work_id = :id", only)
    conn.execute(
        f"""INSERT INTO passages_fts ({PASSAGE_COLUMNS}) SELECT {PASSAGE_COLUMNS.replace('event_id', 'id', 1)}
            FROM citation_events WHERE :id IS NULL OR citing_work_id = :id""",
        only,
    )


def index_passages(conn: sqlite3.Connection, event_ids: Iterable[int]) -> None:
    """Brings the search index up to date with a few citations, whether they changed, appeared or went."""
    ids = json.dumps(sorted(set(event_ids)))
    conn.execute("DELETE FROM passages_fts WHERE event_id IN (SELECT value FROM json_each(?))", (ids,))
    conn.execute(
        f"INSERT INTO passages_fts ({PASSAGE_COLUMNS}) SELECT {PASSAGE_COLUMNS.replace('event_id', 'id', 1)} FROM citation_events WHERE id IN (SELECT value FROM json_each(?))",
        (ids,),
    )


def insert_row(conn: sqlite3.Connection, table: str, values: Dict[str, Any]) -> int:
    return int(conn.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values())).lastrowid)


def json_loads(val: Any, default: Any) -> Any:
    if val is None or val == "":
        return default
    if isinstance(val, (list, dict)):
        return val
    try:
        return json.loads(val)
    except Exception:
        return default
