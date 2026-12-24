"""Pages with positions, the reader's endpoints, and corrections that outlive a new reading."""

import json
import tempfile
import unittest
from pathlib import Path

import pymupdf

from app import db
from app.services import documents
from app.services.epub import read_epub
from app.services.ingestor import parse_document, store_reading
from app.services.pages import Page, flow, pack_words, passage_text, unpack_words
from app.services.pdf import read_pdf
from tests import corpus, files
from tests.test_api import client


def saved(content: bytes, suffix: str) -> Path:
    file = Path(tempfile.mkdtemp()) / f"livro{suffix}"
    file.write_bytes(content)
    return file


class TestPages(unittest.TestCase):
    def test_words_know_their_text_and_place(self):
        page = read_pdf(saved(files.book(), ".pdf"))["pages"][0]
        self.assertIn("como mostrou Prado.1", page.text)
        marker = next(w for w in page.words if w.sup)
        before = page.words[page.words.index(marker) - 1]
        self.assertEqual((page.text[marker.start:marker.end], page.text[before.start:before.end]), ("1", "Prado."))
        self.assertAlmostEqual(marker.x0, before.x1, delta=1)
        self.assertEqual([w[:2] for w in unpack_words(pack_words(page.words))], [w[:2] for w in page.words])

    def test_printed_numbers_come_from_the_running_heads(self):
        pages = read_pdf(saved(files.pdf_pages([["Capa"], ["Abertura", "a"], ["8 Título", "b"], ["Título 9", "c"], ["10 Título", "d"], ["Título 11", "e 1998"]]), ".pdf"))["pages"]
        self.assertEqual([p.printed for p in pages], ["", "7", "8", "9", "10", "11"])
        self.assertEqual([p.text[p.body_start:p.body_end] for p in pages[2:]], ["b", "c", "d", "e 1998"])

    def test_a_head_of_many_lines_and_the_mark_of_a_site_are_not_of_the_text(self):
        doc = pymupdf.open()
        for n in range(1, 13):
            page = doc.new_page(width=420, height=600)
            lines = ["Revista do Palco, Recife, v. 2", "ISSN 0000-0000", "Os maestros e a cortina", "Ana Prado", *([f"Dia {n}"] if n in (5, 6, 7) else []), f"A cena {'abcdefghijkl'[n - 1] * 5} abre.", *(f"{word} {'abcdefghijkl'[n - 1] * 4}." for word in ("Todos entram", "Todos saem", "Fecha a cortina")), str(n + 20)]
            for i, line in enumerate(lines):
                page.insert_text((40, 50 + 16 * i), line, fontsize=10)
            page.insert_text((410, 500), "Downloaded from https://example.org/palco by a library of the theatre on 2 January 2020" + " and kept" * 5, fontsize=6, rotate=90)
        pages = read_pdf(saved(doc.tobytes(), ".pdf"))["pages"]
        for n, p in enumerate(pages, 1):
            body = p.text[p.body_start:p.body_end]
            self.assertTrue(body.startswith(f"Dia {n}\nA cena" if n in (5, 6, 7) else "A cena") and body.endswith(f"Fecha a cortina {'abcdefghijkl'[n - 1] * 4}."), body)
            self.assertEqual(p.printed, str(n + 20))

    def test_the_licence_at_the_foot_of_an_article_is_not_of_the_text(self):
        doc = pymupdf.open()
        page = doc.new_page(width=420, height=600)
        for i in range(12):
            page.insert_text((40, 50 + 14 * i), f"Linha {i} do texto que abre a cena", fontsize=10)
        page.insert_text((40, 520), "Revista do Palco © 2019", fontsize=7)
        page.insert_text((40, 529), "Distributed under a Creative Commons licence", fontsize=7)
        p = read_pdf(saved(doc.tobytes(), ".pdf"))["pages"][0]
        self.assertTrue(p.text[p.body_start:p.body_end].endswith("Linha 11 do texto que abre a cena"), p.text)

    def test_a_rotated_page_is_measured_as_it_is_seen(self):
        page = read_pdf(saved(files.pdf_pages([["Palavra"]], rotation=90), ".pdf"))["pages"][0]
        w = page.words[0]
        self.assertEqual((page.width, page.height), (600, 420))
        self.assertTrue(w.y1 - w.y0 > w.x1 - w.x0 and w.x0 > 500, w)

    def test_running_text_remembers_where_it_came_from(self):
        pages = [Page(1, "Cabeça 1\nO paga\xad\nmento de guarda\u2010\nlivros em 1840-\n1850 foi", body_start=9), Page(2, "2 Cabeça\nviolento.", body_start=9)]
        f = flow(pages)
        self.assertEqual(f.text, "O pagamento de guarda-livros em 1840-1850 foi violento.")
        for word in ("mento", "1850", "violento"):
            page, offset = f.position(f.text.index(word))
            self.assertTrue(pages[page - 1].text[offset:].startswith(word))
            self.assertEqual(f.index((page, offset)), f.text.index(word))
        a, b = f.interval(f.text.index("foi"), len(f.text))
        self.assertEqual(passage_text(pages, a, b), "foi violento.")

    def test_a_locked_or_damaged_file_is_explained(self):
        with self.assertRaisesRegex(ValueError, "danificado"):
            read_pdf(saved(b"%PDF-1.4 cut short", ".pdf"))
        with self.assertRaisesRegex(ValueError, "EPUB"):
            read_epub(saved(b"PK", ".epub"))


