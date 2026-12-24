"""Taking books to the tablet, with a program that answers as `pack/send.py` of the reader. The real one has its own tests, in its folder."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from app import db
from app.services import tablet
from tests import corpus
from tests.test_reader import ReaderCase

FAKE = """
import json, os, sys
from pathlib import Path
_, program, action, *works = sys.argv
assert program == "--program" and Path(os.environ["COTEJO_DIR"], "backend").is_dir()
said = json.loads(Path(__file__).with_name("said.json").read_text(encoding="utf-8"))
if action == "send":
    print("a warning", file=sys.stderr)
    for n, w in enumerate(works):
        print(json.dumps({"work": int(w), "title": "O palco é longe", "done": n, "total": len(works), "part": 0.5}), flush=True)
print(json.dumps(said))
"""


class TestTablet(ReaderCase):
    def setUp(self):
        super().setUp()
        folder = Path(tempfile.mkdtemp(dir=db.DATA_DIR))
        (folder / "pack").mkdir()
        (folder / "pack" / "send.py").write_text(FAKE, encoding="utf-8")
        self.said = folder / "pack" / "said.json"
        for name, value in (("TOOL", folder / "pack" / "send.py"), ("KNOWN", folder / "tablet.json"), ("_progress", dict(tablet._nothing))):
            change = mock.patch.object(tablet, name, value)
            change.start()
            self.addCleanup(change.stop)
        with db.db_session() as conn:
            self.size = db.resolve_upload(conn.execute("SELECT path FROM documents WHERE id = ?", (self.doc,)).fetchone()[0]).stat().st_size

    def book(self, made, attachment=""):
        return {"id": "x", "title": "Os maestros do palco", "attachment": attachment, "size": self.size, "made": made, "bytes": 100}

    def answers(self, koofr=(), there=None, **more):
        told = None if there is None else {"format": 1, "at": "2026-03-01T12:00:00Z", "books": list(there)}
        self.said.write_text(json.dumps({"koofr": list(koofr), "tablet": told, "sent": [], "failed": [], **more}), encoding="utf-8")

    def state(self):
        return next(w["state"] for w in self.call("POST", "/api/tablet/look")["works"] if w["id"] == self.id)

    def test_how_each_work_is(self):
        first = self.call("GET", "/api/tablet")  # it asks nobody
        self.assertEqual((first["tool"], first["looked_at"], first["told_at"], [w["state"] for w in first["works"]]), (True, "", "", [""]))
        old, new = "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z"
        for koofr, there, state in (
            ([], None, ""), ([old], None, "waiting"), ([old], [], "waiting"), ([old], [old], "here"), ([new], [old], "behind"),
            ([old], [new], "here"), ([], [old], "here"), ([new], [""], "behind"),  # taken by a cable; without the package
        ):
            self.answers(map(self.book, koofr), None if there is None else map(self.book, there))
            self.assertEqual(self.state(), state, (koofr, there))
        self.answers([self.book(old, "ANOTHER1")])  # of the same size, but another file of Zotero
        self.assertEqual(self.state(), "")
        with db.db_session() as conn:
            conn.execute("UPDATE documents SET zotero_key = 'ANOTHER1' WHERE id = ?", (self.doc,))
        self.assertEqual(self.state(), "waiting")
        self.assertEqual(self.call("GET", "/api/tablet")["used"], 100)

    def test_an_epub_may_go_too(self):
        self.become_epub()
        with db.db_session() as conn:
            conn.execute("UPDATE documents SET zotero_key = 'EPUB0001' WHERE id = ?", (self.doc,))
        self.answers([self.book("2026-01-01T00:00:00Z", "EPUB0001")])
        self.assertEqual(self.state(), "waiting")

    def done(self):
        for _ in range(200):
            if not (now := self.call("GET", "/api/tablet/progress"))["running"]:
                return now
            time.sleep(0.05)
        self.fail("it did not end")

    def test_works_go_in_the_background(self):
        self.answers([self.book("2026-01-01T00:00:00Z")], sent=[self.id], failed=[{"work": corpus.PALCO, "title": "Maestros", "done": 1, "total": 2, "what": "Não deu."}])
        self.assertTrue(self.call("POST", "/api/tablet", {"action": "send", "works": [self.id, corpus.PALCO]})["running"])
        end = self.done()
        self.assertEqual((end["sent"], end["failed"], end["error"]), ([self.id], [{"work": corpus.PALCO, "title": "Maestros", "what": "Não deu."}], ""))
        self.assertEqual([w["state"] for w in self.call("GET", "/api/tablet")["works"]], ["waiting"])
        self.call("POST", "/api/tablet", {"action": "send", "works": []}, status=400)
        self.call("POST", "/api/tablet", {"action": "other", "works": [1]}, status=422)

    def test_what_went_wrong_is_said_and_what_was_known_stays(self):
        self.answers([self.book("2026-01-01T00:00:00Z")])
        self.assertEqual(self.state(), "waiting")
        for said, message in (({"unknown": True}, "Falta a senha"), ({"error": "O Koofr caiu."}, "O Koofr caiu."), ({"work": 1}, "parou no meio")):
            self.said.write_text(json.dumps(said), encoding="utf-8")
            with self.assertLogs("app.services.tablet") if "work" in said else mock.MagicMock():
                self.assertIn(message, self.call("POST", "/api/tablet/look", status=400)["detail"])
        self.said.write_text('{"error": "O Koofr caiu."}', encoding="utf-8")
        self.call("POST", "/api/tablet", {"action": "update"})
        self.assertEqual(self.done()["error"], "O Koofr caiu.")
        self.assertEqual([w["state"] for w in self.call("GET", "/api/tablet")["works"]], ["waiting"])
        tablet.TOOL.unlink()
        self.assertIn("cotejo-android", self.call("POST", "/api/tablet/look", status=400)["detail"])
        self.assertFalse(self.call("GET", "/api/tablet")["tool"])


if __name__ == "__main__":
    unittest.main()
