"""Taking closed works to MAXQDA. The PDFs are made by the user's own program, which these tests need in its folder."""

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

from app import db
from app.services import codes, maxqda
from tests.test_checking import CheckingCase

FAKE_REMAP = """
import csv, sys
from pathlib import Path
def main(argv):
    print("to be hidden")
    project, mapa, *more = argv
    if more[0] == "--saida":
        Path(more[1]).write_bytes(b"copy")
    if "refuse" in project:
        sys.exit("O MAXQDA ainda está aberto.")
    report = Path(mapa).with_name("remap_pendencias.csv")
    with open(report, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f, delimiter=";").writerows([["tipo", "documento", "pagina", "codigos", "trecho"], ["grifo sem segmento no MAXQDA", "Livro", "1", "som", "um trecho"]])
    counts = dict.fromkeys(("matched", "created", "memos_created", "memos_preserved", "groups_created", "docs_grouped", "unmatched_count", "orphans_count"), 1)
    return {**counts, "up_to_date": False, "sqlite_ok": "broken" not in project, "dst": Path(more[1] if more[1:] else project), "report_csv": report, "backup_path": None if more[1:] else Path("antes.mqda")}
"""


class TestComment(unittest.TestCase):
    def test_what_is_cited_gives_way_and_the_comment_of_the_user_does_not(self):
        def said(comment, cites, page="7"):
            return maxqda.comment_of({"comment": comment, "cites": cites, "page": page})

        self.assertEqual((said("ver", "A; B"), said("", "A"), said("ver", ""), said("", "")), ("ver — Cita: A; B", "Cita: A", "ver", ""))
        many = said("ver", "; ".join(f"Autora {n}, Um título" for n in range(60)))
        self.assertLessEqual(len(f"p. 7 — {many}"), maxqda.COMMENT)
        self.assertRegex(many, r"^ver — Cita: Autora 0, Um título; .* \(e mais \d+\)$")
        self.assertEqual(said("x" * 600, "A; B"), "x" * 600 + " — Cita 2 obras")


