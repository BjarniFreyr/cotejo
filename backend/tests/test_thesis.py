"""What serves the dissertation: the bridge, the gaps, the excerpts, ABNT, quotations and the review of a chapter."""

import io
import unittest
import zipfile

from app import db
from app.services import abnt, bridge, docx, excerpts, manuscript, quotes
from app.services.abnt import Record, person
from app.services.pages import Page
from tests import corpus, files
from tests.corpus import CAMARIM, PALCO, TEATROS
from tests.test_api import client, sse


def said(record: Record) -> str:
    return "".join({"b": f"*{t}*", "i": f"_{t}_"}.get(s, t) for t, s in abnt.reference(record))


class TestAbnt(unittest.TestCase):
    def test_book(self):
        book = Record("book", "Cultura e sociedade: a educação em Fortaleza", 2019, "PT", [person("Ana Maria de Lima"), person("Bento Souza Filho")],
                      {"place": "Rio de Janeiro ; São Paulo", "publisher": "Vozes", "edition": "2nd ed"})
        self.assertEqual(said(book), "LIMA, Ana Maria de; SOUZA FILHO, Bento. *Cultura e sociedade*: a educação em Fortaleza. 2. ed. Rio de Janeiro: Vozes, 2019.")
        self.assertEqual(abnt.citation(book, "p. 5"), "(Lima; Souza Filho, 2019, p. 5)")
        book.language, book.fields["place"] = "EN", ""
        self.assertIn(". 2nd ed. [_S. l._]: Vozes, 2019.", said(book))

    def test_what_is_not_known_is_said(self):
        self.assertEqual(said(Record("book", "O livro dos teatros", 0)), "O LIVRO dos teatros. [_S. l._]: [_s. n._], [_s. d._].")
        many = Record("book", "Tudo?", 1990, "PT", [person(n) for n in files.AUTHORS[:4]], {"publisher": "X", "place": "Rio"})
        self.assertEqual((said(many), abnt.citation(many)), ("PRADO, Ana _et al._ *Tudo?* Rio: X, 1990.", "(Prado et al., 1990)"))

    def test_article_chapter_and_thesis(self):
        article = Record("journalArticle", "O micro e o global", 2015, "PT", [person("Lima, Henrique")], {"publicationTitle": "Topoi", "volume": "16", "issue": "31", "pages": "571–595", "DOI": "10.1/x"})
        self.assertEqual(said(article), "LIMA, Henrique. O micro e o global. *Topoi*, v. 16, n. 31, p. 571-595, 2015. DOI: 10.1/x.")
        chapter = Record("bookSection", "Os aprendizes", 2000, "PT", [person("Ana Prado"), person("Mary Priore", "editor")], {"bookTitle": "Festas: uma história", "place": "Rio", "publisher": "X", "pages": "1-9"})
        self.assertEqual(said(chapter), "PRADO, Ana. Os aprendizes. _In_: PRIORE, Mary (org.). *Festas*: uma história. Rio: X, 2000. p. 1-9.")
        thesis = Record("thesis", "Carpinteiros", 2011, "PT", [person("Ana Prado")], {"thesisType": "Dissertação", "university": "UFJF", "place": "Juiz de Fora, MG", "numPages": "156"})
        self.assertEqual(said(thesis), "PRADO, Ana. *Carpinteiros*. 2011. 156 f. Dissertação (Mestrado) – UFJF, Juiz de Fora, 2011.")

    def test_letters_tell_works_of_the_same_year_apart(self):
        works = [Record("book", title, 1990, "PT", [person("Ana Prado")]) for title in ("Teatros", "Palco")]
        abnt.tell_apart(works)
        self.assertEqual([abnt.citation(w) for w in works], ["(Prado, 1990b)", "(Prado, 1990a)"])


class TestComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def test_bridge(self):
        with db.db_session() as conn:
            found = bridge.bridge(conn, {PALCO, CAMARIM}, {TEATROS, CAMARIM})
        self.assertEqual([w["id"] for w in found["in_both"]], [CAMARIM])
        self.assertEqual([(s["title"], s["a"], s["b"], len(s["ids"])) for s in found["shared"]], [("Comedy on Stage", 1, 1, 3)])
        self.assertEqual([(p["name"], p["a"], p["b"]) for p in found["authors"]], [("David Hale", 1, 1)])
        self.assertEqual([(e["source"], e["target"], e["from_a"]) for e in found["links"]], [(TEATROS, PALCO, False)])

    def test_bridge_with_only_some_citations(self):
        def compare(query=""):
            r = client().get(f"/api/bridge?a=TESTA&b=TESTB{query}")
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()

        def said(found):
            return [(s["title"], s["a"], s["b"], s["citing"], len(s["ids"])) for s in found["shared"]], [(e["source"], e["target"]) for e in found["links"]], found["a"]["counted"], found["b"]["counted"]

        with db.db_session() as conn:
            conn.executemany("INSERT INTO collections (key, name) VALUES (?, ?)", [("TESTA", "Uma"), ("TESTB", "Outra")])
            conn.executemany("INSERT INTO collection_works (collection_key, work_id) VALUES (?, ?)", [("TESTA", PALCO), ("TESTB", TEATROS)])
            conn.execute("UPDATE citation_events SET review = 'corrected' WHERE stance = 'builds_on' OR (citing_work_id = ? AND stance = 'cites')", (TEATROS,))
        try:
            self.assertEqual(said(compare()), ([("Comedy on Stage", 1, 1, [PALCO, TEATROS], 3)], [(TEATROS, PALCO)], 1, 1))
            found = compare("&reviewed=true")
            self.assertEqual(said(found), ([("Comedy on Stage", 1, 1, [PALCO, TEATROS], 2)], [(TEATROS, PALCO)], 1, 1))
            self.assertEqual(found["reviewed"], {"citations": 3, "checked": 3})
            self.assertEqual(said(compare("&stance=builds_on")), ([], [(TEATROS, PALCO)], 1, 1))
            found = compare("&stance=criticizes")
            self.assertEqual((said(found), found["b"]["read"]), (([], [], 1, 0), 1), "it was read, but nothing in it is so")
            self.assertEqual(said(compare("&reviewed=true&code=nenhum")), ([], [], 0, 0))
            self.assertEqual([(w["id"], w["in_a"]) for w in found["works"]], [(PALCO, True), (TEATROS, False)])
        finally:
            with db.db_session() as conn:
                conn.execute("DELETE FROM collection_works WHERE collection_key LIKE 'TEST_'")
                conn.execute("DELETE FROM collections WHERE key LIKE 'TEST_'")
                conn.execute("UPDATE citation_events SET review = ''")

    def test_the_same_work_written_in_two_ways_is_one_gap(self):
        def cite(conn, work, author, title, year, source):
            conn.execute("INSERT INTO cited_sources (id, key, kind, author, title, year) VALUES (?, ?, 'work', ?, ?, ?)", (source, f"k{source}", author, title, year))
            return db.insert_row(conn, "citation_events", {"citing_work_id": work, "cited_author_name": author, "cited_title": title, "cited_year": year, "cited_source_id": source})

        with db.db_session() as conn:
            self.assertEqual(bridge.gaps(conn)["total"], 0, "what is in the library is not missing")
            ids = [
                cite(conn, PALCO, "Joaquim Nabuco", "Um estadista do Império: Nabuco de Araújo", 0, 90001), cite(conn, TEATROS, "J. Nabuco", "Um estadista do Império", 1897, 90002),
                cite(conn, TEATROS, "Joaquim Nabuco", "Minha formação", 1900, 90003),
            ]
            try:
                self.assertEqual([(s["title"], s["year"], s["works"], s["ids"]) for s in bridge.gaps(conn)["sources"]], [("Um estadista do Império", 1897, 2, ids[:2])])
            finally:
                conn.rollback()

    def test_the_addresses_answer(self):
        self.assertEqual(client().get("/api/bridge?a=NO&b=NONE").json()["shared"], [])
        self.assertEqual(client().get("/api/gaps").status_code, 200)


