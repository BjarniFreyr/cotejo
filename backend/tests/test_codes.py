"""The codes: the codebook shared with the plugin, what is done to a code wherever it is, and finding what has it."""

import json
import time
import unittest

from app import db
from app.services import codebook, codes, zotero_write
from app.services.codebook import NOTE_TAG, Book
from tests.test_highlights import HighlightCase
from tests.test_zotero import FOLDER, tree


def meta(color="", memo="", at=1, removed=False):
    return {"color": color, "memo": memo, "updatedAt": at, "removed": removed, "revived": 0}


class TestCodebook(unittest.TestCase):
    def test_names(self):
        self.assertEqual(codebook.path_of("cod: Tema / Sub "), "Tema/Sub")
        self.assertEqual(codebook.key_of("COD:Tema/Sub"), "tema/sub")
        self.assertEqual(codebook.path_of("cod: a//b"), "a//b", "an empty part makes it a single name, as in the plugin")
        self.assertEqual(codebook.above("a//b"), [])
        self.assertEqual(codebook.clean(" cod:  Tema / dois   nomes / "), "Tema/dois nomes")
        self.assertFalse(codebook.is_code("cod:") or codebook.is_code("codigo"))
        self.assertTrue(codebook.under("a/b", "a") and not codebook.under("ab", "a"))

    def test_all_has_the_parents_and_reads_in_order(self):
        book = Book(["cod: b/10", "cod: b/2", "cod: á/x"])
        self.assertEqual(book.all(["cod: c"]), ["cod: á", "cod: á/x", "cod: b", "cod: b/2", "cod: b/10", "cod: c"])
        self.assertEqual(Book(["cod:a"]).tag_for("novo"), "cod:novo", "written as the others")
        self.assertEqual(book.tag_for("B / 2"), "cod: b/2")

    def test_the_latest_change_wins_whichever_side(self):
        book = Book(["cod: a", "cod: b"], {"a": meta("#e5484d", at=5), "b": meta(at=5)})
        book.join({"codes": ["cod: c", "cod: d"], "meta": {"a": {"color": "#30a46c", "updatedAt": 9}, "b": {"updatedAt": 3, "memo": "velho"}, "d": {"updatedAt": 9, "removed": True}}})
        self.assertEqual(book.codes, {"cod: a", "cod: b", "cod: c"})
        self.assertEqual((book.live("a")["color"], book.live("b")["memo"], book.live("d")), ("#30a46c", "", None))
        book.join({"codes": [], "meta": {"c": {"updatedAt": 9, "removed": True}, "a": {"updatedAt": 99, "removed": True}}}, used=["cod: a"])
        self.assertEqual(book.codes, {"cod: a", "cod: b"}, "one still in use stays")

    def test_renaming_joins_colours_and_memos(self):
        book = Book(["cod: a/b", "cod: a/b/b", "cod: z"], {"a/b": meta(memo="um"), "z": meta("#30a46c", "dois"), "a/b/b": meta("#e5484d")})
        book.rename({"cod: a/b": "cod: a", "cod: a/b/b": "cod: a/b"})
        self.assertEqual((book.live("a")["memo"], book.live("a/b")["color"], book.live("a/b")["memo"], book.live("a/b/b")), ("um", "#e5484d", "", None))
        book.rename({"cod: a": "cod: z"})
        self.assertEqual((book.live("z")["color"], book.live("z")["memo"]), ("#30a46c", f"dois{codebook.MEMO_SEPARATOR}um"))
        self.assertIsNotNone(book.live("a") or book.meta["a"], "a parent of what is left")

    def test_the_note_goes_and_comes_back(self):
        book = Book(["cod: <a> & “b”"], {"<a> & “b”": meta("#e5484d", "linha 1\nlinha 2", 7)})
        note = codebook.write_note(book, {"tema:": {"codes": ["tema: x"]}})
        back = codebook.read_note(f'<div class="zotero-note znv1">{note}</div>'.replace(' data-qdacodes-store="1"', ""))
        self.assertTrue(codebook.same_section(back["cod:"], book.section()))
        self.assertEqual(back["tema:"], {"codes": ["tema: x"]}, "what is of another prefix stays")
        self.assertIn("<em>(Red)</em><br/>linha 1<br/>linha 2", note)
        self.assertEqual(codebook.read_note("<p>nada</p>"), {})


