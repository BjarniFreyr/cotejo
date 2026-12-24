"""Taking the closed works to MAXQDA, with their codes, memos, comments and what each coded passage cites.

The user's own program, `plugin_maxqda`, knows how: `zotero2qdpx.py` puts the highlights in a copy of the PDF (an EPUB is
made into one by Calibre), and `remapear_mx.py` gives the right codes to what MAXQDA imported. It is used as it is, from its
folder, and never changed. Here is what it cannot know: which works are closed, what they cite, and what changed.

  status   the works, by what there is to do: new, changed since they were taken there (and how), the same, still open
  start    makes a folder with the PDFs of some works, in the background; `progress` follows it
  apply    gives the codes to a project of MAXQDA, after the user imported those PDFs in it

MAXQDA cannot update a document. One that changed is imported again, and what the user did in it there is lost, so
`maxqda_works` keeps how each work was when it was last taken, and nothing is compared with MAXQDA itself.

Both scripts run in another process: they use PyMuPDF, which is only safe here inside `pdf.py`, and they print and exit.
"""

import contextlib
import csv
import importlib.util
import io
import json
import logging
import multiprocessing
import os
import re
import shutil
import sqlite3
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from app.db import DATA_DIR, ROOT_DIR, db_session, insert_row
from app.language import say
from app.services import abnt, checking, codes, excerpts, maps
from app.services.codebook import above, key_of, order, path_of
from app.services.documents import resolve_document

log = logging.getLogger(__name__)

TOOL = ROOT_DIR.parent / "plugin_maxqda"
FOLDER = DATA_DIR / "maxqda"
WORK, MAP, META = "_trabalho", "mapa_codigos.json", "codigos_meta.json"  # as in zotero2qdpx.py
CONVERTED = "_conversoes_calibre"
PROJECTS = (".mqda", ".mx24")
COMMENT = 511  # characters in the comment of a segment, says the manual of MAXQDA
SECONDS = 2400  # Calibre alone may take 30 minutes in a long EPUB
SHOWN = 200

Row = Dict[str, Any]


class MaxqdaError(ValueError):
    """It cannot be taken there; the message is for the user."""


# --------------------------------------------------------------------------- what goes


def _gather(conn: sqlite3.Connection, work_ids: Iterable[int]) -> Dict[int, List[Row]]:
    """The files of each work with coded highlights, and in each the highlights as they go to MAXQDA."""
    condition = f"d.work_id IN (SELECT value FROM json_each(:works)) AND h.kind IN ('highlight', 'underline') AND d.format IN ('pdf', 'epub') AND {codes.CODED}"
    params = {"works": json.dumps(sorted(work_ids))}
    items = excerpts.of_highlights(conn, condition, params)
    excerpts.say_cited(conn, items)
    rows = {f"h{r['id']}": r for r in conn.execute(f"SELECT h.*, d.format, d.sha256 FROM highlights h JOIN documents d ON d.id = h.document_id WHERE {condition}", params)}
    names = {key_of(t): path_of(t) for t in codes.load(conn).all(codes.used(conn))}
    found: Dict[int, Dict[int, Row]] = {}
    for item in items:
        r = rows[item["id"]]
        doc = found.setdefault(item["work_id"], {}).setdefault(r["document_id"], {"id": r["document_id"], "format": r["format"], "sha256": r["sha256"], "marks": []})
        doc["marks"].append({
            "id": r["id"], "key": r["zotero_key"], "text": r["text"], "position": r["position_json"], "sortIndex": r["sort_index"], "page": item["printed_page"],
            "codes": sorted({names[key_of(t)] for t in codes.codes_in(item["tags"])}, key=order), "comment": item["comment"], "cites": item["cites"],
        })
    return {work: [{**doc, "marks": sorted(doc["marks"], key=lambda m: (m["sortIndex"], m["id"]))} for doc in docs.values()] for work, docs in found.items()}


def _state(docs: Sequence[Row]) -> Row:
    """What of a work reaches MAXQDA, to know later whether it changed. The colour does not."""
    return {
        "files": {str(d["id"]): d["sha256"] for d in docs},
        "marks": {
            m["key"]: {"passage": checking._seal(m["text"], m["position"], m["page"], m["comment"]), "codes": sorted(c.lower() for c in m["codes"]), "cites": m["cites"]}
            for d in docs for m in d["marks"]
        },
    }


