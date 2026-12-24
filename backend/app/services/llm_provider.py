"""The one place that talks to a language model.

AI is off unless the user turns it on in the settings. The only provider today is Ollama,
which runs on this computer, so no text of the library leaves it. To add another, write a
generator like `_ollama` and register it in PROVIDERS, and a function like `_ollama_json` in JSON_PROVIDERS.
"""

import asyncio
import json
import sqlite3
import threading
import time
from typing import Any, AsyncIterator, Callable, Dict, List, Sequence
from urllib.parse import urlparse

import httpx
from app.language import say
from app.services import ollama

DEFAULTS = {
    "language": "",  # empty until the interface is first opened: see `language.begin`
    "llm_provider": "none",
    "llm_model": "",
    "ollama_base_url": "http://127.0.0.1:11434",
    "ollama_start": "",  # "1": Ollama is opened with the program, when the AI or the translator uses it
    "ai_review": "",  # "1": the model also reads the notes of every work, to check the citations
    "translator": "none",  # what translates a passage in the Reader, "ollama" or "deepl": see `translation.py`
    "translator_model": "translategemma:12b",
    "translator_target": "",  # "PT", "EN"…; empty, the language of the interface
    "deepl_key": "",  # never sent to the page: see `routes/ingest.py`
    "openalex_email": "",
    "zotero_dir": "",  # empty: the folders written in Zotero's own preferences
    "zotero_attachments": "",
}
TIMEOUT_SECONDS = 180


def get_settings(conn: sqlite3.Connection) -> Dict[str, str]:
    saved = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM app_settings")}
    return {k: saved.get(k) or v for k, v in DEFAULTS.items()}


def ai_enabled(cfg: Dict[str, str]) -> bool:
    return cfg["llm_provider"] in PROVIDERS and bool(cfg["llm_model"])


def check_ollama_url(raw: str) -> str:
    url = urlparse(raw.strip())
    if url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("O endereço do Ollama precisa ser deste computador (http://127.0.0.1:porta).")
    return f"http://{url.hostname}:{url.port or 11434}"


def wake(cfg: Dict[str, str]) -> bool:
    """Opens Ollama and waits for it, if the user wants that and something uses it. Says whether it is open; False when it is not for us to open."""
    if cfg["ollama_start"] != "1" or not (cfg["translator"] == "ollama" or cfg["llm_provider"] == "ollama" and ai_enabled(cfg)):
        return False
    return ollama.open_at(check_ollama_url(cfg["ollama_base_url"]))


def wake_apart(cfg: Dict[str, str]) -> None:
    """The same, without waiting."""
    threading.Thread(target=wake, args=(cfg,), name="ollama", daemon=True).start()


