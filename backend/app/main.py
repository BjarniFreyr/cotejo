from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

from app.db import init_db
from app.routes import ai, ask, codes, currents, dissertation, hypotheses, ingest, library, maps, maxqda, reader, tablet, thesis, universe, vocabulary, zotero
from app.security import LocalOnlyMiddleware
from app.services import ai_queue, maxqda as to_maxqda, tablet as to_tablet, zotero_write
from app.services.documents import resume_reading, stop_parsing

FRONTEND_DIST = (Path(__file__).resolve().parents[2] / "frontend" / "dist").resolve()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    resume_reading()
    ai_queue.start()
    zotero_write.start_sending()
    yield
    zotero_write.stop_sending()
    ai_queue.stop()
    to_maxqda.stop()
    to_tablet.stop()
    stop_parsing()


# Swagger's page loads its scripts from a CDN, which the CSP blocks.
app = FastAPI(title="Cotejo", lifespan=lifespan, docs_url=None, redoc_url=None)
app.add_middleware(LocalOnlyMiddleware)

for module in (library, reader, codes, ingest, zotero, maps, thesis, dissertation, maxqda, tablet, universe, currents, vocabulary, hypotheses, ask, ai):
    app.include_router(module.router)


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
