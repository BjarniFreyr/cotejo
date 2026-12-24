"""Translates what the user selected in the Reader, with the engine chosen in the settings.

- `ollama`: a model made to translate (TranslateGemma), on this computer. It has a setting of its own, as the model of the AI is another.
- `deepl`: the service of DeepL, with the user's key. The passage and the text around it leave this computer, only when a translation is asked for.

Nothing is stored. A word means little alone, so both engines get the text around it (`around`), and one or a few words come with the
translation of their whole sentence. It is into the language of the setting
`translator_target`, which is not that of the interface: who reads the program in English may want Portuguese. Empty, it is that one.

A graphics card seldom has room for the translator and the model that reads the notes: while there are translations being asked for,
`ai_queue` waits (`resting`), or each would push the other out of the memory at every turn.
"""

import os
import sqlite3
import threading
import time
from collections import Counter, OrderedDict
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx

from app import language
from app.db import json_loads
from app.services.citations.engine import LANGUAGE_WORDS, _sentence_around
from app.services.llm_provider import ask_text
from app.services.pages import Page, Position, flow, passage_text

LONGEST = 3000  # characters at once
AROUND = 500  # characters of context on each side
FEW_WORDS = 3
MARKS = " \n.,;:!?…()[]“”‘’\"'«»„‚–—"
REST_SECONDS = 180
REMEMBERED = 200

NAMES = {"PT": "Portuguese", "ES": "Spanish", "EN": "English", "FR": "French", "DE": "German", "IT": "Italian"}
# What a translation may be into: our name, and those of TranslateGemma and of DeepL.
Target = Tuple[str, str, str, str]
TARGETS: Dict[str, Target] = {
    **{ours: (ours, name, ours.lower(), ours) for ours, name in NAMES.items()},
    "PT": ("PT", "Brazilian Portuguese", "pt-BR", "PT-BR"),
    "EN": ("EN", "English", "en", "EN-US"),
}


class TranslationError(RuntimeError):
    """There is no translation; the message is for the user."""


@dataclass
class Passage:
    text: str
    sentence: str = ""  # the one it is in, when it is only one or a few words
    before: str = ""
    after: str = ""
    source: str = ""  # the language it seems to be in, or empty


# --------------------------------------------------------------------------- what is asked


def _seems(text: str) -> str:
    """The language of a text, even of one sentence, when its small words leave no doubt."""
    words = Counter(text.lower().split())
    scores = sorted(((sum(words[w] for w in common.split()), name) for name, common in LANGUAGE_WORDS.items()), reverse=True)
    return scores[0][1] if scores[0][0] >= 3 and scores[0][0] >= 2 * scores[1][0] else ""


def around(pages: Sequence[Page], start: Position, end: Position, profile: str = "") -> Passage:
    """The passage with what is before and after it. `pages` may have the ones beside it too."""
    text = passage_text(pages, start, end)
    if not text:
        raise TranslationError("O trecho está vazio.")
    if len(text) > LONGEST:
        raise TranslationError(f"O trecho é longo demais para traduzir de uma vez: passa de {LONGEST} caracteres.")
    running = flow(pages, markers=False)
    a, b = running.index(start), running.index(end)
    if " ".join(running.text[a:b].split()) != text:  # in a note or a running head, which the running text goes around
        running = flow([replace(p, body_start=0, body_end=len(p.text), holes=[]) for p in pages if start[0] <= p.num <= end[0]], markers=False)
        a, b = running.index(start), running.index(end)
    whole = running.text
    few = len(text.split()) <= FEW_WORDS and bool(text.strip(MARKS))
    if few:  # a word is selected with the comma after it, which is not of it, and a full stop would hide where its sentence ends
        a, b, text = a + len(whole[a:b]) - len(whole[a:b].lstrip(MARKS)), b - len(whole[a:b]) + len(whole[a:b].rstrip(MARKS)), text.strip(MARKS)
    low, high = _sentence_around(whole, a, b) if few else (a, b)
    sentence = whole[low:high].strip()
    before, after = whole[max(0, low - AROUND):low], whole[high:high + AROUND]
    return Passage(
        text,
        sentence if few and sentence != text and text in sentence else "",
        (before.partition(" ")[2] if low > AROUND else before).strip(),
        (after.rpartition(" ")[0] if high + AROUND < len(whole) else after).strip(),
        _seems(sentence) or _seems(whole) or profile,
    )


def language_of_work(conn: sqlite3.Connection, document_id: int) -> str:
    row = conn.execute("SELECT profile_json FROM documents WHERE id = ?", (document_id,)).fetchone()
    return json_loads(row["profile_json"], {}).get("language", "") if row else ""


# --------------------------------------------------------------------------- TranslateGemma


_lock = threading.Lock()
_asking = 0
_last = float("-inf")


def resting() -> bool:
    """Whether the graphics card is to be left to the translator."""
    return _asking > 0 or time.monotonic() - _last < REST_SECONDS


