"""The citation engine on invented text: each step by itself, and small documents from end to end."""

import json
import unittest

from app import db, measure
from app.services import answers
from app.services.citations import author_date, identify, numeric
from app.services.citations.references import parse_note, split_references
from app.services.ingestor import ingest_bibtex_entries, parse_document
from tests import corpus, files
from tests.test_reader import ReaderCase, saved


def only(text):
    found = parse_note(text)
    assert len(found) == 1, found
    return found[0]


class TestReferences(unittest.TestCase):
    """The ways of writing a reference in a note."""

    def check(self, text, kind, authors, title, year):
        c = only(text)
        self.assertEqual((c.kind, c.authors, c.title, c.year), (kind, authors, title, year), text)

    def test_chicago(self):
        self.check("Joseph F. Kett, Rites of Passage: Adolescence in America, 1790 to the Present (New York: Basic Books, 1977), 50.",
                   "full", ["Joseph F. Kett"], "Rites of Passage: Adolescence in America, 1790 to the Present", 1977)
        self.check("See Carolyn Leffler and Sue Jones, Livingston County in the Civil War (Chillicothe: Livingston County Library, 2011).",
                   "full", ["Carolyn Leffler", "Sue Jones"], "Livingston County in the Civil War", 2011)
        article = only("Michael Grossman, “Who Gets the Land? Property, and the Rise of a Patriarchy,” Feminist Studies 9 (Summer 1983): 235–260.")
        self.assertEqual((article.title, article.year, article.container), ("Who Gets the Land? Property, and the Rise of a Patriarchy", 1983, "Feminist Studies"))
        self.check("Tony Ashworth, Trench Warfare, 1914–1918: The Live and Let Live System (London, 1980)",
                   "full", ["Tony Ashworth"], "Trench Warfare, 1914–1918: The Live and Let Live System", 1980)

    def test_abnt(self):
        self.check("MONTE, Álvaro Pereira do. A cidade das festas: trabalho e disciplina. Rio de Janeiro: Arquivo Nacional, 2001, p. 45.",
                   "full", ["Álvaro Pereira do Monte"], "A cidade das festas: trabalho e disciplina", 2001)
        self.check("MAMIGONIAN, Beatriz G.; RACINE, Karen (Org.). The Human Tradition. Lanham: Rowman, 2009.",
                   "full", ["Beatriz G. Mamigonian", "Karen Racine"], "The Human Tradition", 2009)

    def test_apa(self):
        self.check("Foucault, M. (1975). Surveiller et punir: Naissance de la prison. Paris: Gallimard.",
                   "full", ["M. Foucault"], "Surveiller et punir: Naissance de la prison", 1975)

    def test_short_forms(self):
        self.check("Kett, Rites of Passage, chap. 1.", "short", ["Kett"], "Rites of Passage", 0)
        self.check("Taunay, Diário do Exército, 1869–1870, p. 12.", "short", ["Taunay"], "Diário do Exército", 0)
        self.check("MARCÍLIO, op. cit., p. 73.", "short", ["Marcílio"], "", 0)
        for text in ("Ibid., 45.", "Idem, ibidem, p. 72.", "Ibid., Pg. 49."):
            self.assertEqual(only(text).kind, "ibid")

    def test_primary_sources(self):
        for text, kind, author in (
            ("John Gudgel to Hon. F.P. Blair, May 15, 1862, Addison Files, Box 49.", "letter", "John Gudgel"),
            ("“Query,” Star of the North, March 2, 1864, 2.", "newspaper", "Star of the North"),
            ("Jornal do Commercio, 23 de novembro de 1910, p. 2.", "newspaper", "Jornal do Commercio"),
            ("BRASIL. Lei nº 2.556, de 26 de setembro de 1874.", "law", "Legislação"),
            ("Commonwealth v. Cushing, 11 Mass. (1814), 67–71.", "court case", "Processos judiciais"),
            ("Arquivo Nacional, Série Justiça, IIM-657.", "archive", "Arquivo Nacional"),
        ):
            c = only(text)
            self.assertEqual((c.kind, c.primary_type, c.authors), ("primary", kind, [author]), text)
        # The shape of a letter (someone to someone), but it is a book.
        self.assertEqual(only("Augusto Tasso Fragoso, História da Guerra entre a Tríplice Aliança e o Paraguai, Imprensa do Exército, Rio de Janeiro, 1934, 5 v.").kind, "full")

    def test_apud_gives_the_two_works(self):
        for text in (
            "THOMPSON, E. P. A formação da classe operária. São Paulo: Paz e Terra, 1987 apud SILVA, Maria. História dos teatros. Recife: Massangana, 1999, p. 12.",
            "THOMPSON, E. P. A formação da classe operária. São Paulo: Paz e Terra, 1987. Apud SILVA, Maria. História dos teatros. Recife: Massangana, 1999, p. 12.",
        ):
            cited, where = parse_note(text)
            self.assertEqual((cited.title, where.title, cited.via), ("A formação da classe operária", "História dos teatros", where))

    def test_several_in_a_note_and_comments(self):
        two = parse_note("Daniel Scott Smith, “Parental Power,” Journal of Marriage 35 (1973): 31–35; and Ruth H. Bloch, “Changing Conceptions,” Signs 28 (2003): 1–20. This father was not exaggerating.")
        self.assertEqual([c.authors[0] for c in two], ["Daniel Scott Smith", "Ruth H. Bloch"])
        self.assertEqual(parse_note("Records on Ancestry.com show that two daughters had died in 1857 and 1860 and two sons in 1862."), [])
        self.assertEqual(len(split_references("James M. McPherson, Battle Cry of Freedom (New York: Oxford University Press, 1988), 12.")), 1)
        self.assertEqual(len(parse_note("Creighton, Rites and Passages, 12. See also N. A. M. Rodger, The Wooden World (Annapolis, 1984), 205.")), 2)


