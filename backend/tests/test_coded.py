"""Codes and citations together: the maps limited to a code, who is cited in each theme, and what is taken from it."""

import io
import zipfile
from unittest import mock

from app import db
from app.services import coded, excerpts, held, primary_sources
from tests import files
from tests.test_checking import CheckingCase

PRADO, LIMA, NUNES, HALE = files.AUTHORS[:4]


class CodedCase(CheckingCase):
    """The book whose notes cite one author each: 1 to 3 on the first page, 4 to 6 on the second."""

    def setUp(self):
        super().setUp()
        self.first = self.mark("FILE0020", "número 1 trata", codes=["formação/jovens"])
        self.second = self.mark("FILE0020", "número 2 trata", codes=["formação"], comment="Ver depois")
        self.third = self.mark("FILE0020", "número 4 trata", num=2, codes=["formação/jovens", "jornada"])
        self.silent = self.mark("FILE0020", "Livro 3 do som", num=5, codes=["silêncio"])
        self.mark("FILE0020", "número 5 trata", num=2)

    def names(self, ids):
        return [c["cited_author_name"] for c in self.citations() if c["id"] in ids]

    def themes(self, **params):
        return self.call("GET", "/api/maps/themes?" + "&".join(f"{k}={v}" for k, v in params.items()))

    def archive(self, name, text, keeper="Arquivo Nacional"):
        """Makes a citation one of a primary source."""
        with db.db_session() as conn:
            conn.execute("UPDATE citation_events SET cited_kind = 'archive', cited_author_name = ?, cited_title = ?, origins_json = '[]' WHERE citing_work_id = ? AND cited_author_name = ?", (keeper, text, self.id, name))


