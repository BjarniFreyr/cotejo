"""What ties the works besides citing each other: references in common, what is cited at second hand, the groups they are in, the currents they cite, and how much of each author is here."""

import unittest
from unittest import mock

from app import db
from app.services import apud, coverage
from app.services.citations.identify import Index, Known
from app.services.ingestor import ensure_thinker
from tests import corpus
from tests.corpus import CAMARIM, ATLANTIC, PALCO, TEATROS, STAGE, SOCIAL
from tests.test_api import client


def get(url, status=200):
    r = client().get(f"/api/maps{url}")
    assert r.status_code == status, r.text
    return r.json()


class TiesCase(unittest.TestCase):
    """The invented corpus with more citations, which are taken out at the end: the other tests count on what it has."""

    @classmethod
    def setUpClass(cls):
        corpus.load()

    def setUp(self):
        self.made = []
        self.addCleanup(self.forget)

    def forget(self):
        with db.db_session() as conn:
            conn.executemany("DELETE FROM citation_events WHERE id = ?", [(i,) for i in self.made])
            conn.execute("DELETE FROM cited_sources WHERE key LIKE 'test%'")
            conn.execute("DELETE FROM collection_works")
            conn.execute("DELETE FROM collections")

    def source(self, author, title, year=0, kind="work", **more):
        with db.db_session() as conn:
            found = conn.execute("SELECT id FROM cited_sources WHERE key = ?", (f"test|{author}|{title}",)).fetchone()
            return found[0] if found else db.insert_row(conn, "cited_sources", {"key": f"test|{author}|{title}", "kind": kind, "author": author, "title": title, "year": year, **more})

    def cite(self, work, author, title, year=0, kind="work", via=None, **more):
        source = self.source(author, title, year, kind)
        with db.db_session() as conn:
            self.made.append(db.insert_row(conn, "citation_events", {
                "citing_work_id": work, "cited_author_name": author, "cited_title": title, "cited_year": year, "cited_kind": kind, "cited_source_id": source,
                "via_source_id": via, "where_loc": "footnotes", "page_num": 50, **more,
            }))
        return self.made[-1]


class TestCoupling(TiesCase):
    def setUp(self):
        super().setUp()
        self.a = [self.cite(PALCO, "Edward Thompson", "Costumes em comum", 1998), self.cite(PALCO, "Edward Thompson", "Costumes em comum", 1998), self.cite(PALCO, "Maria Souza", "O teatro", 1980)]
        self.b = [self.cite(TEATROS, "E. Thompson", "Costumes em comum: estudos", 1998), self.cite(TEATROS, "Maria Souza", "O teatro", 1980)]

    def edges(self, query=""):
        found = get(f"/coupling{query}")
        return {(e["source"], e["target"]): sorted(found["sources"][n]["title"] for n in e["shared"]) for e in found["edges"]}

    def test_the_references_two_works_share(self):
        # `Comedy on Stage` is cited by both. That Teatros cites Palco, and Camarim too, is a reference of Teatros and Camarim.
        self.assertEqual(self.edges(), {(PALCO, TEATROS): ["Comedy on Stage", "Costumes em comum", "O teatro"]})
        self.assertEqual(self.edges("?least=1"), {(PALCO, TEATROS): ["Comedy on Stage", "Costumes em comum", "O teatro"], (TEATROS, CAMARIM): ["Maestros do palco"]})
        self.assertEqual((self.edges("?least=4"), get("/coupling?least=4")["most"]), ({}, 3))
        get("/coupling?least=0", 422)

    def test_the_citations_of_each_side(self):
        found = get("/coupling")
        costumes = next(s for s in found["sources"] if s["title"] == "Costumes em comum")
        self.assertEqual(costumes["by_work"], [{"work": PALCO, "ids": self.a[:2]}, {"work": TEATROS, "ids": self.b[:1]}])
        self.assertEqual(found["reviewed"], {"citations": 8, "checked": 0}, "only those behind the lines that are shown")
        self.assertEqual({n["id"]: (n["references"], n["coupled"]) for n in found["nodes"]}, {PALCO: (3, 1), TEATROS: (4, 1), CAMARIM: (1, 0), STAGE: (0, 0)})

    def test_the_filters(self):
        self.assertEqual(self.edges("?least=1&year_from=2000"), {(TEATROS, CAMARIM): ["Maestros do palco"]})
        self.assertEqual(self.edges("?code=nenhum"), {})

    def test_only_the_citations_checked(self):
        with db.db_session() as conn:
            conn.execute("UPDATE citation_events SET review = 'confirmed' WHERE id IN (?, ?, ?)", (self.a[0], self.b[0], self.b[1]))
        self.assertEqual(self.edges("?least=1&reviewed=true"), {(PALCO, TEATROS): ["Costumes em comum"]})
        self.assertEqual(get("/coupling?least=1&reviewed=true")["reviewed"], {"citations": 2, "checked": 2})

    def test_a_work_that_seems_to_cite_itself(self):
        self.cite(PALCO, "Ana Prado", "Maestros do palco", 1998, cited_work_id=PALCO)
        self.assertNotIn("Maestros do palco", self.edges("?least=1")[PALCO, TEATROS])

    def test_an_archive_is_not_a_reference_in_common(self):
        for work in (PALCO, CAMARIM):
            self.cite(work, "Arquivo Nacional", "Arquivo Nacional", kind="archive")
        self.assertNotIn((PALCO, CAMARIM), self.edges("?least=1"))


