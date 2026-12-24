"""Translating what is selected: what is asked of each engine, what is said when it fails, and the key, which never comes back."""

import json
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from app import db, language
from app.services import translation
from app.services.pages import Page
from app.services.translation import around, deepl_url
from tests import files
from tests.test_api import client
from tests.test_reader import ReaderCase

GERMAN = "Der Direktor war mit dem Stück nicht zufrieden. Die Zensur wurde zwar aufgehoben, doch die Theater blieben überwacht. Der Hof schwieg und die Bühne blieb leer."


class FakeTranslator(BaseHTTPRequestHandler):
    """Ollama and DeepL at one address: it says back what it was asked for, between marks."""

    asked: list = []
    status = 200
    text = None  # what the model says, whatever it is asked

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeTranslator.asked.append({**body, "path": self.path, "key": self.headers.get("Authorization")})
        if self.path == "/v2/translate":
            answer = {"translations": [{"detected_source_language": "NL", "text": f"«{t}»"} for t in body["text"]]}
        else:
            answer = {"message": {"content": FakeTranslator.text or f"«{body['messages'][0]['content'].rpartition(chr(10) * 3)[2]}»"}}
        self.send_response(FakeTranslator.status)
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    def log_message(self, *_):
        pass


def place(text, words):
    at = text.index(words)
    return (1, at), (1, at + len(words))


class TestAround(unittest.TestCase):
    def test_a_word_comes_with_its_sentence_and_what_is_beside_it(self):
        p = around([Page(1, GERMAN)], *place(GERMAN, "aufgehoben,"))
        self.assertEqual((p.text, p.sentence), ("aufgehoben", "Die Zensur wurde zwar aufgehoben, doch die Theater blieben überwacht."))
        self.assertEqual((p.before, p.after, p.source), ("Der Direktor war mit dem Stück nicht zufrieden.", "Der Hof schwieg und die Bühne blieb leer.", "DE"))

    def test_a_longer_passage_has_no_sentence(self):
        p = around([Page(1, GERMAN)], *place(GERMAN, "doch die Theater blieben überwacht"))
        self.assertEqual((p.sentence, p.before[-10:], p.after[:6]), ("", "ufgehoben,", ". Der "))

    def test_what_is_around_may_be_in_other_pages_and_in_other_lines(self):
        pages = [Page(1, "Cabeça 1\nIl entra dans", body_start=9), Page(2, "la salle vi\xad\nde. Puis"), Page(3, "il sortit.")]
        p = around(pages, (2, 3), (2, 16))  # with the full stop, as the mouse takes it
        self.assertEqual((p.text, p.sentence, p.after), ("salle vide", "Il entra dans la salle vide.", "Puis il sortit."))

    def test_inside_a_note(self):
        text = "Das Stück begann.\nSiehe dazu das Repertoire der Bühne."
        p = around([Page(1, text, holes=[(18, len(text))])], *place(text, "Repertoire"))
        self.assertEqual((p.text, p.sentence), ("Repertoire", "Siehe dazu das Repertoire der Bühne."))

    def test_in_a_running_head(self):
        text = "Das Theater der Stadt\nDer Hof schwieg."
        p = around([Page(1, text, body_start=22)], *place(text, "Stadt"))
        self.assertEqual((p.text, p.sentence[:21]), ("Stadt", "Das Theater der Stadt"))

    def test_too_long_or_empty(self):
        long = "wort " * 800
        for text, end in ((long, len(long)), ("   ", 3)):
            with self.assertRaises(translation.TranslationError):
                around([Page(1, text)], (1, 0), (1, end))

    def test_the_language_of_the_book_when_the_text_is_short(self):
        self.assertEqual(around([Page(1, "Relâche hier")], (1, 0), (1, 7), "FR").source, "FR")