def _differences(before: Row, now: Row) -> List[str]:
    a, b = before["marks"], now["marks"]
    both = a.keys() & b.keys()

    def different(what: str) -> int:
        return sum(a[k][what] != b[k][what] for k in both)

    count = checking._count
    files = sum(bool(sha and now["files"].get(d) and sha != now["files"][d]) for d, sha in before["files"].items())
    return [
        *count(len(b.keys() - a.keys()), "trecho novo", "trechos novos"),
        *count(len(a.keys() - b.keys()), "trecho a menos", "trechos a menos"),
        *count(different("passage"), "trecho ou comentário mudou", "trechos ou comentários mudaram"),
        *count(different("codes"), "trecho mudou de código", "trechos mudaram de código"),
        *count(different("cites"), "trecho mudou no que cita", "trechos mudaram no que citam"),
        *count(files, "arquivo mudou", "arquivos mudaram"),
    ]


def comment_of(mark: Row) -> str:
    """The user's comment and what the passage cites. When it does not fit, the last ones cited are only counted."""
    comment, cited = mark["comment"], [c for c in mark["cites"].split("; ") if c]
    room = COMMENT - len(f"p. {mark['page']} — ")  # remapear_mx.py puts the page before
    for n in range(len(cited), 0, -1):
        left = len(cited) - n
        said = f"Cita: {'; '.join(cited[:n])}{f' (e mais {left})' if left else ''}"
        whole = f"{comment} — {said}" if comment else said
        if len(whole) <= room:
            return whole
    return " — ".join(filter(None, (comment, f"Cita {len(cited)} {'obra' if len(cited) == 1 else 'obras'}" if cited else "")))


# --------------------------------------------------------------------------- what there is to do


def status(conn: sqlite3.Connection, collection: str = "") -> Row:
    only = maps.scope(conn, collection=collection)
    closings = checking.closed(conn, only)
    closed = {w for w, c in closings.items() if not c["reopened"]}
    taken = {r["work_id"]: r for r in conn.execute("SELECT * FROM maxqda_works") if only is None or r["work_id"] in only}
    gathered = _gather(conn, closed)
    groups: Dict[str, List[Row]] = {"new": [], "changed": [], "same": [], "open": []}
    begun = {
        r[0] for r in conn.execute(f"SELECT DISTINCT d.work_id FROM highlights h JOIN documents d ON d.id = h.document_id WHERE {codes.CODED}")
        if only is None or r[0] in only
    }
    for work in maps._works(conn, begun | closed | taken.keys()):
        w, last = work["id"], taken.get(work["id"])
        entry = {
            **{k: work[k] for k in ("id", "title", "author", "year")}, "marks": sum(len(d["marks"]) for d in gathered.get(w, ())), "why": "",
            "taken_at": last["taken_at"] if last else "", "documents": json.loads(last["documents_json"]) if last else [],
        }
        if w not in closed:
            groups["open"].append({**entry, "why": say("reabriu: {}", closings[w]["reopened"]) if w in closings else say("ainda não foi fechada")})
        elif w not in gathered:
            continue
        elif not last:
            groups["new"].append(entry)
        else:
            why = _differences(json.loads(last["state_json"]), _state(gathered[w]))
            groups["changed" if why else "same"].append({**entry, "why": ", ".join(why)})
    synced = conn.execute("SELECT value FROM app_settings WHERE key = 'zotero_synced_at'").fetchone()
    return {**groups, "synced_at": synced[0] if synced else "", "tool": (TOOL / "zotero2qdpx.py").is_file(), "exports": _exports(conn), "progress": progress()}


def _exports(conn: sqlite3.Connection) -> List[Row]:
    return [
        {
            "id": r["id"], "made_at": r["made_at"], "folder": str(FOLDER / r["folder"]), "there": (FOLDER / r["folder"] / WORK / MAP).is_file(),
            **json.loads(r["result_json"]), "applied": json.loads(r["applied_json"] or "null"),
        }
        for r in conn.execute("SELECT * FROM maxqda_exports ORDER BY id DESC LIMIT 10")
    ]


# --------------------------------------------------------------------------- the other process


def _load(folder: str, name: str) -> Any:
    file = Path(folder) / f"{name}.py"
    if not file.is_file():
        raise ValueError(f"Não encontrei o programa {file}, que prepara os documentos para o MAXQDA.")
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, file)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # its dataclasses look for it there
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[name]
            raise
    return sys.modules[name]


