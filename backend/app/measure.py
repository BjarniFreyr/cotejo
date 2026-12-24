"""Mede a leitura das citações contra o que o usuário conferiu: `uv run python -m app.measure [--aceitar]`.

It reads each work with answers again, in a copy of the database in memory, and compares. It ends with an
error if any work got worse than in `gabarito.json`, which `--aceitar` replaces with the present result.
"""

import json
import sqlite3
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Dict

from app.db import DB_PATH, init_db
from app.services import answers
from app.services.documents import resolve_document
from app.services.ingestor import parse_document, store_reading

BASELINE = DB_PATH.parent / "gabarito.json"
WORKERS = 4


def _copy() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    original = sqlite3.connect(DB_PATH)
    try:
        original.backup(conn)
    finally:
        original.close()
    return conn


def measure(workers: int = WORKERS) -> Dict[str, Dict[str, Any]]:
    conn = _copy()
    todo = []
    for r in conn.execute("SELECT DISTINCT citing_work_id AS id FROM citation_events WHERE review != '' UNION SELECT work_id FROM citation_edits WHERE undone = 0").fetchall():
        doc = conn.execute("SELECT * FROM documents WHERE work_id = ? AND is_main = 1", (r["id"],)).fetchone()
        file = resolve_document(conn, doc) if doc else None
        if (said := answers.answers_of(conn, r["id"])) and file:
            todo.append((r["id"], doc["id"], file, said))
    results = {}
    with ProcessPoolExecutor(workers) as pool:
        for (work_id, document_id, _, said), parsed in zip(todo, pool.map(parse_document, [t[2] for t in todo])):
            conn.execute("DELETE FROM citation_edits WHERE work_id = ?", (work_id,))
            conn.execute("DELETE FROM citation_events WHERE citing_work_id = ?", (work_id,))
            stats = store_reading(conn, work_id, document_id, parsed)
            work = conn.execute("SELECT title, bib_key FROM works WHERE id = ?", (work_id,)).fetchone()
            notes, expected = answers.notes_expected(conn, work_id)
            results[work["bib_key"]] = {
                "title": work["title"], "systems": list(stats["profile"]["systems"]), "notes": notes, "notes_expected": expected, **answers.compare(conn, work_id, said),
            }
    conn.close()
    return results


def worse(now: Dict[str, Dict[str, Any]], before: Dict[str, Dict[str, Any]]) -> Dict[str, str]:
    """The works read worse than before, counting only what both measures have: the answers may have grown."""
    found = {}
    for key in now.keys() & before.keys():
        a, b = now[key], before[key]
        for column, of, name in (("found", "answers", "citações encontradas"), ("identified", "answers", "obras identificadas"), ("notes", "notes_expected", "notas lidas")):
            if a[of] and b[of] and a[column] / a[of] < b[column] / b[of] - 1e-9:
                found[key] = f"{name}: {b[column]} de {b[of]} antes, {a[column]} de {a[of]} agora"
                break
    return found


def main() -> int:
    init_db()
    results = measure()
    if not results:
        print("Nenhuma citação foi conferida ainda. No Leitor, escolha “Amostra para o gabarito”.")
        return 0

    def share(part: int, whole: int) -> str:
        return f"{100 * part / whole:3.0f}% ({part}/{whole})" if whole else "–"

    print(f"{'obra':42}{'encontradas':>17}{'identificadas':>17}{'falsas':>15}{'notas':>19}  sistemas")
    total = dict.fromkeys(("answers", "found", "identified", "not_citations", "still_there", "notes", "notes_expected"), 0)
    for r in [*results.values(), None]:
        r = r or {**total, "title": "Total", "systems": []}
        print(f"{r['title'][:40]:42}{share(r['found'], r['answers']):>17}{share(r['identified'], r['answers']):>17}{share(r['still_there'], r['not_citations']):>15}"
              f"{share(r['notes'], r['notes_expected']):>19}  {', '.join(r['systems'])}")
        for k in total:
            total[k] += r[k]
    before = json.loads(BASELINE.read_text(encoding="utf-8")) if BASELINE.is_file() else {}
    regressions = worse(results, before)
    for key, why in regressions.items():
        print(f"PIOROU {results[key]['title'][:50]}: {why}")
    if "--aceitar" in sys.argv or not before:
        Path(BASELINE).write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Resultado guardado em {BASELINE}.")
        return 0
    return int(bool(regressions))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())
