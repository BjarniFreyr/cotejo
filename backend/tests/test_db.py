"""Migrations and stored PDF paths."""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import db


class TestMigrations(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "pdfs").mkdir()
        for name, value in (("DATA_DIR", self.dir), ("PDF_DIR", self.dir / "pdfs"), ("DB_PATH", self.dir / "t.db")):
            p = mock.patch.object(db, name, value)
            p.start()
            self.addCleanup(p.stop)

    def _old_database(self, *paths):
        conn = sqlite3.connect(self.dir / "t.db")
        conn.executescript(db.SCHEMA_SQL)
        for i, p in enumerate(paths):
            conn.execute("INSERT INTO works (bib_key, title, slug, year, pdf_path) VALUES (?, 't', ?, 2000, ?)", (f"k{i}", f"s{i}", p))
        conn.commit()
        conn.close()

    def _paths(self):
        with db.db_session() as conn:
            return [r["path"] for r in conn.execute("SELECT path FROM documents ORDER BY id")]

    def test_path_from_a_moved_project_becomes_relative(self):
        (self.dir / "pdfs" / "book.pdf").write_bytes(b"%PDF-")
        gone = r"C:\elsewhere\data\pdfs\gone.pdf"
        self._old_database(r"C:\old\place\data\pdfs\book.pdf", gone, "")
        db.init_db()
        self.assertEqual(self._paths(), ["pdfs/book.pdf", gone])
        self.assertEqual(db.resolve_upload("pdfs/book.pdf"), (self.dir / "pdfs" / "book.pdf").resolve())
        self.assertIsNone(db.resolve_upload(gone))

    def test_migrations_run_once_and_back_up_first(self):
        self._old_database("")
        db.init_db()
        db.init_db()
        self.assertEqual(len(list((self.dir / "backups").glob("*.db"))), 1)
        with db.db_session() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], len(db.MIGRATIONS))

    def test_printed_page_leaves_the_explanation(self):
        self._old_database("")
        conn = sqlite3.connect(self.dir / "t.db")
        conn.execute("ALTER TABLE citation_events DROP COLUMN printed_page")
        for text in (
            "Endnote 42 · Chapter 1 · p. 37 · primary source (archive)",
            "Endnote 3 · Notes · PDF p. 9 · secondary literature · note marker not found in body text",
            "Detected explicit citation",
        ):
            conn.execute("INSERT INTO citation_events (citing_work_id, cited_author_name, cited_title, explanation) VALUES (1, 'a', 't', ?)", (text,))
        conn.commit()
        conn.close()
        db.init_db()
        with db.db_session() as conn:
            rows = [tuple(r) for r in conn.execute("SELECT printed_page, explanation FROM citation_events ORDER BY id")]
        self.assertEqual(rows, [
            ("37", "Nota 42 · Chapter 1 · fonte primária (arquivo)"),
            ("", "Nota 3 · Notes · bibliografia · chamada não encontrada no texto"),
            ("", "Detected explicit citation"),
        ])

    def test_files_already_read_go_back_to_the_queue_for_their_positions(self):
        self._old_database("", "")
        conn = sqlite3.connect(self.dir / "t.db")
        conn.row_factory = sqlite3.Row
        for migrate in db.MIGRATIONS[:4]:
            migrate(conn)
        conn.execute("PRAGMA user_version = 4")
        conn.executemany(
            "INSERT INTO documents (work_id, source, path, format, is_main, status, error) VALUES (?, 'zotero', '', ?, ?, ?, ?)",
            [(1, "pdf", 1, "read", ""), (1, "epub", 0, "stored", ""), (2, "epub", 0, "stored", ""), (1, "pdf", 0, "stored", "")],
        )
        conn.commit()
        conn.close()
        db.init_db()
        with db.db_session() as conn:
            self.assertEqual([tuple(r) for r in conn.execute("SELECT is_main, status FROM documents ORDER BY id")],
                             [(1, "pending"), (0, "stored"), (1, "pending"), (0, "stored")])

    def test_unused_tables_go_only_when_empty(self):
        self._old_database("")
        conn = sqlite3.connect(self.dir / "t.db")
        conn.execute("CREATE TABLE cohorts (id INTEGER)")
        conn.execute("CREATE TABLE triage_items (id INTEGER)")
        conn.execute("INSERT INTO triage_items VALUES (1)")
        conn.execute("CREATE TABLE iclr_drafts (title TEXT, abstract TEXT, sections_json TEXT)")
        conn.execute("INSERT INTO iclr_drafts VALUES ('Untitled manuscript', '', '[]')")
        conn.commit()
        conn.close()
        db.init_db()
        with db.db_session() as conn:
            names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master")}
        self.assertEqual(names & {"cohorts", "triage_items", "iclr_drafts"}, {"triage_items"})

    def test_new_database_makes_no_backup(self):
        db.init_db()
        self.assertFalse((self.dir / "backups").exists())

    def test_an_upload_outside_the_folder_is_refused(self):
        (self.dir / "secret.pdf").write_bytes(b"%PDF-")
        self.assertIsNone(db.resolve_upload("secret.pdf"))
        self.assertIsNone(db.resolve_upload("pdfs/../secret.pdf"))
        self.assertIsNone(db.resolve_upload(str(self.dir / "secret.pdf")))


if __name__ == "__main__":
    unittest.main()