class TestQuotes(unittest.TestCase):
    PAGES = [
        Page(1, "O pagamento de maestros pobres foi a regra em todos\nos teatros do Império, dizia o ministro.", "10"),
        Page(2, "Os aprendizes ensaiavam cedo, e a disciplina em cena era dura para quem nunca tinha visto o som.\nO pagamento de maestros pobres foi a regra em toda parte.", "11"),
    ]

    def find(self, quote, page=""):
        return quotes.Text(self.PAGES).find(quote, page)

    def test_equal_words(self):
        m = self.find("Pagamento de maestros pobres foi a regra em todos os teatros do Imperio")
        self.assertEqual((m.differences, m.start[0], m.original.split()[-1]), ([], 1, "Império"))
        self.assertIsNone(self.find("Nada disto está escrito em nenhuma das páginas da obra"))

    def test_a_changed_word_and_a_missing_one(self):
        m = self.find("Os aprendizes ensaiavam tarde, e a disciplina cena era dura")
        self.assertEqual([(d.yours, d.original) for d in m.differences], [("tarde", "cedo"), ("", "em")])

    def test_what_was_left_out_or_put_in(self):
        m = self.find("Os aprendizes [maestros] ensaiavam cedo [...] para quem nunca tinha visto o som")
        self.assertEqual((m.differences, m.start[0]), ([], 2))

    def test_the_page_cited_decides_between_equal_passages(self):
        self.assertEqual([self.find("pagamento de maestros pobres foi a regra", p).start[0] for p in ("p. 11", "p. 10")], [2, 1])

    def test_pages(self):
        self.assertEqual([quotes.pages_of(p) for p in ("p. 45", "145-7", "")], [["45"], ["145", "146", "147"], []])


REFERENCES = [
    ("Heading1", "REFERÊNCIAS"),
    ("", "LIMA, Bento. Teatros e ofícios. Rio de Janeiro: Vozes, 2005."),
    ("", "MELO, Iara. O som. Recife: Massangana, 1990."),
    ("", "Paz, Joana. A terra. Recife: Massangana, 1991"),
    ("", "ARQUIVO NACIONAL. Guia de fundos. Rio de Janeiro: Arquivo Nacional, 1999."),
]


class TestDocx(unittest.TestCase):
    def test_reads_the_text_and_not_what_was_deleted(self):
        ps = docx.read(files.chapter([("TOC1", "1 Os teatros 5"), ("Heading1", "1 Os teatros"), ("", "Um texto ~cortado~com nota.^1^"), ("Quote", "Recuado.")], ["A nota."]))
        self.assertEqual([(p.kind, p.text, p.section, p.note) for p in ps], [
            ("contents", "1 Os teatros 5", "", 0), ("heading", "1 Os teatros", "1 Os teatros", 0), ("", "Um texto com nota.", "1 Os teatros", 0),
            ("quote", "Recuado.", "1 Os teatros", 0), ("", "A nota.", "1 Os teatros", 1),
        ])
        self.assertEqual(ps[2].calls, [(18, 1)])
        for bad in (b"nada", files.epub({"c": "<p>x</p>"})):
            self.assertRaises(ValueError, docx.read, bad)

    def test_what_is_written_can_be_read(self):
        content = docx.write([("title", [("Título & <mais>", "")]), ("quote", [("um\x0b ", ""), ("dois", "b")])])
        self.assertEqual([(p.kind, p.text) for p in docx.read(content)], [("heading", "Título & <mais>"), ("quote", "um dois")])