class TestApud(TiesCase):
    def setUp(self):
        super().setUp()
        self.wood = self.source("Gordon Wood", "The Radicalism of the Revolution", 1991)
        self.hale = self.source("David Hale", "Comedy on Stage", 1990, work_id=STAGE)

    def pairs(self, query=""):
        found = get(f"/apud{query}")
        self.assertEqual(found["reviewed"]["citations"], found["total"])
        return {(found["originals"][p["original"]]["title"], found["vias"][p["via"]]["title"]): (p["works"], len(p["ids"])) for p in found["pairs"]}

    def test_the_original_and_where_it_was_read(self):
        self.assertEqual(get("/apud"), {"total": 0, "originals": [], "vias": [], "pairs": [], "works": [], "reviewed": {"citations": 0, "checked": 0}})
        self.cite(PALCO, "Benjamin Rush", "On the Defects of the Confederation", 1787, via=self.wood)
        self.cite(TEATROS, "B. Rush", "On the Defects of the Confederation", 1787, via=self.wood)
        self.cite(TEATROS, "Benjamin Rush", "On the Defects of the Confederation", 1787, via=self.hale)
        self.cite(PALCO, "Washington", "Washington to Rush, May 1, 1790", 1790, "letter", via=self.wood)
        self.cite(PALCO, "Benjamin Rush", "On the Defects of the Confederation", 1787)  # read in the original
        rush, letter, wood, hale = "On the Defects of the Confederation", "Washington to Rush, May 1, 1790", "The Radicalism of the Revolution", "Comedy on Stage"
        self.assertEqual(self.pairs(), {(rush, wood): ([PALCO, TEATROS], 2), (rush, hale): ([TEATROS], 1), (letter, wood): ([PALCO], 1)})
        self.assertEqual(self.pairs("?year_from=2000"), {(rush, wood): ([TEATROS], 1), (rush, hale): ([TEATROS], 1)})
        self.assertEqual(self.pairs("?code=nenhum"), {})
        self.assertEqual([w["id"] for w in get("/apud")["works"]], [PALCO, TEATROS])
        first = get("/apud")["pairs"][0]
        self.assertEqual(len(client().post("/api/maps/passages", json={"ids": first["ids"]}).json()["passages"]), 2)

    def test_whether_the_user_has_the_original(self):
        self.cite(PALCO, "Bento Lima", "Teatros e ofícios", 2005, via=self.wood, cited_work_id=TEATROS)
        self.cite(PALCO, "Carla Nunes", "Arquivos do camarim", 2011, via=self.wood)  # it came after the citation was read
        self.cite(PALCO, "Alexis de Tocqueville", "Democracy in America", 1835, via=self.wood, cited_zotero_key="ABCD1234")
        self.cite(PALCO, "Karl Marx", "The Civil War in France", 1871, via=self.wood)
        self.cite(PALCO, "Thomas Paine", "The Rights of Man", 1791, via=self.wood)
        self.cite(PALCO, "Jornal do Commercio", "Jornal do Commercio, 3 maio 1910", 1910, "newspaper", via=self.wood)
        zotero = Index([Known("The Civil War in France", 1871, ["Karl Marx"], None, "MARX0001")])
        with db.db_session() as conn:
            conn.execute("INSERT INTO documents (work_id, source, path, format) VALUES (?, 'zotero', 'x.pdf', 'pdf')", (TEATROS,))
        try:
            with mock.patch.object(apud, "zotero_index", return_value=zotero):
                found = get("/apud")
        finally:
            with db.db_session() as conn:
                conn.execute("DELETE FROM documents WHERE path = 'x.pdf'")
        self.assertEqual({o["title"]: (o["where"], o["work_id"], o["zotero_key"]) for o in found["originals"]}, {
            "Teatros e ofícios": ("library", TEATROS, ""), "Arquivos do camarim": ("record", CAMARIM, ""), "Democracy in America": ("zotero", None, "ABCD1234"),
            "The Civil War in France": ("zotero", None, "MARX0001"), "The Rights of Man": ("", None, ""), "Jornal do Commercio, 3 maio 1910": ("", None, ""),
        })
        self.assertEqual([v["where"] for v in found["vias"]], [""])