class CodeCase(HighlightCase):
    def setUp(self):
        super().setUp()
        # A code is also in a work that is not here, in an item, and in the trash.
        other = self.z.item("OTHR0001", title="Fora do Cotejo", tags=["cod: formação", "outra"])
        self.z.highlight(self.z.attach(other, "FILE0030", "attachments:fora.pdf"), "NOTE0030", "Longe daqui", tags=["cod: formação/jovens"])
        self.z.write("INSERT INTO deletedItems VALUES (?)", self.z.highlight(self.book_pdf, "NOTE0031", "Na lixeira", tags=["cod: formação"]))
        self.z.note("CODEBOOK", self.note({"codes": ["cod: formação", "cod: livre"], "meta": {"formação": {"color": "#e5484d", "memo": "quem", "updatedAt": 5}}}), tags=[NOTE_TAG])
        self.sync()

    def note(self, section):
        return f'<div class="zotero-note znv1"><pre data-qdacodes-store="1">{codebook._escape(json.dumps({"qdaCodesCodebook": 1, "prefixes": {"cod:": section}}))}</pre></div>'

    def tree(self, **more):
        return {c["path"]: c for c in self.call("GET", "/api/codes")["codes"]}

    def in_note(self):
        return codebook.read_note(self.api.data("CODEBOOK")["note"])["cod:"]

    def tags(self, key):
        return sorted(t["tag"] for t in self.api.data(key)["tags"])

    def ident(self, key):
        return self.shown(key)["id"]


