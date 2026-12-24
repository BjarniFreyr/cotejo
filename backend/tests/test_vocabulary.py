"""The words and places counted in the text: how they are found, what text is counted, and the list of the user."""

import unittest

from app import db
from app.services import vocabulary
from app.services.pages import Page, save_pages
from tests import corpus
from tests.corpus import PALCO, TEATROS
from tests.test_api import client


def found(ways, text):
    narrow = vocabulary._narrow(text)
    return [text[a:b] for a, b in vocabulary._spans([vocabulary._pattern(w) for w in vocabulary.clean(ways)], narrow, vocabulary._bare(narrow))]


class TestWays(unittest.TestCase):
    def test_whole_words_with_their_plural(self):
        self.assertEqual(found(["operário"], "O operário e os Operários, no operariado."), ["operário", "Operários"])
        self.assertEqual(found(["aprendiz-carpinteiro"], "aprendizes carpinteiros; Aprendiz-Carpinteiro; aprendizes- carpinteiros"), ["aprendizes carpinteiros", "Aprendiz-Carpinteiro", "aprendizes- carpinteiros"])
        for one, many in (("ficção", "ficções"), ("órgão", "órgãos"), ("jornal", "jornais"), ("homem", "homens"), ("colony", "colonies"), ("apprentice craftsman", "apprentice craftsmen"), ("menor", "menores")):
            self.assertEqual(found([one], f"{one}, {many}."), [one, many])
        self.assertEqual(found(["menor"], "carpinteiros12 menores12"), ["menores"])  # with the number of a note

    def test_any_ending(self):
        self.assertEqual(found(["public*"], "publica, publicação; impublicável"), ["publica", "publicação"])

    def test_capitals_and_accents_that_were_written_have_to_be_there(self):
        self.assertEqual(found(["Pará"], "para o Pará, do PARÁ, e Para"), ["Pará", "PARÁ"])
        self.assertEqual(found(["Rio"], "O Rio, os rios e Rios"), ["Rio"])
        self.assertEqual(found(["orgao"], "órgão e orgao"), ["órgão", "orgao"])

    def test_two_ways_in_one_place_count_once(self):
        self.assertEqual(found(["pagamento", "pagamento forçado", "forçado"], "O pagamento forçado, e outro pagamento."), ["pagamento forçado", "pagamento"])

    def test_quotes_and_dashes_of_the_book(self):
        self.assertEqual(found(["miller's son", "trade guild"], "A miller’s son and a trade–guild 𝔸 miller's sons"), ["miller’s son", "trade–guild", "miller's sons"])

    def test_what_would_find_nearly_anything_is_refused(self):
        for way in ("re*", "a", "pu*blic", "* hand"):
            with self.assertRaises(ValueError):
                vocabulary.clean([way])
        self.assertEqual(vocabulary.clean([" trade  guild", "", "trade guild"]), ["trade guild"])


NOTE = "3 Londres, Arquivo Nacional."
BODY = f"Os operários de Londres ensai\xad\navam cedo. Um operário fugiu.\n{NOTE}"
LISTED = "\n".join(f"SILVA, Ana. Livro {n}. Londres: Editora, {1990 + n}." for n in range(9))