def _quietly(work: Callable[[], Row]) -> Row:
    """The scripts print what they do, and leave with `sys.exit`, which would end this process without an answer."""
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return work()
    except SystemExit as e:
        raise ValueError(str(e.code).strip()) from None


def annotate(task: Row) -> Row:
    """Writes one PDF with the highlights, and says in which pages each is and which were not found or are to be seen."""

    def work() -> Row:
        z = _load(task["tool"], "zotero2qdpx")
        book = z.ColorBook()
        book.by_code.update(task["colors"])
        items = [(m, [(c, task["wanted"].get(c)) for c in m["codes"]], m["said"]) for m in task["marks"]]
        source, target = Path(task["source"]), Path(task["target"])
        if task["format"] == "epub":
            try:
                calibre = z.find_ebook_convert(None)
            except SystemExit:
                raise ValueError("Não encontrei o Calibre, que transforma o EPUB em PDF. Instale-o e tente de novo.") from None
            made = z.convert_epub(source, Path(task["converted"]), calibre, [])
            placed, missing, unsure = z.annotate_converted_epub(source, made, target, items, book, "Cotejo")
            pages = {m["id"]: found for (m, _, _), found in placed}
        else:
            _, unsure, _ = z.annotate_pdf(source, target, items, book, "Cotejo", False)
            missing, pages = [], {}
            for m in task["marks"]:
                where = json.loads(m["position"])
                first = where.get("pageIndex", 0) + 1
                pages[m["id"]] = [first, first + 1] if where.get("nextPageRects") else [first]
        return {
            "pages": pages, "missing": [m["id"] for m in missing], "unsure": sorted({m["id"] for m in unsure}), "colors": book.by_code,
            "ris_ty": z.ris_type(task["kind"]),
        }

    return _quietly(work)


def _beside(project: Path) -> Path:
    """Where the copy goes: always a new file. The one `remapear_mx.py` would choose may be a copy the user already works in, and it writes over it."""
    base = re.sub(r"_remapeado(_\d+)?$", "", project.stem) + "_remapeado"
    name, n = base, 2
    while (copy := project.with_name(name + project.suffix)).exists():
        name, n = f"{base}_{n}", n + 1
    return copy


def remap(task: Row) -> Row:
    """Gives the codes to a project. The answer is what `remapear_mx.py` counts, with what it left to be seen."""

    def work() -> Row:
        copy = None if task["in_place"] else _beside(Path(task["project"]))
        try:
            done = _load(task["tool"], "remapear_mx").main([task["project"], task["map"], *(["--saida", str(copy)] if copy else ["--no-lugar"])])
            if not done["sqlite_ok"]:
                raise ValueError("A cópia do projeto saiu com defeito e foi apagada. O projeto não foi alterado; tente de novo.")
        except BaseException:
            if copy:
                copy.unlink(missing_ok=True)
            raise
        left: List[Row] = []
        if done["report_csv"]:
            with open(done["report_csv"], encoding="utf-8-sig", newline="") as f:
                left = [dict(r) for r in csv.DictReader(f, delimiter=";")][:SHOWN]
        kept = ("matched", "created", "memos_created", "memos_preserved", "groups_created", "docs_grouped", "unmatched_count", "orphans_count", "up_to_date")
        return {**{k: done[k] for k in kept}, "project": str(done["dst"]), "backup": str(done.get("backup_path") or ""), "left": left}

    return _quietly(work)


_pool: Any = None


def _ignore_ctrl_c() -> None:
    import signal

    signal.signal(signal.SIGINT, signal.SIG_IGN)


def _apart(work: Callable[[Row], Row], task: Row) -> Row:
    global _pool
    if _pool is None:
        _pool = multiprocessing.get_context("spawn").Pool(1, _ignore_ctrl_c)
    try:
        return _pool.apply_async(work, (task,)).get(SECONDS)
    except multiprocessing.TimeoutError as e:
        stop()
        raise ValueError("Demorou demais e foi interrompido.") from e


def stop() -> None:
    global _pool
    pool, _pool = _pool, None
    if pool:
        pool.terminate()


# --------------------------------------------------------------------------- making the PDFs

_lock = threading.Lock()
_busy = False
_progress: Row = {"running": False, "done": 0, "total": 0, "doing": "", "error": ""}


def progress() -> Row:
    return dict(_progress)


