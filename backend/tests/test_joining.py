"""Highlights that are pieces of one."""

import json
import unittest

from tests.test_highlights import HighlightCase


class TestJoining(HighlightCase):
    def work(self, key):
        return self.call("GET", f"/api/documents/{self.doc(key)}")["work_id"]

    def groups(self, key="FILE0020"):
        return [g["pieces"] for g in self.call("GET", f"/api/works/{self.work(key)}/joins")]

    def test_pieces_of_a_passage_become_one(self):
        a = self.mark("FILE0020", "A frase de número 1", comment="um", codes=["x"])
        b = self.mark("FILE0020", "trata do trabalho em cena", comment="dois")
        c = self.mark("FILE0020", "como mostrou Prado", comment="um", codes=["x"])
        found = self.call("GET", f"/api/works/{self.work('FILE0020')}/joins")
        self.assertEqual([(g["ids"], g["cut"]) for g in found], [([a["id"], b["id"], c["id"]], True)])
        r = self.call("POST", f"/api/works/{self.work('FILE0020')}/joins", {"groups": [found[0]["ids"]]})
        self.assertEqual((len(r["changed"]), r["left"], r["undoable"]["action"]), (1, 0, "join"))
        one = r["changed"][0]
        self.assertEqual((one["id"], one["text"], one["comment"], one["tags"]), (a["id"], "A frase de número 1 trata do trabalho em cena, como mostrou Prado", "um\ndois", ["cod: x"]))
        self.assertEqual(len(json.loads(self.shown(a["zotero_key"])["position_json"])["rects"]), 2)
        self.assertEqual(self.groups(), [])
        back = self.call("POST", f"/api/highlight-edits/{r['undoable']['id']}/undo")
        self.assertEqual([h["text"] for h in back["changed"]], [a["text"], b["text"], c["text"]])

    def test_in_zotero_the_first_stays_and_the_others_go_to_the_trash(self):
        a, b = self.mark("FILE0020", "A frase de número 1"), self.mark("FILE0020", "trata do trabalho")
        self.open()
        r = self.call("POST", f"/api/works/{self.work('FILE0020')}/joins", {"groups": [[b["id"], a["id"]]]})
        self.settle()
        self.assertEqual(self.api.data(a["zotero_key"])["annotationText"], "A frase de número 1 trata do trabalho")
        self.assertEqual(self.api.data(b["zotero_key"])["deleted"], 1)
        self.call("POST", f"/api/highlight-edits/{r['undoable']['id']}/undo")
        self.settle()
        self.assertEqual(self.api.data(a["zotero_key"])["annotationText"], a["text"])
        self.assertNotIn("deleted", self.api.data(b["zotero_key"]))

    def test_what_is_not_suggested(self):
        a = self.mark("FILE0020", "A frase de número 1")
        for other in ({"color": "#ff6666"}, {"kind": "underline"}):
            h = self.mark("FILE0020", "trata do trabalho", **other)
            self.assertEqual(self.groups(), [])
            self.call("DELETE", f"/api/highlights/{h['id']}")
        self.mark("FILE0020", "do trabalho")  # there is a word between them
        self.assertEqual(self.groups(), [])
        b = self.mark("FILE0020", "trata")
        self.assertEqual(self.groups(), [["A frase de número 1", "trata", "do trabalho"]])
        self.call("POST", "/api/highlight-codes", {"ids": [a["id"]], "add": ["x"]})
        self.call("POST", "/api/highlight-codes", {"ids": [b["id"]], "add": ["y"]})
        self.assertEqual(self.groups(), [["trata", "do trabalho"]], "told apart on purpose")
        self.assertEqual(self.call("POST", f"/api/works/{self.work('FILE0020')}/joins", {"groups": [[a["id"], b["id"]]]})["changed"][0]["tags"], ["cod: x", "cod: y"], "but the user may")

    def test_in_an_epub(self):
        text = self.page("FILE0021")["text"]
        first, second = [line for line in text.split("\n") if len(line) > 60][:2]
        self.mark("FILE0021", first[:20].strip())
        self.mark("FILE0021", first[20:].strip())
        self.mark("FILE0021", second)
        self.assertEqual([len(g) for g in self.groups("FILE0021")], [2], "the next paragraph stays apart")
        ids = self.call("GET", f"/api/works/{self.work('FILE0021')}/joins")[0]["ids"]
        r = self.call("POST", f"/api/works/{self.work('FILE0021')}/joins", {"groups": [ids]})
        self.assertEqual(r["changed"][0]["text"], first.strip().replace("Prado.1", "Prado."), "without the number of the note")

    def test_what_cannot_be_joined(self):
        a, b = self.mark("FILE0020", "A frase de número 1"), self.mark("FILE0021", "parágrafo 2. A segunda")
        work = self.work("FILE0020")
        for ids in ([a["id"]], [a["id"], b["id"]], [a["id"], 99999]):
            self.call("POST", f"/api/works/{work}/joins", {"groups": [ids]}, status=400)


if __name__ == "__main__":
    unittest.main()
