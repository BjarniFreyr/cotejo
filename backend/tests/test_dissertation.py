"""The dissertation as a whole: the folder it is read from, the people of each chapter, and what each chapter rests on."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import db
from app.services import dissertation, manuscript, people
from tests import corpus, files
from tests.corpus import PALCO, TEATROS, STAGE
from tests.test_api import client

REFERENCES = [
    ("Heading1", "Referências"),
    ("", "PRADO, Ana. Maestros do palco. Recife: Massangana, 1998."),
    ("", "HALE, David. Comedy on Stage. London: Verso, 1990."),
    ("", "MOTA, Rui da. O camarim. Rio de Janeiro: Vozes, 1970."),
]
FILL = ("", "Este parágrafo só dá tamanho ao capítulo, com palavras comuns que não dizem nada de ninguém e não citam obra alguma. " * 3)


class WholeCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.addCleanup(self.forget)
        off = mock.patch.object(manuscript, "zotero_index", return_value=None)
        off.start()
        self.addCleanup(off.stop)

    def forget(self):
        with db.db_session() as conn:
            conn.execute("DELETE FROM app_settings WHERE key = ?", (dissertation.KEY,))
            for table in ("collection_works", "collections", "vocabulary"):
                conn.execute(f"DELETE FROM {table}")

    def write(self, name, *paragraphs, notes=()):
        (self.folder / name).write_bytes(files.chapter([p if isinstance(p, tuple) else ("", p) for p in paragraphs], notes))

    def call(self, url="", method="GET", body=None, status=200):
        r = client().request(method, f"/api/dissertation{url}", json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def use(self):
        return self.call(method="PUT", body={"folder": str(self.folder)})


class TestFolder(WholeCase):
    def names(self, told):
        return [c["name"] for c in told["chapters"]]

    def test_the_files_in_the_order_of_the_chapters(self):
        for name in ("Conclusão", "Capítulo 10", "Capítulo 2", "Introdução", "Referências"):
            self.write(f"{name}.docx", *(REFERENCES if name == "Referências" else [("Heading1", name), FILL]))
        (self.folder / "~$Capítulo 2.docx").write_bytes(b"open in Word")
        told = self.use()
        self.assertEqual([f["name"][:-5] for f in told["files"]], ["Introdução", "Capítulo 2", "Capítulo 10", "Conclusão", "Referências"])
        self.assertEqual((self.names(told), told["references"], told["files"][-1]["chapters"]), (["Introdução", "Capítulo 2", "Capítulo 10", "Conclusão"], 3, 0))
        told = self.call(method="PUT", body={"order": ["Conclusão.docx"], "off": ["Capítulo 2.docx"]})
        self.assertEqual(self.names(told), ["Conclusão", "Introdução", "Capítulo 10"])

    def test_a_folder_that_cannot_be_used(self):
        self.assertIn("Não há nenhum documento", self.call(method="PUT", body={"folder": str(self.folder)}, status=400)["detail"])
        self.assertIn("Não encontrei", self.call(method="PUT", body={"folder": str(self.folder / "x")}, status=400)["detail"])
        self.assertEqual(self.call()["folder"], "")
        self.assertEqual(self.call("/people")["people"], [])

    def test_a_file_that_cannot_be_read_does_not_stop_the_others(self):
        self.write("1.docx", ("Heading1", "Os teatros"), FILL)
        (self.folder / "2.docx").write_bytes(b"nada")
        told = self.call(method="PUT", body={"folder": f'"{self.folder}"'})  # as Windows copies it
        self.assertEqual((self.names(told), bool(told["files"][0]["error"]), bool(told["files"][1]["error"])), (["Os teatros"], False, True))

    def test_it_follows_what_is_saved_and_changes_nothing(self):
        self.write("1.docx", ("Heading1", "Os teatros"), FILL)
        before = (self.folder / "1.docx").read_bytes()
        first = self.use()
        self.assertEqual((self.folder / "1.docx").read_bytes(), before)
        self.assertEqual(self.call()["version"], first["version"])
        self.write("1.docx", ("Heading1", "Os palcos"), FILL, FILL)
        again = self.call()
        self.assertEqual(self.names(again), ["Os palcos"])
        self.assertNotEqual(again["version"], first["version"])

    def test_the_whole_text_in_one_file(self):
        self.write("tudo.docx", ("TOC1", "Introdução 5"), ("Heading1", "Introdução"), FILL, ("Heading1", "Os teatros"), FILL, "Segundo Prado (1998).", *REFERENCES)
        self.assertEqual([(c["name"], c["citations"]) for c in self.use()["chapters"]], [("Introdução", 0), ("Os teatros", 1)])

    def test_what_was_said_of_the_example_stays_there(self):
        self.write("1.docx", ("Heading1", "Os teatros"), FILL)
        example = self.folder / "example"
        example.mkdir()
        shutil.copy(self.folder / "1.docx", example)
        before, dissertation.EXAMPLE = dissertation.EXAMPLE, example
        self.addCleanup(setattr, dissertation, "EXAMPLE", before)
        self.call(method="PUT", body={"folder": str(example)})
        self.assertTrue(self.call()["is_example"])
        self.call("/people", "POST", {"name": "Joaquim Nabuco", "what": "known"})
        self.use()
        with db.db_session() as conn:
            self.assertEqual(dissertation.choices(conn)["known"], [])


class TestPeople(WholeCase):
    def people(self, *chapters, notes=()):
        for n, paragraphs in enumerate(chapters, 1):
            self.write(f"{n}.docx", ("Heading1", f"Capítulo {n}"), *paragraphs, FILL, *REFERENCES, notes=notes)
        self.use()
        return {p["name"]: p for p in self.call("/people")["people"]}

    def test_who_is_a_person(self):
        found = self.people([
            "O general Osório partiu do Rio de Janeiro. O visconde de Taunay ficou. O soldado Zeferino fugiu da Guerra do Paraguai com José Mariano.",
            "Segundo Prado, a Companhia de Fiação do Estado de Minas era pobre (Hale, 1990). O Ministro da Guerra negou.^1^",
        ], notes=["O tenente Barroso discordou."])
        self.assertEqual(set(found), {"Osório", "visconde de Taunay", "Zeferino", "José Mariano", "Ana Prado"})
        self.assertEqual([n for n, p in found.items() if p["is_author"]], ["Ana Prado"])

    def test_introduced_or_not(self):
        found = self.people([
            "O historiador João Lima escreveu. Pedro Alves, tenente do Exército, leu. José Dias (1849-1910) morreu.",
            "Manuel Reis chegou cedo. Para Antônio Souza, o som era outro. Francisco Pinto saiu. O tenente Francisco Pinto voltou.",
        ])
        self.assertEqual({n: (p["told_at"], p["told"]) for n, p in found.items()}, {
            "João Lima": (0, "role"), "Pedro Alves": (0, "after"), "José Dias": (0, "dates"), "Manuel Reis": (-1, ""), "Antônio Souza": (-1, ""), "Francisco Pinto": (1, "role"),
        })

    def test_one_person_by_the_surname_in_other_chapters(self):
        found = self.people(["O general Joaquim Osório partiu."], ["Nada aqui."], ["Osório voltou."], ["Osório ficou."])
        p = found["Joaquim Osório"]
        self.assertEqual((p["total"], sorted(p["counts"].values()), p["first"], [r["at"] for r in p["returns"]]), (3, [1, 1, 1], "1.docx", [1]))
        places = self.call(f"/people/places?key={p['key']}")
        self.assertEqual([(x["chapter"], x["hit"]) for x in places], [("1.docx", "Joaquim Osório"), ("3.docx", "Osório"), ("4.docx", "Osório")])

    def test_what_the_user_says(self):
        self.people(["Manuel Reis chegou. O velho Quincas riu, e Quincas saiu."])
        say = lambda name, what, on=True: self.call("/people", "POST", {"name": name, "what": what, "on": on})
        say("Quincas", "added")
        say("manuel reis", "known")
        data = self.call("/people")
        found = {p["name"]: p for p in data["people"]}
        self.assertEqual((found["Quincas"]["total"], data["added"], bool(found["Manuel Reis"]["known"])), (2, ["Quincas"], True))
        say("manuel reis", "known", False)
        say("quincas", "hidden")
        found = {p["name"]: p for p in self.call("/people")["people"]}
        self.assertEqual((found["Manuel Reis"]["known"], bool(found["Quincas"]["hidden"])), ("", True))
        self.call("/people/places?key=ninguem", status=404)


class TestWords(WholeCase):
    def test_by_chapter(self):
        self.write("1.docx", ("Heading1", "Capítulo 1"), "Os operários de Londres. Um operário.^1^", FILL, notes=["Outro operário."])
        self.write("2.docx", ("Heading1", "Capítulo 2"), "Nada.", FILL)
        self.use()
        r = client().post("/api/vocabulary", json={"kind": "term", "name": "Operário", "variants": ["operário"]})
        self.assertEqual(r.status_code, 200, r.text)
        row = self.call("/words?kind=term")["rows"][0]
        self.assertEqual({k: n for k, n in row["counts"].items() if n}, {"1.docx": 2})
        self.assertEqual(self.call("/words?kind=term&notes=true")["rows"][0]["counts"]["1.docx"], 3)
        self.assertEqual(self.call("/words?kind=place")["rows"], [])
        places = self.call(f"/words/{row['id']}?notes=true")
        self.assertEqual([(g["chapter"], [(p["hit"], p["note"]) for p in g["places"]]) for g in places], [("1.docx", [("operários", 0), ("operário", 0), ("operário", 1)])])


class TestSupport(WholeCase):
    def setUp(self):
        super().setUp()
        self.write("1.docx", ("Heading1", "Capítulo 1"), "Um (PRADO, 1998, p. 3). Dois (PRADO, 1998, p. 5). Três, “os maestros do teatro voltavam sempre muito tarde” (HALE, 1990, p. 9).", "Quatro.^1^", FILL,
                   notes=["Arquivo Nacional. Série Justiça, XM 541, 1861."])
        self.write("2.docx", ("Heading1", "Capítulo 2"), "Segundo Rui da Mota (1970), sim. Também (LIMA, 2005) e (MOTA, 1970).", FILL, *REFERENCES)
        self.use()

    def works(self):
        self.data = self.call("/support")
        return {w["author"] or w["title"]: w for w in self.data["works"]}

    def test_the_weight_of_each_work(self):
        found = self.works()
        self.assertEqual({k: (w["place"], w["work_id"], w["citations"], w["quotes"]) for k, w in found.items()}, {
            "Ana Prado": ("here", PALCO, 2, 0), "David Hale": ("here", STAGE, 1, 1), "Bento Lima": ("here", TEATROS, 1, 0), "Rui da Mota": ("missing", None, 2, 0), "Arquivo Nacional": ("source", None, 1, 0),
        })
        self.assertEqual([p["page"] for p in found["Ana Prado"]["places"]], ["p. 3", "p. 5"])
        self.assertEqual(found["Ana Prado"]["places"][0]["hit"], "(PRADO, 1998, p. 3)")
        self.assertEqual([(s["name"], s["citations"], s["works"], s["most"]) for s in self.data["sections"]], [("Capítulo 1", 4, 3, 2), ("Capítulo 2", 3, 2, 2)])

    def test_the_collections_divide_the_whole(self):
        with db.db_session() as conn:
            for key, name, parent in (("R", "corpus", ""), ("A", "Brasil", "R"), ("B", "EUA", "R")):
                conn.execute("INSERT INTO collections (key, name, parent_key) VALUES (?, ?, ?)", (key, name, parent))
            for key, work in (("A", PALCO), ("A", TEATROS), ("B", STAGE), ("B", TEATROS), ("B", 3)):
                conn.execute("INSERT INTO collection_works (collection_key, work_id) VALUES (?, ?)", (key, work))
        found = self.works()
        self.assertEqual((self.data["divide"], {k: w["group"] for k, w in found.items()}), ("R", {"Ana Prado": "A", "David Hale": "B", "Bento Lima": "A+B", "Rui da Mota": "fora", "Arquivo Nacional": "fontes"}))
        self.assertEqual([g["label"] for g in self.data["groups"]], ["Brasil", "Brasil e EUA", "EUA", "Arquivos e jornais", "Fora do Cotejo"])
        self.assertEqual({g["key"]: (g["total"], [w["id"] for w in g["works"]]) for g in self.data["unused"]}, {"A": (2, []), "B": (3, [3])})
        self.call(method="PUT", body={"divide": "gone"})
        self.works()
        self.assertEqual(self.data["divide"], "R")

    def test_what_was_coded_and_not_used(self):
        with db.db_session() as conn:
            doc = db.insert_row(conn, "documents", {"work_id": STAGE, "source": "upload", "path": "h.pdf", "format": "pdf", "is_main": 0, "status": "read"})
            self.addCleanup(self.drop, doc)
            ids = [db.insert_row(conn, "highlights", {
                "document_id": doc, "zotero_key": f"DISS{n}", "kind": "highlight", "text": text, "page_num": n, "page_label": label, "tags_json": json.dumps(["cod: som/volta"]),
            }) for n, (text, label) in enumerate([("Uma página citada.", "9"), ("Eis que os maestros do teatro voltavam sempre muito tarde, dizia.", "30"), ("Isto ninguém usou ainda.", "31")], 1)]
        found = self.call("/support/codes?code=som")
        self.assertEqual((found["total"], found["used"], [(w["id"], w["used"], w["left"], w["cited"]) for w in found["works"]]), (3, 2, [(STAGE, ids[:2], ids[2:], 1)]))
        found = self.call("/support/codes?code=som&chapter=2.docx")
        self.assertEqual((found["used"], found["works"][0]["cited"]), (0, 0))

    def drop(self, doc):
        with db.db_session() as conn:
            conn.execute("DELETE FROM documents WHERE id = ?", (doc,))


@unittest.skipUnless(dissertation.EXAMPLE.is_dir(), "there are no example chapters here")
class TestExample(WholeCase):
    def test_the_example_shows_something_in_every_part(self):
        told = self.call(method="PUT", body={"folder": str(dissertation.EXAMPLE)})
        self.assertEqual((len(told["chapters"]), [f["error"] for f in told["files"]]), (4, [""] * 5))
        found = self.call("/people")["people"]
        self.assertTrue({"role", "after", ""} <= {p["told"] for p in found})
        self.assertTrue(any(p["returns"] for p in found))
        data = self.call("/support")
        self.assertTrue(any(s["citations"] >= data["lean"] and s["most"] * 2 >= s["citations"] for s in data["sections"]))
        self.assertTrue(any(s["words"] >= 300 and not s["citations"] for s in data["sections"]))


if __name__ == "__main__":
    unittest.main()
