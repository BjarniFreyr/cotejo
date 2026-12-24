"""Import and synchronisation, against a small invented Zotero library."""

import hashlib
import json
import shutil
import sqlite3
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from app import db
from app.services import documents, zotero
from app.services.ingestor import same_person
from tests import corpus, files
from tests.test_api import client, sse

ROOT = db.DATA_DIR / "fake_zotero"
FOLDER, LINKED = ROOT / "data", ROOT / "linked"

SCHEMA = """
CREATE TABLE libraries (libraryID INTEGER PRIMARY KEY, type TEXT);
CREATE TABLE items (itemID INTEGER PRIMARY KEY, itemTypeID INT, libraryID INT, key TEXT);
CREATE TABLE itemTypesCombined (itemTypeID INT, typeName TEXT);
CREATE TABLE deletedItems (itemID INTEGER PRIMARY KEY);
CREATE TABLE fieldsCombined (fieldID INT, fieldName TEXT);
CREATE TABLE itemData (itemID INT, fieldID INT, valueID INT);
CREATE TABLE itemDataValues (valueID INTEGER PRIMARY KEY, value TEXT);
CREATE TABLE creators (creatorID INTEGER PRIMARY KEY, firstName TEXT, lastName TEXT, fieldMode INT);
CREATE TABLE creatorTypes (creatorTypeID INT, creatorType TEXT);
CREATE TABLE itemTypeCreatorTypes (itemTypeID INT, creatorTypeID INT, primaryField INT);
CREATE TABLE itemCreators (itemID INT, creatorID INT, creatorTypeID INT, orderIndex INT);
CREATE TABLE tags (tagID INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE itemTags (itemID INT, tagID INT);
CREATE TABLE itemNotes (itemID INTEGER PRIMARY KEY, note TEXT);
CREATE TABLE itemAttachments (itemID INTEGER PRIMARY KEY, parentItemID INT, path TEXT, contentType TEXT);
CREATE TABLE itemAnnotations (itemID INTEGER PRIMARY KEY, parentItemID INT, type INT, text TEXT, comment TEXT, color TEXT, pageLabel TEXT, sortIndex TEXT, position TEXT, isExternal INT);
CREATE TABLE collections (collectionID INTEGER PRIMARY KEY, collectionName TEXT, parentCollectionID INT, libraryID INT, key TEXT);
CREATE TABLE deletedCollections (collectionID INTEGER PRIMARY KEY);
CREATE TABLE collectionItems (collectionID INT, itemID INT);
INSERT INTO libraries VALUES (1, 'user'), (2, 'group');
INSERT INTO itemTypesCombined VALUES (1, 'book'), (2, 'thesis'), (3, 'attachment'), (4, 'annotation'), (5, 'map'), (6, 'note');
INSERT INTO creatorTypes VALUES (1, 'author'), (2, 'editor'), (3, 'translator');
INSERT INTO itemTypeCreatorTypes VALUES (1, 1, 1), (1, 2, 0), (1, 3, 0), (2, 1, 1);
"""
FIELD_NAMES = ["title", "date", "publisher", "university", "language", "citationKey", "DOI"]
KINDS = {"book": 1, "thesis": 2, "attachment": 3, "annotation": 4, "map": 5, "note": 6}


def pdf(text: str) -> bytes:
    """A one-page PDF with a line of text."""
    stream = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    table = b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"xref\n0 6\n0000000000 65535 f \n%strailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (table, len(out))