async def _ollama(cfg: Dict[str, str], system: str, user: str) -> AsyncIterator[str]:
    body = {
        "model": cfg["llm_model"],
        "stream": True,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    await asyncio.to_thread(wake, cfg)
    async with httpx.AsyncClient(timeout=httpx.Timeout(TIMEOUT_SECONDS, connect=5)) as client:
        async with client.stream("POST", f"{check_ollama_url(cfg['ollama_base_url'])}/api/chat", json=body) as resp:
            if resp.status_code != 200:
                detail = (await resp.aread()).decode("utf-8", "replace")[:200]
                raise RuntimeError(f"o Ollama respondeu {resp.status_code}: {detail}")
            async for line in resp.aiter_lines():
                chunk = json.loads(line) if line.strip() else {}
                if chunk.get("error"):
                    raise RuntimeError(chunk["error"])
                if text := chunk.get("message", {}).get("content"):
                    yield text


PROVIDERS: Dict[str, Callable[[Dict[str, str], str, str], AsyncIterator[str]]] = {"ollama": _ollama}


async def stream_llm(cfg: Dict[str, str], system: str, user: str, label: str) -> AsyncIterator[Dict[str, Any]]:
    """Yields step, heartbeat and text_delta events, then one `llm_done` with the whole text.

    `text` is empty when AI is off or failed; the reason for a failure goes in the step event.
    """
    if not ai_enabled(cfg):
        yield {"type": "llm_done", "text": "", "model_used": ""}
        return

    model = f"{cfg['llm_provider']}:{cfg['llm_model']}"
    step = {"type": "step", "id": "llm", "title": f"{say(label)} ({model})"}
    yield {**step, "status": "running", "detail": say("Aguardando o modelo…")}

    source = PROVIDERS[cfg["llm_provider"]](cfg, system, user)
    started, parts, failure = time.monotonic(), [], ""
    pending = asyncio.ensure_future(anext(source, None))
    try:
        while True:
            done, _ = await asyncio.wait({pending}, timeout=1)
            if not done:
                yield {"type": "heartbeat", "seconds": round(time.monotonic() - started)}
                continue
            chunk = pending.result()
            if chunk is None:
                break
            parts.append(chunk)
            yield {"type": "text_delta", "delta": chunk}
            pending = asyncio.ensure_future(anext(source, None))
    except httpx.ConnectError:
        failure = "O Ollama não está em execução neste endereço."
    except (httpx.HTTPError, RuntimeError, ValueError) as e:
        failure = f"A IA falhou: {e or type(e).__name__}"
    finally:
        pending.cancel()

    if failure:
        yield {**step, "status": "error", "detail": say(failure)}
        yield {"type": "llm_done", "text": "", "model_used": ""}
        return
    yield {**step, "status": "done", "detail": f"{time.monotonic() - started:.0f} s"}
    yield {"type": "llm_done", "text": "".join(parts).strip(), "model_used": model}


# --------------------------------------------------------------------------- answers in a given format


class AIError(RuntimeError):
    """The model did not answer; the message is for the user."""


class AIUnavailable(AIError):
    """No question would be answered now: the program is closed, or does not have the model."""


def _ask_ollama(cfg: Dict[str, str], body: Dict[str, Any]) -> str:
    try:
        with httpx.Client(timeout=httpx.Timeout(TIMEOUT_SECONDS, connect=5)) as client:
            resp = client.post(f"{check_ollama_url(cfg['ollama_base_url'])}/api/chat", json={"stream": False, **body})
        if resp.status_code == 404:
            raise AIUnavailable(f"O Ollama não tem o modelo {body['model']}.")
        answer = resp.json()
    except httpx.ConnectError as e:
        raise AIUnavailable("O Ollama não está aberto.") from e
    except (httpx.HTTPError, ValueError) as e:
        raise AIError(f"A IA falhou: {e or type(e).__name__}") from e
    if resp.status_code != 200 or answer.get("error"):
        raise AIError(f"A IA falhou: {answer.get('error') or resp.status_code}")
    return str(answer.get("message", {}).get("content", ""))


def _ollama_json(cfg: Dict[str, str], messages: Sequence[Dict[str, Any]], schema: Dict[str, Any]) -> str:
    return _ask_ollama(cfg, {
        "model": cfg["llm_model"], "messages": list(messages), "format": schema, "keep_alive": "10m",
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": 3000},
    })


def ask_text(cfg: Dict[str, str], model: str, prompt: str, longest: int) -> str:
    """One answer as text, of at most `longest` tokens, from a model that may not be the one of the AI, and with the AI off."""
    wake(cfg)
    return _ask_ollama(cfg, {
        "model": model, "messages": [{"role": "user", "content": prompt}], "keep_alive": "15m",
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": longest},
    }).strip()


JSON_PROVIDERS: Dict[str, Callable[[Dict[str, str], Sequence[Dict[str, Any]], Dict[str, Any]], str]] = {"ollama": _ollama_json}


def ask_json(cfg: Dict[str, str], messages: Sequence[Dict[str, Any]], schema: Dict[str, Any]) -> str:
    """One answer in the format of a JSON schema. `messages` may carry pictures, for a model that sees."""
    if not ai_enabled(cfg):
        raise AIUnavailable("A IA está desligada nas configurações.")
    return JSON_PROVIDERS[cfg["llm_provider"]](cfg, messages, schema)


def installed_models(url: str = DEFAULTS["ollama_base_url"]) -> List[Dict[str, Any]]:
    """The models Ollama has, and whether each sees pictures. Empty when it is closed."""
    base = check_ollama_url(url)
    try:
        with httpx.Client(timeout=5) as client:
            names = [m["name"] for m in client.get(f"{base}/api/tags").json()["models"]]
            return [{"name": n, "sees": "vision" in client.post(f"{base}/api/show", json={"model": n}).json().get("capabilities", [])} for n in names]
    except (httpx.HTTPError, ValueError, KeyError):
        return []
