"""Questions, claims and hypotheses put to the library.

All three work the same way: find the passages that mention the subject and, if AI is on,
have it comment on those passages and nothing else. Everything shown opens in the Reader: the
passages that cite something come first, and then the best page of each of the works that speak of it.
"""

import json
from datetime import datetime
from typing import Any, AsyncIterator, Dict, List

from app.db import db_session, json_loads
from app.language import current, of, say
from app.services import maps
from app.services.llm_provider import get_settings, stream_llm
from app.services.pages import page_ref
from app.services.search import find_pages, find_passages

SYSTEM = {"pt": (
    "Você ajuda uma pesquisa em história. Responda em português, usando somente os trechos "
    "numerados que receber e citando o número entre colchetes, como [2], em cada afirmação. "
    "Se os trechos não bastarem, diga o que falta. Nunca invente autor, obra, data ou página."
), "en": (
    "You help with research in history. Answer in English, using only the numbered passages you are given and citing their number "
    "in brackets, as [2], in each statement. If the passages are not enough, say what is missing. Never invent an author, work, date or page."
)}
TASKS = {"pt": {
    "question": "Responda à pergunta",
    "claim": "Diga se os trechos confirmam, contrariam ou não tratam da afirmação, e que ressalva falta a ela",
    "hypothesis": "Separe o que nos trechos favorece e o que enfraquece a hipótese, e diga que fonte a decidiria",
}, "en": {
    "question": "Answer the question",
    "claim": "Say whether the passages confirm, contradict or do not deal with the claim, and what qualification it lacks",
    "hypothesis": "Separate what in the passages favours the hypothesis from what weakens it, and say what source would decide it",
}}


def _numbered(passages: List[Dict[str, Any]]) -> str:
    return "\n\n".join(
        f"[{i}] {p['title']} ({p['year']}), {page_ref(p)}{of(', citando ', ', citing ') if p['cited'] else ''}"
        f"{'; '.join(c['author'] for c in p['cited'][:4])}:\n{p['quote']}"
        for i, p in enumerate(passages, 1)
    )


async def stream_ask(kind: str, text: str, collection: str = "") -> AsyncIterator[Dict[str, Any]]:
    """With `collection`, the key of one of Zotero, only its works and those of the collections inside it are searched, and the answer says so."""
    with db_session() as conn:
        cfg = get_settings(conn)
        works = maps.scope(conn, collection=collection)
        row = conn.execute("SELECT name FROM collections WHERE key = ?", (collection,)).fetchone()
        name = row[0] if row else collection
        passages = find_passages(conn, text, works=works)
        cited = len(passages)
        passages += find_pages(conn, text, [p["quote"] for p in passages], works=works)
    yield {
        "type": "step", "id": "search", "title": say("Busca na coleção “{}”", name) if name else say("Busca no acervo"), "status": "done",
        "detail": say("{} trechos com citação e {} páginas de obras", cited, len(passages) - cited),
    }

    answer = {"text": "", "model_used": ""}
    if passages:
        async for ev in stream_llm(cfg, SYSTEM[current()], f"{TASKS[current()][kind]}: {text}\n\n{of('Trechos', 'Passages')}:\n\n{_numbered(passages)}", "Leitura dos trechos"):
            if ev["type"] == "llm_done":
                answer = ev
            else:
                yield ev

    result = {"text": answer["text"], "model_used": answer["model_used"], "passages": passages, "collection": name}
    if kind == "question":
        now = datetime.now().isoformat(timespec="seconds")
        with db_session() as conn:
            conn.executemany(
                "INSERT INTO chat_messages (role, content, evidence_json, model_used, created_at) VALUES (?, ?, ?, ?, ?)",
                [
                    ("user", text, "{}", "", now),
                    ("assistant", result["text"], json.dumps({"passages": passages, "collection": name}), result["model_used"], now),
                ],
            )
    yield {"type": "done", **result}


def list_questions(conn) -> List[Dict[str, Any]]:
    return [
        {"id": r["id"], "role": r["role"], "text": r["content"], "model_used": r["model_used"],
         "passages": [], "works": [], "collection": "", **json_loads(r["evidence_json"], {})}
        for r in conn.execute("SELECT * FROM chat_messages ORDER BY id")
    ]