class FakeZotero:
    def __init__(self):
        shutil.rmtree(ROOT, ignore_errors=True)
        (FOLDER / "storage").mkdir(parents=True)
        LINKED.mkdir()
        # Zotero keeps its database open, with the latest changes only in the -wal. So does this one.
        self.conn = sqlite3.connect(FOLDER / "zotero.sqlite", check_same_thread=False)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.executemany("INSERT INTO fieldsCombined VALUES (?, ?)", enumerate(FIELD_NAMES))
        self.conn.commit()

    def write(self, sql, *args):
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur.lastrowid

    def item(self, key, kind="book", authors=(), editors=(), tags=(), library=1, **fields):
        i = self.write("INSERT INTO items (itemTypeID, libraryID, key) VALUES (?, ?, ?)", KINDS[kind], library, key)
        for name, value in fields.items():
            self.set(i, name, value)
        people = [(p, 1) for p in authors] + [(p, 2) for p in editors]
        for order, ((first, last), role) in enumerate(people):
            c = self.write("INSERT INTO creators (firstName, lastName, fieldMode) VALUES (?, ?, 0)", first, last)
            self.write("INSERT INTO itemCreators VALUES (?, ?, ?, ?)", i, c, role, order)
        for t in tags:
            self.write("INSERT INTO itemTags VALUES (?, ?)", i, self.write("INSERT INTO tags (name) VALUES (?)", t))
        return i

    def set(self, item, field, value):
        f = FIELD_NAMES.index(field)
        self.write("DELETE FROM itemData WHERE itemID = ? AND fieldID = ?", item, f)
        self.write("INSERT INTO itemData VALUES (?, ?, ?)", item, f, self.write("INSERT INTO itemDataValues (value) VALUES (?)", value))

    def attach(self, parent, key, path, content=None, kind="application/pdf"):
        i = self.write("INSERT INTO items (itemTypeID, libraryID, key) VALUES (3, 1, ?)", key)
        self.write("INSERT INTO itemAttachments VALUES (?, ?, ?, ?)", i, parent, path, kind)
        if content is not None:
            file = LINKED / path.removeprefix("attachments:") if path.startswith("attachments:") else FOLDER / "storage" / key / path.removeprefix("storage:")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        return i

    def highlight(self, attachment, key, text, page=0, tags=(), comment=None, position=None, embedded=0):
        i = self.write("INSERT INTO items (itemTypeID, libraryID, key) VALUES (4, 1, ?)", key)
        where = json.dumps(position or {"pageIndex": page, "rects": [[1, 2, 3, 4]]})
        self.write("INSERT INTO itemAnnotations VALUES (?, ?, 1, ?, ?, '#ffd400', ?, ?, ?, ?)", i, attachment, text, comment, str(page + 100), f"{page:05}", where, embedded)
        for t in tags:
            self.write("INSERT INTO itemTags VALUES (?, ?)", i, self.write("INSERT INTO tags (name) VALUES (?)", t))
        return i

    def note(self, key, text, tags=()):
        i = self.item(key, "note", tags=tags)
        self.write("INSERT INTO itemNotes VALUES (?, ?)", i, text)
        return i

    def collection(self, key, name, parent=None, items=()):
        c = self.write("INSERT INTO collections (collectionName, parentCollectionID, libraryID, key) VALUES (?, ?, 1, ?)", name, parent, key)
        for i in items:
            self.write("INSERT INTO collectionItems VALUES (?, ?)", c, i)
        return c


def tree(folder: Path) -> dict:
    """Every file under a folder with its contents, minus the lock file SQLite itself touches."""
    return {str(f.relative_to(folder)): hashlib.sha256(f.read_bytes()).hexdigest() for f in folder.rglob("*") if f.is_file() and f.suffix != ".sqlite-shm"}