@unittest.skipUnless((maxqda.TOOL / "zotero2qdpx.py").is_file(), "plugin_maxqda is not on this computer")
class TestMaxqda(CheckingCase):
    def setUp(self):
        super().setUp()
        for name, value in (("FOLDER", Path(tempfile.mkdtemp(dir=db.DATA_DIR))), ("_apart", lambda work, task: work(task))):
            change = mock.patch.object(maxqda, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.open()

    def close(self, work=None):
        for c in self.citations(work):
            self.call("POST", f"/api/citations/{c['id']}/confirm")
        self.settle()
        self.call("PUT", f"/api/works/{work or self.id}/closed", {"closed": True})

    def state(self):
        """The works in each group, with the reason."""
        found = self.call("GET", "/api/maxqda")
        return {g: {w["id"]: w["why"] for w in found[g]} for g in ("new", "changed", "same", "open") if found[g]}

    def export(self, *works, **more):
        self.call("POST", "/api/maxqda", {"works": works or [self.id], **more})
        for _ in range(500):
            if not (now := self.call("GET", "/api/maxqda/progress"))["running"]:
                break
            time.sleep(0.02)
        return now["error"] or self.call("GET", "/api/maxqda")["exports"][0]

    def written(self, export):
        work = Path(export["folder"]) / "_trabalho"
        return [json.loads((work / name).read_text("utf-8")) for name in (maxqda.MAP, maxqda.META)]

    def test_a_closed_work_goes_with_codes_memos_comments_and_citations(self):
        with db.db_session() as conn:
            codes.create(conn, "som", "#3b82f6", "Tudo o que é do som")
            codes.create(conn, "terra")
        h = self.mark("FILE0020", "número 1 trata do trabalho em cena,\ncomo mostrou Prado", codes=["som/trabalho", "jornada"], comment="ver depois")
        self.mark("FILE0020", "Livro 3 do som", num=5, codes=["som"])
        self.assertEqual(self.state()["open"][self.id], "ainda não foi fechada")
        self.call("POST", "/api/maxqda", {"works": [self.id]}, status=400)
        self.close()
        self.assertEqual(self.state()["new"], {self.id: ""})

        done = self.export()
        self.assertEqual(([d["marks"] for d in done["documents"]], done["problems"], done["replaced"], done["applied"], done["there"]), ([2], [], [], None, True))
        name = done["documents"][0]["name"]
        with pymupdf.open(Path(done["folder"]) / f"{name}.pdf") as pdf:
            notes = [(page.number, a.info["content"], page.get_textbox(a.rect)) for page in pdf for a in page.annots()]
        self.assertEqual([n[0] for n in notes], [0, 4])
        self.assertRegex(notes[0][1], r"^ver depois — Cita: Ana Prado, .*\(1981\)$")
        self.assertIn("trabalho em cena", notes[0][2])

        entries, meta = self.written(done)
        first = next(e for e in entries if e["texto"] == h["text"])
        self.assertEqual((first["documento"], first["paginas"], first["codigos"], first["comentario"]), (name, [1], ["jornada", "som/trabalho"], notes[0][1]))
        self.assertEqual(first["cores_codigo"], {"som": "#3b82f6"})
        known = {c["caminho"]: (c["cor"], c["memo"], c["usado"]) for c in meta["codigos"]}
        self.assertEqual((known["som"], known["terra"]), (("#3B82F6", "Tudo o que é do som", True), (None, "", False)))
        self.assertLess(list(known).index("som"), list(known).index("som/trabalho"), "a parent first")
        about = meta["documentos"][0]
        self.assertEqual((about["documento"], about["ris_ty"]), (name, "BOOK"))
        self.assertTrue(about["ris_au"] and about["ris_ti"])
        self.assertNotIn("terra", {c["caminho"] for c in self.written(self.export(unused=False))[1]["codigos"]})

    def test_a_second_time_there_is_nothing_to_do_until_something_changes(self):
        h = self.mark("FILE0020", "como mostrou Prado", codes=["som"])
        self.close()
        first = self.export()
        self.assertEqual(self.state().get("same"), {self.id: ""})
        self.sync()
        self.read()
        self.assertEqual(self.state().get("same"), {self.id: ""}, "synchronising and reading again change nothing")
        self.call("PATCH", f"/api/highlights/{h['id']}", {"color": "#ff6666"})
        self.close()
        self.assertEqual(self.state().get("same"), {self.id: ""}, "the colour does not go")

        def changed(expected, *call):
            self.call(*call)
            self.settle()
            self.assertIn(self.id, self.state()["open"], "it reopened")
            self.close()
            self.assertEqual(self.state()["changed"], {self.id: expected})
            return self.export()

        again = changed("1 trecho ou comentário mudou", "PATCH", f"/api/highlights/{h['id']}", {"comment": "ver"})
        self.assertEqual(again["replaced"], [d["name"] for d in first["documents"]], "what to delete in MAXQDA")
        self.assertEqual(again["documents"], first["documents"], "with the same name")
        changed("1 trecho mudou de código", "POST", "/api/highlight-codes", {"ids": [h["id"]], "add": ["outro"]})
        ana = next(c for c in self.citations() if c["cited_author_name"] == "Ana Prado")
        changed("1 trecho mudou no que cita", "PATCH", f"/api/citations/{ana['id']}", {"cited_title": "Outro livro"})
        self.mark("FILE0020", "Livro 3 do som", num=5, codes=["som"])
        self.close()
        self.assertEqual(self.state()["changed"], {self.id: "1 trecho novo"})

    def test_renaming_a_code_keeps_it_closed_but_it_has_to_go_again(self):
        self.mark("FILE0020", "como mostrou Prado", codes=["som"])
        self.close()
        self.export()
        codes.rename("som", "oceano")
        self.settle()
        self.assertEqual(self.state()["changed"], {self.id: "1 trecho mudou de código"})

    def test_an_epub_goes_as_a_pdf_and_what_is_not_found_is_said(self):
        thesis = self.work("THES0001")["id"]
        self.read(thesis, "FILE0021")
        self.mark("FILE0021", "parágrafo 2. A segunda", codes=["som"])
        lost = self.mark("FILE0021", "parágrafo 3. A segunda", codes=["som"])
        self.close(thesis)
        converted = Path(tempfile.mkdtemp(dir=db.DATA_DIR)) / "c.pdf"
        with pymupdf.open() as pdf:
            pdf.new_page()
            pdf.new_page().insert_text((50, 80), "Primeira frase do parágrafo 2. A segunda cita outra pessoa.")
            pdf.save(converted)
        tool = maxqda._load(str(maxqda.TOOL), "zotero2qdpx")
        with mock.patch.object(tool, "find_ebook_convert", return_value="calibre"), mock.patch.object(tool, "convert_epub", return_value=converted):
            done = self.export(thesis)
        self.assertEqual([(p["highlight_id"], p["work_id"]) for p in done["problems"]], [(lost["id"], thesis)])
        self.assertEqual([(e["paginas"], e["pagina_impressa"]) for e in self.written(done)[0]], [([2], "22")], "the page to cite is that of the book")

    def test_a_book_that_fails_leaves_the_others_and_is_still_to_go(self):
        thesis = self.work("THES0001")["id"]
        self.read(thesis, "FILE0021")
        self.mark("FILE0020", "como mostrou Prado", codes=["som"])
        self.mark("FILE0021", "parágrafo 2. A segunda", codes=["som"])
        self.close()
        self.close(thesis)
        tool = maxqda._load(str(maxqda.TOOL), "zotero2qdpx")
        with mock.patch.object(tool, "find_ebook_convert", side_effect=SystemExit("--calibre")):
            done = self.export(self.id, thesis)
            self.assertEqual([d["work_id"] for d in done["documents"]], [self.id])
            self.assertIn("Não encontrei o Calibre", done["problems"][0]["what"])
            self.assertEqual((self.state()["same"], self.state()["new"]), ({self.id: ""}, {thesis: ""}))
            folders = len(list(maxqda.FOLDER.iterdir()))
            self.assertIn("Nenhuma obra pôde ser exportada", self.export(thesis))
        self.assertEqual(len(list(maxqda.FOLDER.iterdir())), folders, "nothing is left of one that failed")

    def test_the_group_is_a_collection_chosen_or_followed_and_never_another(self):
        with db.db_session() as conn:
            for table in ("collection_works", "collections", "zotero_collections"):
                conn.execute(f"DELETE FROM {table}")
            conn.executemany("INSERT INTO collections (key, name, parent_key) VALUES (?, ?, ?)", [("A", "projeto", None), ("B", "corpus", "A"), ("C", "lendo", None), ("D", "agora", "C")])
            conn.executemany("INSERT INTO collection_works (collection_key, work_id) VALUES (?, ?)", [("A", self.id), ("B", self.id), ("D", self.id)])
            self.assertEqual([maxqda._group(conn, self.id, c) for c in ("", "A", "C", "B")], ["", "projeto/corpus", "lendo/agora", "projeto/corpus"])
            conn.execute("INSERT INTO zotero_collections (key, name) VALUES ('A', 'projeto')")
            self.assertEqual(maxqda._group(conn, self.id, ""), "projeto/corpus")

    def test_giving_the_codes_to_a_project(self):
        self.mark("FILE0020", "como mostrou Prado", codes=["som"])
        self.close()
        done = self.export()
        folder = Path(tempfile.mkdtemp(dir=db.DATA_DIR))
        (folder / "remapear_mx.py").write_text(FAKE_REMAP, "utf-8")
        project, refused, broken = (folder / f"{name}.mqda" for name in ("tese", "refuse", "broken"))
        project.write_bytes(b"x")
        refused.write_bytes(b"x")
        broken.write_bytes(b"x")
        url = f"/api/maxqda/{done['id']}/apply"
        with mock.patch.object(maxqda, "TOOL", folder):
            r = self.call("POST", url, {"project": str(project)})
            copy = folder / "tese_remapeado.mqda"
            self.assertEqual((r["matched"], r["project"], r["backup"], [x["trecho"] for x in r["left"]]), (1, str(copy), "", ["um trecho"]))
            copy.write_bytes(b"what the user did in it")
            for source, expected in ((project, "tese_remapeado_2.mqda"), (copy, "tese_remapeado_3.mqda")):
                self.assertEqual(self.call("POST", url, {"project": str(source)})["project"], str(folder / expected))
            self.assertEqual(copy.read_bytes(), b"what the user did in it", "a copy never goes over another")
            self.assertEqual(self.call("POST", url, {"project": f'"{project}"', "in_place": True})["backup"], "antes.mqda")
            self.assertIn("ainda está aberto", self.call("POST", url, {"project": str(refused)}, status=400)["detail"])
            self.assertIn("com defeito", self.call("POST", url, {"project": str(broken)}, status=400)["detail"])
            self.assertEqual([*folder.glob("refuse_*"), *folder.glob("broken_*")], [], "nothing is left of one that failed")
            self.assertIn(str(project.resolve()), [p["path"] for p in self.call("GET", "/api/maxqda/projects")])
        self.assertEqual(self.call("GET", "/api/maxqda")["exports"][0]["applied"]["project"], str(project))
        for wrong in ("tese.mqda", str(folder / "remapear_mx.py"), str(folder / "nada.mqda")):
            self.call("POST", url, {"project": wrong}, status=400)
        self.call("POST", "/api/maxqda/999/apply", {"project": str(project)}, status=400)
