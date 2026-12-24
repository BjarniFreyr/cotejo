"""The HTTP API over the invented corpus in corpus.py, including the local-only guards."""

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from fastapi.testclient import TestClient

from app.db import PDF_DIR, db_session
from app.main import app
from app.security import MAX_BODY_BYTES
from tests import corpus
from tests.corpus import ANA, CAMARIM, ATLANTIC, BENTO, PALCO, CARLA, HALE, TEATROS, STAGE, SOCIAL, TRABALHO

LOCAL = "http://127.0.0.1:8000"


def client(**headers) -> TestClient:
    return TestClient(app, base_url=LOCAL, headers=headers or {"Origin": LOCAL})


def sse(text: str) -> list:
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]


class TestLocalOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def test_refuses_any_other_host_name(self):
        for host in ("example.com", "127.0.0.1.example.com", "192.168.0.10:8000", ""):
            self.assertEqual(client(Host=host).get("/api/bootstrap").status_code, 403, host)
        for host in ("localhost:8000", "127.0.0.1:8000"):
            self.assertEqual(client(Host=host).get("/api/bootstrap").status_code, 200, host)

    def test_refuses_changes_from_other_sites(self):
        url = f"/api/works/{PALCO}/star"
        for headers in ({"Origin": "https://example.com"}, {"Origin": "null"}, {"X-Nothing": "1"}, {"Sec-Fetch-Site": "cross-site"}):
            self.assertEqual(client(**headers).post(url).status_code, 403, headers)
        for headers in ({"Origin": LOCAL}, {"Origin": "http://localhost:5173"}, {"Sec-Fetch-Site": "same-origin"}):
            self.assertEqual(client(**headers).post(url).status_code, 200, headers)

    def test_body_limit_and_bad_uploads(self):
        self.assertEqual(client().post("/api/ingest/bibtex", json={"bibtex": "a" * MAX_BODY_BYTES}).status_code, 413)
        r = client().post("/api/ingest/pdf", files={"file": ("a.pdf", b"not a pdf", "application/pdf")})
        self.assertEqual(r.status_code, 400)

    def test_an_unreadable_pdf_leaves_nothing_behind(self):
        r = client().post("/api/ingest/pdf", files={"file": ("a.pdf", b"%PDF-1.4 cut short", "application/pdf")})
        self.assertEqual(r.status_code, 400, r.text)
        self.assertIn("danificado", r.json()["detail"])
        self.assertEqual(list(PDF_DIR.iterdir()), [])

    def test_headers_and_path_traversal(self):
        r = client().get("/api/bootstrap")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertNotIn("[fonts]", client().get("/%2e%2e/%2e%2e/Windows/win.ini").text.lower())


class TestCorpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus.load()

    def call(self, method, url, body=None, status=200):
        r = client().request(method, url, json=body)
        self.assertEqual(r.status_code, status, r.text)
        return r.json()

    def get(self, url):
        return self.call("GET", url)

    def ask(self, text, kind="question"):
        r = client().post("/api/ask/stream", json={"kind": kind, "text": text})
        self.assertEqual(r.status_code, 200, r.text)
        return sse(r.text)

    def test_universe_counts_who_an_author_cites(self):
        uni = self.get(f"/api/universe/{ANA}")
        self.assertEqual([(n["name"], n["events"], n["deepest_engagement"]) for n in uni["nodes"]], [("David Hale", 2, "central")])
        self.call("GET", "/api/universe/999", status=404)

    def test_shared_universe(self):
        shared = self.get(f"/api/universe/{ANA}/shared/{BENTO}")
        self.assertEqual([(p["name"], p["a_events"], p["b_events"]) for p in shared["shared_persons"]], [("David Hale", 2, 1)])
        self.assertEqual(shared["cross_citations"]["b_cites_a_events"], 1)

    def test_ledger_lists_passages_in_page_order(self):
        ledger = self.get(f"/api/ledger/{ANA}?target_thinker_id={HALE}")
        self.assertEqual([e["page_num"] for e in ledger["texts"][0]["events"]], [12, 40])

    def test_work_search_and_detail(self):
        def ids(query):
            return [w["id"] for w in self.get(f"/api/works?{query}")["items"]]

        self.assertEqual(ids("q=palco"), [PALCO])
        self.assertEqual(ids("q=ofícios"), [TEATROS])
        self.assertEqual(ids("q=oficios teatros"), [TEATROS], "accents are optional and every word must appear")
        self.assertEqual(ids("q=hale"), [STAGE])
        self.assertEqual(len(ids("q=aprendiz")), 4, "the plural is found too")
        self.assertEqual(ids(f"author_id={ANA}"), [PALCO])
        self.assertEqual(len(ids("sort=year_asc&held=true")), 3)
        work = self.get(f"/api/works/{PALCO}")
        self.assertEqual((len(work["citations"]), len(work["cited_in"]), work["documents"]), (2, 2, []))
        self.call("GET", f"/api/works/{PALCO}/pdf", status=404)

    def test_author_page(self):
        author = self.get(f"/api/authors/{HALE}")
        self.assertEqual([w["id"] for w in author["works"]], [STAGE])
        self.assertEqual([(c["work_id"], c["citations"]) for c in author["cited_in"]], [(PALCO, 2), (TEATROS, 1)])

    def test_currents_include_their_descendants(self):
        self.assertEqual([(n["name"], len(n["children"])) for n in self.get("/api/currents")], [("Atlantic history", 0), ("História social", 1)])
        self.assertEqual([m["name"] for m in self.get(f"/api/currents/{SOCIAL}")["members"]], ["Ana Prado"])
        self.assertEqual([(w["work_id"], w["citations"]) for w in self.get(f"/api/currents/{ATLANTIC}")["citing_works"]], [(PALCO, 2), (TEATROS, 1)])

    def test_currents_can_be_edited(self):
        self.call("PATCH", f"/api/currents/{SOCIAL}", {"parent_id": TRABALHO}, status=400)
        new = self.call("POST", "/api/currents", {"name": "Micro-história", "parent_id": ATLANTIC})
        self.assertEqual([m["id"] for m in self.call("POST", f"/api/currents/{new['id']}/members", {"names": ["Lima, Bento"]})["members"]], [BENTO])
        self.assertEqual(len(self.get(f"/api/currents/{ATLANTIC}")["members"]), 2)
        renamed = self.call("PATCH", f"/api/currents/{new['id']}", {"name": "Microanálise"})
        self.assertEqual((renamed["name"], renamed["parent_id"]), ("Microanálise", ATLANTIC))
        self.call("DELETE", f"/api/currents/{new['id']}")
        self.assertEqual(len(self.get(f"/api/currents/{ATLANTIC}")["members"]), 1)

    def test_hypothesis_with_evidence(self):
        h = self.call("POST", "/api/hypotheses", {"title": "Atores"})
        url = f"/api/hypotheses/{h['id']}"
        self.assertRegex(h["code"], r"^H\d+$")
        h = self.call("POST", f"{url}/evidence", {"event_id": 1, "side": "supports"})
        self.assertEqual([(e["page_num"], e["title"]) for e in h["supports"]], [(12, "Maestros do palco")])
        h = self.call("POST", f"{url}/evidence", {"event_id": 1, "side": "contradicts"})
        self.assertEqual((len(h["supports"]), len(h["contradicts"])), (0, 1))
        h = self.call("PATCH", url, {"status": "contested"})
        self.assertEqual((h["status"], h["title"], len(h["contradicts"])), ("contested", "Atores", 1))
        self.assertEqual(self.call("POST", f"{url}/evidence", {"event_id": 1, "side": None})["contradicts"], [])
        self.call("DELETE", url)
        self.call("PATCH", url, {"status": "active"}, status=404)

    def test_reading_set_and_export(self):
        b = self.call("POST", "/api/bundles", {"name": "Capítulo 1"})
        url = f"/api/bundles/{b['id']}"
        self.call("PUT", f"{url}/items", {"work_id": PALCO})
        b = self.call("PUT", f"{url}/items", {"work_id": PALCO, "note": "reler"})
        self.assertEqual([(w["id"], w["note"]) for w in b["items"]], [(PALCO, "reler")])
        export = self.get(f"{url}/export")
        self.assertIn("prado1998", export["bibtex"])
        self.assertIn("reler", export["markdown"])
        self.assertEqual(self.call("DELETE", f"{url}/items/{PALCO}")["items"], [])
        self.call("DELETE", url)

    def test_many_works_at_once(self):
        gone = 999999  # deleted in another window
        self.addCleanup(self.call, "PUT", "/api/works/starred", {"works": [PALCO, TEATROS], "starred": False})
        for _ in range(2):  # it says how they are to be, and does not switch
            self.call("PUT", "/api/works/starred", {"works": [PALCO, TEATROS, gone], "starred": True})
            self.assertEqual({w["id"] for w in self.get("/api/works?starred=true")["items"]}, {PALCO, TEATROS})
        b = self.call("POST", "/api/bundles", {"name": "Capítulo 2"})
        url = f"/api/bundles/{b['id']}"
        self.call("PUT", f"{url}/items", {"work_id": PALCO, "note": "reler"})
        b = self.call("POST", f"{url}/items", {"works": [TEATROS, PALCO, gone, CAMARIM, TEATROS]})
        self.assertEqual([(w["id"], w["note"]) for w in b["items"]], [(PALCO, "reler"), (TEATROS, ""), (CAMARIM, "")], "what was there stays as it was")
        self.call("DELETE", url)
        self.call("POST", f"{url}/items", {"works": [PALCO]}, status=404)
        self.call("POST", "/api/works/delete", {"works": []}, status=422)

    def test_deleting_many_works(self):
        before = self.get("/api/bootstrap")["counts"]
        bib = "@book{um2001, title={Um}, author={Souza, Iara}, year={2001}} @book{dois2002, title={Dois}, author={Souza, Iara}, year={2002}}"
        ids = [w["work_id"] for w in self.call("POST", "/api/ingest/bibtex", {"bibtex": bib})["imported"]]
        r = self.call("POST", "/api/works/delete", {"works": [*ids, 999999]})
        self.assertEqual((r["deleted"], r["citations_removed"]), (2, 0))
        self.assertEqual(self.get("/api/bootstrap")["counts"], before)
        self.assertEqual(self.get("/api/works?q=souza")["items"], [])
        self.assertNotIn("Iara Souza", [a["name"] for a in self.get("/api/bootstrap")["authors"]])

    def test_question_without_ai_returns_the_passages(self):
        self.call("DELETE", "/api/ask/history")
        events = self.ask("O que se diz sobre o pagamento de atores?")
        self.assertEqual([e["type"] for e in events], ["step", "done"])
        done = events[-1]
        self.assertEqual((done["text"], done["model_used"]), ("", ""))
        self.assertIn(("Teatros e ofícios", 33), [(p["title"], p["page_num"]) for p in done["passages"]])
        history = self.get("/api/ask/history")
        self.assertEqual([m["role"] for m in history], ["user", "assistant"])
        self.assertEqual(history[1]["passages"], done["passages"])
        self.ask("pagamento", kind="claim")
        self.assertEqual(self.call("DELETE", "/api/ask/history"), {"deleted": 2})

    def test_bibtex_import_and_delete(self):
        bib = """@book{rocha1987, title={Aprendizes da Oficina}, author={Rocha, Élcio and Dias, Rui}, publisher={Editora}, year={1987}}
                 @misc{semdata, title={Relatório do camarim}}"""
        works = self.call("POST", "/api/ingest/bibtex", {"bibtex": bib})["imported"]
        self.assertEqual([w["year"] for w in works], [1987, 0])
        book = self.get(f"/api/works/{works[0]['work_id']}")
        self.assertEqual((book["authors"], book["work_type"]), ("Élcio Rocha; Rui Dias", "book"))
        for w in works:
            self.call("DELETE", f"/api/works/{w['work_id']}")
        self.assertNotIn("Élcio Rocha", [a["name"] for a in self.get("/api/bootstrap")["authors"]])