def _take_turn() -> None:
    global _busy
    with _lock:
        if _busy:
            raise MaxqdaError("Já há uma exportação ou aplicação de códigos em andamento.")
        _busy = True


def _give_turn() -> None:
    global _busy
    with _lock:
        _progress.update(running=False, doing="")
        _busy = False


def _name(record: abnt.Record, taken: Set[str]) -> str:
    """As zotero2qdpx.py names a document: `Costa e Lima (2010) - Título`."""
    who = [p.surname for p in record.of("author") or record.people]
    said = f"{who[0]}{' et al.' if len(who) > 2 else f' e {who[1]}' if len(who) == 2 else ''} ({record.year or 's.d.'}) - " if who else ""
    name = base = re.sub(r'[\x00-\x1f\\/:*?"<>|]+', "_", f"{said}{record.title}"[:120]).strip(" .") or "Sem título"
    n = 2
    while name.lower() in taken:
        name, n = f"{base} ({n})", n + 1
    taken.add(name.lower())
    return name


def _group(conn: sqlite3.Connection, work_id: int, collection: str) -> str:
    """The Zotero collection that names the group of documents: the deepest, of those inside the chosen one or, without one, of those followed.
    A work may be in many others, which would be odd groups, so without any of these it has none."""
    tree = {r["key"]: r for r in conn.execute("SELECT * FROM collections")}

    def way(key: Optional[str]) -> List[str]:
        keys: List[str] = []
        while key in tree and key not in keys:
            keys.insert(0, key)
            key = tree[key]["parent_key"]
        return keys

    ways = [way(r[0]) for r in conn.execute("SELECT collection_key FROM collection_works WHERE work_id = ?", (work_id,))]
    wanted = {collection} if collection else {r[0] for r in conn.execute("SELECT key FROM zotero_collections")}
    names = [[tree[k]["name"] for k in w] for w in ways if wanted & set(w)]
    return "/".join(min(names, key=lambda n: (-len(n), "/".join(n).lower()))) if names else ""


def start(work_ids: Sequence[int], unused: bool = True, collection: str = "") -> Row:
    """Begins to make the PDFs of these works, which must be closed."""
    if not (TOOL / "zotero2qdpx.py").is_file():
        raise MaxqdaError(f"Não encontrei o programa que prepara os documentos em {TOOL}.")
    _take_turn()
    try:
        with db_session() as conn:
            closed = {w for w, c in checking.closed(conn, work_ids).items() if not c["reopened"]}
            if not work_ids or set(work_ids) - closed:
                raise MaxqdaError("Só obras fechadas vão para o MAXQDA. Recarregue a página para ver quais são.")
            plan = _plan(conn, work_ids, unused, collection)
    except BaseException:
        _give_turn()
        raise
    _progress.update(running=True, done=0, total=len(plan["tasks"]), doing="", error="")
    threading.Thread(target=_make, args=(plan,), name="maxqda", daemon=True).start()
    return progress()


def _plan(conn: sqlite3.Connection, work_ids: Sequence[int], unused: bool, collection: str) -> Row:
    """All that is needed from the database, so that it is not open while the files are made."""
    gathered = _gather(conn, work_ids)
    if set(work_ids) - gathered.keys():
        raise MaxqdaError("Uma destas obras não tem trechos codificados em PDF ou EPUB.")
    book, records = codes.load(conn), abnt.records(conn, work_ids)
    known = {key_of(t): path_of(t) for t in book.all(codes.used(conn))}
    before = {r["work_id"]: json.loads(r["documents_json"]) for r in conn.execute("SELECT work_id, documents_json FROM maxqda_works")}
    taken = {name.lower() for work, names in before.items() if work not in gathered for name in names}

    used = {key for docs in gathered.values() for d in docs for m in d["marks"] for c in m["codes"] for key in [*above(c.lower()), c.lower()]}
    colors = {path: meta["color"] for key, path in known.items() if (meta := book.live(key)) and meta["color"]}
    tasks: List[Row] = []
    for work, docs in gathered.items():
        record = records[work]
        people = record.of("author") or record.people
        for d in docs:
            source = resolve_document(conn, conn.execute("SELECT * FROM documents WHERE id = ?", (d["id"],)).fetchone())
            tasks.append({
                "work_id": work, "title": record.title, "name": _name(record, taken), "format": d["format"], "source": str(source or ""), "kind": record.kind,
                "marks": [{**m, "said": comment_of(m)} for m in d["marks"]], "wanted": colors,
                "about": {
                    "colecao": _group(conn, work, collection), "ris_au": "; ".join(", ".join(filter(None, (p.surname, p.given))) for p in people),
                    "ris_ti": record.title, "ris_py": record.year,
                },
            })
    return {
        "tasks": tasks, "states": {work: _state(docs) for work, docs in gathered.items()}, "replaced": {w: before[w] for w in gathered if w in before},
        "colors": colors, "unused": unused,
        "codes": [{"caminho": known[k], "memo": (book.live(k) or {"memo": ""})["memo"], "usado": k in used} for k in sorted(known, key=order) if unused or k in used],
    }


