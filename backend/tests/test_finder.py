"""The search of the library: what may be asked, why a work answers, and the passages shown."""

import json
import unittest

from app.db import db_session, insert_row
from app.services import finder
from app.services.pages import Page, save_pages
from tests import corpus
from tests.corpus import CAMARIM, PALCO, STAGE, TEATROS
from tests.test_api import client


def said(hit):
    return "".join(f"[{text}]" if found else text for text, found in hit["parts"])


class TestAsking(unittest.TestCase):
    def terms(self, q):
        return [("-" if t.out else "") + (f"{t.field}:" if t.field else "") + " ".join(t.forms[0].words) for t in finder.parse(q)]

    def test_what_may_be_written(self):
        self.assertEqual(self.terms("História da ópera"), ["historia", "opera"], "small words do not count")
        self.assertEqual(self.terms("não"), ["nao"], "unless there is nothing else")
        self.assertEqual(self.terms('“história da ópera” -escola'), ["historia da opera", "-escola"])
        self.assertEqual(self.terms('autor:"Ana Prado" título:palco ano:1990-2000'), ["author:ana prado", "title:palco", "year:1990 2000"])
        self.assertEqual(self.terms("nota: palco"), ["nota", "palco"], "a colon like any other")

    def test_what_is_still_being_written(self):
        for q in ("", " ", '"', "-", "autor:", "ano:", '-"', "()", "*", ":"):
            self.assertEqual(self.terms(q), [], q)
        self.assertEqual(self.terms('"mestre de'), ["mestre de"])

    def test_a_field_takes_the_words_that_are_together_there(self):
        def reach(field, terms):
            return all(t.regex.search({"author": "ana maria de prado", "code": "/oficios/ponto de cena"}.get(field, "")) for t in terms) if field != "code" else "/oficios/ponto de cena".find("/" + terms[0].forms[0].words[0]) >= 0

        for q, there in (("autor: prado", ["author:prado"]), ("autor:de prado", ["author:prado"]), ("Autor: Ana Prado atores", ["author:ana", "author:prado", "atores"]),
                         ("autor: prado titulo: palco", ["author:prado", "title:palco"]), ("ano: 1990 a 2000 palco", ["year:1990 2000", "palco"]),
                         ("codigo: ponto de cena cortina", ["code:ponto de cena", "cortina"]), ('autor: prado "ana maria"', ["author:prado", "ana maria"]), ("-autor: prado", ["-author:prado"])):
            self.assertEqual([("-" if t.out else "") + (f"{t.field}:" if t.field else "") + " ".join(t.forms[0].words) for t in finder.parse(q, reach)], there, q)

    def test_forms_of_a_word(self):
        for asked, there in (("aprendizes", "aprendiz"), ("aprendiz", "aprendizes"), ("revolução", "revoluções"), ("jornais", "jornal"), ("homem", "homens"),
                             ("women", "woman"), ("mar", "mares"), ("microhistória", "micro-história"), ("micro-história", "microhistória"), ("pagam", "pagamento"), ("rec*", "recibo")):
            self.assertTrue(finder.parse(asked)[0].regex.search(finder._bare(there)), (asked, there))
        for asked, there in (("mar", "maria"), ("palco", "empalco"), ('"ator"', "atores"), ("mestre", "contramestre")):
            self.assertFalse(finder.parse(asked)[0].regex.search(there), (asked, there))


class TestFinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def setUp(self):
        with db_session() as conn:
            self.doc = insert_row(conn, "documents", {"work_id": PALCO, "source": "upload", "path": "x.pdf", "format": "pdf", "is_main": 1, "status": "read"})
            save_pages(conn, self.doc, [
                Page(1, "MAESTROS 1\nA cortina de veludo su\u00ad\nbia devagar.", printed="1", body_start=11),
                Page(2, "O ponto soprava as falas aos atores, e a cortina caía.", printed="2"),
                Page(3, "O contrarregra guardava a bilheteria.", printed="3"),
            ])
            other = insert_row(conn, "documents", {"work_id": TEATROS, "source": "upload", "path": "y.pdf", "format": "pdf", "is_main": 1, "status": "read"})
            save_pages(conn, other, [Page(1, "A cortina era cara."), Page(2, "O ponto ganhava pouco."), Page(3, "The stagehand and the prompter.")])
            for key, text, comment, tags in (("FIND0001", "o ponto soprava", "ver a cortina", ["cod: ofícios/ponto"]), ("FIND0002", "guardava a bilheteria", "", [])):
                insert_row(conn, "highlights", {"document_id": self.doc, "zotero_key": key, "kind": "highlight", "text": text, "comment": comment, "color": "#ffd400", "page_num": 2, "tags_json": json.dumps(tags)})
            conn.execute("INSERT INTO vocabulary (kind, name, variants) VALUES ('term', 'Ponto', 'ponto\nprompter')")
        self.addCleanup(self.forget)

    def forget(self):
        with db_session() as conn:
            conn.execute("DELETE FROM documents")
            conn.execute("DELETE FROM vocabulary WHERE name = 'Ponto'")

    def get(self, url, **params):
        r = client().get(url, params=params)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def works(self, q, **params):
        return {w["id"]: w["found"] for w in self.get("/api/works", q=q, sort="relevance", **params)["items"]}

    def test_words_on_one_page_come_before_those_on_many(self):
        found = self.works("ponto cortina")
        self.assertEqual([*found], [PALCO, TEATROS])
        self.assertEqual([(f["marks"], f["pages"], f["apart"]) for f in found.values()], [(1, 1, False), (0, 0, True)])
        self.assertEqual(said(found[PALCO]["hits"][1]), "O [ponto] soprava as falas aos atores, e a [cortina] caía.")

    def test_the_title_and_the_author_answer_for_their_words(self):
        found = self.works("prado cortina")
        self.assertEqual((found[PALCO]["named"], found[PALCO]["pages"]), (["author"], 2))
        self.assertNotIn(TEATROS, found)
        self.assertEqual([*self.works("maestros")][0], PALCO)
        self.assertEqual(self.works("MAESTROS")[PALCO]["pages"], 0, "a running head is not the text")

    def test_a_phrase_and_a_word_to_leave_out(self):
        self.assertEqual([*self.works('"cortina de veludo"')], [PALCO])
        self.assertEqual(self.works('"veludo subia"')[PALCO]["pages"], 1, "a word divided at the end of the line is whole")
        self.assertEqual(self.works("cortina -veludo")[PALCO]["pages"], 1)
        self.assertNotIn(PALCO, self.works("cortina -maestros"), "nor a work with it in the title")

    def test_fields(self):
        self.assertEqual({*self.works("ano:2005-")}, {TEATROS, CAMARIM})
        self.assertEqual({*self.works("ano:19")}, {PALCO, STAGE})
        self.assertEqual({*self.works("autor:prado")}, {PALCO})
        self.assertEqual({*self.works("título:prado")}, set())
        self.assertEqual(self.works("código:ofícios")[PALCO]["marks"], 1)
        self.assertEqual(self.works("código:ponto cortina")[PALCO]["marks"], 1)
        self.assertEqual(self.works("código:ponto bilheteria"), {})

    def test_an_author_with_a_space_a_whole_name_or_one_like_it(self):
        with db_session() as conn:
            for work, name in ((STAGE, "Rui de Brito"), (CAMARIM, "Eva Britosa")):
                conn.execute("INSERT INTO work_authors (work_id, author_name) VALUES (?, ?)", (work, name))
        self.addCleanup(self.only_the_authors_of_the_corpus)
        for q in ("autor: de brito", "autor:de brito", "autor: brito", "autor: rui de brito", "autor: Brito, Rui"):
            self.assertEqual([*self.works(q)], [STAGE], q)
        self.assertEqual({*self.works("autor: brit")}, {STAGE, CAMARIM}, "still being written")
        self.assertEqual([*self.works("brito")], [STAGE, CAMARIM], "the whole name first")
        self.assertEqual("".join(f"[{t}]" if hit else t for t, hit in self.works("autor: brito")[STAGE]["authors"]), "David Hale; Rui de [Brito]")
        self.assertEqual(self.get("/api/works", q="autor: britto")["suggestion"], "autor: brito")

    def only_the_authors_of_the_corpus(self):
        with db_session() as conn:
            conn.execute("DELETE FROM work_authors WHERE thinker_id IS NULL")

    def test_the_works_of_an_author_come_before_a_book_that_speaks_of_them(self):
        with db_session() as conn:
            save_pages(conn, self.doc, [Page(n, "Hale outra vez, como disse Hale.") for n in range(1, 60)])
        self.assertEqual([*self.works("hale")], [STAGE, PALCO])

    def test_with_one_word_less(self):
        r = self.get("/api/works", q="autor: prado navio")
        self.assertEqual((r["items"], r["broader"]), ([], "autor: prado"))

    def test_the_notes_of_a_page_are_apart_from_its_text(self):
        text = "A cortina subia.1\n1 Sobre a cortina, ver Hale."
        with db_session() as conn:
            save_pages(conn, self.doc, [Page(1, text, holes=[(18, len(text))])])
        for place, notes in (("", [False, True]), ("text", [False]), ("notes", [True])):
            r = self.get(f"/api/works/{PALCO}/found", q="cortina", place=place)
            self.assertEqual([p["in_note"] for p in r["pages"]], notes, place)
        self.assertEqual(r["pages"][0]["start"], [1, text.index("cortina, ver")])
        self.assertEqual(self.works("subia hale")[PALCO]["pages"], 1, "one word in the text and one in the note")

    def test_only_what_the_user_wrote(self):
        self.assertEqual(self.works("cortina", place="comments")[PALCO]["marks"], 1)
        self.assertEqual(self.works("soprava", place="comments"), {})
        self.assertEqual(self.works("autor:prado", place="comments")[PALCO]["marks"], 1)

    def test_every_passage_of_a_long_page_and_no_samples(self):
        with db_session() as conn:
            save_pages(conn, self.doc, [Page(1, ("A cortina subia. " + "Nada acontecia no teatro. " * 20) * 3)])
        self.assertEqual(len(self.get(f"/api/works/{PALCO}/found", q="cortina", place="text")["pages"]), 3)
        self.assertEqual(self.works("cortina", samples=False)[PALCO]["hits"], [])

    def test_where_to_look(self):
        self.assertEqual((self.works("bilheteria", place="marks")[PALCO]["pages"], self.works("bilheteria", place="text")[PALCO]["marks"]), (0, 0))
        self.assertEqual(self.works("bilheteria", place="title"), {})
        self.assertEqual(self.works("autor:prado", place="marks")[PALCO]["marks"], 2)
        self.assertEqual({*self.works("autor:prado", place="text")}, {PALCO})

    def test_the_vocabulary_of_the_user(self):
        self.assertEqual(self.get("/api/works", q="soprava pontos")["also"], ["prompter"])
        self.assertEqual(self.works("pontos")[TEATROS]["pages"], 1)
        self.assertEqual(self.works("pontos", wide=True)[TEATROS]["pages"], 2)

    def test_a_slip_gets_a_suggestion(self):
        with db_session() as conn:
            save_pages(conn, self.doc, [Page(n, "A bilheteria fechou.") for n in range(1, 5)])
        r = self.get("/api/works", q="bilhetreia palco")
        self.assertEqual((r["items"], r["suggestion"]), ([], "bilheteria palco"))
        self.assertEqual(self.get("/api/works", q="bilheteria")["suggestion"], "")

    def test_a_new_reading_is_found(self):
        self.assertNotIn(PALCO, self.works("camarote"))
        with db_session() as conn:
            save_pages(conn, self.doc, [Page(1, "O camarote.")])
        self.assertEqual(self.works("camarote")[PALCO]["pages"], 1)
        self.assertEqual(self.works("veludo"), {})

    def test_all_the_passages_of_a_work(self):
        r = self.get(f"/api/works/{PALCO}/found", q="cortina")
        self.assertEqual([(p["page_num"], p["printed_page"]) for p in r["pages"]], [(1, "1"), (2, "2")])
        self.assertEqual([(m["in_comment"], said(m), m["codes"]) for m in r["marks"]], [(True, "ver a [cortina]", ["ofícios/ponto"])])
        first = r["pages"][0]
        self.assertEqual((first["start"], first["end"]), ([1, 13], [1, 20]))
        self.assertEqual(self.get(f"/api/works/{STAGE}/found", q="cortina"), {"marks": [], "pages": [], "left_out": 0})
        self.assertEqual(self.get("/api/search/ready"), {"ready": True})


if __name__ == "__main__":
    unittest.main()