class TestInText(unittest.TestCase):
    def found(self, text):
        return [(m.citation.authors[0].split()[-1], m.citation.year) for m in author_date.find(text)]

    def test_author_and_date(self):
        self.assertEqual(self.found("Isso já foi dito (SILVA, 1999, p. 12)."), [("Silva", 1999)])
        self.assertEqual(self.found("Isso já foi dito (Silva; Souza, 2020, p. 3)."), [("Silva", 2020)])
        self.assertEqual(self.found("Segundo Thompson (1987, p. 12), havia uma cultura."), [("Thompson", 1987)])
        self.assertEqual(sorted(self.found("Os estudos (MELLO, 2001; REIS, 2005, p. 4) concordam.")), [("Mello", 2001), ("Reis", 2005)])

    def test_dates_that_cite_nothing(self):
        self.assertEqual(self.found("Morreu em Lisboa (1822). Em maio (1823), voltou. A guerra (1864-1870) acabou."), [])

    def test_numbers_in_brackets(self):
        text = "Como se sabe [3, 7-9], e de novo [2]. No ano [1888] não."
        self.assertEqual([number for _, _, number in numeric.find(text, range(1, 12))], [3, 7, 8, 9, 2])


LONG = "é o começo de uma linha do texto que tem o tamanho das outras"
WORDS = "cena luz fala palco voz ato cortina ponto figurino camarim plateia coxia bilhete ensaio corda".split()


def footnoted():
    """Two notes on each of twelve pages, the last line of which is almost the same in all."""
    pages = []
    for p in range(1, 13):
        first = 2 * p - 1
        body = [f"{WORDS[(p * 5 + n) % len(WORDS)].capitalize()} {LONG} {WORDS[(p + n) % len(WORDS)]}" for n in range(8)]
        body[2] += f" e nisto.^{first}^"
        body[5] += f" e aquilo.^{first + 1}^"
        pages.append((body, [
            f"{first} {files.AUTHORS[p % 10]}, Livro {p} do som (Rio: Editora, {1980 + p}), 10.",
            f"{first + 1} Ibidem, p. {p}." if p % 2 else f"{first + 1} {files.AUTHORS[(p + 1) % 10].split()[-1]}, op. cit., p. 4.",
        ]))
    return pages