def _new_folder() -> Path:
    FOLDER.mkdir(parents=True, exist_ok=True)
    name = base = f"{datetime.now():%Y-%m-%d %Hh%M}"
    n = 2
    while (FOLDER / name).exists():
        name, n = f"{base} ({n})", n + 1
    (FOLDER / name / WORK).mkdir(parents=True)
    return FOLDER / name


def _make(plan: Row) -> None:
    folder: Optional[Path] = None
    try:
        folder = _new_folder()
        _write(plan, folder)
    except Exception as e:
        if not isinstance(e, ValueError):
            log.exception("exporting to MAXQDA")
        _progress["error"] = str(e) or type(e).__name__
        if folder:  # it is ours and nobody was told of it yet
            shutil.rmtree(folder, ignore_errors=True)
    finally:
        _give_turn()


def _problem(task: Row, what: str, mark: Optional[Row] = None) -> Row:
    return {"work_id": task["work_id"], "title": task["title"], "what": what, "highlight_id": mark["id"] if mark else 0, "text": excerpts._short(mark["text"], 200) if mark else ""}


def _write(plan: Row, folder: Path) -> None:
    made: List[Tuple[Row, Row]] = []
    problems: List[Row] = []
    failed: Set[int] = set()
    by_code: Dict[str, str] = {}
    for n, task in enumerate(plan["tasks"]):
        _progress.update(done=n, doing=task["title"])
        if task["work_id"] in failed:
            continue
        try:
            if not task["source"]:
                raise ValueError("o arquivo não está no caminho que o Zotero indica")
            done = _apart(annotate, {**task, "tool": str(TOOL), "target": str(folder / f"{task['name']}.pdf"), "converted": str(FOLDER / CONVERTED), "colors": by_code})
        except Exception as e:  # one book does not stop the others
            if not isinstance(e, ValueError):
                log.exception("exporting %s to MAXQDA", task["title"])
            failed.add(task["work_id"])
            problems.append(_problem(task, f"Esta obra ficou de fora: {e}"))
            continue
        by_code = done["colors"]
        made.append((task, done))
        marks = {m["id"]: m for m in task["marks"]}
        problems += [_problem(task, "Não encontrei este trecho no PDF feito do EPUB, e ele não foi.", marks[i]) for i in done["missing"]]
        problems += [_problem(task, "O texto no PDF não é bem o do destaque. Confira no MAXQDA.", marks[i]) for i in done["unsure"]]
    for task in plan["tasks"]:  # a work goes whole or does not go
        if task["work_id"] in failed:
            (folder / f"{task['name']}.pdf").unlink(missing_ok=True)
    made = [(task, done) for task, done in made if task["work_id"] not in failed]
    if not made:
        raise ValueError("Nenhuma obra pôde ser exportada. " + " ".join(f"{p['title']}: {p['what']}" for p in problems[:3]))

    levels = plan["colors"]
    entries = [
        {
            "documento": task["name"], "paginas": done["pages"][m["id"]], "texto": m["text"], "codigos": m["codes"], "comentario": m["said"], "pagina_impressa": m["page"],
            "cores": {c: by_code.get(c) for c in m["codes"]}, "cores_codigo": {level: levels[level] for c in m["codes"] for level in [*above(c), c] if level in levels},
        }
        for task, done in made for m in task["marks"] if m["id"] in done["pages"]
    ]
    meta = {
        "versao": 1, "incluir_sem_uso": plan["unused"],
        "codigos": [{**c, "cor": (levels.get(c["caminho"]) or by_code.get(c["caminho"]) or "").upper() or None} for c in plan["codes"]],
        "documentos": [{"documento": task["name"], "ris_ty": done["ris_ty"], **task["about"]} for task, done in made],
    }
    for name, content in ((MAP, entries), (META, meta)):
        (folder / WORK / name).write_text(json.dumps(content, ensure_ascii=False, indent=1), encoding="utf-8")

    now, names = f"{datetime.now():%Y-%m-%d %H:%M}", {}
    for task, _ in made:
        names.setdefault(task["work_id"], []).append(task["name"])
    result = {
        "documents": [{"work_id": t["work_id"], "name": t["name"], "marks": sum(m["id"] in d["pages"] for m in t["marks"])} for t, d in made],
        "problems": problems, "replaced": [name for work in names for name in plan["replaced"].get(work, ())],
    }
    with db_session() as conn:
        insert_row(conn, "maxqda_exports", {"folder": folder.name, "made_at": now, "result_json": json.dumps(result, ensure_ascii=False)})
        for work, documents in names.items():
            if conn.execute("SELECT 1 FROM works WHERE id = ?", (work,)).fetchone():  # it may have been deleted meanwhile
                conn.execute(
                    "INSERT OR REPLACE INTO maxqda_works (work_id, taken_at, documents_json, state_json) VALUES (?, ?, ?, ?)",
                    (work, now, json.dumps(documents, ensure_ascii=False), json.dumps(plan["states"][work], ensure_ascii=False)),
                )
    _progress["done"] = len(plan["tasks"])


