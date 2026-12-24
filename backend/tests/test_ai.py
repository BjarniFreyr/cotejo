"""The second reading of the notes: what is believed of the model's answer, the comparison, and the suggestions."""

import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from app import db
from app.services import ai_reader, ai_review
from app.services.ai_reader import Source
from tests import files
from tests.test_api import client
from tests.test_citations import footnoted
from tests.test_reader import ReaderCase


def source(author, title, year=0, form="full", kind="publication", begins=""):
    return {"begins": begins or f"{author}, {title}", "kind": kind, "form": form, "author": author, "title": title, "year": year}


class TestReader(unittest.TestCase):
    def test_what_is_not_in_the_note_is_not_believed(self):
        note = "Thompson, Making, 210; Tire Powlratan brdia11s ofVirginia: Their Traditional Cu1ture, 1989."
        said = json.dumps({"sources": [
            source("Edward P. Thompson", "The Making of the English Working Class", 1963, "short"),
            source("Helen Rountree", "The Powhatan Indians of Virginia: Their Traditional Culture", 1989),
            source("Carlo Ginzburg", "Il formaggio e i vermi", 1976),
            source("Thompson", "Making", 210, "short"),
        ]})
        found = ai_reader.understood(said, note)
        self.assertEqual([(s.author, s.title, s.year) for s in found], [
            ("Edward P. Thompson", "", 0),  # the title and the year come from memory
            ("", "The Powhatan Indians of Virginia: Their Traditional Culture", 1989),
            ("Thompson", "Making", 0),  # 210 is a page
        ])
        self.assertEqual(ai_reader.understood("isto não é JSON", note), [])

    def test_damaged_text(self):
        self.assertTrue(ai_reader.is_damaged("Helen ROUNTREE, Tire Powlratan brdia11s ofVirginia: Their Traditional Cu1ture, 1989"))
        self.assertFalse(ai_reader.is_damaged("Snelgrave, Account of the Slave Trade, 241; deposition of Robert Dunn, CO 152/13 (1720), f. 26; ver McDonald, p. 12-14."))


class TestCompare(unittest.TestCase):
    @staticmethod
    def event(n, author, title, raw, **more):
        return {"id": n, "cited_author_name": author, "cited_title": title, "cited_year": 0, "cited_kind": "work", "cited_work_id": None, "cited_zotero_key": "", "review": "",
                "confidence": "low", "origins_json": json.dumps([{"page": 1, "pos": 0, "note": "1", "raw": raw}]), **more}

    def said(self, note, events, sources):
        return [(o.kind, o.event_id, o.source and o.source.author) for o in ai_review.compare(note, events, [Source(**{**s, "kind": "work"}) for s in sources])]

    def test_the_four_opinions(self):
        note = "benjamin, Walter O narrador: a obra de Nikolai Leskow. In: Textos escolhidos, p. 60; Ana Prado, Maestros do palco, 12; Bento Lima, Teatros, 1990."
        events = [self.event(1, "Nikolai Leskow", "In: Textos escolhidos", "benjamin, Walter O narrador: a obra de Nikolai Leskow. In: Textos escolhidos, p. 60"), self.event(2, "Ana Prado", "Maestros do palco", "Ana Prado, Maestros do palco, 12")]
        sources = [source("Walter Benjamin", "O narrador: a obra de Nikolai Leskow", begins="benjamin, Walter O narrador"), source("Ana Prado", "Maestros do palco"), source("Bento Lima", "Teatros", 1990)]
        self.assertEqual(sorted(self.said(note, events, sources), key=str), sorted([("fix", 1, "Walter Benjamin"), ("agrees", 2, "Ana Prado"), ("add", None, "Bento Lima")], key=str))
        self.assertEqual(self.said("Edusp, 1976.", [self.event(1, "Edusp", "Edusp (1976)", "Edusp, 1976")], []), [("reject", 1, None)])

    def test_ibidem_is_left_alone(self):
        self.assertEqual(self.said("Ibidem, p. 4.", [self.event(1, "Ana Prado", "Maestros do palco", "Ibidem, p. 4")], []), [])
        note = "Citado por A. Prado, ibidem, p. 4."
        self.assertEqual(self.said(note, [self.event(1, "Bento Lima", "Ibidem", note)], [source("A. Prado", "", form="ibid", begins="Citado por A. Prado")]), [])

    def test_what_the_model_reads_better(self):
        note = "Smith, History, 12. In the 1950s, few agreed; Mr. Palco: The Life of Ana Prado, 1995; Stage v. Port, HCA 24/139 (1738); Bento Lima, A Redempção do som, 1887."
        events = [
            self.event(1, "Smith", "History", "Smith, History, 12. In the 1950s", cited_year=1950), self.event(2, "Mr", "Palco: The Life of Ana Prado", "Palco: The Life of Ana Prado, 1995", cited_year=1995),
            self.event(3, "Stage", "Stage (1738)", "Stage v. Port, HCA 24/139 (1738)", cited_year=1738), self.event(4, "Bento Lima", "A Redemp", "Bento Lima, A Redempção do som, 1887"),
        ]
        sources = [Source("Smith, History", "work", "short", "Smith", "History", 0), Source("Mr. Palco", "work", "full", "", "Mr. Palco: The Life of Ana Prado", 1995),
                   Source("Stage v. Port", "court case", "full", "", "Stage v. Port", 1738), Source("Bento Lima, A Redempção", "work", "full", "Bento Lima", "A Redempção do som", 1887)]
        found = {o.event_id: o.kind for o in ai_review.compare(note, events, sources)}
        self.assertEqual(found, {2: "agrees", 3: "fix", 4: "fix"}, "the year of the first is from the next sentence, so it still has to be checked")


