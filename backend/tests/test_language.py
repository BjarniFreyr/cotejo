"""The program in English: every text it says is in the list, and what is not its own stays as it is."""

import ast
import json
import re
import sqlite3
import unittest
from pathlib import Path

from app import language
from app.english import ENGLISH
from app.services import finder, primary_sources
from app.services.citations.references import PRIMARY_LABELS
from app.services.vocabulary import STARTERS
from app.services.zotero_sync import FIELDS
from tests import corpus
from tests.test_api import client

APP = Path(__file__).resolve().parents[1] / "app"
# Raised for who writes the program, or passed on from another one.
NOT_SAID = {"{}", "error", "closed", "disabled", "permission"}


def _texts(node: ast.AST) -> list:
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.JoinedStr):
        return ["".join(str(v.value) if isinstance(v, ast.Constant) else "{}" for v in node.values)]
    if isinstance(node, ast.IfExp):
        return _texts(node.body) + _texts(node.orelse)
    return []


def said() -> dict:
    """What is raised, and what is given to `say`, with where it is."""
    found = {}
    for file in APP.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                given = [*node.exc.args, *(k.value for k in node.exc.keywords)]
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("say", "exact") and node.args:
                given = [node.args[0]]
            else:
                continue
            for text in (t for g in given for t in _texts(g)):
                found.setdefault(text, f"{file.name}:{node.lineno}")
    return found


class LanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def setUp(self):
        self.addCleanup(language.use, "pt")

    def test_everything_said_is_in_english(self):
        # A text raised in English is a mistake of who calls, and is not for the user.
        missing = {t: at for t, at in said().items() if t not in ENGLISH and t not in NOT_SAID and re.search(r"[À-ÿ]|\b(?:o|a|os|as|de|do|da|não|um|uma)\b", t)}
        self.assertEqual(missing, {})
        for text in [*PRIMARY_LABELS.values(), *primary_sources.KINDS.values(), *primary_sources.VAGUE - {"Diary", "Journal Entry", "Log Entry", "Diary Entry", "Letter"}, *FIELDS.values(), *STARTERS["term"], *STARTERS["place"]]:
            self.assertIn(text, ENGLISH)

    def test_both_have_the_same_holes(self):
        for portuguese, english in ENGLISH.items():
            self.assertEqual(portuguese.count("{}"), len(language.HOLE_RE.findall(english)), portuguese)

    def test_portuguese_is_left_as_it_is(self):
        self.assertEqual(language.say("Só em {}", "Teatro"), "Só em Teatro")
        self.assertEqual(language.say("Obra não encontrada."), "Obra não encontrada.")

    def test_what_was_stored_is_said_in_english(self):
        language.use("en")
        for portuguese, english in {
            "Nota de rodapé 12 · autor e ano: autor e ano de uma referência da obra": "Footnote 12 · author and year: author and year of a reference in the work",
            "Nota de rodapé sem número · ABNT": "Footnote with no number · ABNT",
            "Nota 3 · fonte primária (jornal) · título e data": "Note 3 · primary source (newspaper) · title and date",
            "No texto · op. cit.: única obra do autor citada antes": "In the text · op. cit.: the author's only work cited before",
            "Nota 5 · ibidem: a última citação, 3 notas antes · citada por meio de Ana Costa, Título não lido": "Note 5 · ibidem: the last citation, 3 notes before · cited through Ana Costa, Título não lido",
            "Nota 7 · bibliografia, sobrenome, nome, no meio da frase": "Note 7 · bibliography, surname, first name, in mid-sentence",
            "Nota 9 · lida pela IA e aceita por você": "Note 9 · read by the AI and accepted by you",
            "Falta o ponto final. Falta a data de acesso. Você tem outra edição, de 1901.": "The final full stop is missing. The date of access is missing. You have another edition, of 1901.",
            "Citação: (Costa, 1990). No arquivo, o trecho está na p. 12.": "Citation: (Costa, 1990). In the file, the passage is on p. 12.",
            "Você tem a obra original no acervo, em edição de 1901. O trecho citado está na p. 3 do PDF do original.":
                "You have the original work in the library, in an edition of 1901. The passage cited is on p. 3 of the PDF of the original.",
            "Não consegui ler o arquivo: O PDF não tem essa página.": "I could not read the file: The PDF does not have that page.",
            "HTTP 500 — something else": "HTTP 500 — something else",
        }.items():
            self.assertEqual(language.say(portuguese), english)

    def test_only_the_fields_of_the_program_change(self):
        language.use("en")
        told = language.told({"title": "Relatórios", "works": [{"explanation": "No texto", "section_name": "Introdução", "quote_passage": "No texto"}], "error": ""})
        self.assertEqual(told, {"title": "Relatórios", "works": [{"explanation": "In the text", "section_name": "Introduction", "quote_passage": "No texto"}], "error": ""})

    def test_archives_and_newspapers_keep_their_names(self):
        language.use("en")
        rows = [
            {"id": n, "citing_work_id": 1, "cited_kind": kind, "cited_author_name": name, "cited_title": raw, "cited_year": year, "review": "", "raw": raw}
            for n, (kind, name, raw, year) in enumerate([
                ("newspaper", "Justiça", "Justiça, 3 maio 1890", 1890),
                ("report", "Ministério da Justiça", "Relatório do Ministério da Justiça, 1871", 1871),
                ("archive", "Arquivo Nacional", "Arquivo Nacional, Série Justiça, caixa 12", 0),
                ("archive", "Papéis de um ator", "Papéis de um ator", 0),
            ])
        ]
        tree = {n["label"]: [c["label"] for c in n["children"]] for n in primary_sources.tree(rows)}
        self.assertEqual(tree["Newspapers and magazines"], ["Justiça"])
        self.assertEqual(tree["Reports"], ["Justice"])
        self.assertIn("No archive indicated", tree["Archives and collections"])
        self.assertIn("Série Justiça", json.dumps(primary_sources.tree(rows), ensure_ascii=False))

    def test_the_library_is_searched_in_both(self):
        for q in ("autor:costa ano:1850 a 1870", "author:costa year:1850 to 1870"):
            with self.subTest(q):
                self.assertEqual([t.field for t in finder.parse(q)], ["author", "year"])


class FirstLanguageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def begun(self, works: int, accepted: str) -> str:
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.executescript("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT); CREATE TABLE works (id INTEGER)")
        conn.executemany("INSERT INTO works VALUES (?)", [(n,) for n in range(works)])
        self.addCleanup(language.use, "pt")
        first = language.begin(conn, accepted)
        self.assertEqual(language.begin(conn, "fr"), first)  # chosen once
        return first

    def test_a_new_library_follows_the_browser(self):
        self.assertEqual(self.begun(0, "en-GB,en;q=0.9"), "en")
        self.assertEqual(self.begun(0, "pt-BR,pt;q=0.9,en;q=0.8"), "pt")
        self.assertEqual(self.begun(0, ""), "pt")

    def test_one_already_begun_stays_in_portuguese(self):
        self.assertEqual(self.begun(1, "en-US"), "pt")

    def test_the_setting_changes_the_answers(self):
        self.addCleanup(language.use, "pt")
        api = client()
        self.addCleanup(api.post, "/api/settings", json={"language": "pt"})
        self.assertEqual(api.get("/api/works/999999").json()["detail"], "Obra não encontrada.")
        self.assertEqual(api.post("/api/settings", json={"language": "en"}).json()["language"], "en")
        self.assertEqual(api.get("/api/works/999999").json()["detail"], "Work not found.")
        self.assertEqual(api.get("/api/bootstrap").json()["language"], "en")
        self.assertEqual(client(Host="example.com").get("/api/bootstrap").json()["detail"], "The program only answers on this computer.")
        self.assertEqual(api.post("/api/settings", json={"language": "fr"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