# --------------------------------------------------------------------------- giving the codes


def _export(conn: sqlite3.Connection, export_id: int) -> Tuple[sqlite3.Row, Path]:
    row = conn.execute("SELECT * FROM maxqda_exports WHERE id = ?", (export_id,)).fetchone()
    if not row or not (FOLDER / row["folder"]).is_dir():
        raise MaxqdaError("A pasta desta exportação não está mais no lugar. Exporte de novo.")
    return row, FOLDER / row["folder"]


def open_folder(export_id: int) -> None:
    with db_session() as conn:
        _, folder = _export(conn, export_id)
    os.startfile(folder)


def projects(conn: sqlite3.Connection) -> List[Row]:
    """The projects of MAXQDA in the folders where the user has had them, the latest first."""
    known = [a["project"] for r in conn.execute("SELECT applied_json FROM maxqda_exports WHERE applied_json != ''") if (a := json.loads(r[0]))]
    try:
        known += json.loads((TOOL / "gui_config.json").read_text("utf-8")).get("projetos_recentes", [])
    except (OSError, ValueError):
        pass
    folders = {Path(p).parent for p in known} | {Path.home() / a / b / "MAXQDA" for a in ("", "OneDrive") for b in ("Documents", "Documentos")}
    found = {f.resolve() for folder in folders if folder.is_dir() for f in folder.iterdir() if f.suffix.lower() in PROJECTS and ".tmp_remap" not in f.name}
    dated = sorted(((f.stat().st_mtime, str(f)) for f in found if f.is_file()), reverse=True)
    return [{"path": path, "saved_at": f"{datetime.fromtimestamp(at):%Y-%m-%d %H:%M}"} for at, path in dated[:12]]


def apply(export_id: int, project: str, in_place: bool) -> Row:
    """Without `in_place`, the project stays as it is and the codes go to a copy. With it, the copy kept is the one from before."""
    file = Path(project.strip().strip('"'))
    if not file.is_absolute() or file.suffix.lower() not in PROJECTS or not file.is_file():
        raise MaxqdaError("Não encontrei este projeto. Escreva o caminho inteiro de um arquivo .mqda ou .mx24.")
    with db_session() as conn:
        _, folder = _export(conn, export_id)
    if not (folder / WORK / MAP).is_file():
        raise MaxqdaError(f"Falta a subpasta {WORK} desta exportação, que diz de que código é cada trecho. Exporte de novo.")
    _take_turn()
    try:
        done = _apart(remap, {"tool": str(TOOL), "project": str(file), "map": str(folder / WORK / MAP), "in_place": in_place})
    except ValueError as e:
        raise MaxqdaError(str(e)) from e
    finally:
        _give_turn()
    done["at"] = f"{datetime.now():%Y-%m-%d %H:%M}"
    with db_session() as conn:
        conn.execute("UPDATE maxqda_exports SET applied_json = ? WHERE id = ?", (json.dumps(done, ensure_ascii=False), export_id))
    return done