class TestLimits(CodedCase):
    def test_the_citations_of_a_code_and_of_those_under_it(self):
        with db.db_session() as conn:
            found = {code: self.names(coded.events(conn, code)) for code in ("formação", "formação/jovens", "jornada", "silêncio", "formaç")}
            self.assertIsNone(coded.events(conn, ""))
            self.assertEqual(coded.events(conn, "formação", {0}), set())
        self.assertEqual(found, {"formação": [PRADO, LIMA, HALE], "formação/jovens": [PRADO, HALE], "jornada": [HALE], "silêncio": [], "formaç": []})

    def test_every_map_takes_a_code(self):
        with db.db_session() as conn:
            conn.execute("UPDATE works SET year = 2001 WHERE id = ?", (self.id,))
        ages = self.call("GET", "/api/maps/ages?code=formação")
        self.assertEqual([[y["year"] for y in w["years"]] for w in ages["works"]], [[1981, 1982, 1984]])
        self.assertEqual(ages["reviewed"], {"citations": 3, "checked": 0})
        whole, book = (self.call("GET", f"/api/maps/book/{self.id}?split=paginas{more}") for more in ("", "&code=formação"))
        self.assertEqual([c["title"] for c in book["chapters"]], [c["title"] for c in whole["chapters"]], "a chapter without the theme is still there")
        self.assertEqual(([c["count"] for c in book["chapters"]], book["total"], len(book["columns"])), ([2, 1, 0, 0], 3, 3))
        author = self.call("GET", f"/api/works/{self.id}")["people"][0]["id"]
        self.assertEqual(self.call("GET", f"/api/universe/{author}?code=jornada")["summary"]["total_events"], 1)
        self.assertEqual(self.call("GET", f"/api/ledger/{author}?target_author_name={PRADO}&code=jornada")["total_events"], 0)
        self.assertEqual(self.call("GET", f"/api/ledger/{author}?target_author_name={HALE}&code=jornada")["total_events"], 1)

    def test_many_codes_added_up_or_crossed(self):
        cases = {
            ("formação", "jornada"): ([PRADO, LIMA, HALE], [HALE]),
            ("formação/jovens", "jornada"): ([PRADO, HALE], [HALE]),
            ("formação", "formação/jovens"): ([PRADO, LIMA, HALE], [PRADO, HALE]),  # one with the code below has both
            ("jornada", "silêncio"): ([HALE], []),
            ("jornada", "jornada", ""): ([HALE], [HALE]),
            ("jornada", "nenhum"): ([HALE], []),
        }
        with db.db_session() as conn:
            for codes, (some, every) in cases.items():
                with self.subTest(codes=codes):
                    self.assertEqual(self.names(coded.events(conn, codes)), some)
                    self.assertEqual(self.names(coded.events(conn, codes, every=True)), every)
            self.assertEqual(coded.events(conn, ["formação"]), coded.events(conn, "formação"))
            self.assertEqual(coded.events(conn, ["formação"], every=True), coded.events(conn, "formação"))
            self.assertIsNone(coded.events(conn, ["", ""]))

    def test_every_address_takes_many_codes(self):
        with db.db_session() as conn:
            conn.execute("UPDATE works SET year = 2001 WHERE id = ?", (self.id,))
        author = self.call("GET", f"/api/works/{self.id}")["people"][0]["id"]
        addresses = {
            "/api/maps/ages?": lambda r: r["reviewed"]["citations"],
            f"/api/maps/book/{self.id}?": lambda r: r["total"],
            "/api/maps/themes?": lambda r: r["reviewed"]["citations"],
            f"/api/universe/{author}?": lambda r: r["summary"]["total_events"],
            f"/api/ledger/{author}?target_author_name={HALE}&": lambda r: r["total_events"],
            "/api/excerpts?": lambda r: r["total"],
        }
        expected = {  # each address with one code, with either of two, with both, and with none
            "code=jornada": (1, 1, 1, 1, 1, 1), "code=jornada&code=formação": (3, 3, 3, 3, 1, 4), "code=jornada&code=formação&match=and": (1, 1, 1, 1, 1, 1), "code=jornada&match=and": (1, 1, 1, 1, 1, 1),
        }
        for codes, counts in expected.items():
            self.assertEqual(tuple(count(self.call("GET", address + codes)) for address, count in addresses.items()), counts, codes)
        self.assertEqual(self.call("GET", "/api/maps/ages?code="), self.call("GET", "/api/maps/ages"), "an empty code is none")
        self.call("GET", "/api/maps/ages?code=jornada&match=xor", status=422)

    def test_codes_with_what_is_asked_of_the_citations(self):
        with db.db_session() as conn:
            conn.execute("UPDATE works SET year = 2001 WHERE id = ?", (self.id,))
            conn.execute("UPDATE citation_events SET stance = 'cites', review = '' WHERE citing_work_id = ?", (self.id,))
            for name, stance, review in ((PRADO, "criticizes", "confirmed"), (LIMA, "criticizes", ""), (HALE, "builds_on", "corrected"), (NUNES, "criticizes", "confirmed")):
                conn.execute("UPDATE citation_events SET stance = ?, review = ? WHERE citing_work_id = ? AND cited_author_name = ? AND cited_title LIKE 'Livro%'", (stance, review, self.id, name))
        author = self.call("GET", f"/api/works/{self.id}")["people"][0]["id"]

        def cited(query):
            # Whom each address says is cited: all must agree.
            themes = self.themes_of(query)
            found = {n for n in (PRADO, LIMA, NUNES, HALE) if self.call("GET", f"/api/ledger/{author}?target_author_name={n}&{query}")["total_events"]}
            self.assertEqual({c["label"] for c in self.call("GET", f"/api/maps/book/{self.id}?{query}")["columns"]} & {PRADO, LIMA, NUNES, HALE}, found, query)
            self.assertEqual({n["name"] for n in self.call("GET", f"/api/universe/{author}?{query}")["nodes"]} & {PRADO, LIMA, NUNES, HALE}, found, query)
            self.assertLessEqual({r["label"] for r in themes["rows"]}, found, query)
            return found

        self.assertEqual(cited("code=formação&reviewed=true"), {PRADO, HALE})
        self.assertEqual(cited("code=formação&stance=criticizes"), {PRADO, LIMA})
        self.assertEqual(cited("code=formação&stance=criticizes&reviewed=true"), {PRADO})
        self.assertEqual(cited("code=formação&code=jornada&match=and&reviewed=true"), {HALE})
        self.assertEqual(cited("code=formação&code=jornada&match=and&stance=criticizes"), set())
        self.assertEqual(cited("stance=criticizes&reviewed=true"), {PRADO, NUNES}, "without a code, also what no highlight has")
        self.assertEqual(self.call("GET", "/api/maps/ages?code=formação&reviewed=true")["reviewed"], {"citations": 2, "checked": 2})
        self.assertEqual(self.call("GET", "/api/maps/ages?code=formação&reviewed=true&year_from=2002")["reviewed"]["citations"], 0)

        t = self.themes_of("stance=builds_on")
        self.assertEqual(([(c["key"], len(c["ids"])) for c in t["columns"]], t["citing"], t["highlights"], t["lost"]), ([("formação", 1), ("jornada", 1)], 1, 5, 1))
        t = self.themes_of("stance=criticizes")
        self.assertEqual([s["key"] for s in t["silent"]], ["jornada", "silêncio"], "a theme without such citations is not hidden")
        for table in ("matrix", "together"):
            self.assertEqual(self.call("GET", f"/api/maps/{table}?reviewed=true&stance=criticizes"), self.call("GET", f"/api/maps/{table}"), "these count highlights")

    def themes_of(self, query):
        return self.call("GET", f"/api/maps/themes?{query}")

    def test_the_network_has_only_the_works_the_code_ties(self):
        other = self.work("THES0001")["id"]
        with db.db_session() as conn:
            conn.execute("UPDATE citation_events SET cited_work_id = ? WHERE citing_work_id = ? AND cited_author_name IN (?, ?)", (other, self.id, PRADO, NUNES))
        net = self.call("GET", "/api/maps/network?code=formação")
        self.assertEqual(({n["id"] for n in net["nodes"]}, [len(e["ids"]) for e in net["edges"]]), ({self.id, other}, [1]))
        self.assertEqual([n["id"] for n in self.call("GET", "/api/maps/network?code=jornada")["nodes"]], [self.id])

    def test_an_archive_is_known_by_the_whole_book(self):
        """The box is cited alone in the passage, and it is elsewhere in the book that its archive is named."""
        self.archive(PRADO, "Henneberry Papers, box 3", "Henneberry Papers")
        self.archive(NUNES, "Henneberry Papers, Library of Congress", "Henneberry Papers")
        tree = self.call("GET", "/api/maps/sources?code=formação")["tree"]
        self.assertEqual((tree[0]["count"], tree[0]["children"][0]["label"]), (1, "Library of Congress"))
        passage = self.call("GET", "/api/excerpts?code=formação/jovens")["groups"][0]["items"][0]
        self.assertIn("Library of Congress", passage["cites"])