class ZoteroCase(unittest.TestCase):
    def setUp(self):
        self.parse_apart = documents._parse_apart
        here = mock.patch.object(documents, "_parse_apart", documents.parse_document)  # starting a process takes a second
        here.start()
        self.addCleanup(here.stop)
        corpus.load()
        self.forget()
        self.addCleanup(self.forget)
        self.z = z = FakeZotero()
        self.addCleanup(z.conn.close)
        self.call("POST", "/api/settings", {"zotero_dir": str(FOLDER), "zotero_attachments": str(LINKED)})

        self.book = z.item("BOOK0001", authors=[("Karen L.", "Zipf")], tags=["_selecionado"], title="Work <i>and</i> Orphans", date="2005-00-00 2005",
                           publisher="LSU Press", language="eng", citationKey="zipfWork2005")
        self.book_pdf = z.attach(self.book, "FILE0001", "attachments:Z/zipf.pdf", pdf("Actors went to stage, as Hale (1990) showed."))
        z.highlight(self.book_pdf, "NOTE0001", "Actors went to stage", 3, tags=["cod: formação"], comment="importante")
        self.epub = z.attach(self.book, "FILE0002", "attachments:Z/zipf.epub", b"PK", "application/epub+zip")
        z.highlight(self.epub, "NOTE0002", "Num EPUB", position={"type": "FragmentSelector", "value": "epubcfi(/6/2)"})
        self.thesis = z.item("THES0001", "thesis", authors=[("Álvaro Pereira do", "Monte")], title="A cidade das festas", date="2001-03-00 03/2001",
                             university="Unicamp", language="pt-BR", citationKey="monte2001")
        z.attach(self.thesis, "FILE0003", "storage:tese.pdf", pdf("Sobre a folia."))
        self.edited = z.item("EDIT0001", editors=[("Mary", "Del Priore")], title="História das festas", date="s.d.", citationKey="priore")
        z.attach(self.edited, "FILE0004", "attachments:gone.pdf")
        top = z.collection("TOPCOLL1", "corpus")
        z.collection("SUBCOLL1", "1 fontes", top, [self.book, self.thesis])
        self.sub = z.collection("SUBCOLL2", "2 cultura", top, [self.edited, self.book])

    def forget(self):
        self.wait()
        with db.db_session() as conn:
            conn.execute("DELETE FROM works WHERE id > ?", (len(corpus.WORKS),))
            conn.execute("DELETE FROM thinkers WHERE id > ?", (len(corpus.AUTHORS),))
            for table in ("zotero_collections", "zotero_ignored", "collection_works", "collections", "app_settings", "codes", "code_meta", "coded_elsewhere", "item_tag_queue", "code_edits"):
                conn.execute(f"DELETE FROM {table}")
            db.rebuild_fts(conn)
        for f in db.PDF_DIR.iterdir():
            f.unlink()

    def call(self, method, url, body=None, status=200):
        r = client().request(method, url, json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def wait(self):
        for _ in range(500):
            thread = documents._thread
            if thread is None or not thread.is_alive():
                return
            time.sleep(0.02)
        self.fail("the reading queue did not finish")

    def bring(self, **what):
        result = self.call("POST", "/api/zotero/import", what)
        self.wait()
        return result

    def sync(self):
        result = self.call("POST", "/api/zotero/sync")
        self.wait()
        return result

    def work(self, key):
        with db.db_session() as conn:
            row = conn.execute("SELECT id FROM works WHERE zotero_key = ?", (key,)).fetchone()
        return self.call("GET", f"/api/works/{row['id']}") if row else None

    def everything(self):
        with db.db_session() as conn:
            tables = ("works", "work_authors", "thinkers", "documents", "highlights", "citation_events", "zotero_collections", "zotero_ignored", "collections", "collection_works")
            return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY 1")] for t in tables}


class TestBrowse(ZoteroCase):
    def test_tree_counts_an_item_once_in_each_collection_above_it(self):
        o = self.call("GET", "/api/zotero")
        self.assertEqual([(c["name"], c["parent_key"], c["items"]) for c in o["collections"]],
                         [("1 fontes", "TOPCOLL1", 2), ("2 cultura", "TOPCOLL1", 2), ("corpus", None, 3)])

    def test_search_by_title_author_tag_and_key(self):
        def keys(query):
            return [i["key"] for i in self.call("GET", f"/api/zotero/items?{query}")["items"]]

        for q in ("orphans", "zipf", "_selecionado", "zipfwork2005", "BOOK0001", "karen 2005"):
            self.assertEqual(keys(f"q={q}"), ["BOOK0001"], q)
        self.assertEqual(keys("q=alvaro"), ["THES0001"], "accents are optional")
        self.assertEqual(keys("collection=SUBCOLL2&q=folia"), [])
        self.assertEqual(len(keys("collection=TOPCOLL1")), 3)

    def test_trash_and_group_libraries_are_left_out(self):
        self.z.write("INSERT INTO deletedItems VALUES (?)", self.thesis)
        self.z.item("GROUP001", library=2, title="De um grupo")
        self.assertEqual({i["key"] for i in self.call("GET", "/api/zotero/items")["items"]}, {"BOOK0001", "EDIT0001"})

    def test_a_wrong_folder_is_explained(self):
        self.call("POST", "/api/settings", {"zotero_dir": str(LINKED)}, status=400)
        with db.db_session() as conn:
            conn.execute("UPDATE app_settings SET value = ? WHERE key = 'zotero_dir'", (str(LINKED),))
        self.assertIn("Configurações", self.call("GET", "/api/zotero", status=400)["detail"])


class TestImport(ZoteroCase):
    def test_a_collection_comes_whole(self):
        r = self.bring(collections=["TOPCOLL1"])
        self.assertEqual((len(r["added"]), r["updated"], r["unchanged"]), (3, [], 0))
        book = self.work("BOOK0001")
        self.assertEqual(
            [book[k] for k in ("title", "authors", "year", "venue", "work_type", "language", "bib_key", "held")],
            ["Work and Orphans", "Karen L. Zipf", 2005, "LSU Press", "book", "EN", "zipfWork2005", 1],
        )
        self.assertEqual([(d["format"], d["is_main"], d["status"], d["found"]) for d in book["documents"]], [("pdf", 1, "read", True), ("epub", 0, "stored", True)])
        self.assertEqual([(c["cited_author_name"], c["cited_work_id"], c["page_num"]) for c in book["citations"]], [("David Hale", corpus.STAGE, 1)])
        thesis = self.work("THES0001")
        self.assertEqual([thesis[k] for k in ("year", "venue", "work_type", "language")], [2001, "Unicamp", "thesis", "PT"])
        self.assertEqual(self.work("EDIT0001")["people"][0]["role"], "editor")
        self.assertEqual([w["id"] for w in self.call("GET", "/api/works?q=orphans")["items"]], [book["id"]])

    def test_highlights_come_with_their_page(self):
        self.bring(items=["BOOK0001"])
        marks = self.call("GET", f"/api/works/{self.work('BOOK0001')['id']}/highlights")["items"]
        self.assertEqual([(m["text"], m["page_num"], m["page_label"], m["comment"], m["tags"]) for m in marks],
                         [("Actors went to stage", 4, "103", "importante", ["cod: formação"]), ("Num EPUB", 1, "100", "", [])])

    def test_the_pdf_is_served_from_where_it_is(self):
        self.bring(items=["BOOK0001", "EDIT0001"])
        book = self.work("BOOK0001")
        url = f"/api/works/{book['id']}/pdf"
        self.assertEqual(client().get(url).content, (LINKED / "Z/zipf.pdf").read_bytes())
        self.call("GET", f"{url}?document_id={book['documents'][1]['id']}", status=404)
        self.call("GET", f"/api/works/{self.work('EDIT0001')['id']}/pdf", status=404)

    def test_a_missing_file_is_reported_and_read_once_it_appears(self):
        self.bring(collections=["TOPCOLL1"])
        self.assertEqual([(m["title"], m["path"]) for m in self.call("GET", "/api/reading")["missing"]], [("História das festas", "attachments:gone.pdf")])
        (LINKED / "gone.pdf").write_bytes(pdf("Silva (1999)"))
        self.assertEqual([u["changes"] for u in self.sync()["updated"]], [["arquivos"]])
        self.assertEqual(self.call("GET", "/api/reading")["missing"], [])
        self.assertEqual(len(self.work("EDIT0001")["citations"]), 1)

    def test_a_damaged_pdf_does_not_stop_the_queue(self):
        (LINKED / "Z/zipf.pdf").write_bytes(b"%PDF-1.4 cut short")
        self.bring(collections=["TOPCOLL1"])
        p = self.call("GET", "/api/reading")
        self.assertEqual(([e["title"] for e in p["errors"]], p["read"], p["waiting"]), (["Work and Orphans"], 1, 0))
        (LINKED / "Z/zipf.pdf").write_bytes(pdf("Hale (1990)"))
        self.call("POST", "/api/reading/retry")
        self.wait()
        self.assertEqual((self.call("GET", "/api/reading")["errors"], len(self.work("BOOK0001")["citations"])), ([], 1))

    def test_pdfs_are_parsed_in_another_process_with_a_time_limit(self):
        with mock.patch.object(documents, "_parse_apart", self.parse_apart):
            self.bring(items=["BOOK0001"])
            self.assertEqual(len(self.work("BOOK0001")["citations"]), 1)
            self.assertIsNone(documents._pool, "it ends with the queue")
            with mock.patch.object(documents, "PARSE_SECONDS", 0.01):
                self.bring(items=["THES0001"])
        self.assertIn("demorou", self.work("THES0001")["documents"][0]["error"])

    def test_the_queue_can_be_paused_and_survives_closing(self):
        self.call("POST", "/api/reading/pause", {"paused": True})
        self.bring(collections=["TOPCOLL1"])
        self.assertEqual(self.call("GET", "/api/reading")["waiting"], 2)
        with db.db_session() as conn:  # as if the program had been closed in the middle of a book
            conn.execute("UPDATE documents SET status = 'reading' WHERE zotero_key = 'FILE0001'")
            conn.execute("DELETE FROM app_settings WHERE key = 'reading_paused'")
        documents.resume_reading()
        self.wait()
        self.assertEqual((self.call("GET", "/api/reading")["waiting"], self.work("BOOK0001")["documents"][0]["status"]), (0, "read"))

    def test_many_works_are_read_again_in_the_queue(self):
        self.bring(collections=["TOPCOLL1"])  # the file of EDIT0001 is not there
        self.bring(items=["THES0001"])
        works = [self.work(k)["id"] for k in ("BOOK0001", "THES0001", "EDIT0001")]
        with db.db_session() as conn:
            conn.execute("UPDATE works SET reading_only = 1 WHERE id = ?", (works[0],))
            conn.execute("DELETE FROM citation_events WHERE citing_work_id = ?", (works[0],))
        self.call("POST", "/api/reading/pause", {"paused": True})
        r = self.call("POST", "/api/works/reread", {"works": works})
        self.assertEqual((r["queued"], r["reading"]["waiting"]), (2, 2))
        self.call("POST", "/api/reading/pause", {"paused": False})
        self.wait()
        book = self.work("BOOK0001")
        self.assertEqual((book["reading_only"], book["documents"][0]["status"], len(book["citations"])), (0, "read", 1))
        self.assertEqual(self.call("GET", "/api/reading")["errors"], [], "the one without its file was left alone")

    def test_many_works_deleted_do_not_come_back(self):
        self.bring(collections=["TOPCOLL1"])
        self.call("POST", "/api/works/delete", {"works": [self.work("BOOK0001")["id"], self.work("THES0001")["id"]]})
        self.sync()
        self.assertEqual((self.work("BOOK0001"), self.work("THES0001")), (None, None))
        self.assertTrue((LINKED / "Z/zipf.pdf").exists(), "the files are the user's")

    def test_a_work_already_here_is_adopted_not_duplicated(self):
        copy = client().post("/api/ingest/pdf", files={"file": ("zipf.pdf", (LINKED / "Z/zipf.pdf").read_bytes(), "application/pdf")},
                             data={"title": "Work and Orphans", "authors": "Karem Zipf", "year": "2005"}).json()
        self.assertEqual(len(list(db.PDF_DIR.iterdir())), 1)
        citations = [c["id"] for c in self.call("GET", f"/api/works/{copy['work_id']}")["citations"]]
        r = self.bring(items=["BOOK0001"])
        book = self.work("BOOK0001")
        self.assertEqual((r["added"], book["id"], book["bib_key"]), ([], copy["work_id"], "zipfWork2005"))
        self.assertEqual([c["id"] for c in book["citations"]], citations, "the same file is not read twice")
        self.assertEqual([d["source"] for d in book["documents"]], ["zotero", "zotero"])
        self.assertEqual(list(db.PDF_DIR.iterdir()), [], "the copy is redundant")

    def test_an_adopted_work_is_read_from_the_file_in_zotero(self):
        copy = client().post("/api/ingest/pdf", files={"file": ("a.pdf", pdf("Outra vers\xe3o, sem nada."), "application/pdf")},
                             data={"title": "Work and Orphans", "year": "2005"}).json()
        self.bring(items=["BOOK0001"])
        book = self.work("BOOK0001")
        self.assertEqual((book["id"], len(book["citations"])), (copy["work_id"], 1))
        self.assertEqual([(d["source"], d["is_main"]) for d in book["documents"]], [("zotero", 1), ("upload", 0), ("zotero", 0)])
        self.assertEqual(self.sync()["updated"], [])
        self.assertTrue(self.call("DELETE", f"/api/works/{book['id']}")["pdf_removed"])
        self.assertTrue((LINKED / "Z/zipf.pdf").is_file())

    def test_another_pdf_can_become_the_main_one(self):
        self.z.attach(self.book, "FILE0009", "attachments:other.pdf", pdf("Lima (2005) e Prado (1998)"))
        self.bring(items=["BOOK0001"])
        book = self.work("BOOK0001")
        other = next(d for d in book["documents"] if d["name"] == "other.pdf")
        self.call("POST", f"/api/works/{book['id']}/reextract?document_id={other['id']}")
        book = self.work("BOOK0001")
        self.assertEqual((book["documents"][0]["name"], len(book["citations"])), ("other.pdf", 2))
        self.assertEqual(self.sync()["updated"], [])

    def test_a_work_with_only_an_epub_is_read_from_it(self):
        only = self.z.item("EPUB0001", title="Só em EPUB", authors=[("Rui", "Sá")])
        file = self.z.attach(only, "FILE0010", "attachments:so.epub", files.linked_book(), "application/epub+zip")
        self.z.highlight(file, "NOTE0010", "segunda cita Ana Prado", position={"type": "FragmentSelector", "value": "epubcfi(/6/2)"})
        self.bring(items=["EPUB0001"])
        work = self.work("EPUB0001")
        self.assertEqual([(d["format"], d["is_main"], d["status"]) for d in work["documents"]], [("epub", 1, "read")])
        self.assertEqual([c["cited_author_name"] for c in work["citations"]], files.AUTHORS[:6])
        c = work["citations"][0]
        self.assertEqual((c["quote_passage"], c["printed_page"], c["section_name"]), ("A segunda cita Ana Prado.", "“Capítulo do palco”, § 2", "Capítulo do palco"))
        page = self.call("GET", f"/api/documents/{work['documents'][0]['id']}/pages/1")
        self.assertEqual((page["format"]["title"], page["words"], len(page["notes"])), ("Capítulo do palco", [], 6))
        self.assertEqual([page["text"][h["start"]:h["end"]] for h in page["highlights"]], ["segunda cita Ana Prado"])
        self.assertEqual(self.call("GET", f"/api/works/{work['id']}/highlights")["items"][0]["page_num"], 1)
        self.assertEqual(self.sync()["updated"], [])

    def test_highlights_are_measured_on_the_page_as_seen(self):
        self.bring(items=["BOOK0001"])
        doc = self.work("BOOK0001")["documents"][0]["id"]
        with db.db_session() as conn:
            conn.execute("UPDATE highlights SET page_num = 1, position_json = ? WHERE zotero_key = 'NOTE0001'", (json.dumps({"pageIndex": 0, "rects": [[50, 698, 100, 712]]}),))
        page = self.call("GET", f"/api/documents/{doc}/pages/1")
        self.assertEqual([h["boxes"] for h in page["highlights"]], [[[50.0, 88.0, 100.0, 102.0]]])
        self.assertTrue(85 < page["words"][0][3] < 100, "the words are in the same coordinates")


class TestReadingOnly(ZoteroCase):
    """Works brought to be read and coded, whose citations nobody wants."""

    def status(self, key):
        work = self.work(key)
        return work["reading_only"], work["documents"][0]["status"], len(work["citations"])

    def test_the_text_comes_without_the_citations(self):
        with mock.patch("app.services.citations.engine.read") as read:
            self.bring(items=["BOOK0001", "THES0001"], reading_only=True)
            read.assert_not_called()
        self.assertEqual((self.status("BOOK0001"), self.status("THES0001")), ((1, "read", 0), (1, "read", 0)))
        book = self.work("BOOK0001")
        doc = self.call("GET", f"/api/documents/{book['documents'][0]['id']}")
        self.assertEqual((doc["is_read"], doc["profile"], len(doc["pages"])), (True, None, 1))
        self.assertIn("Actors went to stage", self.call("GET", f"/api/documents/{doc['id']}/pages/1")["text"])
        self.assertEqual(len(self.call("GET", f"/api/works/{book['id']}/highlights")["items"]), 2)
        self.assertEqual(self.call("GET", f"/api/documents/{doc['id']}/search?q=actors")["total"], 1)
        self.assertEqual([w["id"] for w in self.call("GET", "/api/works?q=folia")["items"]], [self.work("THES0001")["id"]])
        self.assertIn(book["id"], [w["id"] for w in self.call("GET", "/api/tablet")["works"]], "it may go to the tablet")
        done = sse(client().post("/api/ask/stream", json={"text": "folia"}).text)[-1]
        self.assertEqual([p["title"] for p in done["passages"]], ["A cidade das festas"], "its text answers questions")

    def test_the_citations_can_be_asked_for_later(self):
        self.bring(items=["BOOK0001"], reading_only=True)
        self.call("POST", f"/api/works/{self.work('BOOK0001')['id']}/reextract")
        self.assertEqual(self.status("BOOK0001"), (0, "read", 1))
        self.assertIsNotNone(self.call("GET", f"/api/documents/{self.work('BOOK0001')['documents'][0]['id']}")["profile"])
        self.assertEqual(self.sync()["updated"], [])

    def test_it_stays_so_when_the_file_changes(self):
        self.bring(items=["BOOK0001"], reading_only=True)
        before = self.everything()
        self.assertEqual(self.sync()["updated"], [])
        self.assertEqual(self.everything(), before)
        (LINKED / "Z/zipf.pdf").write_bytes(pdf("Lima (2005) e Prado (1998) respondem."))
        self.assertEqual([u["changes"] for u in self.sync()["updated"]], [["arquivos"]])
        self.assertEqual(self.status("BOOK0001"), (1, "read", 0))
        self.assertIn("respondem", self.call("GET", f"/api/documents/{self.work('BOOK0001')['documents'][0]['id']}/pages/1")["text"])

    def test_it_is_only_for_what_was_not_here(self):
        self.bring(items=["BOOK0001"])
        self.bring(collections=["SUBCOLL1"], reading_only=True)
        self.assertEqual((self.status("BOOK0001"), self.status("THES0001")), ((0, "read", 1), (1, "read", 0)))

    def test_a_followed_collection_remembers_it(self):
        self.bring(collections=["SUBCOLL1"], reading_only=True)
        self.assertEqual([(c["key"], c["reading_only"]) for c in self.call("GET", "/api/zotero")["followed"]], [("SUBCOLL1", 1)])

        def arrives(key, *collections):
            item = self.z.item(key, title=f"Obra {key}")
            self.z.attach(item, f"F{key}", f"attachments:{key}.pdf", pdf("Como Hale (1990) mostrou."))
            for c in collections:
                self.z.write("INSERT INTO collectionItems SELECT collectionID, ? FROM collections WHERE key = ?", item, c)

        arrives("NEW00001", "SUBCOLL1")
        self.sync()
        self.assertEqual(self.status("NEW00001"), (1, "read", 0))
        self.bring(collections=["SUBCOLL2"])
        arrives("NEW00002", "SUBCOLL1", "SUBCOLL2")
        self.sync()
        self.assertEqual(self.status("NEW00002"), (0, "read", 1), "the other collection wants them")

    def test_a_work_brought_by_itself_is_not_changed_by_synchronising(self):
        self.bring(items=["EDIT0001"])  # its file is missing
        self.bring(items=["THES0001"], reading_only=True)
        (LINKED / "gone.pdf").write_bytes(pdf("Silva (1999)"))
        self.sync()
        self.assertEqual((self.status("EDIT0001"), self.status("THES0001")), ((0, "read", 1), (1, "read", 0)))

    def test_an_epub(self):
        only = self.z.item("EPUB0001", title="Só em EPUB")
        self.z.attach(only, "FILE0010", "attachments:so.epub", files.linked_book(), "application/epub+zip")
        self.bring(items=["EPUB0001"], reading_only=True)
        self.assertEqual(self.status("EPUB0001"), (1, "read", 0))
        self.assertEqual(self.call("GET", f"/api/documents/{self.work('EPUB0001')['documents'][0]['id']}/pages/1")["format"]["title"], "Capítulo do palco")

    def test_an_uploaded_pdf(self):
        def upload(**data):
            r = client().post("/api/ingest/pdf", files={"file": ("a.pdf", pdf("Como Hale (1990) mostrou."), "application/pdf")}, data=data)
            self.assertEqual(r.status_code, 200, r.text)
            return self.call("GET", f"/api/works/{r.json()['work_id']}")

        work = upload(title="Texto da disciplina", reading_only="true")
        self.assertEqual((work["reading_only"], work["documents"][0]["status"], work["citations"]), (1, "read", []))
        self.assertIn("Hale", self.call("GET", f"/api/documents/{work['documents'][0]['id']}/pages/1")["text"])
        self.assertEqual(self.call("POST", f"/api/works/{work['id']}/reextract")["events_created"], 1)
        self.assertEqual(self.call("GET", f"/api/works/{work['id']}")["reading_only"], 0)
        self.assertEqual(len(upload(title="Outro")["citations"]), 1, "unless it is asked for, the citations are read")


class TestSync(ZoteroCase):
    def test_the_collections_of_our_works_are_copied(self):
        def ours():
            with db.db_session() as conn:
                tree = {(r["key"], r["name"], r["parent_key"]) for r in conn.execute("SELECT * FROM collections")}
                return tree, {(r[0], r[1]) for r in conn.execute("SELECT cw.collection_key, w.zotero_key FROM collection_works cw JOIN works w ON w.id = cw.work_id")}

        self.bring(items=["BOOK0001"])
        # Only the collections with a work of ours in them, and those above.
        self.assertEqual(ours(), ({("TOPCOLL1", "corpus", None), ("SUBCOLL1", "1 fontes", "TOPCOLL1"), ("SUBCOLL2", "2 cultura", "TOPCOLL1")}, {("SUBCOLL1", "BOOK0001"), ("SUBCOLL2", "BOOK0001")}))
        self.z.write("DELETE FROM collectionItems WHERE collectionID = ? AND itemID = ?", self.sub, self.book)
        self.z.write("UPDATE collections SET collectionName = 'fontes' WHERE key = 'SUBCOLL1'")
        self.assertEqual([u["changes"] for u in self.sync()["updated"]], [["coleções"]])
        self.assertEqual(ours(), ({("TOPCOLL1", "corpus", None), ("SUBCOLL1", "fontes", "TOPCOLL1")}, {("SUBCOLL1", "BOOK0001")}))
        self.assertEqual(self.sync()["updated"], [])

    def test_a_second_synchronisation_changes_nothing(self):
        self.bring(collections=["TOPCOLL1"])
        before = self.everything()
        r = self.sync()
        self.assertEqual((r["added"], r["updated"], r["unchanged"], r["gone"]), ([], [], 3, []))
        self.assertEqual(self.everything(), before)

    def test_nothing_is_ever_written_or_deleted_in_zotero(self):
        before = tree(ROOT)
        self.bring(collections=["TOPCOLL1"])
        self.sync()
        for key in ("BOOK0001", "THES0001", "EDIT0001"):
            r = self.call("DELETE", f"/api/works/{self.work(key)['id']}")
            self.assertFalse(r["pdf_removed"])
        self.assertEqual(tree(ROOT), before)

    def test_changes_made_in_zotero_arrive(self):
        self.bring(items=["BOOK0001"])
        ids = [c["id"] for c in self.work("BOOK0001")["citations"]]
        self.z.set(self.book, "title", "Labor of Innocents")
        self.z.write("UPDATE creators SET lastName = 'Outra' WHERE lastName = 'Zipf'")
        self.z.write("UPDATE itemAnnotations SET comment = 'rever' WHERE itemID = (SELECT itemID FROM items WHERE key = 'NOTE0001')")
        self.assertEqual([u["changes"] for u in self.sync()["updated"]], [["título", "autores", "destaques"]])
        book = self.work("BOOK0001")
        self.assertEqual((book["title"], book["authors"], [c["id"] for c in book["citations"]]), ("Labor of Innocents", "Karen L. Outra", ids))
        self.assertNotIn("Karen L. Zipf", [a["name"] for a in self.call("GET", "/api/bootstrap")["authors"]])

    def test_only_a_file_with_new_contents_is_read_again(self):
        self.bring(items=["BOOK0001"])
        file = LINKED / "Z/zipf.pdf"
        ids = [c["id"] for c in self.work("BOOK0001")["citations"]]
        time.sleep(0.02)
        file.write_bytes(file.read_bytes())
        self.assertEqual(self.sync()["updated"], [])
        self.assertEqual([c["id"] for c in self.work("BOOK0001")["citations"]], ids)
        file.write_bytes(pdf("Lima (2005) e Prado (1998) respondem."))
        self.assertEqual([u["changes"] for u in self.sync()["updated"]], [["arquivos"]])
        self.assertEqual(len(self.work("BOOK0001")["citations"]), 2)

    def test_new_items_come_only_from_followed_collections(self):
        self.bring(collections=["SUBCOLL1"])
        self.z.write("INSERT INTO collectionItems VALUES (?, ?)", self.sub, self.z.item("NEW00001", title="Em outra coleção"))
        self.z.write("INSERT INTO collectionItems SELECT collectionID, ? FROM collections WHERE key = 'SUBCOLL1'", self.z.item("NEW00002", title="Na mesma"))
        self.assertEqual([w["title"] for w in self.sync()["added"]], ["Na mesma"])
        self.call("DELETE", "/api/zotero/collections/SUBCOLL1")
        self.z.write("INSERT INTO collectionItems SELECT collectionID, ? FROM collections WHERE key = 'SUBCOLL1'", self.z.item("NEW00003", title="Depois"))
        self.assertEqual(self.sync()["added"], [])

    def test_a_work_deleted_here_stays_out_until_imported_again(self):
        self.bring(collections=["TOPCOLL1"])
        self.call("DELETE", f"/api/works/{self.work('BOOK0001')['id']}")
        self.assertEqual(self.sync()["added"], [])
        self.assertEqual(len(self.bring(items=["BOOK0001"])["added"]), 1)

    def test_a_work_gone_from_zotero_is_kept_and_reported(self):
        self.bring(collections=["TOPCOLL1"])
        self.z.write("INSERT INTO deletedItems VALUES (?)", self.book)
        self.assertEqual([w["title"] for w in self.sync()["gone"]], ["Work and Orphans"])
        self.assertEqual(len(self.work("BOOK0001")["citations"]), 1)


class TestPieces(unittest.TestCase):
    def test_same_person(self):
        for a, b in (
            ("Karen L. Zipf", "Zipf, Karen"), ("E. P. Thompson", "Edward Palmer Thompson"), ("E.P. Thompson", "E. P. Thompson"),
            ("Álvaro Pereira do Monte", "Alvaro Pereira Monte"),
        ):
            self.assertTrue(same_person(a, b), (a, b))
        for a, b in (
            ("José Santos", "José Carlos dos Santos"), ("J. Silva", "João Silva"), ("Ana Prado", "Ana Lima"), ("Karen L. Zipf", "Karen M. Zipf"),
            ("Silva", "João Silva"), ("", ""),
        ):
            self.assertFalse(same_person(a, b), (a, b))

    def test_attachment_paths_stay_inside_their_folder(self):
        where = zotero.Folders(FOLDER, LINKED)
        self.assertEqual(zotero.attachment_path(where, "K", "storage:a.pdf"), (FOLDER / "storage/K/a.pdf").resolve())
        self.assertIsNone(zotero.attachment_path(where, "K", "attachments:../data/zotero.sqlite"))
        self.assertIsNone(zotero.attachment_path(where, "K", "storage:../../zotero.sqlite"))
        self.assertIsNone(zotero.attachment_path(zotero.Folders(FOLDER, None), "K", "attachments:a.pdf"))

    def test_folders_come_from_the_preferences_of_zotero(self):
        profile = ROOT / "Zotero" / "Zotero" / "Profiles" / "x.default"
        profile.mkdir(parents=True, exist_ok=True)
        (profile / "prefs.js").write_text(
            'user_pref("extensions.zotero.dataDir", "D:\\\\bib\\\\_zotero");\nuser_pref("extensions.zotero.baseAttachmentPath", "D:\\\\bib\\\\anexos");\n', "utf-8"
        )
        with mock.patch.dict("os.environ", {"APPDATA": str(ROOT)}):
            self.assertEqual(zotero.folders({"zotero_dir": "", "zotero_attachments": ""}), (Path("D:\\bib\\_zotero"), Path("D:\\bib\\anexos")))
            self.assertEqual(zotero.folders({"zotero_dir": "C:\\z", "zotero_attachments": ""}).data, Path("C:\\z"))

    def test_the_copy_is_taken_again_when_zotero_starts_a_new_wal(self):
        source = db.DATA_DIR / "busy.sqlite"
        with closing(sqlite3.connect(source)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS t (x)")
        headers = iter([b"", b"new", b"", b""])
        with mock.patch.object(zotero, "_wal_header", lambda _: next(headers)), closing(zotero._load_copy(source)) as copy:
            self.assertEqual(copy.execute("SELECT COUNT(*) FROM t").fetchone()[0], 0)
        self.assertEqual(list(headers), [])


if __name__ == "__main__":
    unittest.main()