class TestEpub(unittest.TestCase):
    def test_text_format_and_linked_notes(self):
        book = read_epub(saved(files.linked_book(), ".epub"))
        page = book["pages"][0]
        self.assertEqual(page.text.split("\n")[:2], ["O palco", "Primeira frase do parágrafo 1. A segunda cita Ana Prado.1 Fim."])
        self.assertEqual({page.text[a:b] for a, b, kind in page.format["marks"] if kind == "i"}, {"segunda"})
        self.assertEqual([o[:3] for o in book["outline"]], [(1, "Capítulo do palco", 1), (1, "Notas", 2)])
        self.assertEqual([n.number for n in book["notes"]], list("123456"), "the links back from the notes are not calls")
        n = book["notes"][1]
        self.assertEqual(book["pages"][1].text[n.start[1]:n.end[1]], "Bento Lima, Livro 2 do som (Rio: Editora, 1982), 5.")
        self.assertEqual(page.printed_at(page.text.index("Bento")), "“Capítulo do palco”, § 3")

    def test_printed_pages_when_the_file_tells_them(self):
        page = read_epub(saved(files.linked_book(page_breaks=True), ".epub"))["pages"][0]
        self.assertEqual([page.printed_at(page.text.index(name)) for name in ("Ana", "Bento")], ["21", "22"])


class ReaderCase(unittest.TestCase):
    def setUp(self):
        corpus.load()
        r = self.call("POST", "/api/ingest/pdf", files={"file": ("livro.pdf", files.book(), "application/pdf")}, data={"title": "Os maestros do palco", "authors": "Rui Sá", "year": "2001"})
        self.id = r["work_id"]
        self.assertEqual(r["citation_extraction"]["events_created"], 10)
        self.addCleanup(lambda: self.call("DELETE", f"/api/works/{self.id}"))
        self.doc = self.work()["documents"][0]["id"]

    def call(self, method, url, body=None, status=200, **more):
        r = client().request(method, url, json=body, **more) if body is not None else client().request(method, url, **more)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def work(self):
        return self.call("GET", f"/api/works/{self.id}")

    def cited(self, name):
        return next(c for c in self.work()["citations"] if c["cited_author_name"] == name)

    def names(self):
        return sorted(c["cited_author_name"] for c in self.work()["citations"])

    def read_again(self, content=None):
        with db.db_session() as conn:
            file = documents.resolve_document(conn, conn.execute("SELECT * FROM documents WHERE id = ?", (self.doc,)).fetchone())
        if content:
            file.write_bytes(content)
        self.call("POST", f"/api/works/{self.id}/reextract")

    def become_epub(self):
        """The work gets an EPUB in the place of its PDF: `linked_book`, whose six citations are of the first six authors."""
        with db.db_session() as conn:
            pdf = documents.resolve_document(conn, conn.execute("SELECT * FROM documents WHERE id = ?", (self.doc,)).fetchone())
            epub = pdf.rename(pdf.with_suffix(".epub"))
            self.addCleanup(epub.unlink, missing_ok=True)
            conn.execute("UPDATE documents SET format = 'epub', path = ? WHERE id = ?", (epub.relative_to(db.DATA_DIR).as_posix(), self.doc))
        self.read_again(files.linked_book())

    def shown(self, c):
        """What the positions of a citation point to."""
        text = self.call("GET", f"/api/documents/{self.doc}/pages/{c['start_page']}")["text"]
        return " ".join(text[c["start_pos"]:c["end_pos"]].split())


