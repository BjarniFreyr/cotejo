"""The codes in tables: in each work and group of works, and with each other."""

from app import db
from app.services import groups, matrix
from tests import files
from tests.test_coded import CodedCase


class MatrixCase(CodedCase):
    """Two works have codes: the book of `CodedCase`, with four highlights, and another with one. The thesis, an EPUB, has none yet."""

    def setUp(self):
        super().setUp()
        self.thesis = self.work("THES0001")["id"]
        with db.db_session() as conn:
            self.other = conn.execute("SELECT d.work_id FROM highlights h JOIN documents d ON d.id = h.document_id WHERE h.tags_json LIKE '%\"cod:%' AND d.work_id != ?", (self.id,)).fetchone()[0]
            conn.execute("DELETE FROM collection_works")
            conn.execute("DELETE FROM collections")
            conn.executemany("INSERT INTO collections VALUES (?, ?, ?)", [("TOP", "projeto", None), ("STAGE", "2 som", "TOP"), ("LAND", "10 terra", "TOP"), ("EMPTY", "vazia", None)])
            conn.executemany("INSERT INTO collection_works VALUES (?, ?)", [("STAGE", self.id), ("TOP", self.other)])

    def across(self, **params):
        return self.ask("matrix", params)

    def together(self, **params):
        return self.ask("together", params)

    def ask(self, name, params):
        return self.call("GET", f"/api/maps/{name}?" + "&".join(f"{k}={v}" for k, vs in params.items() for v in (vs if isinstance(vs, list) else [vs])))

    def table(self, t):
        return {r["key"]: {t["columns"][c["column"]]["key"]: len(c["marks"]) for c in r["cells"]} for r in t["rows"]}

    def pairs(self, t):
        return {(t["rows"][c["row"]]["key"], t["rows"][c["column"]]["key"]): c["count"] for c in t["cells"]}


class TestAcross(MatrixCase):
    def test_the_works_in_the_columns(self):
        t = self.across()
        book, other = str(self.id), str(self.other)
        self.assertEqual(self.table(t), {"formação": {book: 3, other: 1}, "jornada": {book: 1}, "silêncio": {book: 1}})
        self.assertEqual({c["key"]: c["highlights"] for c in t["columns"]}, {book: 4, other: 1})
        self.assertEqual((t["highlights"], {w["id"] for w in t["works"]}), (5, {self.id, self.other}), "one with two codes counts once")

    def test_the_share_is_of_the_coded_highlights_of_the_column(self):
        shares = {(r["key"], c["column"]): c["share"] for r in self.across()["rows"] for c in r["cells"]}
        order = [c["key"] for c in self.across()["columns"]]
        book, other = order.index(str(self.id)), order.index(str(self.other))
        self.assertEqual((shares["formação", book], shares["jornada", book], shares["formação", other]), (0.75, 0.25, 1))
        few = self.across(code="jornada")
        self.assertEqual(few["rows"][0]["cells"][0]["share"], 0.25, "choosing codes changes the rows, and not what they are measured against")
        self.assertEqual(len(few["columns"]), 2, "a work without the code is still there")

    def test_the_level_of_the_rows(self):
        book = str(self.id)
        self.assertEqual(self.table(self.across(code="formação"))["formação/jovens"], {book: 2})
        self.assertEqual(self.table(self.across(code=["jornada", "nenhum"])), {"jornada": {book: 1}, "nenhum": {}})
        each = self.table(self.across(each="true"))
        self.assertEqual((set(each), each["formação/jovens"]), ({"formação", "formação/jovens", "jornada", "silêncio"}, {book: 2}))
        self.assertEqual(each["formação"][book], 1, "a code stands only for itself")
        self.assertEqual(set(self.table(self.across(each="true", code=["formação", "silêncio"]))), {"formação", "formação/jovens", "silêncio"})

    def test_the_groups_and_the_filters(self):
        first = self.across(by="collection")
        self.assertEqual([(c["key"], c["label"], c["highlights"], c["more"]) for c in first["columns"]], [("TOP", "projeto", 5, True)])
        inside = self.across(by="collection", collection="TOP")
        self.assertEqual([(c["key"], c["label"], c["highlights"]) for c in inside["columns"]], [("STAGE", "2 som", 4), ("", "Só em projeto", 1)])
        self.assertEqual([c["highlights"] for c in self.across(by="work", collection="STAGE")["columns"]], [4])
        self.assertEqual([(c["key"], c["label"]) for c in self.across(by="current")["columns"]], [("", "Sem corrente")])
        self.assertEqual(self.across(collection="EMPTY"), {"highlights": 0, "works": [], "columns": [], "rows": []})

    def test_the_works_by_current(self):
        with db.db_session() as conn:
            people = [r[0] for r in conn.execute("SELECT DISTINCT thinker_id FROM work_authors WHERE work_id = ?", (self.id,))]
            top = db.insert_row(conn, "schools", {"name": "Social", "slug": "x-social"})
            low = db.insert_row(conn, "schools", {"name": "Do trabalho", "slug": "x-trabalho", "parent_id": top})
            conn.execute("INSERT INTO school_members (school_id, thinker_id) VALUES (?, ?)", (low, people[0]))
            try:
                found = groups.groups(conn, "current", only={self.id, self.thesis})
                inside = groups.groups(conn, "current", str(top), {self.id})
            finally:
                conn.execute("DELETE FROM schools WHERE id IN (?, ?)", (low, top))
        self.assertEqual([(g["key"], g["works"], g["more"]) for g in found], [(str(top), [self.id], True), ("", [self.thesis], False)])
        self.assertEqual([g["label"] for g in inside], ["Do trabalho"])


