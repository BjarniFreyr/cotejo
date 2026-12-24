"""Changing highlights here, and sending them to an invented Zotero that answers as the local API of the real one."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
from urllib.parse import parse_qs, urlparse

from app import db
from app.services import epub_address, highlights, zotero_write
from app.services.epub import read_epub
from tests import files
from tests.test_reader import saved
from tests.test_zotero import FOLDER, LINKED, ZoteroCase, tree

TYPES = {"highlight": 1, "note": 2, "image": 3, "ink": 4, "underline": 5, "text": 6}
COLUMNS = {
    "annotationText": "text", "annotationComment": "comment", "annotationColor": "color", "annotationPageLabel": "pageLabel",
    "annotationSortIndex": "sortIndex", "annotationPosition": "position",
}


class Api:
    """The local API over the database of FakeZotero, so that what is sent comes back in the next synchronisation."""

    def __init__(self, z):
        self.z, self.versions, self.allows, self.writes = z, {}, True, 0
        self.before_write = None  # called once, as if something happened in Zotero at that very moment
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def answer(self, status, body):
                content = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Zotero-Server-ID", "SERVER1")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)

            def do_GET(self):
                url = urlparse(self.path)
                if url.path == "/api/":
                    return self.answer(200, "")
                if "tag=" in url.query:
                    return self.answer(200, [{"key": d["key"], "data": d} for d in api.tagged(parse_qs(url.query)["tag"][0]) if not d.get("deleted")])
                if "itemKey" not in url.query:
                    data = api.data(url.path.split("/")[-1])
                    return self.answer(200, {"key": data["key"], "data": data}) if data else self.answer(404, "Not found")
                keys = parse_qs(url.query)["itemKey"][0].split(",")  # as in the real one, what is in the trash is left out
                self.answer(200, [{"key": k, "data": d} for k in keys if (d := api.data(k)) and not d.get("deleted")])

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.headers.get("Zotero-Server-ID") != "SERVER1":
                    return self.answer(428, "")
                if self.path == "/api/local/authorize":
                    return self.answer(200, {"key": "SECRET", "remember": True}) if api.allows else self.answer(403, {"denied": True})
                if self.headers.get("Zotero-API-Key") != "SECRET" or not api.allows:
                    return self.answer(401, "")
                self.answer(200, api.write(body))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def row(self, key):
        self.z.conn.row_factory = db.sqlite3.Row
        try:
            return self.z.conn.execute("SELECT a.*, i.key, EXISTS (SELECT 1 FROM deletedItems WHERE itemID = a.itemID) AS deleted FROM itemAnnotations a JOIN items i USING (itemID) WHERE i.key = ?", (key,)).fetchone()
        finally:
            self.z.conn.row_factory = None

    def tagged(self, tag):
        """Everything with a tag, the oldest last."""
        found = self.z.conn.execute("SELECT DISTINCT i.key FROM items i JOIN itemTags USING (itemID) JOIN tags t USING (tagID) WHERE t.name = ? ORDER BY i.itemID DESC", (tag,)).fetchall()
        return [self.data(k) for k, in found]

    def plain(self, key):
        """An item that is not a highlight."""
        r = self.z.conn.execute(
            """SELECT i.itemID, typeName, note, EXISTS (SELECT 1 FROM deletedItems WHERE itemID = i.itemID) FROM items i
               LEFT JOIN itemTypesCombined USING (itemTypeID) LEFT JOIN itemNotes USING (itemID) WHERE key = ?""", (key,)).fetchone()
        return r and {
            "key": key, "version": self.versions.get(key, 1), "itemType": r[1], "tags": [{"tag": t} for t in self.tags(r[0])],
            "dateAdded": f"{r[0]:09}", **({"note": r[2]} if r[2] is not None else {}), **({"deleted": 1} if r[3] else {}),
        }

    def tags(self, item):
        return [t for t, in self.z.conn.execute("SELECT t.name FROM itemTags JOIN tags t USING (tagID) WHERE itemID = ?", (item,))]

    def data(self, key):
        r = self.row(key)
        if not r:
            return self.plain(key)
        tags = self.z.conn.execute("SELECT t.name FROM itemTags JOIN tags t USING (tagID) WHERE itemID = ?", (r["itemID"],)).fetchall()
        return {
            "key": key, "version": self.versions.get(key, 1), "annotationType": next(k for k, n in TYPES.items() if n == r["type"]),
            **{name: r[column] or "" for name, column in COLUMNS.items()}, "tags": [{"tag": t, "type": 1} if t.startswith("auto") else {"tag": t} for t, in tags],
            **({"deleted": 1} if r["deleted"] else {}),
        }

    def change(self, key, tags=None, deleted=None, **fields):
        """A change made in Zotero, or that came from the tablet."""
        item = self.z.conn.execute("SELECT itemID FROM items WHERE key = ?", (key,)).fetchone()[0]
        if "note" in fields:  # the editor of Zotero wraps what it is given
            self.z.write("INSERT OR REPLACE INTO itemNotes VALUES (?, ?)", item, f'<div class="zotero-note znv1">{fields.pop("note")}</div>')
        for name, value in fields.items():
            column = "type" if name == "annotationType" else COLUMNS[name]
            self.z.write(f"UPDATE itemAnnotations SET {column} = ? WHERE itemID = ?", TYPES[value] if column == "type" else value, item)
        if tags is not None:
            self.z.write("DELETE FROM itemTags WHERE itemID = ?", item)
            for t in tags:
                self.z.write("INSERT INTO itemTags VALUES (?, ?)", item, self.z.write("INSERT INTO tags (name) VALUES (?)", t))
        if deleted is not None:
            self.z.write("DELETE FROM deletedItems WHERE itemID = ?", item)
            if deleted:
                self.z.write("INSERT INTO deletedItems VALUES (?)", item)
        self.versions[key] = self.versions.get(key, 1) + 1

    def write(self, entries):
        self.writes += 1
        if self.before_write:
            happening, self.before_write = self.before_write, None
            happening()
        result = {"successful": {}, "unchanged": {}, "failed": {}}
        for n, e in enumerate(entries):
            key, there = e.pop("key"), self.row(e["key"]) if "key" in e else None
            there = self.data(key)
            if e.pop("version") != (self.versions.get(key, 1) if there else 0):
                result["failed"][str(n)] = {"key": key, "code": 412, "message": "version"}
                continue
            if not there and e.get("itemType") == "note":
                self.z.item(key, e.pop("itemType"))
                self.versions[key] = 0
            elif not there:
                parent = self.z.conn.execute("SELECT itemID FROM items WHERE key = ?", (e.pop("parentItem"),)).fetchone()[0]
                item = self.z.write("INSERT INTO items (itemTypeID, libraryID, key) VALUES (4, 1, ?)", key)
                self.z.write("INSERT INTO itemAnnotations (itemID, parentItemID, type) VALUES (?, ?, 1)", item, parent)
                self.versions[key] = 1
                e.pop("itemType")
            if e.get("annotationColor") == "#000000":
                result["failed"][str(n)] = {"key": key, "code": 400, "message": "cor inválida"}
                continue
            self.change(key, [t["tag"] for t in e.pop("tags")] if "tags" in e else None, e.pop("deleted", None), **e)
            result["successful"][str(n)] = {"key": key, "data": self.data(key)}
        return result


class HighlightCase(ZoteroCase):
    def setUp(self):
        super().setUp()
        self.z.attach(self.edited, "FILE0020", "attachments:livro.pdf", files.book())
        self.z.attach(self.thesis, "FILE0021", "attachments:livro.epub", files.linked_book(True), "application/epub+zip")
        self.bring(items=["BOOK0001", "THES0001", "EDIT0001"])
        self.api = Api(self.z)
        self.addCleanup(self.api.close)
        self.addCleanup(self.empty)
        for name, value in (("WAIT", 0.05), ("SETTLE", 0), ("URL", "http://127.0.0.1:9")):  # closed, until `open`
            change = mock.patch.object(zotero_write, name, value)
            change.start()
            self.addCleanup(change.stop)

    def empty(self):
        with db.db_session() as conn:
            conn.execute("DELETE FROM highlight_queue")
            conn.execute("DELETE FROM item_tag_queue")
            conn.execute("DELETE FROM app_settings WHERE key = 'codebook_waiting'")
        self.settle()

    def open(self, allow=True):
        zotero_write.URL = self.api.url
        if allow:
            self.call("POST", "/api/highlight-queue/permission")
            self.settle()

    def settle(self):
        """Until nothing is being sent."""
        zotero_write.start_sending()
        for _ in range(400):
            thread = zotero_write._thread
            if thread is None:
                return
            thread.join(0.02)
        self.fail("the queue did not empty")

    def queue(self):
        return self.call("GET", "/api/highlight-queue")

    def doc(self, key):
        with db.db_session() as conn:
            return conn.execute("SELECT id FROM documents WHERE zotero_key = ?", (key,)).fetchone()[0]

    def page(self, key, num=1):
        return self.call("GET", f"/api/documents/{self.doc(key)}/pages/{num}")

    def mark(self, key, words, num=1, **more):
        text = self.page(key, num)["text"]
        at = text.index(words)
        r = self.call("POST", f"/api/documents/{self.doc(key)}/highlights", {"start": [num, at], "end": [num, at + len(words)], "color": "#ffd400", **more})
        return r["changed"][0]

    def shown(self, zotero_key):
        with db.db_session() as conn:
            return conn.execute("SELECT * FROM highlights WHERE zotero_key = ?", (zotero_key,)).fetchone()


class TestPlaces(HighlightCase):
    def test_a_highlight_in_a_pdf(self):
        h = self.mark("FILE0020", "A frase de número 1 trata do trabalho em cena,\ncomo mostrou Prado", comment="ver")
        self.assertEqual((h["text"], h["page_num"], h["comment"], h["waiting"]), ("A frase de número 1 trata do trabalho em cena, como mostrou Prado", 1, "ver", 1))
        position = json.loads(self.shown(h["zotero_key"])["position_json"])
        self.assertEqual((position["pageIndex"], len(position["rects"])), (0, 2), "a box for each line")
        x0, y0, x1, y1 = position["rects"][0]
        self.assertTrue(39 <= x0 <= 41 and 600 - 70 < y0 < y1 < 600 - 50, position)
        page, top = self.shown(h["zotero_key"])["sort_index"].split("|")[::2]
        self.assertEqual((page, int(top)), ("00000", int(600 - y1)))
        placed = next(x for x in self.page("FILE0020")["highlights"] if x["id"] == h["id"])
        self.assertEqual(self.page("FILE0020")["text"][placed["start"]:placed["end"]].split()[-1], "Prado", "to the letter")

    def test_a_highlight_over_two_pages_goes_around_the_running_head(self):
        first, second = self.page("FILE0020", 2)["text"], self.page("FILE0020", 3)["text"]
        a, b = first.index("como mostrou Dias"), second.index("como mostrou Reis")
        r = self.call("POST", f"/api/documents/{self.doc('FILE0020')}/highlights", {"start": [2, a], "end": [3, b + 17], "color": "#ffd400"})["changed"][0]
        self.assertEqual(r["text"], "como mostrou Dias. como mostrou Reis")
        self.assertEqual([len(json.loads(self.shown(r["zotero_key"])["position_json"])[k]) for k in ("rects", "nextPageRects")], [1, 1])
        self.assertTrue(all(any(h["id"] == r["id"] for h in self.page("FILE0020", n)["highlights"]) for n in (2, 3)))
        self.call("POST", f"/api/documents/{self.doc('FILE0020')}/highlights", {"start": [1, 0], "end": [3, 9], "color": "#ffd400"}, status=400)

    def test_a_highlight_in_an_epub_opened_without_reading_its_citations(self):
        info = self.call("GET", f"/api/documents/{self.doc('FILE0021')}")
        self.assertEqual((info["is_read"], info["outline"][0]["title"]), (True, "Capítulo do palco"))
        h = self.mark("FILE0021", "parágrafo 2. A segunda")
        row = self.shown(h["zotero_key"])
        self.assertEqual((row["page_label"], h["page_num"]), ("22", 1))
        self.assertRegex(json.loads(row["position_json"])["value"], r"^epubcfi\(/6/2!/4/6,/\d:\d+,/4/1:7\)$")
        placed = self.page("FILE0021")["highlights"][0]
        self.assertEqual(self.page("FILE0021")["text"][placed["start"]:placed["end"]], "parágrafo 2. A segunda")
        self.assertEqual(self.sync()["updated"], [])

    def test_addresses_count_as_zotero_does(self):
        text = '<p>um<!-- x -->dois 𝕏 três</p><style>p {}</style><p><b>quatro</b> cinco &amp; seis &ccedil;</p>'
        file = saved(files.epub({"c": text}), ".epub")
        page = read_epub(file)["pages"][0]
        section = epub_address.section(file, 1)
        for words, cfi in (
            ("dois 𝕏", "epubcfi(/6/2!/4/2,/3:0,/3:7)"), ("três", "epubcfi(/6/2!/4/2,/3:8,/3:12)"), ("quatro cinco", "epubcfi(/6/2!/4/4,/2/1:0,/1:6)"), ("seis ç", "epubcfi(/6/2!/4/4,/1:9,/1:15)"),
        ):
            at = page.text.index(words)
            address = section.address(page.text, at, at + len(words))
            self.assertEqual((address.cfi, section.find(page.text, address.cfi)), (cfi, (at, at + len(words))), words)

    def test_the_printed_pages_of_an_epub_are_those_zotero_finds(self):
        def pages(*chapters):
            return [p.format["breaks"] for p in read_epub(saved(files.epub({f"c{n}": c for n, c in enumerate(chapters)}), ".epub"))["pages"]]

        self.assertEqual(pages('<a id="page_7"/><p>um</p>', '<p>dois <span id="page_8"></span>três</p>'), [[[0, "7"]], [[5, "8"]]])
        self.assertEqual(pages('<a id="page_7"/><p>um</p>', "<p>dois</p>", "<p>três</p>"), [[], [], []], "in less than half of the files")
        self.assertEqual(pages('<div id="page_header">um</div>', '<div id="page_footer">um</div>'), [[], []], "not numbers")


class TestChanges(HighlightCase):
    def test_every_change_can_be_undone(self):
        work = self.work("EDIT0001")["id"]
        h = self.mark("FILE0020", "como mostrou Prado")
        r = self.call("PATCH", f"/api/highlights/{h['id']}", {"color": "#ff6666", "comment": "sim", "kind": "underline"})
        self.assertEqual([r["changed"][0][k] for k in ("color", "comment", "kind", "id")], ["#ff6666", "sim", "underline", h["id"]])
        at = self.page("FILE0020")["text"].index("Lima")
        moved = self.call("PATCH", f"/api/highlights/{h['id']}", {"passage": {"start": [1, at], "end": [1, at + 4]}})["changed"][0]
        self.assertEqual((moved["text"], moved["comment"]), ("Lima", "sim"))
        self.assertEqual(self.call("DELETE", f"/api/highlights/{h['id']}")["changed"], [])
        seen = []
        while edit := self.call("GET", f"/api/works/{work}/highlights")["undoable"]:
            back = self.call("POST", f"/api/highlight-edits/{edit['id']}/undo")["changed"]
            seen.append([(b["text"], b["color"]) for b in back])
        self.assertEqual(seen, [[("Lima", "#ff6666")], [("como mostrou Prado", "#ff6666")], [("como mostrou Prado", "#ffd400")], []])
        self.assertEqual(self.queue()["waiting"], 0, "made and undone, it is nothing to Zotero")

    def test_what_cannot_be_changed_is_explained(self):
        self.z.highlight(self.book_pdf, "NOTE0009", "Actors went to stage", embedded=1)
        self.sync()
        inside = self.shown("NOTE0009")["id"]
        self.assertIn("dentro do arquivo", self.call("PATCH", f"/api/highlights/{inside}", {"color": "#ff6666"}, status=400)["detail"])
        self.call("DELETE", f"/api/highlights/{inside}", status=400)
        self.call("PATCH", f"/api/highlights/{inside}", {"color": "red"}, status=422)
        self.call("DELETE", "/api/highlights/999999", status=400)

    def test_nothing_is_written_in_the_files_of_zotero(self):
        before = tree(FOLDER), tree(LINKED)
        self.mark("FILE0020", "como mostrou Prado")
        self.mark("FILE0021", "segunda")
        self.call("DELETE", f"/api/highlights/{self.shown('NOTE0001')['id']}")
        self.sync()
        self.assertEqual((tree(FOLDER), tree(LINKED)), before)


class TestSending(HighlightCase):
    def test_changes_wait_for_zotero_to_open_and_survive_a_synchronisation(self):
        new = self.mark("FILE0020", "como mostrou Prado")
        old = self.shown("NOTE0001")["id"]
        self.call("PATCH", f"/api/highlights/{old}", {"comment": "mudei"})
        gone = self.shown("NOTE0002")["id"]
        self.call("DELETE", f"/api/highlights/{gone}")
        self.assertEqual(self.sync()["updated"], [])
        self.assertEqual((self.shown("NOTE0001")["comment"], self.shown("NOTE0002"), self.shown(new["zotero_key"])["id"]), ("mudei", None, new["id"]))
        for _ in range(100):
            if self.queue()["state"] == "closed":
                break
            threading.Event().wait(0.02)
        self.assertEqual((self.queue()["waiting"], self.queue()["state"]), (3, "closed"))
        self.open()
        self.assertEqual((self.queue()["waiting"], self.queue()["stuck"]), (0, []))
        self.assertEqual(self.api.data("NOTE0001")["annotationComment"], "mudei")
        self.assertEqual(self.api.data("NOTE0001")["tags"], [{"tag": "cod: formação"}])
        self.assertTrue(self.api.data("NOTE0002")["deleted"])
        self.assertEqual(self.api.data(new["zotero_key"])["annotationText"], "como mostrou Prado")
        self.assertEqual(self.sync()["updated"], [], "it comes back as it was sent")

    def test_without_permission_nothing_goes(self):
        self.api.allows = False
        self.open(allow=False)
        self.assertIn("não permitiu", self.call("POST", "/api/highlight-queue/permission", status=409)["detail"])
        h = self.mark("FILE0020", "como mostrou Prado")
        with self.assertRaises(zotero_write.NotNow) as refused:
            zotero_write.send_batch()
        self.assertEqual((refused.exception.state, self.api.writes, self.api.data(h["zotero_key"])), ("permission", 0, None))

    def test_codes_of_both_sides_are_added_up(self):
        self.api.change("NOTE0001", tags=["auto", "cod: formação", "cod: tablet"], annotationColor="#5fb236")
        self.call("PATCH", f"/api/highlights/{self.shown('NOTE0001')['id']}", {"comment": "daqui"})
        self.open()
        d = self.api.data("NOTE0001")
        self.assertEqual((d["annotationComment"], d["annotationColor"], sorted(t["tag"] for t in d["tags"])), ("daqui", "#5fb236", ["auto", "cod: formação", "cod: tablet"]))
        self.assertEqual((self.shown("NOTE0001")["color"], self.queue()["stuck"]), ("#5fb236", []), "and what only Zotero changed arrives")

    def clash(self):
        self.api.change("NOTE0001", tags=["cod: formação", "cod: tablet"], annotationComment="de lá")
        self.call("PATCH", f"/api/highlights/{self.shown('NOTE0001')['id']}", {"comment": "daqui", "color": "#ff6666"})
        self.open()
        (stuck,) = self.queue()["stuck"]
        self.assertEqual((stuck["clashes"], stuck["mine"]["comment"], stuck["theirs"]["comment"]), (["comment"], "daqui", "de lá"))
        self.assertEqual(self.api.data("NOTE0001")["annotationComment"], "de lá", "nothing goes before the user chooses")

    def test_the_same_thing_changed_on_both_sides_waits_for_a_choice(self):
        for side, comment in (("mine", "daqui"), ("theirs", "de lá")):
            with self.subTest(side):
                self.clash()
                self.call("POST", "/api/highlight-queue/NOTE0001/choose", {"side": side})
                self.settle()
                d = self.api.data("NOTE0001")
                self.assertEqual((d["annotationComment"], d["annotationColor"], len(d["tags"])), (comment, "#ff6666", 2), "what did not clash stays, from both")
                self.assertEqual((self.shown("NOTE0001")["comment"], self.queue()["stuck"]), (comment, []))
                self.api.change("NOTE0001", tags=["cod: formação"], annotationComment="importante", annotationColor="#ffd400")
                self.sync()

    def test_changed_here_and_in_the_trash_there(self):
        self.call("PATCH", f"/api/highlights/{self.shown('NOTE0001')['id']}", {"comment": "daqui"})
        self.api.change("NOTE0001", deleted=True)
        self.open()
        (stuck,) = self.queue()["stuck"]
        self.assertEqual((stuck["theirs"], stuck["mine"]["comment"]), (None, "daqui"))
        self.call("POST", "/api/highlight-queue/NOTE0001/choose", {"side": "mine"})
        self.settle()
        self.assertEqual((self.api.data("NOTE0001").get("deleted"), self.api.data("NOTE0001")["annotationComment"]), (None, "daqui"))

    def test_deleted_here_and_changed_there(self):
        self.call("DELETE", f"/api/highlights/{self.shown('NOTE0001')['id']}")
        self.api.change("NOTE0001", tags=["cod: formação", "cod: tablet"])
        self.open()
        self.assertEqual(self.queue()["stuck"][0]["mine"], None)
        self.call("POST", "/api/highlight-queue/NOTE0001/choose", {"side": "theirs"})
        self.settle()
        self.assertEqual((json.loads(self.shown("NOTE0001")["tags_json"]), self.api.data("NOTE0001").get("deleted")), (["cod: formação", "cod: tablet"], None))

    def test_a_change_at_the_very_moment_of_sending(self):
        self.open()
        self.api.before_write = lambda: self.api.change("NOTE0001", tags=["cod: formação", "cod: agora"])
        self.call("PATCH", f"/api/highlights/{self.shown('NOTE0001')['id']}", {"comment": "daqui"})
        self.settle()
        d = self.api.data("NOTE0001")
        self.assertEqual((d["annotationComment"], len(d["tags"]), self.api.writes), ("daqui", 2, 2))

    def test_the_user_goes_on_changing_while_it_is_sent(self):
        self.open()
        h = self.shown("NOTE0001")["id"]
        self.api.before_write = lambda: self.call("PATCH", f"/api/highlights/{h}", {"color": "#a28ae5"})
        self.call("PATCH", f"/api/highlights/{h}", {"comment": "daqui"})
        self.settle()
        d = self.api.data("NOTE0001")
        self.assertEqual((d["annotationComment"], d["annotationColor"], self.shown("NOTE0001")["color"]), ("daqui", "#a28ae5", "#a28ae5"))

    def test_an_answer_that_was_lost_does_not_make_two(self):
        h = self.mark("FILE0020", "como mostrou Prado")
        with db.db_session() as conn:
            row = conn.execute("SELECT * FROM highlight_queue").fetchone()
            columns = tuple(row)
        self.open()
        with db.db_session() as conn:  # as if the program had closed before hearing that it was saved
            conn.execute("INSERT INTO highlight_queue VALUES (?, ?, ?, ?, ?, ?)", columns)
        self.settle()
        self.assertEqual((self.queue()["waiting"], self.queue()["stuck"], self.api.writes), (0, [], 1))
        self.assertEqual(self.z.conn.execute("SELECT COUNT(*) FROM items WHERE key = ?", (h["zotero_key"],)).fetchone()[0], 1)

    def test_a_deletion_already_sent_is_undone(self):
        self.open()
        r = self.call("DELETE", f"/api/highlights/{self.shown('NOTE0001')['id']}")
        self.settle()
        self.assertTrue(self.api.data("NOTE0001")["deleted"])
        self.call("POST", f"/api/highlight-edits/{r['undoable']['id']}/undo")
        self.settle()
        self.assertEqual((self.api.data("NOTE0001").get("deleted"), self.shown("NOTE0001")["comment"]), (None, "importante"))
        self.assertEqual(self.sync()["updated"], [])

    def test_what_zotero_refuses_is_told_and_can_be_dropped(self):
        self.open()
        self.call("PATCH", f"/api/highlights/{self.shown('NOTE0001')['id']}", {"color": "#000000"})
        self.settle()
        self.assertEqual([s["problem"] for s in self.queue()["stuck"]], ["cor inválida"])
        self.assertEqual(self.call("DELETE", "/api/highlight-queue/NOTE0001")["stuck"], [])
        self.assertEqual(self.shown("NOTE0001")["color"], "#ffd400")


class TestReading(HighlightCase):
    def test_searching_the_book(self):
        doc = self.doc("FILE0020")
        r = self.call("GET", f"/api/documents/{doc}/search?q=TRABALHO em cena, como")
        self.assertEqual((r["total"], r["hits"][0]["match"], r["hits"][0]["page_num"]), (7, "trabalho em cena, como", 1))
        page = self.page("FILE0020")["text"]
        (_, a), (_, b) = r["hits"][0]["start"], r["hits"][0]["end"]
        self.assertEqual(page[a:b], "trabalho em cena,\ncomo")
        self.assertEqual(self.call("GET", f"/api/documents/{doc}/search?q=numero 3")["total"], 1, "accents are optional")
        self.assertEqual(self.call("GET", f"/api/documents/{doc}/search?q=")["total"], 0)

    def test_a_passage_is_copied_with_its_reference(self):
        text = self.page("FILE0021")["text"]
        at = text.index("Primeira frase do parágrafo 3")
        r = self.call("POST", f"/api/documents/{self.doc('FILE0021')}/quote", {"start": [1, at], "end": [1, at + 29]})
        self.assertEqual(r["with_reference"], "“Primeira frase do parágrafo 3” (Monte, 2001, p. 23)")


if __name__ == "__main__":
    unittest.main()
