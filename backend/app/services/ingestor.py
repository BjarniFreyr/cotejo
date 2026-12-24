import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.db import PDF_DIR, insert_row, rebuild_fts, stored_pdf_path
from app.services import ai_review, corrections
from app.services.citations import engine, identify, store
from app.services.epub import read_epub
from app.services.llm_provider import get_settings
from app.services.names import name_tokens, same_person, strip_accents
from app.services.pages import Page, flow, save_pages
from app.services.pdf import Eyes, read_pdf


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", strip_accents(text or "").lower()).strip("-")
    return s[:90] or "sem-titulo"


def make_bib_key(first_author: str, year: int, title: str) -> str:
    first_author, title = strip_accents(first_author), strip_accents(title)
    surname = re.sub(r"[^a-z]", "", (first_author.split()[-1] if first_author else "anon").lower()) or "anon"
    words = [re.sub(r"[^a-z]", "", w.lower()) for w in title.split() if len(w) > 3]
    stop = {"with", "from", "that", "this", "toward", "towards", "para", "pelo", "pela", "como", "entre", "sobre"}
    kw = next((w for w in words if w and w not in stop), words[0] if words else "obra")
    return f"{surname}{year}{kw}"


SECTION_NAMES = {
    "Introdução": r"introdu[çc][ãa]o|introduction",
    "Conclusão": r"conclus[ãa]o|considera[çc][õo]es finais|conclusions?",
    "Apêndice": r"ap[êe]ndice|anexo|appendix",
}
SECTION_RE = re.compile("|".join(rf"^\W*(?:\d+\W+)?(?:{rx})\W*$" for rx in SECTION_NAMES.values()), re.I | re.M)

def detect_section(text_before: str) -> str:
    found = list(SECTION_RE.finditer(text_before))
    if not found:
        return ""
    return next(name for name, rx in SECTION_NAMES.items() if re.search(rx, found[-1].group(0), re.I))


def ensure_thinker(
    conn: sqlite3.Connection,
    name: str,
    affiliation: str = "",
    openalex_id: str = "",
    bio: str = "",
    tags: Optional[List[str]] = None,
) -> int:
    clean = name.strip()
    slug = slugify(clean)
    if slug == slugify(""):  # a name in another alphabet
        slug = clean.lower()
    row = conn.execute("SELECT id FROM thinkers WHERE slug = ? OR lower(name) = lower(?)", (slug, clean)).fetchone()
    if row:
        return int(row["id"])
    if tokens := name_tokens(clean):
        near = conn.execute("SELECT id, name FROM thinkers WHERE slug LIKE ?", (f"%{slugify(tokens[-1])}%",))
        same = [int(r["id"]) for r in near if same_person(r["name"], clean)]
        if len(same) == 1:
            return same[0]
    cur = conn.execute(
        """INSERT INTO thinkers (name, slug, entity_type, years_active, affiliation, bio, tags_json, openalex_id, last_audited_at)
           VALUES (?, ?, 'author', ?, ?, ?, ?, ?, ?)""",
        (
            clean,
            slug,
            "",
            affiliation,
            bio,
            json.dumps(tags or []),
            openalex_id,
            datetime.now().strftime("%Y-%m-%d"),
        ),
    )
    thinker_id = int(cur.lastrowid)
    # Someone who was only cited, and in a current by name, now has a work here.
    for r in conn.execute("SELECT school_id, name FROM school_names").fetchall():
        if same_person(r["name"], clean):
            conn.execute("INSERT OR IGNORE INTO school_members (school_id, thinker_id) VALUES (?, ?)", (r["school_id"], thinker_id))
            conn.execute("DELETE FROM school_names WHERE school_id = ? AND name = ?", (r["school_id"], r["name"]))
    return thinker_id


READABLE = {"pdf": read_pdf, "epub": read_epub}