class TestReview(unittest.TestCase):
    """A chapter against its list of references and against a book that was read."""

    @classmethod
    def setUpClass(cls):
        corpus.load()
        with db.db_session() as conn:
            conn.execute("INSERT INTO works (id, bib_key, title, slug, year) VALUES (77, 'rocha2001', 'Os maestros do palco', 'rocha2001', 2001)")
            conn.execute("INSERT INTO work_authors (work_id, author_name) VALUES (77, 'Elisa Rocha')")
            doc = db.insert_row(conn, "documents", {"work_id": 77, "source": "upload", "path": "x.pdf", "format": "pdf", "is_main": 1, "status": "read"})
            for n, text in enumerate(["Os maestros ensaiavam cedo e raramente voltavam para casa.", "A disciplina em cena era dura para todos eles."], 1):
                conn.execute("INSERT INTO pages (document_id, page_num, text, printed_page, body_end, layout) VALUES (?, ?, ?, ?, ?, x'')", (doc, n, text, str(n + 20), len(text)))

    @classmethod
    def tearDownClass(cls):
        with db.db_session() as conn:
            conn.execute("DELETE FROM works WHERE id = 77")

    def review(self, *texts, references=REFERENCES, notes=()):
        with db.db_session() as conn:
            return manuscript.review(conn, files.chapter([("Heading1", "1 Os teatros"), *(t if isinstance(t, tuple) else ("", t) for t in texts), *references], notes))

    def titles(self, found, *kinds):
        return [f["title"] for f in found["findings"] if f["kind"] in kinds]

    def test_references_and_citations(self):
        found = self.review("Segundo Lima (2005), sim (Melo, 1989, p. 3; Rocha, 2001). Também Leal (1998) e o Arquivo Nacional (1999). Em Paris (1990), não.")
        self.assertEqual(self.titles(found, "other_year"), ["Melo, 1989"])
        missing = [f for f in found["findings"] if f["kind"] == "no_reference"]
        self.assertEqual([(f["title"], f["work_id"], abnt.plain(f["suggestion"])) for f in missing], [("Rocha, 2001", 77, "ROCHA, Elisa. Os maestros do palco. [S. l.]: [s. n.], 2001.")])
        self.assertEqual(self.titles(found, "maybe_reference")[:1], ["Leal, 1998"])
        self.assertEqual([t[:4] for t in self.titles(found, "not_cited")], ["MELO", "Paz,"])

    def test_the_whole_name_of_an_author_in_the_sentence(self):
        listed = [*REFERENCES[:1], ("", "MONTE, Álvaro Pereira do. A cidade. Rio de Janeiro: Vozes, 2001."), *REFERENCES[1:]]
        found = self.review("Segundo Álvaro Pereira do Monte (2001, p. 5), sim. Em Corrientes, e Bento Lima (2005, p. 3) diz. A Batalha de Tsushima (1905) não é.", references=listed)
        self.assertEqual(self.titles(found, "no_reference", "maybe_reference", "other_year"), [])
        self.assertFalse([t for t in self.titles(found, "not_cited") if t[:4] in ("NASC", "LIMA")])

    def test_the_form_of_the_references(self):
        found = {f["title"][:4]: f["detail"] for f in self.review("Texto.")["findings"] if f["kind"] == "reference_format"}
        self.assertEqual(set(found), {"Paz,", "ARQU"})
        self.assertIn("ordem", found["ARQU"])
        self.assertIn("maiúsculas", found["Paz,"])
        self.assertIn("ponto final", found["Paz,"])

    def test_the_form_of_the_citations(self):
        def better(text):
            places = [p for f in self.review(text)["findings"] if f["kind"] == "citation_format" for p in f["places"]]
            return places[0]["better"] if places else None

        for wrong, right in (
            ("(LIMA, 2005, p.4)", "(Lima, 2005, p. 4)"), ("(Lima 2005: 4)", "(Lima, 2005, p. 4)"), ("(Lima & Melo, 2005)", "(Lima; Melo, 2005)"), ("(Lima et al, 2005, pp. 4-5)", "(Lima et al., 2005, p. 4-5)"),
            ("(Lima, 2005, p. 4)", None), ("(Lima, 2005; Melo, 1990, p. 7)", None), ("(IBGE, 1990)", None),
        ):
            self.assertEqual(better(f"Texto {wrong}."), right, wrong)

    def test_direct_quotations(self):
        found = self.review(
            "Diz que “os maestros ensaiavam cedo e raramente voltavam para casa” (Rocha, 2001, p. 21).",
            "Diz que “os maestros ensaiavam tarde e raramente voltavam para casa” (Rocha, 2001, p. 21).",
            "Rocha (2001, p. 30) diz que “a disciplina em cena era dura para todos”.",
            "E ainda: “a disciplina era dura para todos eles” (Rocha, 2001).",
            "Ninguém sabe quem disse que “o som é a pátria dos que não têm nenhuma”.",
            ("Quote", "A disciplina em cena era dura para todos eles (Rocha, 2001, p. 22)."),
        )
        self.assertEqual([(q["status"], q["page"]) for q in found["quotes"]], [("same", "21"), ("words", "21"), ("page", "22"), ("words", "22"), ("same", "22")])
        self.assertEqual(found["quotes"][1]["differences"], [{"yours": "tarde", "original": "cedo", "slight": False}])
        no_page = next(f for f in found["findings"] if f["kind"] == "no_page")
        self.assertIn("p. 22", no_page["detail"])
        self.assertEqual([f["places"][0]["hit"] for f in found["findings"] if f["kind"] == "no_source"], ["“o som é a pátria dos que não têm nenhuma”"])

    def test_apud(self):
        found = self.review("Dizia que “os maestros ensaiavam cedo e raramente voltavam” (Rocha, 2001 apud Lima, 2005, p. 9).")
        apud = next(f for f in found["findings"] if f["kind"] == "apud")
        self.assertEqual((apud["work_id"], apud["page_num"]), (77, 1))
        self.assertIn("p. 21", apud["detail"])
        self.assertEqual(self.titles(found, "no_reference"), [], "only the work that was read goes in the list")

    def test_notes(self):
        notes = ["LIMA, Bento. Teatros e ofícios. Rio de Janeiro: Vozes, 2005, p. 4.", "Ibidem, p. 8.", "DIAS, Fábio. O sertão. Salvador: Edufba, 1980, p. 4."]
        found = self.review("Um.^1^ Dois “os teatros do sul eram muitos”.^2^ Três.^3^", notes=notes)
        self.assertEqual(self.titles(found, "no_reference"), ["Fábio Dias, O sertão"])
        self.assertNotIn("LIMA", " ".join(self.titles(found, "not_cited")))
        self.assertEqual(self.titles(found, "no_page", "no_source"), [])

    def test_a_chapter_on_the_sources_is_not_the_list(self):
        found = self.review(("Heading1", "Fontes"), "As fontes deste capítulo foram lidas no arquivo e dizem muito pouco sobre os maestros (Lima, 2005).", references=[])
        self.assertEqual((found["counts"]["references"], found["counts"]["citations"]), (0, 1))
        self.assertEqual(self.titles(found, "no_reference"), ["Lima, 2005"])

    def test_what_was_dismissed_stays_so_when_the_chapter_changes(self):
        def send(text):
            r = client().post("/api/manuscripts", files={"file": ("cap 1.docx", files.chapter([("", text)]))})
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()

        first = send("Um texto (Dias, 1980).")
        key = first["findings"][0]["key"]
        self.assertEqual(client().post(f"/api/manuscripts/{first['id']}/dismiss", json={"key": key}).json(), [key])
        again = send("Outro começo. Um texto (Dias, 1980) maior.")
        self.assertEqual((again["id"], again["dismissed"], again["findings"][0]["key"]), (first["id"], [key], key))
        self.assertEqual(client().post(f"/api/manuscripts/{first['id']}/dismiss", json={"key": key, "dismissed": False}).json(), [])
        self.assertEqual([m["name"] for m in client().get("/api/manuscripts").json()], ["cap 1.docx"])
        client().delete(f"/api/manuscripts/{first['id']}")
        self.assertEqual(client().get(f"/api/manuscripts/{first['id']}").status_code, 404)
        self.assertEqual(client().post("/api/manuscripts", files={"file": ("a.docx", b"nada")}).status_code, 400)