class TestThemes(CodedCase):
    def cells(self, table):
        return {r["label"]: {table["columns"][c["column"]]["key"]: len(c["ids"]) for c in r["cells"]} for r in table["rows"]}

    def test_from_the_first_codes_down(self):
        t = self.themes()
        self.assertEqual([(c["key"], c["highlights"]) for c in t["columns"]], [("formação", 4), ("jornada", 1)])
        self.assertEqual(self.cells(t), {PRADO: {"formação": 1}, LIMA: {"formação": 1}, HALE: {"formação": 1, "jornada": 1}})
        self.assertEqual((t["silent"], t["highlights"], t["citing"], t["lost"]), ([{"key": "silêncio", "highlights": 1}], 5, 3, 1), "one is in a file whose text does not have it")
        t = self.themes(code="formação")  # the code itself, for what is in none of those under it, and they
        self.assertEqual(self.cells(t), {PRADO: {"formação/jovens": 1}, LIMA: {"formação": 1}, HALE: {"formação/jovens": 1}})
        t = self.themes(code="formação/jovens", by="work")
        self.assertEqual([(r["label"], r["year"], r["detail"], r["works"]) for r in t["rows"]], [("Livro 1 do som", 1981, PRADO, 1), ("Livro 4 do som", 1984, HALE, 1)])
        self.assertEqual((len(t["columns"]), t["reviewed"]["citations"]), (1, 2))

    def test_the_codes_chosen_side_by_side(self):
        self.mark("FILE0020", "número 6 trata", num=2, codes=["outro"])
        t = self.themes(code="formação&code=jornada&code=silêncio")
        self.assertEqual([(c["key"], c["highlights"]) for c in t["columns"]], [("formação", 4), ("jornada", 1)])
        self.assertEqual(self.cells(t), {PRADO: {"formação": 1}, LIMA: {"formação": 1}, HALE: {"formação": 1, "jornada": 1}})
        self.assertEqual((t["highlights"], t["silent"], t["reviewed"]["citations"]), (5, [{"key": "silêncio", "highlights": 1}], 3), "a citation in two columns counts once")
        t = self.themes(code="formação&code=formação/jovens")
        self.assertEqual(self.cells(t), {PRADO: {"formação": 1, "formação/jovens": 1}, LIMA: {"formação": 1}, HALE: {"formação": 1, "formação/jovens": 1}})
        self.assertEqual(self.themes(code="jornada&code=nenhum")["silent"], [{"key": "nenhum", "highlights": 0}], "one without highlights is not hidden")

    def test_only_what_has_all_the_codes_chosen(self):
        t = self.themes(code="formação&code=jornada", match="and")
        self.assertEqual((self.cells(t), t["highlights"], t["lost"]), ({HALE: {"formação": 1, "jornada": 1}}, 1, 0))
        t = self.themes(code="jornada&code=silêncio", match="and")
        self.assertEqual((t["rows"], t["highlights"]), ([], 0))
        self.assertEqual(self.themes(code="formação", match="and"), self.themes(code="formação"), "one alone opens as ever")

    def test_every_number_leads_to_its_passages(self):
        for by in ("author", "work"):
            t = self.themes(by=by)
            for r in t["rows"]:
                self.assertEqual({i for c in r["cells"] for i in c["ids"]}, set(r["ids"]))
                self.assertEqual(len(self.call("POST", "/api/maps/passages", {"ids": r["ids"]})["passages"]), len(r["ids"]))

    def test_primary_sources(self):
        self.archive(PRADO, "Arquivo Nacional, Série Justiça, caixa 12")
        t = self.themes(by="primary")
        self.assertEqual([(r["label"], r["depth"], len(r["ids"])) for r in t["rows"]], [("Arquivo Nacional", 0, 1), ("Série Justiça", 1, 1)])
        self.assertEqual((t["citations"], self.names(t["rows"][0]["ids"])), ({"work": 2, "primary": 1}, ["Arquivo Nacional"]))
        self.assertNotIn("Arquivo Nacional", self.cells(self.themes()))

    def test_what_only_has_an_author_is_not_left_out(self):
        with db.db_session() as conn:
            conn.execute("UPDATE citation_events SET cited_source_id = NULL, cited_work_id = NULL, cited_zotero_key = '', cited_title = 'Prado (1981)' WHERE citing_work_id = ? AND cited_author_name = ?", (self.id, PRADO))
        self.assertIn(PRADO, self.cells(self.themes()))

    def test_a_highlight_that_is_not_in_the_text_is_counted(self):
        with db.db_session() as conn:
            conn.execute("UPDATE highlights SET position_json = '{}' WHERE id = ?", (self.first["id"],))
        t = self.themes()
        self.assertEqual((t["lost"], t["highlights"], PRADO in self.cells(t)), (2, 5, False))