class TestTable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def setUp(self):
        self.addCleanup(self.forget)
        with db.db_session() as conn:
            self.doc = self.read(conn, PALCO, [Page(1, BODY, "11", holes=[(BODY.index(NOTE), len(BODY))]), Page(2, "Outro operário."), Page(3, f"Referências\n{LISTED}")])
            self.read(conn, TEATROS, [Page(1, "Nada aqui.")])

    def read(self, conn, work, pages):
        doc = db.insert_row(conn, "documents", {"work_id": work, "source": "upload", "path": "x.pdf", "format": "pdf", "is_main": 1, "status": "read"})
        save_pages(conn, doc, pages)
        return doc

    def forget(self):
        with db.db_session() as conn:
            conn.execute("DELETE FROM documents")
            conn.execute("DELETE FROM vocabulary")

    def call(self, method, path="", body=None, status=200):
        r = client().request(method, f"/api/vocabulary{path}", json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def add(self, name, *variants, kind="term", status=200):
        return self.call("POST", "", {"kind": kind, "name": name, "variants": variants}, status).get("id")

    def rows(self, query=""):
        return {r["name"]: r["counts"] for r in self.call("GET", f"?kind=place{query}")["rows"]}

    def test_the_bibliography_never_counts_and_the_notes_only_when_asked(self):
        self.add("Londres", "Londres", "London", kind="place")
        self.assertEqual(self.rows(), {"Londres": {str(PALCO): 1}})
        self.assertEqual(self.rows("&notes=true"), {"Londres": {str(PALCO): 2}})

    def test_works_forms_and_filters(self):
        self.add("Operário")
        table = self.call("GET")
        self.assertEqual([(w["id"], w["words"]) for w in table["works"]], [(PALCO, 12), (TEATROS, 2)])
        self.assertEqual((table["rows"][0]["variants"], table["rows"][0]["counts"]), (["Operário"], {}))  # a capital has to be there
        self.call("PUT", f"/{table['rows'][0]['id']}", {"kind": "term", "name": "Operário", "variants": ["operário", "factory hand"]})
        row = self.call("GET")["rows"][0]
        self.assertEqual((row["counts"], row["forms"]), ({str(PALCO): 3}, [{"form": "operário", "count": 2}, {"form": "operários", "count": 1}]))
        self.assertEqual(self.call("GET", "?year_from=2000")["rows"][0]["counts"], {})
        self.assertEqual([c["label"] for c in self.call("GET", "?by=current")["columns"]], ["História social", "Sem corrente"])
        self.assertEqual(self.call("GET")["unread"], 2)

    def test_a_new_reading_is_counted_again(self):
        self.add("Londres", kind="place")
        self.assertEqual(self.rows(), {"Londres": {str(PALCO): 1}})
        with db.db_session() as conn:
            save_pages(conn, self.doc, [Page(1, "Londres, Londres e Londres.")])
        self.assertEqual(self.rows(), {"Londres": {str(PALCO): 3}})

    def test_the_passages_know_their_place(self):
        entry = self.add("Londres", kind="place")
        found = self.call("GET", f"/{entry}/passages?work_id={PALCO}&notes=true")
        self.assertEqual([(h["in_note"], h["printed_page"], h["match"]) for h in found["hits"]], [(False, "11", "Londres"), (True, "11", "Londres")])
        for h in found["hits"]:
            self.assertEqual(BODY[h["start"][1]:h["end"][1]], "Londres")
        self.assertTrue(found["hits"][0]["after"].startswith(" ensaiavam cedo. Um operário fugiu. Outro"))
        self.assertEqual(self.call("GET", f"/{entry}/passages?work_id={PALCO}")["total"], 1)
        self.call("GET", f"/{entry}/passages?work_id=99", status=404)
        self.call("GET", f"/999/passages?work_id={PALCO}", status=404)

    def test_trying_before_saving(self):
        self.assertEqual(self.call("GET", "/try?way=operári*&way=factory hand"), {"total": 3, "works": 1, "forms": [{"form": "operário", "count": 2}, {"form": "operários", "count": 1}], "all_forms": 2})
        self.call("GET", "/try?way=a", status=400)

    def test_the_list(self):
        entry = self.add("Operário", "operário")
        self.add("operário", status=400)
        self.add("Operário", kind="place")
        self.add("Curto", "a", status=400)
        self.call("PUT", f"/{entry}", {"kind": "term", "name": "Operário", "variants": ["factory hand"]})
        self.call("POST", "/start?kind=term")
        self.call("POST", "/start?kind=term")
        rows = self.call("GET")["rows"]
        self.assertEqual((len(rows), next(r["variants"] for r in rows if r["id"] == entry)), (len(vocabulary.STARTERS["term"]), ["factory hand"]))
        self.call("DELETE", f"/{entry}")
        self.call("DELETE", f"/{entry}", status=404)