class TestReader(ReaderCase):
    def test_the_document_and_its_pages(self):
        d = self.call("GET", f"/api/documents/{self.doc}")
        self.assertEqual(([p["printed_page"] for p in d["pages"]], [o["title"] for o in d["outline"]], d["is_read"]), (["11", "12", "13", "14", "15"], ["Os maestros", "Notas"], True))
        page = self.call("GET", f"/api/documents/{self.doc}/pages/2")
        self.assertEqual([n["number"] for n in page["notes"]], ["4", "5", "6"])
        note = page["notes"][1]
        self.assertEqual(page["text"][note["marker_start"]:note["marker_end"]], "5")
        self.assertTrue(note["text"].startswith("Elisa Rocha"))
        image = client().get(f"/api/documents/{self.doc}/pages/2/image?width=300")
        self.assertEqual((image.status_code, image.headers["content-type"], image.content[:2]), (200, "image/jpeg", b"\xff\xd8"))
        self.call("GET", f"/api/documents/{self.doc}/pages/9/image", status=400)
        self.call("GET", "/api/documents/999", status=404)

    def test_every_citation_has_its_place(self):
        c = self.cited("Elisa Rocha")
        self.assertEqual((c["page_num"], c["printed_page"], c["confidence"], c["review"]), (2, "12", "high", ""))
        self.assertEqual(c["quote_passage"], "A frase de número 5 trata do trabalho em cena, como mostrou Rocha.")
        self.assertEqual(self.shown(c), c["quote_passage"])

    def test_a_book_whose_notes_are_comments_cites_in_the_text(self):
        with db.db_session() as conn:
            for comments, where in ((True, "in_text"), (False, "footnotes")):
                parsed = parse_document(saved(files.linked_book(comments=comments), ".epub"))
                self.assertEqual(store_reading(conn, self.id, self.doc, parsed)["events_created"], 6)
                self.assertEqual([r[0] for r in conn.execute("SELECT DISTINCT where_loc FROM citation_events WHERE citing_work_id = ?", (self.id,))], [where])

    def test_notes_that_nothing_in_the_text_calls(self):
        """An EPUB with its notes at the end, by chapter, with no number and no link."""
        parsed = parse_document(saved(files.unlinked_book(), ".epub"))
        notes = [n for n, _, _ in parsed["reading"].notes]
        self.assertEqual(len(notes), 20, "what comes under the next heading is not a note")
        self.assertEqual([n.section for n in notes[::5]], [f"{c}. Capítulo do palco {c}" for c in range(1, 5)])
        with db.db_session() as conn:
            store_reading(conn, self.id, self.doc, parsed)
            rows = [dict(r) for r in conn.execute("SELECT * FROM citation_events WHERE citing_work_id = ? ORDER BY id", (self.id,))]
        self.assertEqual({r["where_loc"] for r in rows}, {"footnotes"}, "the places in the list of pictures are not citations")
        r = next(r for r in rows if r["cited_title"].startswith("Livro 21"))
        self.assertEqual((r["quote_passage"], r["confidence"], r["page_num"]), ("Lima escreveu que “o som 21 não espera ninguém”.", "medium", 3))
        self.assertIn("trecho deduzido", r["explanation"])
        self.assertEqual([o["page"] for o in json.loads(r["origins_json"])], [6], "it is known by its note, as a new reading may place it better")
        unplaced = [r for r in rows if r["cited_title"].startswith("Papéis")]
        self.assertTrue(unplaced and all(r["confidence"] == "low" for r in unplaced))

    def test_a_bibliography_divided_by_chapters_is_not_notes(self):
        reading = parse_document(saved(files.unlinked_book(listed=True), ".epub"))["reading"]
        self.assertEqual((reading.notes, reading.mentions), ([], []))

    def test_suggestions(self):
        def titles(q):
            return [(s["title"], s["source"]) for s in self.call("GET", f"/api/works/{self.id}/suggestions?q={q}")]

        self.assertEqual(titles("hale comedy")[0], ("Comedy on Stage", "acervo"))
        self.assertEqual(titles("Livro 3 nunes 1983")[0], ("Livro 3 do som", "obra"))
        self.assertEqual(titles("zz"), [])


