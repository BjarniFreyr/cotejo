"""Checking what is in the highlights, closing a work, and correcting a cited work wherever it is."""

import json

from app import db
from app.services import codes
from tests import files
from tests.test_highlights import HighlightCase


class CheckingCase(HighlightCase):
    def setUp(self):
        super().setUp()
        self.id = self.work("EDIT0001")["id"]
        self.read()

    def read(self, work=None, file="FILE0020"):
        self.call("POST", f"/api/works/{work or self.id}/reextract?document_id={self.doc(file)}")

    def checking(self, work=None):
        return self.call("GET", f"/api/works/{work or self.id}/checking")

    def closing(self):
        return self.checking()["closing"]

    def citations(self, work=None):
        return self.call("GET", f"/api/works/{work or self.id}")["citations"]

    def held(self, mark, work=None):
        """Who is cited in a highlight."""
        ids = self.checking(work)["marks"].get(str(mark["id"]), {"citations": []})["citations"]
        return [c["cited_author_name"] for c in self.citations(work) if c["id"] in ids]

    def confirm(self, name):
        for c in self.citations():
            if c["cited_author_name"] == name:
                self.call("POST", f"/api/citations/{c['id']}/confirm")

    def lose(self, name):
        """As if the program had not recognised a citation."""
        with db.db_session() as conn:
            conn.execute("DELETE FROM citation_events WHERE citing_work_id = ? AND cited_author_name = ?", (self.id, name))


class TestWithin(CheckingCase):
    def test_the_citations_in_a_highlight(self):
        part = self.mark("FILE0020", "número 1 trata")  # of the passage of the first note
        end = self.mark("FILE0020", "cena,\ncomo mostrou Lima", codes=["x"])
        elsewhere = self.mark("FILE0020", "Livro 3 do som", num=5)
        self.assertEqual((self.held(part), self.held(end), self.held(elsewhere)), (files.AUTHORS[:1], files.AUTHORS[1:2], []))
        closing = self.closing()
        self.assertEqual((closing["uncoded"], len(closing["pending"]), closing["marks"]), ([part["id"], elsewhere["id"]], 1, 3), "only what is coded has to be checked")

    def test_a_highlight_in_an_epub_and_one_made_in_another_file_of_the_work(self):
        thesis = self.work("THES0001")["id"]
        self.read(thesis, "FILE0021")
        h = self.mark("FILE0021", "parágrafo 2. A segunda")
        self.assertEqual(self.held(h, thesis), files.AUTHORS[1:2])
        # The same words in a file that is not the one the citations come from.
        with db.db_session() as conn:
            other = db.insert_row(conn, "documents", {"work_id": thesis, "source": "zotero", "path": "x.pdf", "format": "pdf"})
            conn.execute("UPDATE highlights SET document_id = ?, position_json = '{}' WHERE id = ?", (other, h["id"]))
        self.assertEqual(self.held(h, thesis), files.AUTHORS[1:2])

    def test_a_note_where_nothing_was_recognised(self):
        self.lose(files.AUTHORS[4])
        self.mark("FILE0020", "número 5 trata do trabalho em cena,\ncomo mostrou Rocha", num=2)
        note = self.checking()["notes"]
        self.assertEqual([(n["number"], n["is_comment"]) for n in note], [("5", False)])
        made = self.call("POST", f"/api/notes/{note[0]['id']}/citations", {"cited_author_name": "Elisa Rocha", "cited_title": "Livro 5 do som", "stance": "criticizes"})
        c = made["changed"][0]
        self.assertEqual((c["review"], c["stance"], c["explanation"]), ("created", "criticizes", "Nota 5 · criada por você"))
        self.assertIn("como mostrou Rocha", c["quote_passage"])
        self.assertEqual(self.checking()["notes"], [])
        self.read()
        self.assertEqual([x["id"] for x in self.citations() if x["cited_author_name"] == "Elisa Rocha"], [c["id"]], "the program finds it now, and it does not come twice")
        self.call("POST", "/api/notes/999999/citations", {"cited_author_name": "X", "cited_title": "Y"}, status=400)

    def test_what_is_only_a_comment_stays_so(self):
        self.mark("FILE0020", "número 5 trata do trabalho em cena,\ncomo mostrou Rocha", num=2)
        rocha = next(c for c in self.citations() if c["cited_author_name"] == files.AUTHORS[4])
        self.call("POST", f"/api/citations/{rocha['id']}/reject")
        self.assertEqual([n["is_comment"] for n in self.checking()["notes"]], [True], "the user has seen it")
        self.lose(files.AUTHORS[3])
        self.mark("FILE0020", "número 4 trata do trabalho em cena,\ncomo mostrou", num=2)
        self.assertEqual(len(self.checking()["notes"]), 1, "the number is not in the highlight")
        self.mark("FILE0020", "em cena,\ncomo mostrou " + files.AUTHORS[3].split()[-1], num=2)
        first = self.checking()["notes"][0]
        self.assertEqual((first["number"], first["is_comment"]), ("4", False))
        said = self.call("PUT", f"/api/works/{self.id}/notes/{first['id']}/comment", {"is_comment": True})
        self.assertEqual([n["is_comment"] for n in said["notes"]], [True, True])
        with db.db_session() as conn:  # a new reading makes the notes again
            conn.execute("UPDATE notes SET id = id + 100000 WHERE id = ?", (first["id"],))
        again = self.checking()["notes"][0]
        self.assertTrue(again["is_comment"])
        self.assertFalse(self.call("PUT", f"/api/works/{self.id}/notes/{again['id']}/comment", {"is_comment": False})["notes"][0]["is_comment"])