class TestTranslate(ReaderCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeTranslator)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        FakeTranslator.asked, FakeTranslator.status, FakeTranslator.text = [], 200, None
        super().setUp()
        address = mock.patch.dict(os.environ, {"COTEJO_DEEPL_URL": self.url})
        address.start()
        self.addCleanup(address.stop)
        self.addCleanup(self.forget)
        self.forget()
        self.read_again(files.pdf_pages([[GERMAN[:48], GERMAN[48:117], GERMAN[117:]]]))
        with db.db_session() as conn:
            row = conn.execute("SELECT p.document_id, p.text FROM pages p JOIN documents d ON d.id = p.document_id WHERE p.text LIKE '%Zensur%' AND d.is_main = 1").fetchone()
        self.doc, self.text = row["document_id"], row["text"]

    def forget(self):
        translation._known.clear()
        translation._last = float("-inf")
        language.use("pt")
        self.settings(translator="none", translator_target="", language="pt", deepl_key="", ollama_base_url="http://127.0.0.1:11434")

    def settings(self, **changes):
        r = client().post("/api/settings", json=changes)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def ask(self, words, status=200, **more):
        start, end = place(self.text, words)
        return self.call("POST", f"/api/documents/{self.doc}/translate", {"start": start, "end": end, **more}, status)

    def test_nothing_leaves_while_no_translator_was_chosen(self):
        self.assertIn("Escolha um tradutor", self.ask("Zensur", 400)["detail"])
        self.assertEqual(FakeTranslator.asked, [])

    def test_a_passage_with_the_model_of_this_computer(self):
        self.settings(translator="ollama", ollama_base_url=self.url)
        said = self.ask("doch die Theater blieben überwacht")
        self.assertEqual(said, {"text": "doch die Theater blieben überwacht", "translation": "«doch die Theater blieben überwacht»", "sentence": "", "source": "DE", "target": "PT", "engine": "ollama"})
        asked = FakeTranslator.asked[0]
        self.assertEqual(asked["model"], "translategemma:12b")
        prompt = asked["messages"][0]["content"]
        self.assertTrue(prompt.startswith("You are a professional German (de) to Brazilian Portuguese (pt-BR) translator."))
        self.assertIn("must not be translated:\n\nDer Direktor war", prompt)
        self.assertTrue(translation.resting(), "the queue of the notes must wait")

    def test_a_word_is_asked_in_its_sentence_and_only_once(self):
        FakeTranslator.text = "revogada.\nsuspensa."
        self.settings(translator="ollama", ollama_base_url=self.url)
        said = self.ask("aufgehoben")
        self.assertEqual((said["translation"], said["sentence"]), ("revogada", "revogada.\nsuspensa."))
        self.assertIn("what does “aufgehoben” mean", FakeTranslator.asked[0]["messages"][0]["content"])
        self.ask("aufgehoben")
        self.assertEqual(len(FakeTranslator.asked), 2)

    def test_deepl_gets_the_context_apart_and_the_key_in_the_header(self):
        self.settings(translator="deepl", deepl_key="chave-inventada:fx")
        said = self.ask("aufgehoben")
        self.assertEqual((said["translation"], said["sentence"][:11], said["source"], said["engine"]), ("«aufgehoben»", "«Die Zensur", "DE", "deepl"))
        asked = FakeTranslator.asked[0]
        self.assertEqual((asked["target_lang"], asked["source_lang"], asked["key"]), ("PT-BR", "DE", "DeepL-Auth-Key chave-inventada:fx"))
        self.assertTrue(asked["context"].startswith("Der Direktor") and len(asked["text"]) == 2)
        self.assertFalse(translation.resting())

    def test_the_user_may_say_the_language_or_leave_it_to_the_translator(self):
        self.settings(translator="deepl", deepl_key="x")
        self.assertEqual(self.ask("Zensur", source="FR")["source"], "FR")
        self.assertEqual(self.ask("Zensur", source="")["source"], "NL")
        self.assertEqual([a.get("source_lang") for a in FakeTranslator.asked], ["FR", None])
        self.ask("Zensur", 422, source="XX")

    def test_the_language_of_the_translation_is_not_that_of_the_interface(self):
        self.settings(translator="deepl", deepl_key="x", language="en")
        self.assertEqual(self.ask("Zensur")["target"], "EN")  # nothing was chosen yet
        self.settings(translator_target="PT")
        self.assertEqual(self.ask("Zensur")["target"], "PT")
        self.settings(translator_target="FR")
        self.ask("Zensur")
        self.assertEqual([a["target_lang"] for a in FakeTranslator.asked], ["EN-US", "PT-BR", "FR"])

    def test_a_text_already_in_that_language_is_not_translated(self):
        self.settings(translator="deepl", deepl_key="x", translator_target="DE")
        whole = self.text[self.text.index("Die Zensur"):self.text.index("Der Hof")].strip()
        for more in ({"source": "DE"}, {}):
            passage = self.text.strip() if not more else whole
            self.assertIn("já está no idioma", self.ask(passage, 400, **more)["detail"])
        self.assertEqual(FakeTranslator.asked, [])
        self.assertEqual(self.ask("Zensur")["source"], "NL")  # a word may be a foreign one in a book in the user's language

    def test_the_italics_of_the_model_are_left_out(self):
        FakeTranslator.text = "o romance *A cortina*"
        self.settings(translator="ollama", ollama_base_url=self.url)
        self.assertEqual(self.ask("doch die Theater blieben überwacht")["translation"], "o romance A cortina")

    def test_the_key_never_comes_back(self):
        self.assertEqual(self.settings(translator="deepl", deepl_key="chave-inventada")["deepl_key"], "1")
        self.assertNotIn("chave-inventada", json.dumps(self.call("GET", "/api/settings")))
        self.settings(translator="deepl")  # the form sends it only when it was typed
        self.ask("Zensur")
        self.assertEqual(self.settings(deepl_key="")["deepl_key"], "")
        self.assertIn("Falta a chave", self.ask("Bühne", 400)["detail"])

    def test_it_says_what_went_wrong(self):
        self.settings(translator="deepl", deepl_key="x")
        for status, said in ((403, "não aceitou a chave"), (456, "acabaram"), (429, "ocupado"), (500, "erro 500")):
            FakeTranslator.status = status
            self.assertIn(said, self.ask("Zensur", 400)["detail"])
        with mock.patch.dict(os.environ, {"COTEJO_DEEPL_URL": "http://127.0.0.1:9"}):
            self.assertIn("internet", self.ask("Zensur", 400)["detail"])
        self.settings(translator="ollama", ollama_base_url=self.url)
        FakeTranslator.status = 404
        self.assertIn("não tem o modelo translategemma:12b", self.ask("Zensur", 400)["detail"])

    def test_the_notes_wait_while_the_user_translates(self):
        with db.db_session() as conn:
            conn.execute("UPDATE notes SET ai_read = 0")
            conn.execute("INSERT INTO notes (document_id, number, text, start_page) VALUES (?, '1', 'Ana Prado, A cortina do palco (Recife, 1990)', 1)", (self.doc,))
        self.addCleanup(self.settings, llm_provider="none", ai_review="")
        translation._last = time.monotonic()
        self.settings(llm_provider="ollama", llm_model="teste", ollama_base_url=self.url, ai_review="1")
        time.sleep(0.3)
        self.assertTrue(self.call("GET", "/api/ai")["running"])
        self.assertEqual(FakeTranslator.asked, [])
        translation._last = float("-inf")
        for _ in range(100):
            if FakeTranslator.asked:
                break
            time.sleep(0.05)
        self.assertEqual(FakeTranslator.asked[0]["model"], "teste")

    def test_a_free_key_has_its_own_address(self):
        with mock.patch.dict(os.environ):
            del os.environ["COTEJO_DEEPL_URL"]
            self.assertEqual((deepl_url("a:fx"), deepl_url("a")), ("https://api-free.deepl.com", "https://api.deepl.com"))


if __name__ == "__main__":
    unittest.main()