class TestCollections(unittest.TestCase):
    """What a collection of Zotero leaves out, outside the maps of works: the reading of a course must not be in the dissertation."""

    @classmethod
    def setUpClass(cls):
        corpus.load()

    def setUp(self):
        with db_session() as conn:
            conn.executemany("INSERT INTO collections VALUES (?, ?, ?)", [("TOP", "dissertação", None), ("SUB", "cultura", "TOP"), ("COURSE", "disciplina", None)])
            conn.executemany("INSERT INTO collection_works VALUES (?, ?)", [("TOP", CAMARIM), ("SUB", PALCO), ("SUB", STAGE), ("COURSE", TEATROS)])
        self.addCleanup(self.forget)

    def forget(self):
        with db_session() as conn:
            for table in ("collection_works", "collections", "chat_messages"):
                conn.execute(f"DELETE FROM {table}")

    def get(self, url):
        r = client().get(url)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def ask(self, **body):
        r = client().post("/api/ask/stream", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        return sse(r.text)

    def test_library(self):
        def works(query):
            return {w["id"] for w in self.get(f"/api/works?{query}")["items"]}

        self.assertEqual(works(""), {PALCO, TEATROS, CAMARIM, STAGE})
        self.assertEqual(works("collection=TOP"), {PALCO, CAMARIM, STAGE}, "with the collections inside it")
        self.assertEqual(works("collection=SUB"), {PALCO, STAGE})
        self.assertEqual(works("collection=TOP&held=true&year_from=2000"), {CAMARIM}, "it adds to the other filters")
        self.assertEqual(works("collection=TOP&q=teatros"), {PALCO, CAMARIM, STAGE}, "and to the search")
        self.assertEqual(works("collection=NONE"), set())
        self.assertEqual(set(self.get("/api/works?collection=COURSE&q=nothing")["author_ids"]), {BENTO}, "whom there is to choose from does not depend on the other filters")
        bundle = client().post("/api/bundles", json={"name": "Capítulo 1"}).json()["id"]
        for work in (TEATROS, PALCO):
            client().put(f"/api/bundles/{bundle}/items", json={"work_id": work})
        self.assertEqual(works(f"bundle_id={bundle}&collection=TOP"), {PALCO})
        client().delete(f"/api/bundles/{bundle}")

    def test_totals(self):
        whole, some = self.get("/api/bootstrap"), self.get("/api/bootstrap?collection=TOP")
        self.assertIsNone(whole["in_focus"])
        self.assertEqual(some["in_focus"], {"key": "TOP", "works": 3, "citations": 3})
        self.assertEqual(some["counts"], whole["counts"], "those of the library stay")
        self.assertEqual([(c["key"], c["level"], c["works"]) for c in whole["collections"]], [("COURSE", 0, 1), ("TOP", 0, 3), ("SUB", 1, 2)])

    def test_maps_of_authors(self):
        def cited(author, query=""):
            uni = self.get(f"/api/universe/{author}{query}")
            return [(n["name"], n["events"]) for n in uni["nodes"]], uni["summary"]["texts_held"]

        self.assertEqual(cited(BENTO), ([("David Hale", 1), ("Ana Prado", 1)][::-1], 1))
        self.assertEqual(cited(BENTO, "?collection=TOP"), ([], 0))
        self.assertEqual(cited(ANA, "?collection=TOP"), ([("David Hale", 2)], 1), "through the collection inside it")
        self.assertEqual(cited(ANA, "?collection=TOP&stance=criticizes"), ([("David Hale", 1)], 1), "it adds to what is asked of the citations")
        self.assertEqual([a["id"] for a in self.get("/api/universe")], [ANA, BENTO, CARLA])
        self.assertEqual([(a["id"], a["cites"]) for a in self.get("/api/universe?collection=TOP")], [(ANA, 2), (CARLA, 1)])

        shared = self.get(f"/api/universe/{ANA}/shared/{BENTO}?collection=TOP")
        self.assertEqual((shared["shared_persons"], shared["cross_citations"]["b_cites_a_events"], [p["name"] for p in shared["only_a"]]), ([], 0, ["David Hale"]))
        self.assertFalse(self.get(f"/api/universe/{ANA}/shared/{BENTO}?collection=NONE")["same_works"], "neither has any there, which is another thing")

        self.assertEqual(self.get(f"/api/ledger/{BENTO}?target_thinker_id={ANA}")["total_events"], 1)
        self.assertEqual(self.get(f"/api/ledger/{BENTO}?target_thinker_id={ANA}&collection=TOP")["total_events"], 0)
        self.assertEqual(self.get(f"/api/ledger/{ANA}?target_thinker_id={BENTO}&collection=TOP")["cited_back"]["events"], 0)

    def test_questions(self):
        def found(**body):
            step, *_, done = self.ask(text="pagamento de atores e aprendizes nos teatros", **body)
            return {p["work_id"] for p in done["passages"]}, done["collection"], step["title"]

        self.assertEqual(found(), ({PALCO, TEATROS, CAMARIM}, "", "Busca no acervo"))
        self.assertEqual(found(collection="TOP"), ({PALCO, CAMARIM}, "dissertação", "Busca na coleção “dissertação”"))
        self.assertEqual(found(collection="SUB", kind="claim")[0], {PALCO})
        self.assertEqual(found(collection="COURSE", kind="hypothesis")[0], {TEATROS})
        answers = [m["collection"] for m in self.get("/api/ask/history") if m["role"] == "assistant"]
        self.assertEqual(answers, ["", "dissertação"], "an answer remembers where it was looked for")


class FakeOllama(BaseHTTPRequestHandler):
    received: list = []

    def do_POST(self):
        FakeOllama.received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()
        if FakeOllama.received[-1]["model"] == "broken":
            chunks = [{"message": {"content": "meia "}}, {"error": "sem memória"}]
        else:
            chunks = [{"message": {"content": "Hale "}}, {"message": {"content": "mostra [1]."}}, {"done": True}]
        for c in chunks:
            self.wfile.write(json.dumps(c).encode() + b"\n")

    def log_message(self, *_):
        pass


class TestOllama(TestCorpus):
    """Repeats every corpus test with AI on, plus what only happens then."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = HTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.configure(llm_provider="ollama", llm_model="teste", ollama_base_url=f"http://localhost:{cls.server.server_port}")

    @classmethod
    def tearDownClass(cls):
        cls.configure(llm_provider="none")
        cls.server.shutdown()
        cls.server.server_close()

    @staticmethod
    def configure(**settings):
        r = client().post("/api/settings", json=settings)
        assert r.status_code == 200, r.text

    test_question_without_ai_returns_the_passages = None

    def test_answer_is_streamed_from_the_passages(self):
        events = self.ask("maestros ensaiavam cedo")
        self.assertEqual([e["delta"] for e in events if e["type"] == "text_delta"], ["Hale ", "mostra [1]."])
        self.assertEqual((events[-1]["text"], events[-1]["model_used"]), ("Hale mostra [1].", "ollama:teste"))
        self.assertIn("raramente voltavam", FakeOllama.received[-1]["messages"][1]["content"])

    def test_nothing_found_means_no_model_call(self):
        before = len(FakeOllama.received)
        self.assertEqual(self.ask("submarinos nucleares")[-1]["text"], "")
        self.assertEqual(len(FakeOllama.received), before)

    def test_a_failure_is_reported_and_the_passages_still_come(self):
        self.configure(llm_model="broken")
        try:
            events = self.ask("maestros ensaiavam cedo")
        finally:
            self.configure(llm_model="teste")
        self.assertIn("sem memória", [e["detail"] for e in events if e.get("status") == "error"][0])
        self.assertTrue(events[-1]["passages"])
        self.assertEqual(events[-1]["text"], "")

    def test_memo_is_saved(self):
        r = client().post("/api/memos/stream", json={"kind": "citation_memo", "source_thinker_id": ANA, "target_thinker_id": HALE})
        self.assertEqual(sse(r.text)[-1]["type"], "done")
        self.assertEqual(self.get(f"/api/universe/{ANA}")["memos"][0]["content_markdown"], "Hale mostra [1].")

    def test_only_a_local_address_is_accepted(self):
        for url in ("https://example.com", "http://example.com:11434", "http://127.0.0.1.example.com"):
            self.call("POST", "/api/settings", {"ollama_base_url": url}, status=400)


if __name__ == "__main__":
    unittest.main()