class FakeModel(BaseHTTPRequestHandler):
    """An Ollama that agrees with every note, except where a test says otherwise."""

    asked: list = []
    says: dict = {}  # what it answers when the note has these words
    missing = False

    def answer(self, body, status=200):
        self.send_response(status)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def do_GET(self):
        self.answer({"models": [{"name": "teste"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            return self.answer({"capabilities": ["completion", "vision"]})
        if FakeModel.missing:
            return self.answer({"error": "model not found"}, 404)
        note = body["messages"][-1]["content"]
        FakeModel.asked.append(body)
        for words, sources in FakeModel.says.items():
            if words in note:
                return self.answer({"message": {"content": json.dumps({"sources": sources})}})
        author, _, rest = note.partition(", ")
        said = source(author, "", form="short") if "op. cit." in note else source(author, rest.partition(" (")[0])
        self.answer({"message": {"content": json.dumps({"sources": [said]})}})

    def log_message(self, *_):
        pass


class TestReview(ReaderCase):
    """From the setting to the corrections, through the API."""

    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeModel)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeModel.asked, FakeModel.says, FakeModel.missing = [], {}, False
        super().setUp()
        with db.db_session() as conn:
            conn.execute("DELETE FROM ai_answers")  # they do not go with the work
        self.addCleanup(lambda: client().post("/api/settings", json={"llm_provider": "none", "ai_review": ""}))
        self.read_again(files.footnoted_pdf(footnoted()))

    def turn_on(self):
        self.call("POST", "/api/settings", {"llm_provider": "ollama", "llm_model": "teste", "ollama_base_url": f"http://127.0.0.1:{self.server.server_port}", "ai_review": "1"})
        return self.wait()

    def wait(self):
        for _ in range(400):
            state = self.call("GET", "/api/ai")
            if not state["running"]:
                return state
            time.sleep(0.02)
        self.fail("the queue did not end")

    def suggestions(self):
        return {s["kind"]: s for s in self.work()["ai"]["suggestions"]}

    def note(self, number):
        return next(c for c in self.work()["citations"] if c["note_text"].startswith(f"[{number}]"))

    def test_nothing_is_asked_while_it_is_off(self):
        self.call("POST", "/api/ai/start", {})
        self.assertEqual((self.call("GET", "/api/ai")["on"], FakeModel.asked), (False, []))

    def test_agreeing_and_differing(self):
        FakeModel.says = {"Livro 1 do som": [source("Bento Lima", "Livro 1 do som", 1981), source("Carlo Ginzburg", "Il formaggio e i vermi", 1976)], "Livro 3 do som": []}
        before = self.work()["citations"]
        state = self.turn_on()
        self.assertEqual((state["waiting"], state["problem"]), (0, ""))
        ai = self.work()["ai"]
        self.assertEqual((ai["read"], ai["total"]), (24, 24))
        self.assertFalse(any("Ibidem" in b["messages"][-1]["content"] for b in FakeModel.asked), "there is nothing to ask of an ibidem")
        self.assertIn(self.note(1)["id"], ai["agrees"])
        self.assertEqual(ai["suggestions"], [], "the model sees nothing in a note where the program is sure, and an invented author is not believed")
        self.assertEqual(self.work()["citations"], before, "no citation changes by itself")

    def test_a_fix_is_accepted_undone_and_remembered(self):
        FakeModel.says = {"Livro 3 do som": [source("Livro do Rio", "Editora 1983", begins=self.note(5)["cited_author_name"])]}
        self.turn_on()
        s = self.suggestions()["fix"]
        done = self.call("POST", f"/api/opinions/{s['id']}/accept", {})
        self.assertEqual((done["changed"][0]["cited_author_name"], done["changed"][0]["review"]), ("Livro do Rio", "corrected"))
        self.assertNotIn("fix", {x["kind"] for x in done["ai"]["suggestions"]})
        undone = self.call("POST", f"/api/corrections/{done['edit_id']}/undo")
        self.assertEqual([x["kind"] for x in undone["ai"]["suggestions"]], ["fix"], "it is offered again")
        self.call("POST", f"/api/citations/{s['event_id']}/confirm")
        self.assertEqual(self.suggestions(), {}, "the user prefers what the program read")
        asked = len(FakeModel.asked)
        self.read_again()
        self.assertEqual((self.wait()["waiting"], len(FakeModel.asked), self.suggestions()), (0, asked, {}), "the same text is not asked twice")

    def test_the_same_mistake_is_accepted_at_once(self):
        pages = footnoted()
        for p in range(4):
            pages[p][1][1] = f"{2 * p + 2} Porto Editora, 1976."
        self.read_again(files.footnoted_pdf(pages))
        FakeModel.says = {"Porto Editora": []}
        wrong = [c["id"] for c in self.work()["citations"] if "Porto Editora" in c["note_text"]]
        with db.db_session() as conn:
            conn.execute(f"UPDATE citation_events SET confidence = 'low' WHERE id IN ({','.join(map(str, wrong))})")
        self.turn_on()
        found = [s for s in self.work()["ai"]["suggestions"] if s["kind"] == "reject"]
        self.assertGreater(len(wrong), 2)
        self.assertEqual(sorted(s["event_id"] for s in found), sorted(wrong))
        done = self.call("POST", f"/api/opinions/{found[0]['id']}/accept", {"everywhere": True})
        self.assertEqual((done["removed"], done["ai"]["suggestions"]), (sorted(wrong), []))
        self.assertEqual(len(self.call("POST", f"/api/corrections/{done['edit_id']}/undo")["ai"]["suggestions"]), len(wrong), "undone at once too")

    def test_an_addition_is_created_or_dismissed(self):
        FakeModel.says = {f"Livro {n} do som": [source(files.AUTHORS[n], f"Livro {n} do som"), source("Rio", "Editora", 1980 + n)] for n in (1, 3)}
        self.turn_on()
        one, other = [s for s in self.work()["ai"]["suggestions"] if s["kind"] == "add"]
        done = self.call("POST", f"/api/opinions/{one['id']}/accept", {})
        new = done["changed"][0]
        self.assertEqual((new["cited_title"], new["cited_year"], new["review"]), ("Editora", 1981, "created"))
        self.assertTrue(self.shown(new).endswith("e nisto."), "it has the passage of its note")
        self.assertEqual([s["id"] for s in done["ai"]["suggestions"]], [other["id"]])
        self.assertEqual(self.call("POST", f"/api/opinions/{other['id']}/dismiss")["suggestions"], [])
        self.read_again()
        self.wait()
        self.assertEqual((self.suggestions(), [c["cited_title"] for c in self.work()["citations"]].count("Editora")), ({}, 1), "both outlive a new reading")
        self.call("POST", f"/api/citations/{self.note(3)['id']}/reject")
        self.assertEqual(self.suggestions(), {}, "what the user rejects is not offered as missing")

    def test_a_damaged_note_is_read_in_the_picture(self):
        pages = footnoted()
        pages[0][1][0] = "1 Bento Li1na, Livr0s d0 som anti9o (Rio: Editora, 1981), 10."
        self.read_again(files.footnoted_pdf(pages))
        self.turn_on()
        seen = [b["messages"][-1] for b in FakeModel.asked if b["messages"][-1].get("images")]
        self.assertEqual(len(seen), 1)
        self.assertIn("Li1na", seen[0]["content"])

    def test_it_says_why_it_stopped_and_goes_on(self):
        FakeModel.missing = True
        state = self.turn_on()
        self.assertEqual((state["waiting"], state["problem"]), (24, "O Ollama não tem o modelo teste."))
        FakeModel.missing = False
        self.call("POST", "/api/ai/start", {"work_id": self.id})
        state = self.wait()
        self.assertEqual((state["waiting"], state["problem"]), (0, ""))


if __name__ == "__main__":
    unittest.main()