def parse_document(file: Path, cites: bool = True) -> Dict[str, Any]:
    """
    The pages of a PDF or an EPUB, its outline and, unless `cites` is false, its citations, which are what takes long. Uses no
    database, as it may run in another process.
    """
    # Files in Zotero are what their name says, but ours are always PDFs.
    parsed = {"notes": [], **READABLE.get(file.suffix.lower().lstrip("."), read_pdf)(file)}
    pages: List[Page] = parsed["pages"]
    full_text = flow(pages, markers=False).text  # with the notes, which are not known yet
    notes = parsed.pop("notes")
    parsed["reading"] = engine.read(pages, parsed["outline"], notes, Eyes(file)) if cites else None
    for p in pages:
        p.__dict__.pop("words", None)  # what was unpacked would only make the way back from the other process longer
    return {**parsed, "full_text": full_text}


def store_reading(conn: sqlite3.Connection, work_id: int, document_id: int, parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Keeps what was read in a document and replaces the citations of its work, except those the user reviewed. Without a `reading`, there are none to put in their place."""
    from app.services import checking  # which imports this module

    pages, outline = parsed["pages"], parsed["outline"]
    conn.execute("UPDATE works SET full_text = ? WHERE id = ?", (parsed["full_text"], work_id))
    conn.execute("UPDATE documents SET outline_json = ? WHERE id = ?", (json.dumps(outline, ensure_ascii=False), document_id))
    save_pages(conn, document_id, pages)
    conn.execute("DELETE FROM citation_events WHERE citing_work_id = ? AND review = ''", (work_id,))
    conn.execute("DELETE FROM notes WHERE document_id IN (SELECT id FROM documents WHERE work_id = ?)", (work_id,))
    stats = store.save(conn, work_id, document_id, pages, outline, parsed["reading"] or engine.Reading())
    conn.execute("UPDATE works SET reading_only = ? WHERE id = ?", (parsed["reading"] is None, work_id))
    if parsed["reading"] is None:  # nobody looked at how it cites
        conn.execute("UPDATE documents SET profile_json = '{}' WHERE id = ?", (document_id,))
    corrections.reapply(conn, work_id, document_id, pages)
    ai_review.after_reading(conn, work_id)
    checking.after_reading(conn, work_id)
    identify.drop_unused(conn)
    rebuild_fts(conn, work_id)
    return stats


def ingest_uploaded_pdf(conn: sqlite3.Connection, filename: str, file_bytes: bytes, *overrides: Any) -> Dict[str, Any]:
    """Keep the PDF in the library folder and read it. If anything fails, the file does not stay behind."""
    safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", strip_accents(filename))
    pdf_file = PDF_DIR / f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{safe_name}"
    pdf_file.write_bytes(file_bytes)
    try:
        return _ingest_stored_pdf(conn, filename, pdf_file, *overrides)
    except Exception:
        pdf_file.unlink(missing_ok=True)
        raise


def _ingest_stored_pdf(
    conn: sqlite3.Connection,
    filename: str,
    pdf_file: Path,
    title_override: str = "",
    authors_override: str = "",
    year_override: int = 0,
    venue_override: str = "",
    cites: bool = True,
) -> Dict[str, Any]:
    parsed = parse_document(pdf_file, cites)
    first_page_lines = [ln.strip() for ln in parsed["pages"][0].text.splitlines() if ln.strip()]
    inferred_title = title_override.strip() or (first_page_lines[0][:220] if first_page_lines else Path(filename).stem)
    # 0 means unknown. The first page is searched, minus years in parentheses, which belong to citations.
    years = [int(y) for y in re.findall(r"(?<!\()\b(?:19|20)\d\d\b(?!\))", "\n".join(first_page_lines[:12]))]
    year = year_override or max((y for y in years if y <= datetime.now().year), default=0)

    # "Ana Prado; Bento Lima" (or comma-separated when no semicolon is given)
    sep = ";" if ";" in authors_override else ","
    authors = [a.strip() for a in authors_override.split(sep) if a.strip()] if authors_override else []
    heading = re.search(r"(?m)^\W*(?:abstract|resumo)\W*$", "\n".join(p.text for p in parsed["pages"][:12]), re.I)
    start = parsed["full_text"].find(heading[0].strip()) + len(heading[0].strip()) if heading else 0
    abstract = parsed["full_text"][start:start + 1000].strip()

    slug = slugify(f"{inferred_title}-{year}-{datetime.now().strftime('%H%M%S')}")
    bib_key = make_bib_key(authors[0] if authors else "", year, inferred_title)
    if conn.execute("SELECT 1 FROM works WHERE bib_key = ?", (bib_key,)).fetchone():
        bib_key = f"{bib_key}_{datetime.now().strftime('%H%M%S')}"

    cur = conn.execute(
        """INSERT INTO works (
             bib_key, title, slug, year, venue, venue_tier, work_type, kind,
             abstract, held, read_status, added_at, tags_json, tldr
           ) VALUES (?, ?, ?, ?, ?, '', 'other', 'primary', ?, 1, 'parsed', ?, ?, ?)""",
        (
            bib_key,
            inferred_title,
            slug,
            year,
            venue_override.strip(),
            abstract,
            datetime.now().strftime("%Y-%m-%d"),
            "[]",
            abstract[:240],
        ),
    )
    work_id = int(cur.lastrowid)
    document_id = insert_row(conn, "documents", {
        "work_id": work_id, "source": "upload", "path": stored_pdf_path(pdf_file), "format": "pdf", "is_main": 1, "status": "read",
    })
    for idx, author_name in enumerate(authors):
        tid = ensure_thinker(conn, author_name)
        conn.execute(
            "INSERT INTO work_authors (work_id, thinker_id, author_name, author_order) VALUES (?, ?, ?, ?)",
            (work_id, tid, author_name, idx),
        )

    cite_stats = store_reading(conn, work_id, document_id, parsed)
    identify.relink(conn)
    return {
        "work_id": work_id,
        "bib_key": bib_key,
        "title": inferred_title,
        "year": year,
        "page_count": len(parsed["pages"]),
        "citation_extraction": cite_stats,
    }


BIBTEX_WORK_TYPES = {
    "article": "article", "book": "book", "incollection": "chapter", "inbook": "chapter",
    "phdthesis": "thesis", "mastersthesis": "thesis",
}


def ingest_bibtex_entries(conn: sqlite3.Connection, bibtex: str) -> Dict[str, Any]:
    entries = re.split(r"(?=@\w+\s*\{)", bibtex.strip())
    imported = []
    for raw in entries:
        raw = raw.strip()
        if not raw.startswith("@"):
            continue
        header_m = re.match(r"@(\w+)\s*\{\s*([^,]+),", raw)
        if not header_m:
            continue
        entry_type = header_m.group(1).lower()
        bib_key = header_m.group(2).strip()

        def grab(field: str) -> str:
            fm = re.search(rf"\b{field}\s*=\s*(?:\{{((?:[^{{}}]|\{{[^{{}}]*\}})*)\}}|\"([^\"]*)\"|(\d+))", raw, re.IGNORECASE | re.DOTALL)
            if not fm:
                return ""
            val = fm.group(1) or fm.group(2) or fm.group(3) or ""
            return re.sub(r"\s+", " ", val.replace("{", "").replace("}", "")).strip()

        title = grab("title")
        if not title:
            continue
        year_s = grab("year")
        year = int(year_s[:4]) if year_s[:4].isdigit() else 0
        venue = grab("booktitle") or grab("journal") or grab("publisher") or grab("school")
        authors_raw = grab("author")
        authors = [a.strip() for a in re.split(r"\s+and\s+", authors_raw) if a.strip()]
        abstract = grab("abstract")
        url = grab("url")
        doi = grab("doi")

        slug = slugify(f"{title}-{year}")
        if conn.execute("SELECT 1 FROM works WHERE bib_key = ? OR slug = ?", (bib_key, slug)).fetchone():
            continue

        work_type = BIBTEX_WORK_TYPES.get(entry_type, "other")
        cur = conn.execute(
            """INSERT INTO works (
                 bib_key, title, slug, year, venue, work_type, kind, doi, url, abstract, full_text,
                 held, read_status, added_at, tags_json, tldr
               ) VALUES (?, ?, ?, ?, ?, ?, 'primary', ?, ?, ?, ?, 0, 'unread', ?, ?, ?)""",
            (
                bib_key,
                title,
                slug,
                year,
                venue,
                work_type,
                doi,
                url,
                abstract,
                abstract,
                datetime.now().strftime("%Y-%m-%d"),
                "[]",
                abstract[:240],
            ),
        )
        wid = int(cur.lastrowid)
        for idx, a_name in enumerate(authors):
            # Convert "Last, First" -> "First Last"
            if "," in a_name:
                parts = [p.strip() for p in a_name.split(",", 1)]
                a_name = f"{parts[1]} {parts[0]}".strip()
            tid = ensure_thinker(conn, a_name)
            conn.execute(
                "INSERT INTO work_authors (work_id, thinker_id, author_name, author_order) VALUES (?, ?, ?, ?)",
                (wid, tid, a_name, idx),
            )
        imported.append({"work_id": wid, "bib_key": bib_key, "title": title, "year": year})

    rebuild_fts(conn)
    identify.relink(conn)
    return {"imported_count": len(imported), "imported": imported}


def reconstruct_openalex_abstract(inverted_index: Optional[Dict[str, List[int]]]) -> str:
    if not inverted_index:
        return ""
    pos_map: Dict[int, str] = {}
    for word, positions in inverted_index.items():
        for p in positions:
            pos_map[p] = word
    return " ".join(pos_map[i] for i in sorted(pos_map.keys()))


async def harvest_from_openalex(
    conn: sqlite3.Connection,
    query: str,
    entity_type: str = "author",
    max_works: int = 15,
    harvest_citations: bool = True,
) -> Dict[str, Any]:
    """
    Adds an author's or a topic's most cited works from OpenAlex, and optionally the works
    that cite the top three. These are catalogue records only: no file comes with them.
    """
    # OpenAlex asks for a contact address; it is sent only if the user wrote one in the settings.
    email = get_settings(conn)["openalex_email"]
    contact = {"mailto": email} if email else {}

    async with httpx.AsyncClient(timeout=30.0, params=contact) as client:
        oa_author_id = ""
        resolved_thinker_id: Optional[int] = None
        resolved_name = query

        if entity_type == "author":
            r = await client.get("https://api.openalex.org/authors", params={"search": query, "per-page": 1})
            r.raise_for_status()
            results = r.json().get("results", [])
            if not results:
                raise ValueError(f"nenhum autor encontrado para “{query}”")
            top = results[0]
            oa_author_id = top["id"].split("/")[-1]
            resolved_name = top.get("display_name", query)
            affiliations = top.get("affiliations") or [{}]
            affiliation = (affiliations[0].get("institution") or {}).get("display_name", "")
            resolved_thinker_id = ensure_thinker(conn, resolved_name, affiliation=affiliation, openalex_id=oa_author_id)

            w_resp = await client.get(
                "https://api.openalex.org/works",
                params={
                    "filter": f"author.id:{oa_author_id}",
                    "sort": "cited_by_count:desc",
                    "per-page": min(max_works, 30),
                },
            )
            w_resp.raise_for_status()
            oa_works = w_resp.json().get("results", [])
        else:
            w_resp = await client.get(
                "https://api.openalex.org/works",
                params={
                    "search": query,
                    "sort": "cited_by_count:desc",
                    "per-page": min(max_works, 30),
                },
            )
            w_resp.raise_for_status()
            oa_works = w_resp.json().get("results", [])

        added_works = []
        citing_added = 0
        oa_id_to_local: Dict[str, int] = {}

        for ow in oa_works:
            title = (ow.get("display_name") or "").strip()
            if not title:
                continue
            oa_wid = ow["id"].split("/")[-1]
            year = int(ow.get("publication_year") or 0)
            cited_by = int(ow.get("cited_by_count") or 0)
            venue = (ow.get("primary_location") or {}).get("source", {}) or {}
            venue_name = venue.get("display_name") or ""
            abstract = reconstruct_openalex_abstract(ow.get("abstract_inverted_index"))
            doi = (ow.get("doi") or "").replace("https://doi.org/", "")
            authorships = ow.get("authorships", [])
            author_names = [a.get("author", {}).get("display_name", "") for a in authorships if a.get("author", {}).get("display_name")]

            slug = slugify(f"{title}-{year}")
            existing = conn.execute("SELECT id FROM works WHERE openalex_id = ? OR slug = ?", (oa_wid, slug)).fetchone()
            if existing:
                local_wid = int(existing["id"])
                conn.execute("UPDATE works SET openalex_id = ?, citation_count = MAX(citation_count, ?) WHERE id = ?", (oa_wid, cited_by, local_wid))
            else:
                bib_key = make_bib_key(author_names[0] if author_names else "", year, title)
                if conn.execute("SELECT 1 FROM works WHERE bib_key = ?", (bib_key,)).fetchone():
                    bib_key = f"{bib_key}_{oa_wid[-4:].lower()}"
                cur = conn.execute(
                    """INSERT INTO works (
                         bib_key, title, slug, year, venue, venue_tier, work_type, kind, doi, openalex_id, url,
                         abstract, full_text, held, read_status, citation_count, declared_ref_count, extracted_ref_count,
                         verification_status, added_at, tags_json, tldr
                       ) VALUES (?, ?, ?, ?, ?, '', 'other', 'primary', ?, ?, ?, ?, ?, 0, 'unread', ?, ?, ?, 'ok', ?, ?, ?)""",
                    (
                        bib_key,
                        title,
                        slug,
                        year,
                        venue_name,
                        doi,
                        oa_wid,
                        ow.get("id", ""),
                        abstract,
                        abstract,
                        cited_by,
                        len(ow.get("referenced_works") or []),
                        0,
                        datetime.now().strftime("%Y-%m-%d"),
                        "[]",
                        abstract[:240],
                    ),
                )
                local_wid = int(cur.lastrowid)
                for idx, aname in enumerate(author_names[:10]):
                    tid = ensure_thinker(conn, aname)
                    conn.execute(
                        "INSERT INTO work_authors (work_id, thinker_id, author_name, author_order) VALUES (?, ?, ?, ?)",
                        (local_wid, tid, aname, idx),
                    )
                added_works.append({"work_id": local_wid, "title": title, "year": year, "citations": cited_by})

            oa_id_to_local[oa_wid] = local_wid

        # The works that cite the three most cited ones
        if harvest_citations and oa_id_to_local and resolved_thinker_id:
            top_seeds = list(oa_id_to_local.items())[:3]
            for seed_oa_id, seed_local_id in top_seeds:
                seed_row = conn.execute("SELECT title, year FROM works WHERE id = ?", (seed_local_id,)).fetchone()
                try:
                    c_resp = await client.get(
                        "https://api.openalex.org/works",
                        params={
                            "filter": f"cites:{seed_oa_id}",
                            "sort": "cited_by_count:desc",
                            "per-page": 10,
                        },
                    )
                    if c_resp.status_code != 200:
                        continue
                    for cw in c_resp.json().get("results", []):
                        ctitle = (cw.get("display_name") or "").strip()
                        if not ctitle:
                            continue
                        coa_id = cw["id"].split("/")[-1]
                        cyear = int(cw.get("publication_year") or 0)
                        c_cites = int(cw.get("cited_by_count") or 0)
                        cslug = slugify(f"{ctitle}-{cyear}")
                        c_auths = [a.get("author", {}).get("display_name", "") for a in cw.get("authorships", []) if a.get("author", {}).get("display_name")]
                        ex = conn.execute("SELECT id FROM works WHERE openalex_id = ? OR slug = ?", (coa_id, cslug)).fetchone()
                        if ex:
                            c_local_id = int(ex["id"])
                        else:
                            cbib = make_bib_key(c_auths[0] if c_auths else "", cyear, ctitle)
                            if conn.execute("SELECT 1 FROM works WHERE bib_key = ?", (cbib,)).fetchone():
                                cbib = f"{cbib}_{coa_id[-4:].lower()}"
                            c_venue = ((cw.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
                            c_abs = reconstruct_openalex_abstract(cw.get("abstract_inverted_index"))
                            cur = conn.execute(
                                """INSERT INTO works (
                                     bib_key, title, slug, year, venue, venue_tier, work_type, kind, openalex_id, url,
                                     abstract, full_text, held, read_status, citation_count, added_at, tags_json, tldr
                                   ) VALUES (?, ?, ?, ?, ?, '', 'other', 'primary', ?, ?, ?, ?, 0, 'unread', ?, ?, ?, ?)""",
                                (
                                    cbib,
                                    ctitle,
                                    cslug,
                                    cyear,
                                    c_venue,
                                    coa_id,
                                    cw.get("id", ""),
                                    c_abs,
                                    c_abs,
                                    c_cites,
                                    datetime.now().strftime("%Y-%m-%d"),
                                    "[]",
                                    c_abs[:220],
                                ),
                            )
                            c_local_id = int(cur.lastrowid)
                            for idx, an in enumerate(c_auths[:6]):
                                conn.execute(
                                    "INSERT INTO work_authors (work_id, thinker_id, author_name, author_order) VALUES (?, NULL, ?, ?)",
                                    (c_local_id, an, idx),
                                )
                        # Add citation event if not present
                        if not conn.execute(
                            "SELECT 1 FROM citation_events WHERE citing_work_id = ? AND cited_work_id = ?",
                            (c_local_id, seed_local_id),
                        ).fetchone():
                            conn.execute(
                                """INSERT INTO citation_events (
                                     citing_work_id, cited_work_id, cited_thinker_id, cited_author_name, cited_title, cited_year,
                                     where_loc, how_cited, stance, engagement_depth, page_num, section_name,
                                     quote_passage, explanation, resolved, verified
                                   ) VALUES (?, ?, ?, ?, ?, ?, 'in_text', 'explicit', 'cites', 'undetermined', 0, '', ?, ?, 1, 1)""",
                                (
                                    c_local_id,
                                    seed_local_id,
                                    resolved_thinker_id,
                                    resolved_name,
                                    seed_row["title"],
                                    seed_row["year"],
                                    "",
                                    "OpenAlex",
                                ),
                            )
                            citing_added += 1
                except Exception:
                    continue

        if resolved_thinker_id:
            w_cnt = conn.execute("SELECT COUNT(DISTINCT work_id) AS c FROM work_authors WHERE thinker_id = ?", (resolved_thinker_id,)).fetchone()["c"]
            c_cnt = conn.execute("SELECT COUNT(*) AS c FROM citation_events WHERE cited_thinker_id = ?", (resolved_thinker_id,)).fetchone()["c"]
            conn.execute(
                "UPDATE thinkers SET works_harvested = MAX(works_harvested, ?), citations_harvested = MAX(citations_harvested, ?), last_audited_at = ? WHERE id = ?",
                (w_cnt, c_cnt, datetime.now().strftime("%Y-%m-%d"), resolved_thinker_id),
            )

        rebuild_fts(conn)
        return {
            "thinker_id": resolved_thinker_id,
            "thinker_name": resolved_name,
            "openalex_author_id": oa_author_id,
            "works_added": len(added_works),
            "citing_edges_added": citing_added,
            "works": added_works,
        }