class TestCodes(CodeCase):
    def test_the_tree_comes_from_the_tags_and_the_note(self):
        t = self.tree()
        self.assertEqual(list(t), ["formação", "formação/jovens", "livre"])
        c = t["formação"]
        self.assertEqual((c["color"], c["memo"], c["own"], c["total"], c["elsewhere"]), ("#e5484d", "quem", 1, 1, 1))
        with db.db_session() as conn:
            self.assertEqual(codes.waiting(conn), ([], 0), "looking sends nothing")
        self.assertEqual(self.sync()["updated"], [])

    def test_coding_many_highlights_is_one_change(self):
        a, b = self.mark("FILE0020", "A frase de número 1"), self.mark("FILE0020", "como mostrou Prado")
        r = self.call("POST", "/api/highlight-codes", {"ids": [a["id"], b["id"]], "add": ["Formação", "novo / filho"]})
        self.assertEqual([h["tags"] for h in r["changed"]], [["cod: formação", "cod: novo/filho"]] * 2)
        t = self.call("GET", "/api/codes")
        self.assertEqual(t["recent"], ["novo/filho", "formação"])
        r = self.call("POST", "/api/highlight-codes", {"ids": [a["id"]], "remove": ["formação"]})
        self.assertEqual(r["changed"][0]["tags"], ["cod: novo/filho"])
        self.call("POST", f"/api/highlight-edits/{r['undoable']['id']}/undo")
        r = self.call("POST", f"/api/highlight-edits/{r['undoable']['id'] - 1}/undo")
        self.assertEqual([h["tags"] for h in r["changed"]], [[], []])
        self.call("POST", "/api/highlight-codes", {"ids": [a["id"], self.ident("NOTE0001")], "add": ["x"]}, status=400)
        self.call("POST", "/api/highlight-codes", {"ids": [a["id"]], "add": [" / "]}, status=400)
        self.assertEqual(self.mark("FILE0020", "trabalho em cena", codes=["livre"])["tags"], ["cod: livre"])

    def test_a_code_made_here_reaches_the_note(self):
        self.open()
        self.call("POST", "/api/codes", {"name": "Trabalho/som", "color": "#30a46c", "memo": "o que é"})
        self.settle()
        self.assertEqual(set(self.in_note()["codes"]), {"cod: formação", "cod: livre", "cod: Trabalho/som", "cod: formação/jovens"})
        self.assertEqual(self.in_note()["meta"]["trabalho/som"]["memo"], "o que é")
        self.assertFalse(self.queue()["codes"])
        writes = self.api.writes
        self.call("PATCH", "/api/codes", {"key": "trabalho/som", "color": "#30a46c"})
        self.settle()
        self.assertEqual(self.api.writes, writes, "nothing changed")
        self.call("POST", "/api/codes", {"name": "trabalho / SOM"}, status=400)

    def test_a_colour_goes_to_the_codes_inside_and_is_undone_at_once(self):
        for name, color in (("formação/jovens/atores", "#30a46c"), ("formação/adultos", ""), ("formaçãozinha", "")):
            self.call("POST", "/api/codes", {"name": name, "color": color})
        self.call("PATCH", "/api/codes", {"key": "formação/jovens", "memo": "até 14"})
        before = self.tree()
        colors = lambda t: {k: c["color"] for k, c in t.items() if c["color"]}
        red = dict.fromkeys(["formação", "formação/adultos", "formação/jovens", "formação/jovens/atores"], "#e5484d")

        # its own colour is the same, and only those inside change
        r = self.call("PATCH", "/api/codes", {"key": "formação", "color": "#e5484d", "children": True})
        self.assertEqual((colors(self.tree()), self.tree()["formação/jovens"]["memo"]), (red, "até 14"))
        self.assertEqual((r["undoable"]["action"], r["undoable"]["label"]), ("describe", "formação"))
        again = self.call("PATCH", "/api/codes", {"key": "formação", "color": "#e5484d", "children": True})
        self.assertEqual(again["undoable"], r["undoable"], "nothing changed")
        self.open()
        self.settle()
        self.assertEqual({k: m["color"] for k, m in self.in_note()["meta"].items() if m.get("color")}, red)

        self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        self.assertEqual(self.tree(), before)
        self.settle()
        self.assertEqual({k: m["color"] for k, m in self.in_note()["meta"].items() if m.get("color")}, colors(before))

        self.call("PATCH", "/api/codes", {"key": "formação", "color": "", "children": True})
        self.assertEqual(colors(self.tree()), {}, "no colour goes to them too")

    def test_undoing_a_code_made_here_does_not_let_the_note_bring_it_back(self):
        self.open()
        made = self.call("POST", "/api/codes", {"name": "engano"})
        self.settle()
        self.assertIn("cod: engano", self.in_note()["codes"])
        self.call("POST", f"/api/codes/undo/{made['undoable']['id']}")
        self.settle()
        self.sync()
        self.assertNotIn("engano", self.tree())
        self.assertNotIn("cod: engano", self.in_note()["codes"])

    def test_renaming_reaches_everything_and_is_undone(self):
        before = tree(FOLDER)
        r = self.call("POST", "/api/codes/rename", {"key": "formação", "to": "Pagamento/formação"})
        self.assertEqual(r["key"], "pagamento/formação")
        self.assertEqual({k: v for k, v in tree(FOLDER).items() if "zotero.sqlite" in k}, {k: v for k, v in before.items() if "zotero.sqlite" in k})
        self.open()
        self.settle()
        self.assertEqual(self.tags("NOTE0001"), ["cod: Pagamento/formação"])
        self.assertEqual(self.tags("NOTE0030"), ["cod: Pagamento/formação/jovens"])
        self.assertEqual((self.tags("NOTE0031"), self.api.data("NOTE0031")["deleted"]), (["cod: Pagamento/formação"], 1))
        self.assertEqual(self.tags("OTHR0001"), ["cod: Pagamento/formação", "outra"])
        note = self.in_note()["meta"]
        self.assertEqual((note["pagamento/formação"]["memo"], note["formação"]["removed"]), ("quem", True))
        self.sync()
        self.assertEqual(list(self.tree()), ["livre", "Pagamento", "Pagamento/formação", "Pagamento/formação/jovens"])

        self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        self.settle()
        self.assertEqual((self.tags("NOTE0001"), self.tags("NOTE0030"), self.tags("OTHR0001")), (["cod: formação"], ["cod: formação/jovens"], ["cod: formação", "outra"]))
        self.assertEqual((self.tags("NOTE0031"), self.api.data("NOTE0031")["deleted"]), (["cod: formação"], 1))
        self.sync()
        t = self.tree()
        self.assertEqual((list(t), t["formação"]["memo"]), (["formação", "formação/jovens", "livre"], "quem"))

    def test_the_empty_record_of_the_plugin_does_not_erase_a_memo_that_came_back(self):
        self.open()
        r = self.call("POST", "/api/codes/rename", {"key": "formação", "to": "Pagamento"})
        self.settle()
        self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        self.settle()

        def plugin_empties():
            section = self.in_note()
            section["meta"]["formação"] = {"updatedAt": section["meta"]["formação"]["updatedAt"] + 1000}
            self.api.change("CODEBOOK", note=self.note(section))
            self.z.write("UPDATE itemNotes SET note = ? WHERE itemID = (SELECT itemID FROM items WHERE key = 'CODEBOOK')", self.note(section))
            self.sync()
            self.settle()
            return self.tree()["formação"]["memo"], self.in_note()["meta"]["formação"].get("memo", "")

        self.assertEqual(plugin_empties(), ("quem", "quem"), "the plugin found the code in use before it read the note")
        self.assertEqual(plugin_empties(), ("", ""), "the second time, it was the user")

    def test_the_note_waits_for_the_plugin_when_a_code_comes_back(self):
        self.open()
        r = self.call("POST", "/api/codes/rename", {"key": "formação", "to": "Pagamento"})
        self.settle()
        zotero_write.SETTLE = 0.6
        self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        start = time.monotonic()
        self.settle()
        self.assertGreater(time.monotonic() - start, 0.6)
        self.assertGreater(self.in_note()["meta"]["formação"]["updatedAt"], (time.time() - 0.6) * 1000, "dated when it goes, and not when it was undone")

    def test_a_code_the_plugin_brings_back_keeps_its_memo(self):
        self.call("POST", "/api/codes/delete", {"keys": ["livre"]})
        section = {"codes": ["cod: livre"], "meta": {"livre": {"memo": "de volta", "updatedAt": int(time.time() * 1000) + 5000}}}
        self.z.write("UPDATE itemNotes SET note = ? WHERE itemID = (SELECT itemID FROM items WHERE key = 'CODEBOOK')", self.note(section))
        self.z.highlight(self.book_pdf, "NOTE0032", "De novo", tags=["cod: livre"])
        self.sync()
        self.assertEqual(self.tree()["livre"]["memo"], "de volta")

    def test_joining_two_codes(self):
        self.call("PATCH", "/api/codes", {"key": "livre", "memo": "outro"})
        r = self.call("POST", "/api/codes/rename", {"key": "formação", "to": "LIVRE"})
        t = {c["path"]: c for c in r["codes"]}
        self.assertEqual((list(t), r["undoable"]["action"]), (["livre", "livre/jovens"], "join"))
        self.assertEqual((t["livre"]["color"], t["livre"]["memo"], t["livre"]["own"]), ("#e5484d", f"outro{codebook.MEMO_SEPARATOR}quem", 1))
        self.call("POST", "/api/codes/rename", {"key": "livre", "to": "livre/dentro"}, status=400)
        self.call("POST", "/api/codes/rename", {"key": "não há", "to": "x"}, status=400)

    def test_a_code_moved_out_leaves_the_one_it_was_in(self):
        self.call("POST", "/api/codes", {"name": "cena/luz/cor"})
        r = self.call("POST", "/api/codes/move", {"keys": ["cena/luz/cor"], "to": "formação"})
        self.assertEqual([c["path"] for c in r["codes"]], ["cena", "cena/luz", "formação", "formação/cor", "formação/jovens", "livre"])
        r = self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        self.assertEqual([c["path"] for c in r["codes"]], ["cena", "cena/luz", "cena/luz/cor", "formação", "formação/jovens", "livre"])
        r = self.call("POST", "/api/codes/rename", {"key": "cena/luz/cor", "to": "cor"})
        self.assertEqual([c["path"] for c in r["codes"]], ["cor", "formação", "formação/jovens", "livre"])

    def test_moving_many_is_one_change(self):
        a = self.mark("FILE0020", "A frase de número 1", codes=["livre", "Cena/Luz"])
        self.call("PATCH", "/api/codes", {"key": "livre", "memo": "um"})
        was = self.tree()
        # what is inside another that moves goes along, and one already there stays
        r = self.call("POST", "/api/codes/move", {"keys": ["formação/jovens", "formação", "livre", "cena/luz"], "to": "CENA"})
        self.assertEqual([c["path"] for c in r["codes"]], ["Cena", "Cena/formação", "Cena/formação/jovens", "Cena/livre", "Cena/Luz"])
        self.assertEqual((r["undoable"]["action"], r["undoable"]["label"]), ("rename", "formação, livre"))
        self.assertEqual(json.loads(self.shown(a["zotero_key"])["tags_json"]), ["cod: Cena/Luz", "cod: Cena/livre"])
        self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        self.assertEqual(self.tree(), was)
        r = self.call("POST", "/api/codes/move", {"keys": ["cena/luz", "formação/jovens"]})
        self.assertEqual([c["path"] for c in r["codes"]], ["Cena", "formação", "jovens", "livre", "Luz"])
        self.call("POST", "/api/codes/move", {"keys": ["livre", "cena"], "to": "cena"}, status=400)

    def test_joining_many_with_one(self):
        a = self.mark("FILE0020", "A frase de número 1", codes=["um/x", "dois/X", "livre"])
        for key, memo in (("um", "primeiro"), ("dois", "segundo"), ("livre", "terceiro")):
            self.call("PATCH", "/api/codes", {"key": key, "memo": memo})
        was = self.tree()
        r = self.call("POST", "/api/codes/move", {"keys": ["um", "dois"], "to": "livre", "join": True})
        t = {c["path"].lower(): c for c in r["codes"]}
        self.assertEqual((list(t), r["undoable"]["action"]), (["formação", "formação/jovens", "livre", "livre/x"], "join"))
        self.assertEqual(t["livre"]["memo"], codebook.MEMO_SEPARATOR.join(["terceiro", "primeiro", "segundo"]))
        self.assertEqual(len(json.loads(self.shown(a["zotero_key"])["tags_json"])), 2, "the two x are one, however they were written")
        self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        self.assertEqual(self.tree(), was)

    def test_deleting_keeps_the_highlights_and_what_changed_there_meanwhile(self):
        self.api.change("NOTE0001", tags=["cod: formação", "do tablet"])  # not synchronised here yet
        r = self.call("POST", "/api/codes/delete", {"keys": ["formação"]})
        self.assertEqual([c["path"] for c in r["codes"]], ["livre"])
        self.open()
        self.settle()
        self.assertEqual((self.tags("NOTE0001"), self.tags("NOTE0030"), self.tags("NOTE0031"), self.tags("OTHR0001")), (["do tablet"], [], [], ["outra"]))
        self.assertTrue(self.in_note()["meta"]["formação"]["removed"] and self.in_note()["meta"]["formação/jovens"]["removed"])
        self.assertEqual(self.in_note()["codes"], ["cod: livre"])

    def test_deleting_many_is_one_change(self):
        self.call("POST", "/api/codes", {"name": "fica"})
        before = self.tree()
        tags = {k: self.tags(k) for k in ("NOTE0001", "NOTE0030", "NOTE0031", "OTHR0001")}
        self.call("POST", "/api/codes/delete", {"keys": ["livre", "não há"]}, status=400)
        self.assertEqual(self.tree(), before, "one that is not there stops them all")
        r = self.call("POST", "/api/codes/delete", {"keys": ["formação/jovens", "livre", "formação"]})
        self.assertEqual([c["path"] for c in r["codes"]], ["fica"])
        self.assertEqual((r["undoable"]["action"], r["undoable"]["label"]), ("delete", "livre, formação"), "the one inside another goes with it")
        r = self.call("POST", f"/api/codes/undo/{r['undoable']['id']}")
        self.assertEqual({c["key"]: c for c in r["codes"]}, before)
        self.open()
        self.settle()
        self.assertEqual({k: self.tags(k) for k in tags}, tags)

    def test_a_highlight_deleted_here_is_renamed_too_and_comes_back_with_the_new_name(self):
        gone = self.call("DELETE", f"/api/highlights/{self.ident('NOTE0001')}")
        self.call("POST", "/api/codes/rename", {"key": "formação", "to": "nova"})
        self.open()
        self.settle()
        self.assertEqual((self.tags("NOTE0001"), self.api.data("NOTE0001")["deleted"]), (["cod: nova"], 1))
        back = self.call("POST", f"/api/highlight-edits/{gone['undoable']['id']}/undo")
        self.assertEqual(back["changed"][0]["tags"], ["cod: nova"])

    def test_what_the_plugin_writes_meanwhile_is_kept(self):
        self.call("PATCH", "/api/codes", {"key": "formação", "color": "#30a46c"})
        self.api.change("CODEBOOK", note=self.note({"codes": ["cod: formação", "cod: livre", "cod: do plugin"], "meta": {"livre": {"memo": "lá", "updatedAt": 50}, "formação": {"color": "#e5484d", "memo": "quem", "updatedAt": 5}}}))
        self.open()
        self.settle()
        note = self.in_note()
        self.assertIn("cod: do plugin", note["codes"])
        self.assertEqual((note["meta"]["livre"]["memo"], note["meta"]["formação"]["color"]), ("lá", "#30a46c"))
        self.assertIn("do plugin", self.tree())

    def test_the_note_is_made_when_there_is_none(self):
        self.api.change("CODEBOOK", deleted=True)
        self.open()
        self.call("POST", "/api/codes", {"name": "x"})
        self.settle()
        made = [d for d in self.api.tagged(NOTE_TAG) if not d.get("deleted")]
        self.assertEqual(len(made), 1)
        self.assertIn("cod: x", codebook.read_note(made[0]["note"])["cod:"]["codes"])

    def test_pinned_codes_follow_a_new_name(self):
        self.call("PATCH", "/api/codes", {"key": "formação/jovens", "pinned": True})
        self.assertEqual(self.call("POST", "/api/codes/rename", {"key": "formação", "to": "c"})["pinned"], ["c/jovens"])
        self.assertEqual(self.call("PATCH", "/api/codes", {"key": "c/jovens", "pinned": False})["pinned"], [])

    def test_finding_by_codes(self):
        a, b, c = (self.mark("FILE0020", w, codes=k) for w, k in (("A frase de número 1", ["t/a"]), ("como mostrou Prado", ["t/b", "u"]), ("trabalho em cena", ["u"])))
        ids = lambda **q: {int(i["id"][1:]) for g in self.call("POST", "/api/codes/passages", q)["groups"] for i in g["items"]}
        self.assertEqual(ids(every=["t"]), {a["id"], b["id"]})
        self.assertEqual(ids(every=["t"], branch=False), set())
        self.assertEqual(ids(every=["t", "u"]), {b["id"]})
        self.assertEqual(ids(some=["t/a", "u"]), {a["id"], b["id"], c["id"]})
        self.assertEqual(ids(some=["u"], none=["t"]), {c["id"]})
        self.assertEqual(ids(), {a["id"], b["id"], c["id"], self.ident("NOTE0001")})
        self.assertEqual(ids(work_id=999), set())
        found = self.call("POST", "/api/codes/passages", {"every": ["t/b"]})["groups"][0]["items"][0]
        self.assertEqual((found["codes"], found["text"]), (["t/b", "u"], "como mostrou Prado"))


if __name__ == "__main__":
    unittest.main()