class TestPlacesKept(CodedCase):
    def test_a_place_is_worked_out_once_until_something_changes(self):
        self.themes()
        with mock.patch.object(held, "load_pages", side_effect=AssertionError):
            self.assertEqual(len(self.themes()["rows"]), 3)
        self.call("PATCH", f"/api/highlights/{self.first['id']}", {"passage": self.passage("número 3 trata")})
        self.assertEqual({r["label"] for r in self.themes()["rows"]}, {NUNES, LIMA, HALE})
        self.read()  # another reading of the text
        with mock.patch.object(held, "load_pages", side_effect=held.load_pages) as load:
            self.assertEqual({r["label"] for r in self.themes()["rows"]}, {NUNES, LIMA, HALE})
        load.assert_called_once()

    def passage(self, words):
        at = self.page("FILE0020")["text"].index(words)
        return {"start": [1, at], "end": [1, at + len(words)]}


class TestTaken(CodedCase):
    def test_a_fichamento_by_code(self):
        found = self.call("GET", "/api/excerpts?code=formação")
        items = found["groups"][0]["items"]
        self.assertEqual([(i["text"], i["comment"], i["cites"]) for i in items], [
            ("número 1 trata", "", "Ana Prado, Livro 1 do som (1981)"), ("número 2 trata", "Ver depois", "Bento Lima, Livro 2 do som (1982)"), ("número 4 trata", "", "David Hale, Livro 4 do som (1984)"),
        ])
        ids = [i["id"] for i in items]
        for cites in (True, False):
            r = self.export({"title": "Formação", "ids": ids, "cites": cites})
            self.assertEqual("Bento Lima, Livro 2 do som (1982)." in r, cites)
            self.assertIn("Ver depois", r)

    def export(self, body):
        from tests.test_api import client

        r = client().post("/api/excerpts/export", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        return zipfile.ZipFile(io.BytesIO(r.content)).read("word/document.xml").decode()

    def test_the_passages_of_a_code_say_what_they_cite(self):
        found = self.call("POST", "/api/codes/passages", {"every": ["jornada"]})
        self.assertEqual([i["cites"] for i in found["groups"][0]["items"]], ["David Hale, Livro 4 do som (1984)"])

    def test_the_names_of_what_is_cited(self):
        def said(kind, author, title, year=0, path=()):
            return excerpts.cited_as({"cited_kind": kind, "cited_author_name": author, "cited_title": title, "cited_year": year}, path)

        self.assertEqual(said("work", "Mendes", "Mendes (2004)", 2004), "Mendes (2004)")
        self.assertEqual(said("work", "James McPherson", "The U.S. army: a history", 1990), "James McPherson, The U.S. army (1990)")
        self.assertEqual(said("newspaper", "O Globo", "O Globo, August 14, 1874, 2.", 1874), "O Globo (1874)")
        self.assertEqual(said("law", "Legislação", "Art. 1º da Lei de 18 de agosto de 1831.", 1831), "Art. 1º da Lei de 18 de agosto de 1831")
        path = primary_sources.path_of("archive", "AN", "Arquivo Nacional, Série Justiça, caixa 12.")
        self.assertEqual(said("archive", "AN", "AN", 1870, path), "Arquivo Nacional, Série Justiça, Caixa 12")

    def test_evidence_from_a_code(self):
        h = self.call("POST", "/api/hypotheses", {"title": "Os maestros eram formados"})
        url = f"/api/hypotheses/{h['id']}"
        put = self.call("POST", f"{url}/highlights", {"ids": [self.first["id"]], "side": "contradicts"})
        self.assertEqual((len(put["added"]), put["already"]), (1, 0))
        put = self.call("POST", f"{url}/highlights", {"ids": [self.first["id"], self.second["id"], self.third["id"]], "side": "supports", "origin": "formação"})
        self.assertEqual((len(put["added"]), put["already"]), (2, 1), "one the user put on the other side stays there")
        now = put["hypothesis"]
        self.assertEqual([(e["quote"], e["comment"], e["origin"], e["work_id"], e["highlight_id"]) for e in now["supports"]],
                         [("número 2 trata", "Ver depois", "formação", self.id, self.second["id"]), ("número 4 trata", "", "formação", self.id, self.third["id"])])
        # With a citation filed beside them, and one of the highlights gone.
        self.call("POST", f"{url}/evidence", {"event_id": self.citations()[0]["id"], "side": "supports"})
        self.call("DELETE", f"/api/highlights/{self.third['id']}")
        now = next(x for x in self.call("GET", "/api/hypotheses") if x["id"] == h["id"])
        self.assertEqual([(e["quote"][:14], e.get("highlight_id")) for e in now["supports"][:2]], [("número 2 trata", self.second["id"]), ("número 4 trata", None)])
        now = self.call("POST", f"{url}/highlights/remove", {"highlights": put["added"]})
        self.assertEqual((len(now["supports"]), len(now["contradicts"])), (1, 1))
        self.call("POST", f"{url}/highlights", {"ids": [999999], "side": "supports"}, status=404)
        self.call("DELETE", url)
