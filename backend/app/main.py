from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from app import language
from app.db import db_session, init_db
from app.language import say
from app.routes import ai, ask, codes, currents, dissertation, hypotheses, ingest, library, maps, maxqda, reader, tablet, thesis, universe, vocabulary, zotero
from app.security import LocalOnlyMiddleware
from app.services import ai_queue, llm_provider, maxqda as to_maxqda, ollama, tablet as to_tablet, zotero_write
from app.services.documents import resume_reading, stop_parsing

FRONTEND_DIST = (Path(__file__).resolve().parents[2] / "frontend" / "dist").resolve()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with db_session() as conn:
        language.load(conn)
        llm_provider.wake_apart(llm_provider.get_settings(conn))
    resume_reading()
    ai_queue.start()
    zotero_write.start_sending()
    yield
    zotero_write.stop_sending()
    ai_queue.stop()
    ollama.stop()
    to_maxqda.stop()
    to_tablet.stop()
    stop_parsing()


# Swagger's page loads its scripts from a CDN, which the CSP blocks.
app = FastAPI(title="Cotejo", lifespan=lifespan, docs_url=None, redoc_url=None, default_response_class=language.Answer)
app.add_middleware(LocalOnlyMiddleware)

for module in (library, reader, codes, ingest, zotero, maps, thesis, dissertation, maxqda, tablet, universe, currents, vocabulary, hypotheses, ask, ai):
    app.include_router(module.router)


@app.exception_handler(HTTPException)
async def say_why(_: Request, e: HTTPException) -> JSONResponse:
    return JSONResponse({"detail": say(e.detail) if isinstance(e.detail, str) else e.detail}, status_code=e.status_code, headers=e.headers)


@app.get("/{full_path:path}")
def serve_spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Rota inexistente.")
    file = (FRONTEND_DIST / full_path).resolve()
    if file.is_relative_to(FRONTEND_DIST) and file.is_file():
        return FileResponse(file)
    index = FRONTEND_DIST / "index.html"
    if not index.is_file():
        raise HTTPException(status_code=503, detail="Interface não montada: rode `bun run build` em frontend/.")
    return FileResponse(index)
