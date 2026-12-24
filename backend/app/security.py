"""Guards for a program that only this computer should reach.

The server listens on 127.0.0.1, but any page open in the browser can still send
requests there. So every request must address the program by a local name (which stops
DNS rebinding), and every change must come from the program's own page.
"""

from typing import Dict
from urllib.parse import urlparse

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from app.language import say

LOCAL_HOSTS = {"127.0.0.1", "localhost"}
VITE_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}  # bun run dev

MAX_BODY_BYTES = 5 * 1024 * 1024  # a BibTeX export of a whole library fits
MAX_PDF_BYTES = 150 * 1024 * 1024  # whole books and image-heavy PDFs
MAX_DOCX_BYTES = 60 * 1024 * 1024  # a chapter with its images
UPLOADS = {"/api/ingest/pdf": MAX_PDF_BYTES, "/api/manuscripts": MAX_DOCX_BYTES}

SECURITY_HEADERS: Dict[str, str] = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "SAMEORIGIN",  # the reader shows PDFs in an iframe
    "referrer-policy": "no-referrer",
    "cache-control": "private, no-store",
}

APP_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-src 'self' blob:; "
    "object-src 'self' blob:; "
    "base-uri 'none'; "
    "frame-ancestors 'self'; "
    "form-action 'self'"
)

def is_local_host(request: Request) -> bool:
    return urlparse(f"//{request.headers.get('host', '')}").hostname in LOCAL_HOSTS


def is_same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    if origin:
        return origin in VITE_ORIGINS or origin == f"http://{request.headers.get('host')}"
    return request.headers.get("sec-fetch-site") == "same-origin"


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await self._refuse(request) or await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers[k] = v
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["content-security-policy"] = APP_CSP
        return response

    async def _refuse(self, request: Request) -> Response | None:
        if not is_local_host(request):
            return JSONResponse({"detail": say("O programa só atende neste computador.")}, status_code=403)
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return None
        if not is_same_origin(request):
            return JSONResponse({"detail": say("Pedido recusado: veio de outro site.")}, status_code=403)

        is_upload = request.url.path in UPLOADS
        limit = UPLOADS.get(request.url.path, MAX_BODY_BYTES)
        declared = request.headers.get("content-length", "0")
        # Uploads are streamed to disk, so only their declared size is checked here.
        if not declared.isdigit() or int(declared) > limit or (not is_upload and len(await request.body()) > limit):
            return JSONResponse({"detail": say("Arquivo ou texto grande demais.")}, status_code=413)
        return None