class TestGroups(TiesCase):
    def groups(self, query):
        return [(g["label"], g["works"], g["more"]) for g in get(f"/groups?{query}")["groups"]]

    def test_collections(self):
        self.assertEqual(self.groups("by=collection"), [("Sem coleção", [PALCO, TEATROS, CAMARIM, STAGE], False)])
        with db.db_session() as conn:
            conn.executemany("INSERT INTO collections VALUES (?, ?, ?)", [("TOP", "corpus", None), ("B", "10 teatros", "TOP"), ("A", "2 cultura", "TOP"), ("LOST", "de outra", "GONE")])
            conn.executemany("INSERT INTO collection_works VALUES (?, ?)", [("TOP", CAMARIM), ("A", PALCO), ("A", STAGE), ("B", PALCO), ("LOST", STAGE)])
        self.assertEqual(self.groups("by=collection"), [("corpus", [PALCO, CAMARIM, STAGE], True), ("de outra", [STAGE], False), ("Sem coleção", [TEATROS], False)])
        self.assertEqual(self.groups("by=collection&collection=TOP"), [("2 cultura", [PALCO, STAGE], False), ("10 teatros", [PALCO], False), ("Só em corpus", [CAMARIM], False)])
        self.assertEqual(self.groups("by=collection&year_from=2010"), [("corpus", [CAMARIM], True)])

    def test_currents(self):
        self.assertEqual(self.groups("by=current"), [("Atlantic history", [STAGE], False), ("História social", [PALCO], True), ("Sem corrente", [TEATROS, CAMARIM], False)])
        self.assertEqual(self.groups(f"by=current&current={SOCIAL}"), [("História social do trabalho", [PALCO], False)])
        self.assertEqual(self.groups(f"by=current&current={ATLANTIC}"), [("Só em Atlantic history", [STAGE], False)])
        get("/groups?by=author", 422)