def _prompt(p: Passage, text: str, source: str, target: Target, word: str = "") -> str:
    """The words are those TranslateGemma was trained with, down to the two blank lines; what is ours is the context."""
    _, name, code, _ = target
    of = f"{NAMES[source]} " if source else ""
    begin = f"You are a professional {f'{of}({source.lower()}) ' if source else ''}to {name} ({code}) translator."
    if word:
        whole = " ".join(filter(None, (p.before, text, p.after)))
        return (
            f"{begin} In the {of}text below, what does “{word}” mean, in the sentence “{text}”? Produce only the {name} translation of “{word}” as it is used there, "
            f"without the rest of the sentence and without any explanation.\n\n\n{whole}"
        )
    context = f"{p.before} […] {p.after}".strip(" […]")
    given = f"The text is part of a longer one, given here only so that you understand it, and which must not be translated:\n\n{p.before} […] {p.after}\n\n" if context else ""
    return (
        f"{begin} Your goal is to accurately convey the meaning and nuances of the original {of}text while adhering to {name} grammar, vocabulary, and cultural sensitivities.\n"
        f"Produce only the {name} translation, without any additional explanations or commentary. {given}"
        f"Please translate {'only ' if context else ''}the following {of}text into {name}:\n\n\n{text}"
    )


def _with_ollama(cfg: Dict[str, str], p: Passage, source: str, target: Target) -> Tuple[List[str], str]:
    global _asking, _last

    def ask(prompt: str, longest: int) -> str:
        said = ask_text(cfg, cfg["translator_model"], prompt, longest)
        return said if "*" in p.text + p.sentence else said.replace("*", "")  # it knows the titles, and puts them in italics as in Markdown

    with _lock:
        _asking += 1
    try:
        if not p.sentence:
            return [ask(_prompt(p, p.text, source, target), 200 + len(p.text))], source
        # A word may come with other ways of saying it, one in each line.
        word = ask(_prompt(p, p.sentence, source, target, p.text), 60).partition("\n")[0]
        return [word.strip().rstrip("."), ask(_prompt(p, p.sentence, source, target), 200 + len(p.sentence))], source
    finally:
        with _lock:
            _asking -= 1
            _last = time.monotonic()


# --------------------------------------------------------------------------- DeepL


def deepl_url(key: str) -> str:
    """The keys of the free plan end in `:fx`, and have an address of their own. `COTEJO_DEEPL_URL` is for trying things out."""
    return os.environ.get("COTEJO_DEEPL_URL") or ("https://api-free.deepl.com" if key.endswith(":fx") else "https://api.deepl.com")


def _with_deepl(cfg: Dict[str, str], p: Passage, source: str, target: Target) -> Tuple[List[str], str]:
    key = cfg["deepl_key"]
    if not key:
        raise TranslationError("Falta a chave do DeepL, nas configurações.")
    body: Dict[str, Any] = {"text": [p.text, p.sentence] if p.sentence else [p.text], "target_lang": target[3]}
    if context := " ".join(filter(None, (p.before, p.sentence, p.after))):
        body["context"] = context  # it is not translated, and does not count in the characters of the month
    if source:
        body["source_lang"] = source
    try:
        with httpx.Client(timeout=httpx.Timeout(30, connect=10)) as client:
            resp = client.post(f"{deepl_url(key)}/v2/translate", json=body, headers={"Authorization": f"DeepL-Auth-Key {key}"})
        if resp.status_code == 403:
            raise TranslationError("O DeepL não aceitou a chave. Confira-a nas configurações.")
        if resp.status_code == 456:
            raise TranslationError("Os caracteres deste mês no DeepL acabaram.")
        if resp.status_code in (429, 503, 529):
            raise TranslationError("O DeepL está ocupado. Tente de novo daqui a pouco.")
        if resp.status_code != 200:
            raise TranslationError(f"O DeepL respondeu com o erro {resp.status_code}.")
        said = resp.json()["translations"]
        texts = [str(t["text"]).strip() for t in said]
        if len(texts) != len(body["text"]):
            raise ValueError
        return texts, source or str(said[-1].get("detected_source_language", ""))
    except httpx.HTTPError as e:
        raise TranslationError("Não consegui falar com o DeepL. Confira a internet.") from e
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise TranslationError("Não entendi a resposta do DeepL.") from e


# --------------------------------------------------------------------------- translating


ENGINES = {"ollama": _with_ollama, "deepl": _with_deepl}
_known: "OrderedDict[Tuple[Any, ...], Dict[str, Any]]" = OrderedDict()


def translate(cfg: Dict[str, str], p: Passage, chosen: Optional[str] = None) -> Dict[str, Any]:
    """`chosen` is the language the user said the text is in: empty leaves it to the engine, and None to us."""
    engine = ENGINES.get(cfg["translator"])
    if not engine:
        raise TranslationError("Escolha um tradutor nas configurações.")
    target = TARGETS.get(cfg["translator_target"]) or TARGETS[language.current().upper()]
    if target[0] == (chosen or (chosen is None and not p.sentence and _seems(p.text))):
        raise TranslationError("O trecho já está no idioma da tradução. Escolha acima para qual traduzir.")
    source = p.source if chosen is None else chosen
    if source == target[0]:
        source = ""  # a foreign word in a book in the user's language
    key = (cfg["translator"], cfg["translator_model"], target[3], source, p.text, p.sentence, p.before, p.after)
    with _lock:
        if key in _known:
            _known.move_to_end(key)
            return _known[key]
    texts, found = engine(cfg, p, source, target)
    if not all(texts):
        raise TranslationError("O tradutor não devolveu texto.")
    answer = {"text": p.text, "translation": texts[0], "sentence": texts[1] if p.sentence else "", "source": found, "target": target[0], "engine": cfg["translator"]}
    with _lock:
        _known[key] = answer
        while len(_known) > REMEMBERED:
            _known.popitem(last=False)
    return answer