class TestClosing(CheckingCase):
    def close(self, closed=True, status=200):
        return self.call("PUT", f"/api/works/{self.id}/closed", {"closed": closed}, status=status)

    def closed(self):
        """Why the work is open again; None when it was never closed."""
        listed = self.call("GET", "/api/closed").get(str(self.id))
        now = self.closing()
        self.assertEqual((now["closed_at"], now["reopened"]), (listed["closed_at"], listed["reopened"]) if listed else ("", ""))
        return listed and listed["reopened"]

    def ready(self):
        self.open()
        h = self.mark("FILE0020", "como mostrou Prado", codes=["som/trabalho"])
        self.confirm("Ana Prado")
        self.settle()
        return h

    def test_what_is_missing(self):
        self.assertIn("não tem destaques", self.close(status=400)["detail"])
        h = self.mark("FILE0020", "como mostrou Prado")
        self.assertEqual({k: v for k, v in self.closing().items() if k != "marks"}, {"uncoded": [h["id"]], "pending": [], "unsent": 1, "reading": False, "closed_at": "", "reopened": ""})
        self.close(status=400)
        self.call("POST", "/api/highlight-codes", {"ids": [h["id"]], "add": ["som"]})
        self.assertEqual((self.closing()["uncoded"], len(self.closing()["pending"])), ([], 1))
        self.confirm("Ana Prado")
        self.assertEqual((self.closing()["pending"], self.closing()["unsent"]), ([], 1))
        self.close(status=400)
        self.open()
        self.assertIsNone(self.closed())
        done = self.close()["closing"]
        self.assertTrue(done["closed_at"] and not done["reopened"])
        self.assertEqual(sum(c["review"] == "" for c in self.citations()), len(files.AUTHORS) - 1, "without looking at the others")
        self.close(False)
        self.assertIsNone(self.closed())

    def test_it_reopens_when_something_changes_and_closes_again_when_it_is_undone(self):
        h = self.ready()
        self.close()
        self.assertEqual(self.closed(), "")
        def change(expected, undo, *call):
            r = self.call(*call)
            self.settle()
            self.assertEqual(self.closed(), expected)
            self.call("POST", undo.format(r["undoable"]["id"]))
            self.settle()
            self.assertEqual(self.closed(), "", expected)

        mark, citation = "/api/highlight-edits/{}/undo", "/api/corrections/{}/undo"
        change("1 destaque mudou", mark, "PATCH", f"/api/highlights/{h['id']}", {"comment": "ver"})
        change("1 destaque mudou", mark, "POST", "/api/highlight-codes", {"ids": [h["id"]], "add": ["outro"]})
        change("1 destaque excluído", mark, "DELETE", f"/api/highlights/{h['id']}")
        ana = next(c for c in self.citations() if c["cited_author_name"] == "Ana Prado")
        change("1 citação mudou", citation, "PATCH", f"/api/citations/{ana['id']}", {"cited_title": "Outro livro"})
        change("1 citação a menos em trecho codificado", citation, "POST", f"/api/citations/{ana['id']}/reject")
        far = next(c for c in self.citations() if c["cited_author_name"] == files.AUTHORS[8])
        change("", citation, "PATCH", f"/api/citations/{far['id']}", {"cited_title": "Outro livro"})
        new = self.mark("FILE0020", "Livro 3 do som", num=5)
        self.settle()
        self.assertEqual((self.closed(), self.closing()["uncoded"]), ("1 destaque novo", [new["id"]]))
        self.close(status=400)

    def test_a_new_reading_keeps_it_closed_unless_it_finds_something(self):
        self.ready()
        ana = next(c for c in self.citations() if c["cited_author_name"] == "Ana Prado")
        self.call("PATCH", f"/api/citations/{ana['id']}", {"cited_title": "Como eu corrigi"})
        self.close()
        self.read()
        self.assertEqual(self.closed(), "")
        self.assertEqual([c["cited_title"] for c in self.citations() if c["cited_author_name"] == "Ana Prado"], ["Como eu corrigi"])
        with db.db_session() as conn:  # a better program finds another citation in the same sentence
            row = {**dict(conn.execute("SELECT * FROM citation_events WHERE id = ?", (ana["id"],)).fetchone()), "review": "", "cited_author_name": "Outra"}
            del row["id"]
            db.insert_row(conn, "citation_events", row)
        self.assertEqual(self.closed(), "1 citação nova em trecho codificado")
        self.assertEqual(len(self.closing()["pending"]), 1)

    def test_renaming_a_code_everywhere_does_not_reopen(self):
        h = self.ready()
        self.close()
        codes.rename("som/trabalho", "som/ofício")
        self.assertEqual(self.closed(), "1 mudança por enviar ao Zotero")
        self.settle()
        self.assertEqual((json.loads(self.shown(h["zotero_key"])["tags_json"]), self.closed()), (["cod: som/ofício"], ""))
        with db.db_session() as conn:
            edit = codes.undoable(conn)["id"]
        codes.undo(edit)
        self.settle()
        self.assertEqual(self.closed(), "")
        codes.delete(["som/trabalho"])
        self.settle()
        self.assertEqual((self.closed(), self.closing()["uncoded"]), ("1 destaque mudou", [h["id"]]), "but without any code there is something to do")