class TestCurrents(TiesCase):
    """Currents of authors who are only cited, and the works that cite two of them."""

    def setUp(self):
        super().setUp()
        self.stage, self.child = [self.call("POST", "", {"name": n})["id"] for n in ("Som", "Cultura")]
        self.cite(PALCO, "E. P. Thompson", "Costumes em comum", 1998)
        self.cite(PALCO, "Edward Palmer Thompson", "A formação da classe operária", 1987)
        self.cite(PALCO, "Thompson", "Costumes em comum", 1998)
        self.cite(PALCO, "Philippe Aubert", "História social da festa", 1981)
        self.cite(TEATROS, "E. P. Thompson", "Costumes em comum", 1998, page_num=8)
        self.cite(CAMARIM, "Philippe Aubert", "História social da festa", 1981)

    def forget(self):
        with db.db_session() as conn:
            conn.execute("DELETE FROM schools WHERE id IN (?, ?)", (self.stage, self.child))
            conn.execute("DELETE FROM thinkers WHERE name LIKE '%Thompson'")
        super().forget()

    def call(self, method, url, body=None, status=200):
        r = client().request(method, f"/api/currents{url}", json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def put(self, current, *names):
        return self.call("POST", f"/{current}/members", {"names": list(names)})

    def cross(self, query=""):
        return get(f"/currents?a={self.stage}&b={self.child}{query}")

    def test_an_author_who_is_only_cited(self):
        self.assertEqual([(p["name"], p["works"], p["citations"]) for p in self.call("GET", "/people?q=thomp")], [("E. P. Thompson", 2, 3), ("Thompson", 1, 1)])
        self.assertEqual([p["name"] for p in self.call("GET", "/people?q=Carla")], ["Carla Nunes"], "with a work here, though nobody cites her")
        found = self.put(self.stage, "E. P. Thompson", "Edward P. Thompson")
        self.assertEqual([(m["id"], m["name"], m["works"], m["citations"]) for m in found["members"]], [(None, "E. P. Thompson", 2, 3)], "the bare surname may be of someone else")
        self.assertEqual([(w["work_id"], w["citations"]) for w in found["citing_works"]], [(PALCO, 2), (TEATROS, 1)])
        self.assertEqual(next(n["authors"] for n in self.call("GET", "") if n["id"] == self.stage), 1)
        self.assertEqual(self.call("DELETE", f"/{self.stage}/members?name=E.%20P.%20Thompson")["members"], [])
        self.call("POST", f"/{self.stage}/members", {"names": ["  "]}, status=422)

    def test_a_work_of_theirs_arrives(self):
        self.put(self.stage, "E. P. Thompson")
        with db.db_session() as conn:
            arrived = ensure_thinker(conn, "Edward Palmer Thompson")
            self.assertFalse(conn.execute("SELECT 1 FROM school_names").fetchone())
        self.assertEqual([(m["id"], m["works"]) for m in self.call("GET", f"/{self.stage}")["members"]], [(arrived, 2)])

    def test_crossed(self):
        self.put(self.stage, "E. P. Thompson", "Robert Darnton")
        self.put(self.child, "Philippe Aubert")
        found = self.cross()
        self.assertEqual([(w["id"], [len(s) for s in w["sides"]], w["near"]["places"]) for w in found["works"]], [(PALCO, [1, 1], 1), (TEATROS, [1, 0], 0), (CAMARIM, [0, 1], 0)])
        self.assertEqual([(s["title"], s["year"], len(s["ids"])) for s in found["works"][0]["sides"][0][0]["sources"]], [("A formação da classe operária", 1987, 1), ("Costumes em comum", 1998, 1)])
        self.assertEqual([(c["name"], c["authors"], c["uncited"]) for c in found["currents"]], [("Som", 2, ["Robert Darnton"]), ("Cultura", 1, [])])
        self.assertEqual((found["read"], found["in_both"], found["reviewed"]), (3, [], {"citations": 5, "checked": 0}))
        self.assertEqual([w["id"] for w in self.cross("&year_from=2011")["works"]], [CAMARIM])
        get(f"/currents?a={self.stage}&b=999", status=404)

    def test_who_is_in_both_tells_nothing(self):
        self.put(self.stage, "E. P. Thompson")
        self.put(self.child, "E. P. Thompson", "Philippe Aubert")
        found = self.cross()
        self.assertEqual((found["in_both"], [w["id"] for w in found["works"]], found["currents"][0]["authors"]), (["E. P. Thompson"], [PALCO, CAMARIM], 0))

    def test_nobody_is_cited_by_themselves(self):
        self.cite(PALCO, "Ana Prado", "Maestros do palco", 1998)
        self.put(self.stage, "Ana Prado")
        self.put(self.child, "Philippe Aubert")
        found = {w["id"]: (len(w["sides"][0]), w["wrote"]) for w in self.cross()["works"]}
        self.assertEqual(found, {PALCO: (0, [True, False]), TEATROS: (1, [False, False]), CAMARIM: (1, [False, False])})

    def test_suggestions(self):
        self.assertEqual(self.call("GET", f"/{self.stage}/suggestions"), [])
        self.put(self.stage, "E. P. Thompson")
        self.assertEqual([(p["name"], p["with_it"], p["works"]) for p in self.call("GET", f"/{self.stage}/suggestions")], [("David Hale", 2, 2)], "one work in common is not enough")
        self.call("GET", "/999/suggestions", status=404)


class TestCoverage(TiesCase):
    def authors(self, query="", zotero=None):
        with mock.patch.object(coverage, "zotero_index", return_value=zotero):
            r = client().get(f"/api/coverage{query}")
        self.assertEqual(r.status_code, 200, r.text)
        found = r.json()
        self.assertEqual(found["reviewed"]["citations"], sum(a["citations"] for a in found["authors"]))
        self.nameless = found["nameless"]
        return {a["name"]: a for a in found["authors"]}

    def places(self, author):
        return [(s["title"], s["year"], s["place"], s["works"], len(s["ids"])) for s in author["sources"]]

    def test_what_is_here_in_zotero_and_missing(self):
        self.cite(PALCO, "Joaquim Nabuco", "Um estadista do Império: Nabuco de Araújo", 1897)
        self.cite(TEATROS, "Joaquim Nabuco", "O abolicionismo", 1883)
        self.cite(TEATROS, "Joaquim Nabuco", "Minha formação", 1900)
        nabuco = self.authors()["Joaquim Nabuco"]
        self.assertEqual([nabuco[k] for k in ("works", "citations", "here", "zotero", "missing")], [2, 3, 0, 0, 3])
        items = Index([Known("O Abolicionismo", 1988, ["Joaquim Nabuco"], None, "ZABOL")])
        found = self.authors(zotero=items)
        nabuco, hale = found["Joaquim Nabuco"], found["David Hale"]
        self.assertEqual([nabuco[k] for k in ("here", "zotero", "missing")], [0, 1, 2])
        self.assertEqual((hale["here"], hale["missing"], self.places(hale)), (3, 0, [("Comedy on Stage", 1990, "here", 2, 3)]))
        with db.db_session() as conn:
            conn.execute("UPDATE works SET zotero_key = 'ZABOL' WHERE id = ?", (STAGE,))
        try:
            self.assertEqual(self.authors(zotero=items)["Joaquim Nabuco"]["here"], 1)
        finally:
            with db.db_session() as conn:
                conn.execute("UPDATE works SET zotero_key = '' WHERE id = ?", (STAGE,))

    def test_short_forms_are_of_the_work_they_shorten(self):
        for work, title, year in (
            (PALCO, "Um estadista do Império: Nabuco de Araújo", 1897), (PALCO, "Um estadista, 2:71–76", 0), (PALCO, "Um estadista, I: 80", 0),
            (TEATROS, "O abolicionismo, Petrópolis, Vozes, 1977", 1977), (TEATROS, "O abolicionismo", 1988), (TEATROS, "Um estadista do Império, 4. edição", 1975),
        ):
            self.cite(work, "Joaquim Nabuco", title, year)
        self.assertEqual(self.places(self.authors()["Joaquim Nabuco"]), [("Um estadista do Império: Nabuco de Araújo", 1897, "missing", 2, 4), ("O abolicionismo", 1988, "missing", 1, 2)])

    def test_a_piece_of_another_title_is_another_work(self):
        self.cite(PALCO, "François Furet", "Interpreting the French Revolution", 1981)
        self.cite(TEATROS, "François Furet", "The French Revolution", 1996)
        self.cite(TEATROS, "François Furet", "Memórias, 1:20", 0)  # it may be of either of the next two
        self.cite(TEATROS, "François Furet", "Memórias da França", 1990)
        self.cite(TEATROS, "François Furet", "Memórias de Paris", 1991)
        self.assertEqual(len(self.authors()["François Furet"]["sources"]), 5)

    def test_who_does_not_count(self):
        self.cite(PALCO, "Ana Prado", "Cartas do teatro", 1990)  # who wrote it
        self.cite(TEATROS, "Carvalho", "Os bestializados", 1987)
        self.cite(CAMARIM, "Carvalho", "Os bestializados", 1987)
        self.cite(PALCO, "Maria Souza", "O teatro", 1980)  # by a single work
        found = self.authors()
        self.assertEqual((sorted(found), self.nameless), (["Ana Prado", "David Hale"], 2))
        self.assertEqual(self.places(found["Ana Prado"]), [("Maestros do palco", 1998, "here", 2, 2)])
        self.assertEqual(sorted(self.authors(f"?year_to={2005}")), ["David Hale"])

    def test_a_citation_that_does_not_say_which_work(self):
        event = self.cite(CAMARIM, "David Hale", "Hale (1990)", 1990)
        with db.db_session() as conn:
            conn.execute("UPDATE citation_events SET cited_source_id = NULL WHERE id = ?", (event,))
        hale = self.authors()["David Hale"]
        self.assertEqual((hale["works"], hale["citations"], hale["here"], hale["vague"]["ids"]), (3, 4, 3, [event]))
