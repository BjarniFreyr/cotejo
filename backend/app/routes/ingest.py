from pathlib import Path
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app import language
from app.db import db_session
from app.security import MAX_PDF_BYTES
from app.services import ai_queue, ollama
from app.services.ingestor import harvest_from_openalex, ingest_bibtex_entries, ingest_uploaded_pdf
from app.services.llm_provider import DEFAULTS, check_ollama_url, get_settings, wake_apart

router = APIRouter(prefix="/api", tags=["ingest"])


class BibtexRequest(BaseModel):
    bibtex: str


class OpenAlexRequest(BaseModel):
    query: str = Field(min_length=2)
    entity_type: Literal["author", "topic"] = "author"
    max_works: int = Field(default=20, ge=1, le=30)
    harvest_citations: bool = True


class Settings(BaseModel):
    language: Optional[Literal["pt", "en"]] = None
    llm_provider: Optional[Literal["none", "ollama"]] = None
    llm_model: Optional[str] = None
    ollama_base_url: Optional[str] = None
    ollama_start: Optional[Literal["", "1"]] = None
    ai_review: Optional[Literal["", "1"]] = None
    translator: Optional[Literal["none", "ollama", "deepl"]] = None
    translator_model: Optional[str] = None
    translator_target: Optional[Literal["", "PT", "EN", "ES", "FR", "DE", "IT"]] = None
    deepl_key: Optional[str] = None
    openalex_email: Optional[str] = None
    zotero_dir: Optional[str] = None
    zotero_attachments: Optional[str] = None


@router.post("/ingest/pdf")
async def ingest_pdf(
    file: UploadFile = File(...),
    title: str = Form(""),
    authors: str = Form(""),
    year: int = Form(0),
    venue: str = Form(""),
    reading_only: bool = Form(False),
) -> Dict[str, Any]:
    """With `reading_only`, the work is kept with its text and its citations are not looked for."""
    raw = await file.read(MAX_PDF_BYTES + 1)
    if len(raw) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail=f"O PDF passa de {MAX_PDF_BYTES // (1024 * 1024)} MB.")
    if raw[:5] != b"%PDF-":
        raise HTTPException(status_code=400, detail="Este arquivo não é um PDF válido.")
    with db_session() as conn:
        try:
            stats = ingest_uploaded_pdf(conn, file.filename or "arquivo.pdf", raw, title, authors, year, venue, not reading_only)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    ai_queue.start()
    return stats


@router.post("/ingest/bibtex")
def ingest_bibtex(req: BibtexRequest) -> Dict[str, Any]:
    with db_session() as conn:
        return ingest_bibtex_entries(conn, req.bibtex)


@router.post("/ingest/openalex")
async def ingest_openalex(req: OpenAlexRequest) -> Dict[str, Any]:
    with db_session() as conn:
        try:
            return await harvest_from_openalex(conn, req.query, req.entity_type, req.max_works, req.harvest_citations)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"A busca no OpenAlex falhou: {e or type(e).__name__}")


def _shown(cfg: Dict[str, str]) -> Dict[str, str]:
    """The settings as the page gets them: of the key of DeepL, only whether there is one."""
    return {**cfg, "deepl_key": "1" if cfg["deepl_key"] else ""}


@router.get("/settings")
def read_settings() -> Dict[str, str]:
    with db_session() as conn:
        return _shown(get_settings(conn))


@router.post("/settings")
def save_settings(req: Settings) -> Dict[str, str]:
    changes = req.model_dump(exclude_none=True)
    try:
        if changes.get("ollama_base_url"):
            changes["ollama_base_url"] = check_ollama_url(changes["ollama_base_url"])
        if changes.get("ollama_start") and not ollama.command():
            raise ValueError("Não encontrei o Ollama neste computador. Instale-o, ou desmarque a opção de abri-lo com o Cotejo.")
        if (folder := changes.get("zotero_dir", "").strip()) and not (Path(folder) / "zotero.sqlite").is_file():
            raise ValueError("Não há um zotero.sqlite na pasta de dados do Zotero que você informou.")
        if (folder := changes.get("zotero_attachments", "").strip()) and not Path(folder).is_dir():
            raise ValueError("A pasta dos anexos vinculados do Zotero não existe.")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    with db_session() as conn:
        for key in DEFAULTS.keys() & changes.keys():
            conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?)", (key, changes[key].strip()))
        saved = get_settings(conn)
        language.load(conn)
    wake_apart(saved)
    ai_queue.start()
    return _shown(saved)