class TestCorrections(ReaderCase):
    def undo(self, edit, status=200):
        return self.call("POST", f"/api/corrections/{edit['edit_id']}/undo", status=status)

    def test_corrections_survive_a_new_reading(self):
        ids = {c["cited_author_name"]: c["id"] for c in self.work()["citations"]}
        self.call("POST", f"/api/citations/{ids['Ana Prado']}/confirm")
        self.call("POST", f"/api/citations/{ids['Bento Lima']}/reject")
        changed = self.call("PATCH", f"/api/citations/{ids['Carla Nunes']}", {"cited_work_id": corpus.STAGE})["changed"][0]
        self.assertEqual((changed["cited_author_name"], changed["cited_title"], changed["cited_thinker_id"], changed["review"]), ("David Hale", "Comedy on Stage", corpus.HALE, "corrected"))
        self.call("PATCH", f"/api/citations/{ids['Fábio Dias']}", {"cited_author_name": "Fabiana Dias", "cited_title": "Outro", "cited_year": 1999})
        before = self.work()["citations"]
        self.assertEqual(len(before), 9)

        self.read_again()
        after = self.work()["citations"]
        keep = ("cited_author_name", "cited_title", "review", "start_page", "start_pos", "end_pos", "note_text")
        self.assertEqual([[c[k] for k in keep] for c in after], [[c[k] for k in keep] for c in before])
        kept = {c["id"] for c in after}
        self.assertTrue({ids["Ana Prado"], ids["Carla Nunes"], ids["Fábio Dias"]} <= kept, "a reviewed citation keeps its id")
        self.assertTrue(all(c["note_id"] for c in after))
        self.assertEqual(len(self.search("Fabiana")), 1)

    def search(self, word):
        with db.db_session() as conn:
            return [r[0] for r in conn.execute("SELECT event_id FROM passages_fts WHERE passages_fts MATCH ? AND citing_work_id = ?", (word, self.id))]

    def test_and_also_a_different_file(self):
        """A new version of the file, with one page more and one sentence more: everything has moved."""
        rocha, lima = self.cited("Elisa Rocha"), self.cited("Bento Lima")
        self.call("POST", f"/api/citations/{rocha['id']}/confirm")
        self.call("POST", f"/api/citations/{lima['id']}/reject")
        self.read_again(files.book("Uma frase nova no começo do livro.", first_page=True))
        now = self.cited("Elisa Rocha")
        self.assertEqual((now["id"], now["review"], now["page_num"], now["printed_page"]), (rocha["id"], "confirmed", 3, "12"))
        self.assertEqual(self.shown(now), rocha["quote_passage"])
        self.assertEqual(self.names().count("Elisa Rocha"), 1)
        self.assertNotIn("Bento Lima", self.names())

    def test_a_passage_that_is_gone_is_kept_without_a_place(self):
        c = self.cited("Elisa Rocha")
        self.call("POST", f"/api/citations/{c['id']}/confirm")
        self.read_again(files.pdf_pages([["Outro livro, sem nada do primeiro, que fala de outras coisas."]]))
        now = self.work()["citations"]
        self.assertEqual([(x["id"], x["start_page"], x["quote_passage"]) for x in now], [(c["id"], 0, c["quote_passage"])])

    def test_resize_and_undo(self):
        c = self.cited("Elisa Rocha")
        text = self.call("GET", f"/api/documents/{self.doc}/pages/2")["text"]
        end = text.index("número 6") + len("número 6")
        url = f"/api/citations/{c['id']}/passage"
        edit = self.call("PUT", url, {"document_id": self.doc, "start": [2, c["start_pos"]], "end": [2, end]})
        self.assertEqual(edit["changed"][0]["quote_passage"], c["quote_passage"] + " A frase de número 6")
        self.assertEqual(self.search('"6 trata"').count(c["id"]), 0)
        self.call("PUT", url, {"document_id": self.doc, "start": [2, 50], "end": [2, 50]}, status=400)
        self.call("PUT", url, {"document_id": self.doc, "start": [2, 50], "end": [99, 5]}, status=400)
        self.read_again()
        self.assertEqual(self.cited("Elisa Rocha")["end_pos"], end)
        back = self.undo(edit)
        self.assertEqual((back["changed"][0]["end_pos"], back["changed"][0]["review"], back["undoable"]), (c["end_pos"], "", None))
        self.assertEqual(self.names(), sorted(files.AUTHORS))
        self.undo(edit, status=400)

    def test_split_merge_and_undo_in_order(self):
        c = self.cited("Elisa Rocha")
        middle = c["quote_passage"].index("trata") + c["start_pos"]
        split = self.call("POST", f"/api/citations/{c['id']}/split", {"at": [2, middle]})
        first, second = split["changed"]
        self.assertEqual((first["id"], first["quote_passage"], second["quote_passage"]), (c["id"], "A frase de número 5", "trata do trabalho em cena, como mostrou Rocha."))
        self.read_again()
        self.assertEqual(self.names().count("Elisa Rocha"), 2, "neither lost nor doubled")
        merged = self.call("POST", f"/api/citations/{first['id']}/merge", {"other_id": second["id"]})
        self.assertEqual((merged["changed"][0]["quote_passage"], merged["removed"]), (c["quote_passage"], [second["id"]]))
        self.assertIn("mais recente", self.undo(split, status=400)["detail"])
        self.assertEqual({r["id"] for r in self.undo(merged)["changed"]}, {first["id"], second["id"]})
        self.assertEqual(self.undo(split)["removed"], [second["id"]])
        self.assertEqual(self.names(), sorted(files.AUTHORS))

    def test_a_corrected_citation_whose_passage_left_the_text_takes_the_new_one(self):
        c = self.cited("Ana Prado")
        good = c["quote_passage"]
        self.call("PATCH", f"/api/citations/{c['id']}", {"cited_title": "Outro título"})
        with db.db_session() as conn:  # as when it was read, a note was taken for the text
            conn.execute("UPDATE citation_events SET quote_passage = 'Agradeço aos colegas do teatro.' WHERE id = ?", (c["id"],))
        self.read_again()
        now = [x for x in self.work()["citations"] if x["cited_author_name"] == "Ana Prado"]
        self.assertEqual([(x["id"], x["cited_title"], x["quote_passage"], x["start_page"]) for x in now], [(c["id"], "Outro título", good, c["start_page"])])

    def test_reject_and_undo_after_a_new_reading(self):
        c = self.cited("Bento Lima")
        edit = self.call("POST", f"/api/citations/{c['id']}/reject")
        self.assertEqual((edit["changed"], edit["removed"]), ([], [c["id"]]))
        self.read_again()
        self.assertNotIn("Bento Lima", self.names())
        self.assertEqual(self.undo(edit)["changed"][0]["id"], c["id"])
        self.read_again()
        self.assertEqual(self.names(), sorted(files.AUTHORS))

    def test_a_correction_can_go_to_every_citation_of_the_same_work(self):
        with db.db_session() as conn:
            conn.execute("UPDATE citation_events SET cited_author_name = 'X', cited_title = 'Y', cited_year = 0 WHERE citing_work_id = ? AND page_num = 2", (self.id,))
        c = self.cited("X")
        edit = self.call("PATCH", f"/api/citations/{c['id']}", {"cited_author_name": "Certo", "cited_title": "Livro", "cited_year": 1990, "stance": "criticizes", "everywhere": True})
        self.assertEqual((len(edit["changed"]), [r["stance"] == "criticizes" for r in edit["changed"]].count(True)), (3, 1))
        self.undo(edit)
        self.assertEqual(self.names().count("X"), 3)

    def test_create_and_a_later_reading_that_finds_it_too(self):
        c = self.cited("Elisa Rocha")
        with db.db_session() as conn:  # as if the program had missed it
            conn.execute("DELETE FROM citation_events WHERE id = ?", (c["id"],))
        body = {"document_id": self.doc, "start": [2, c["start_pos"]], "end": [2, c["end_pos"]], "cited_author_name": "Elisa Rocha", "cited_title": "Livro 5"}
        new = self.call("POST", f"/api/works/{self.id}/citations", body)["changed"][0]
        self.assertEqual((new["review"], new["quote_passage"], new["note_text"][:15], new["section_name"]), ("created", c["quote_passage"], "[5] Elisa Rocha", "Os maestros"))
        self.read_again()
        self.assertEqual([x["id"] for x in self.work()["citations"] if x["cited_author_name"] == "Elisa Rocha"], [new["id"]])
        self.call("POST", f"/api/works/{self.id}/citations", {**body, "cited_title": " "}, status=400)
        self.call("POST", f"/api/works/{corpus.PALCO}/citations", body, status=400)


if __name__ == "__main__":
    unittest.main()