class TestExcerpts(unittest.TestCase):
    """The passages and highlights of a book, to choose and to export."""

    @classmethod
    def setUpClass(cls):
        corpus.load()
        with db.db_session() as conn:
            conn.execute("INSERT INTO works (id, bib_key, title, slug, year, venue) VALUES (78, 'reis1988', 'O camarim', 'reis1988', 1988, 'Vozes')")
            conn.execute("INSERT INTO work_authors (work_id, author_name) VALUES (78, 'Gilda Reis')")
            doc = db.insert_row(conn, "documents", {"work_id": 78, "source": "upload", "path": "y.pdf", "format": "pdf", "is_main": 1, "status": "read"})
            text = "No camarim, os aprendizes trabalhavam dez horas. A chuva caía sobre o pátio vazio."
            conn.execute("INSERT INTO pages (document_id, page_num, text, printed_page, body_end, layout) VALUES (?, 3, ?, '41', ?, x'')", (doc, text, len(text)))
            conn.execute("UPDATE works SET full_text = ? WHERE id = 78", (text,))
            for n, (said_there, comment, page, label) in enumerate([("os aprendizes trabalhavam dez horas", "", 3, "3"), ("fim", "Rever a conta", 9, "9")]):
                db.insert_row(conn, "highlights", {"document_id": doc, "zotero_key": f"HX{n}", "kind": "highlight", "text": said_there, "comment": comment, "page_num": page, "page_label": label})
            for author in ("David Hale", "Ana Prado"):
                db.insert_row(conn, "citation_events", {"citing_work_id": 78, "cited_author_name": author, "cited_title": "X", "page_num": 3, "printed_page": "41", "quote_passage": "Os aprendizes trabalhavam dez horas. " * 8})
            db.rebuild_fts(conn, 78)

    @classmethod
    def tearDownClass(cls):
        with db.db_session() as conn:
            conn.execute("DELETE FROM works WHERE id = 78")
            conn.execute("DELETE FROM works_fts WHERE work_id = 78")
            conn.execute("DELETE FROM passages_fts WHERE citing_work_id = 78")

    def collect(self, query):
        r = client().get(f"/api/excerpts?{query}").json()
        return [(i["id"][0], excerpts.page_label({**i, "in_flow": False}), i["cites"]) for g in r["groups"] for i in g["items"]]

    def test_by_work_and_by_theme(self):
        # A page nobody numbered is given as what it is: the count of the file.
        self.assertEqual(self.collect("work_id=78&passages=false"), [("h", "p. 41", ""), ("h", "p. 9 do PDF", "")])
        self.assertEqual(self.collect("q=aprendiz horas"), [("h", "p. 41", ""), ("c", "p. 41", "David Hale, X; Ana Prado, X")])
        self.assertEqual(self.collect("q=conta rever"), [("h", "p. 9 do PDF", "")], "the comments count too")
        self.assertEqual(client().get("/api/excerpts").status_code, 400)

    def test_export(self):
        found = client().get("/api/excerpts?work_id=78").json()
        ids = [i["id"] for g in found["groups"] for i in g["items"]]
        r = client().post("/api/excerpts/export", json={"title": "Fichamento", "ids": ids})
        self.assertEqual(r.headers["content-type"], docx.MIME)
        self.assertIsNone(zipfile.ZipFile(io.BytesIO(r.content)).testzip())
        texts = [(p.kind, p.text) for p in docx.read(r.content)]
        self.assertEqual(texts[:2], [("heading", "Fichamento"), ("", "REIS, Gilda. O camarim. [S. l.]: Vozes, 1988.")])
        self.assertIn(("", "“os aprendizes trabalhavam dez horas” (Reis, 1988, p. 41)."), texts)
        self.assertIn(("", "Comentário: Rever a conta"), texts)
        self.assertTrue(any(k == "quote" and t.endswith("(Reis, 1988, p. 41).") for k, t in texts))
        self.assertEqual([excerpts._inside(t) for t in ("“Um” e “dois”", "“Um”")], ["‘Um’ e ‘dois’", "Um"])
        for ids, status in ((["h999999"], 404), (["x1"], 400)):
            self.assertEqual(client().post("/api/excerpts/export", json={"title": "T", "ids": ids}).status_code, status)

    def test_a_question_also_finds_pages_that_cite_nothing(self):
        answer = sse(client().post("/api/ask/stream", json={"text": "chuva no pátio vazio"}).text)[-1]
        self.assertEqual([(p["event_id"], p["work_id"], p["page_num"], p["printed_page"]) for p in answer["passages"]], [(None, 78, 3, "41")])
        self.assertIn("A chuva caía", answer["passages"][0]["quote"])
        client().delete("/api/ask/history")


if __name__ == "__main__":
    unittest.main()