class TestDocuments(ReaderCase):
    """From the file to the rows, through the API."""

    def setUp(self):
        super().setUp()
        self.read_again(files.footnoted_pdf(footnoted()))

    def rows(self, sql, *args):
        with db.db_session() as conn:
            return [tuple(r) for r in conn.execute(sql, args)]

    def test_footnotes(self):
        d = self.call("GET", f"/api/documents/{self.doc}")
        self.assertEqual((d["profile"]["systems"], d["profile"]["language"]), ({"footnote": 24}, "PT"))
        citations = self.work()["citations"]
        self.assertEqual(len(citations), 24)
        by_note = {c["note_text"].split("]")[0][1:]: c for c in citations}
        self.assertEqual((by_note["1"]["cited_title"], by_note["2"]["cited_title"]), ("Livro 1 do som", "Livro 1 do som"), "ibidem")
        self.assertEqual((by_note["2"]["page_num"], by_note["2"]["confidence"]), (1, "high"))
        self.assertTrue(self.shown(by_note["1"]).endswith("e nisto."))
        self.assertNotIn("Editora", by_note["2"]["quote_passage"], "the notes are not part of the text")
        page = self.call("GET", f"/api/documents/{self.doc}/pages/1")
        (page_num, start), (_, end) = page["notes"][0]["parts"][0]
        self.assertEqual((page_num, page["text"][start:end].split(",")[0]), (1, "Bento Lima"))

    def test_short_notes_that_repeat_are_not_page_numbers_or_running_feet(self):
        pages = [([f"{WORDS[(p * 5 + n) % len(WORDS)].capitalize()} {LONG} {WORDS[(p + n) % len(WORDS)]}" for n in range(8)], []) for p in range(12)]
        for p, (body, notes) in enumerate(pages):
            last = 2 * p + 2
            body[2] += f" e nisto.^{last - 1}^"
            body[5] += f" e aquilo.^{last}^"
            notes += [f"{last - 1} Arquivo Nacional. Série Justiça. XVIIM 4719.", f"{last} Ibidem." if p < 6 else f"{last} Arquivo Nacional. Série Justiça. XVIIM 4720."]
        self.read_again(files.footnoted_pdf(pages))
        self.assertEqual(self.rows("SELECT COUNT(*) FROM notes WHERE document_id = ?", self.doc), [(24,)])

    def test_a_note_with_an_asterisk_is_taken_out_of_the_text(self):
        pages = [([*body], [*notes]) for body, notes in footnoted()]
        pages[0][0][0] += "*"
        pages[0][1].insert(0, "* Agradeço aos colegas do teatro.")
        self.read_again(files.footnoted_pdf(pages))
        text, holes = self.rows("SELECT text, holes_json FROM pages WHERE document_id = ? AND page_num = 1", self.doc)[0]
        self.assertTrue(any(a <= text.index("* Agradeço") < b for a, b in json.loads(holes)), holes)
        self.assertEqual(self.rows("SELECT COUNT(*) FROM notes WHERE document_id = ?", self.doc), [(24,)], "it has no number, and is not counted")
        page = self.call("GET", f"/api/documents/{self.doc}/pages/1")
        self.assertEqual(page["holes"], json.loads(holes))
        self.assertEqual(len(page["body"]), 2)

    def test_the_numbers_a_scan_lost_are_read_in_the_picture(self):
        self.read_again(files.scanned(files.footnoted_pdf(footnoted())))
        rows = self.rows("SELECT number, marker_page, start_page FROM notes WHERE document_id = ? ORDER BY id", self.doc)
        self.assertEqual([n for n, _, _ in rows], [str(n) for n in range(1, 25)])
        self.assertEqual([marker for _, marker, _ in rows], [page for _, _, page in rows])
        by_note = {c["note_text"].split("]")[0][1:]: c for c in self.work()["citations"]}
        shown = self.shown(by_note["14"])
        self.assertTrue(shown.endswith("e aquilo.") and "nisto" not in shown, shown)
        self.assertEqual(by_note["14"]["confidence"], "high")

    def test_the_user_says_how_it_cites(self):
        self.call("PUT", f"/api/documents/{self.doc}/profile", {"systems": {"footnote": False}})
        self.read_again()
        d = self.call("GET", f"/api/documents/{self.doc}")
        self.assertEqual((d["profile"]["systems"], d["profile"]["unused"], self.work()["citations"]), ({}, {"footnote": 24}, []))
        self.call("PUT", f"/api/documents/{self.doc}/profile", {"systems": {"footnote": True}})
        self.read_again()
        self.assertEqual(len(self.work()["citations"]), 24)
        self.call("PUT", f"/api/documents/{self.doc}/profile", {"systems": {"outra": True}}, status=422)

    def test_one_record_for_each_source_and_a_work_imported_later(self):
        def cited():
            return self.rows("SELECT DISTINCT cited_work_id, s.work_id FROM citation_events e JOIN cited_sources s ON s.id = e.cited_source_id WHERE citing_work_id = ? AND cited_title = 'Livro 1 do som'", self.id)

        self.assertEqual(cited(), [(None, None)])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM cited_sources WHERE title = 'Livro 1 do som'"), [(1,)])
        with db.db_session() as conn:
            new = ingest_bibtex_entries(conn, "@book{lima81, author={Lima, Bento}, title={Livro 1 do som}, year={1981}}")["imported"][0]["work_id"]
            self.assertEqual(identify.relink(conn), 0, "a second time changes nothing")
        self.addCleanup(lambda: self.call("DELETE", f"/api/works/{new}"))
        self.assertEqual(cited(), [(new, new)])

    def test_correcting_to_a_primary_source(self):
        c = self.work()["citations"][0]
        now = self.call("PATCH", f"/api/citations/{c['id']}", {"cited_author_name": "Arquivo Nacional", "cited_title": "IIM-657", "cited_kind": "archive"})["changed"][0]
        self.assertEqual(self.rows("SELECT kind, author FROM cited_sources WHERE id = ?", now["cited_source_id"]), [("archive", "Arquivo Nacional")])
        self.read_again()
        self.assertEqual([x["cited_kind"] for x in self.work()["citations"] if x["id"] == c["id"]], ["archive"])

    def test_the_sample_and_the_measure(self):
        first = self.work()["sample"]
        self.assertEqual((len(first["ids"]), first["done"], first["total"]), (24, 0, 24))
        a, b, c, d = first["ids"][:4]
        self.call("POST", f"/api/citations/{a}/confirm")
        self.call("POST", f"/api/citations/{b}/reject")
        self.call("PATCH", f"/api/citations/{c}", {"cited_author_name": "Outra Pessoa", "cited_title": "Coisa bem diferente", "cited_year": 1950})
        now = self.work()["sample"]
        self.assertEqual((now["ids"], now["done"], now["total"]), ([i for i in first["ids"] if i != b], 3, 24), "the same ones, now with answers")

        result = next(r for r in measure.measure(workers=1).values() if r["title"] == "Os maestros do palco")
        self.assertEqual({k: result[k] for k in ("answers", "found", "identified", "not_citations", "still_there", "notes", "notes_expected")},
                         {"answers": 2, "found": 2, "identified": 1, "not_citations": 1, "still_there": 1, "notes": 24, "notes_expected": 24})
        self.assertEqual(len(self.work()["citations"]), 23, "measuring changes nothing")

    def test_measures_are_compared(self):
        one = {"answers": 10, "found": 9, "identified": 8, "notes": 100, "notes_expected": 100}
        self.assertEqual(measure.worse({"a": one}, {"a": one, "b": one}), {})
        self.assertIn("a", measure.worse({"a": {**one, "identified": 7}}, {"a": one}))