class TestTogether(MatrixCase):
    def test_in_the_same_highlight(self):
        t = self.together()
        self.assertEqual(self.pairs(t), {("formação", "jornada"): 1})
        self.assertEqual(t["cells"][0]["marks"], [self.third["id"]])
        self.assertEqual(([r["count"] for r in t["rows"]], [(r["key"], r["count"]) for r in t["alone"]]), ([4, 1], [("silêncio", 1)]))
        self.assertEqual(self.pairs(self.together(each="true")), {("formação/jovens", "jornada"): 1})
        self.assertEqual(self.pairs(self.together(code=["formação/jovens", "jornada", "formação"])), {("formação", "formação/jovens"): 2, ("formação", "jornada"): 1, ("formação/jovens", "jornada"): 1})
        self.assertEqual(self.together(collection="EMPTY")["rows"], [])

    def test_on_the_same_page(self):
        self.assertEqual(self.pairs(self.together(each="true", near="page")), {("formação", "formação/jovens"): 1, ("formação/jovens", "jornada"): 1})
        self.mark("FILE0020", "número 3 trata", codes=["silêncio"])
        t = self.together(near="page")
        self.assertEqual(self.pairs(t), {("formação", "jornada"): 1, ("formação", "silêncio"): 1})
        marks = next(c["marks"] for c in t["cells"] if t["rows"][c["column"]]["key"] == "silêncio")
        self.assertEqual(len(marks), 3, "those of both codes on the page, and not those of other pages")
        self.assertEqual(len(self.pairs(self.together())), 1, "they are not in the same highlight")

    def test_a_page_of_an_epub_is_a_stretch_of_the_text(self):
        self.read(self.thesis, "FILE0021")
        a = self.mark("FILE0021", "parágrafo 2. A segunda", codes=["aqui"])
        b = self.mark("FILE0021", "parágrafo 3", codes=["ali"])
        t = self.together(code=["aqui", "ali"], near="page")
        self.assertEqual((self.pairs(t), t["cells"][0]["marks"]), ({("ali", "aqui"): 1}, sorted([a["id"], b["id"]])))
        with db.db_session() as conn:
            before, matrix.STRETCH = matrix.STRETCH, 5
            try:
                self.assertEqual(matrix.together(conn, ["aqui", "ali"], near="page")["cells"], [])
            finally:
                matrix.STRETCH = before
            conn.execute("UPDATE highlights SET position_json = '{}', page_num = 0 WHERE id = ?", (a["id"],))
        self.assertGreater(self.together(near="page")["lost"], t["lost"], "one that is not in the text is counted")


class TestRead(MatrixCase):
    def test_every_cell_leads_to_its_highlights(self):
        ids = self.together()["cells"][0]["marks"]
        found = self.call("POST", "/api/codes/marks", {"ids": [*ids, 999999]})
        item = found["groups"][0]["items"][0]
        self.assertEqual((found["total"], item["codes"], item["cites"]), (1, ["formação/jovens", "jornada"], f"{files.AUTHORS[3]}, Livro 4 do som (1984)"))
        self.assertEqual(found["groups"], self.call("POST", "/api/codes/passages", {"every": ["formação", "jornada"]})["groups"], "as the area of codes shows them")
        self.call("POST", "/api/codes/marks", {"ids": [1] * 501}, status=422)
