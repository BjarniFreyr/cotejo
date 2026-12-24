"""A small invented corpus: four authors, four works, two currents, one hypothesis."""

from app.db import db_session, init_db, rebuild_fts

ANA, BENTO, CARLA, HALE = 1, 2, 3, 4  # thinker ids
PALCO, TEATROS, CAMARIM, STAGE = 1, 2, 3, 4  # work ids
SOCIAL, TRABALHO, ATLANTIC = 1, 2, 3  # school ids; TRABALHO sits under SOCIAL

AUTHORS = ["Ana Prado", "Bento Lima", "Carla Nunes", "David Hale"]
WORKS = [
    ("prado1998", "Maestros do palco", 1998, 1),
    ("lima2005", "Teatros e ofícios", 2005, 1),
    ("nunes2011", "Arquivos do camarim", 2011, 1),
    ("hale1990", "Comedy on Stage", 1990, 0),
]
# citing work, cited work, stance, depth, page, passage
EVENTS = [
    (PALCO, STAGE, "builds_on", "central", 12, "Como mostrou Hale, os maestros ensaiavam cedo e raramente voltavam."),
    (PALCO, STAGE, "criticizes", "supporting", 40, "Hale não considera o pagamento forçado nos teatros do sul."),
    (TEATROS, STAGE, "cites", "passing", 7, "Sobre o trabalho infantil em cena, ver Hale."),
    (TEATROS, PALCO, "builds_on", "substantive", 33, "Prado descreve o pagamento de atores no palco."),
    (CAMARIM, PALCO, "cites", "supporting", 21, "O camarim recebia aprendizes, segundo Prado."),
]


def load() -> None:
    init_db()
    with db_session() as conn:
        if conn.execute("SELECT 1 FROM works").fetchone():
            return
        for i, name in enumerate(AUTHORS, 1):
            conn.execute("INSERT INTO thinkers (id, name, slug) VALUES (?, ?, ?)", (i, name, f"a{i}"))
        for i, (key, title, year, held) in enumerate(WORKS, 1):
            conn.execute(
                "INSERT INTO works (id, bib_key, title, slug, year, held, abstract) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (i, key, title, key, year, held, f"{title}: pagamento de aprendizes nos teatros."),
            )
            # each author wrote the work of the same position
            conn.execute("INSERT INTO work_authors (work_id, thinker_id, author_name) VALUES (?, ?, ?)", (i, i, AUTHORS[i - 1]))
        for citing, cited, stance, depth, page, quote in EVENTS:
            conn.execute(
                """INSERT INTO citation_events (citing_work_id, cited_work_id, cited_thinker_id, cited_author_name,
                       cited_title, cited_year, stance, engagement_depth, page_num, quote_passage, resolved)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (citing, cited, cited, AUTHORS[cited - 1], WORKS[cited - 1][1], WORKS[cited - 1][2], stance, depth, page, quote),
            )
        for i, (name, parent, member) in enumerate(
            [("História social", None, None), ("História social do trabalho", SOCIAL, ANA), ("Atlantic history", None, HALE)], 1
        ):
            conn.execute("INSERT INTO schools (id, name, slug, parent_id) VALUES (?, ?, ?, ?)", (i, name, f"c{i}", parent))
            if member:
                conn.execute("INSERT INTO school_members (school_id, thinker_id) VALUES (?, ?)", (i, member))
        conn.execute(
            """INSERT INTO hypotheses (code, title, claim, falsification_criterion, created_at, updated_at)
               VALUES ('H1', 'Pagamento', 'O pagamento de atores cresceu nos teatros', 'Registros sem aumento', '2026-01-01', '2026-01-01')"""
        )
        rebuild_fts(conn)