class TestAuthorDate(ReaderCase):
    def test_a_book_that_cites_in_the_text(self):
        refs = [f"{name.split()[-1].upper()}, {name.split()[0]}. Estudo {n} sobre o teatro. Rio: Editora, {1990 + n}." for n, name in enumerate(sorted(files.AUTHORS, key=lambda a: a.split()[-1]))]
        said = [f"Isto é sabido há muito ({r.split(',')[0]}, {r[-5:-1]}, p. {n + 3})." for n, r in enumerate(refs)]
        self.read_again(files.pdf_pages([[*said[:5]], [*said[5:]], ["Referências", *refs]]))
        citations = [c for c in self.work()["citations"]]
        self.assertEqual({(c["cited_author_name"], c["where_loc"], c["confidence"]) for c in citations}, {(a, "in_text", "high") for a in files.AUTHORS})
        self.assertTrue(all(c["cited_title"].startswith("Estudo") for c in citations))


class TestStore(ReaderCase):
    def test_apud_is_kept_in_both_citations(self):
        notes = [f"{n} SILVA, Ana. Livro {n} do som. Rio: Editora, {1980 + n} apud LIMA, Rui. Teatro {n}. Recife: Porto, {1990 + n}, p. 3." for n in range(1, 25)]
        pages = [([f"{WORDS[(p * 5 + i) % len(WORDS)].capitalize()} {LONG} {WORDS[(p + i) % len(WORDS)]}" + (f" e nisto.^{p + 1}^" if i == 3 else "") for i in range(8)], [notes[p]]) for p in range(24)]
        self.read_again(files.footnoted_pdf(pages))
        with db.db_session() as conn:
            rows = conn.execute(
                """SELECT e.cited_title, s.title FROM citation_events e LEFT JOIN cited_sources s ON s.id = e.via_source_id
                   WHERE citing_work_id = ? AND note_text LIKE '[7]%' ORDER BY e.id""", (self.id,)).fetchall()
        self.assertEqual([tuple(r) for r in rows], [("Livro 7 do som", "Teatro 7"), ("Teatro 7", None)])


if __name__ == "__main__":
    unittest.main()