class TestCitedWorks(CheckingCase):
    def setUp(self):
        super().setUp()
        self.other = self.work("THES0001")["id"]
        self.read(self.other, "FILE0021")  # its notes cite the first six works that the other cites
        self.first = self.of("Ana Prado")

    def of(self, name):
        return [c for w in (self.id, self.other) for c in self.citations(w) if c["cited_author_name"] == name]

    def one(self, event):
        return self.call("GET", f"/api/cited/{event}")

    def test_the_list(self):
        found = self.call("GET", "/api/cited?q=prado som")
        self.assertEqual([(s["author"], s["works"], len(s["ids"]), s["checked"], s["spellings"]) for s in found["sources"]], [("Ana Prado", 2, 2, 0, 1)])
        self.assertEqual(self.call("GET", "/api/cited?q=ninguém")["total"], 0)
        self.call("GET", "/api/cited/999999", status=404)

    def test_a_correction_goes_to_every_work_and_is_undone_at_once(self):
        ids = [c["id"] for c in self.first]
        made = self.call("POST", "/api/cited", {"ids": ids, "cited_author_name": "Ana Prado", "cited_title": "O livro certo", "cited_year": 1990})
        self.assertEqual((made["citations"], made["works"]), (2, 2))
        self.assertEqual({(c["cited_title"], c["review"]) for c in self.of("Ana Prado")}, {("O livro certo", "corrected")})
        self.assertEqual((self.one(ids[0])["checked"], self.one(ids[0])["title"]), (2, "O livro certo"))
        self.read()
        self.read(self.other, "FILE0021")
        self.assertEqual([(c["id"], c["cited_title"]) for c in self.of("Ana Prado")], [(i, "O livro certo") for i in ids], "and it outlives a new reading")
        self.assertIn("Nada a corrigir", self.call("POST", "/api/cited", {"ids": ids, "cited_author_name": "Ana Prado", "cited_title": "O livro certo", "cited_year": 1990}, status=400)["detail"])
        undoable = self.call("GET", f"/api/works/{self.other}")["undoable"]
        self.assertEqual((undoable["action"], undoable["works"]), ("update", 2))
        self.call("POST", f"/api/corrections/{undoable['id']}/undo")  # from any of the works
        self.assertEqual({(c["cited_title"], c["review"]) for c in self.of("Ana Prado")}, {(self.first[0]["cited_title"], "")})
        self.call("POST", f"/api/corrections/{made['edit_id']}/undo", status=400)

    def test_it_is_not_undone_by_halves(self):
        ids = [c["id"] for c in self.first]
        made = self.call("POST", "/api/cited", {"ids": ids, "cited_author_name": "Ana Prado", "cited_title": "O livro certo"})
        later = self.call("PATCH", f"/api/citations/{ids[1]}", {"stance": "criticizes"})
        self.assertIn("corrigida de novo", self.call("POST", f"/api/corrections/{made['edit_id']}/undo", status=400)["detail"])
        self.assertEqual({c["cited_title"] for c in self.of("Ana Prado")}, {"O livro certo"})
        self.call("POST", f"/api/corrections/{later['edit_id']}/undo")
        self.call("POST", f"/api/corrections/{made['edit_id']}/undo")
        self.assertEqual({c["cited_title"] for c in self.of("Ana Prado")}, {self.first[0]["cited_title"]})

    def test_two_that_are_one_are_joined(self):
        wrong = self.first[1]["id"]
        self.call("PATCH", f"/api/citations/{wrong}", {"cited_author_name": "A. Prado", "cited_title": "Livro do som", "cited_year": self.first[0]["cited_year"]})
        one = self.one(self.first[0]["id"])
        self.assertEqual((one["works"], [(n["author"], n["title"]) for n in one["near"]]), (1, [("A. Prado", "Livro do som")]))
        self.call("POST", "/api/cited", {"ids": one["near"][0]["ids"], **{f"cited_{k}": one[k] for k in ("title", "year")}, "cited_author_name": one["author"]})
        one = self.one(wrong)
        self.assertEqual((one["works"], len(one["ids"]), one["checked"], one["near"]), (2, 2, 1, []))

    def test_the_maps_say_how_much_was_checked(self):
        self.confirm("Ana Prado")
        for url, shown in ((f"book/{self.id}", 10), ("cross", 12)):
            drawn = self.call("GET", f"/api/maps/{url}")["reviewed"]
            self.assertEqual(drawn["checked"], 1, url)
            self.assertGreaterEqual(drawn["citations"], shown, url)
        self.assertEqual(self.call("POST", "/api/maps/passages", {"ids": [self.first[0]["id"]]})["passages"][0]["review"], "confirmed")
        self.assertEqual(self.call("GET", "/api/gaps")["reviewed"]["checked"], 1)
