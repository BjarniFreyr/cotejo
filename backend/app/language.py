"""The language of the program: Portuguese or English.

The texts are written in Portuguese where they are used, and stay so in the database: what is stored does not depend on the language of
that day. `english.py` has each of them in English, and they are changed on the way out:

- what is raised, and what is in the fields of `SPOKEN`, by themselves (`Answer`, `told`);
- any other, where it goes into an answer, by `say`.

`tests/test_language.py` looks for those that are missing in `english.py`. What comes from the user, from the works or from the archives is
never changed: titles, codes, collections, references in the Brazilian norm.
"""

import re
import sqlite3
from functools import lru_cache
from typing import Any, List, Literal, Optional, Tuple

from fastapi.responses import JSONResponse

from app.english import ENGLISH, SECTIONS

Language = Literal["pt", "en"]
# Fields that only ever have what the program itself wrote, much of it stored.
SPOKEN = {"error", "problem", "message", "explanation", "rationale", "sample_explanation", "remark", "what"}

_language: Language = "pt"


def current() -> Language:
    return _language


def use(language: str) -> None:
    global _language
    _language = "en" if language == "en" else "pt"


def load(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'language'").fetchone()
    use(row[0] if row else "")


def begin(conn: sqlite3.Connection, accepted: str = "") -> Language:
    """The language chosen. The first time nobody has chosen: a library already begun was in Portuguese, and a new one follows the browser."""
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'language'").fetchone()
    if not row or not row[0]:
        first = accepted.strip().lower()[:2]
        begun = conn.execute("SELECT 1 FROM works LIMIT 1").fetchone()
        conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES ('language', ?)", ("en" if first not in ("", "pt", "*") and not begun else "pt",))
    load(conn)
    return _language


# --------------------------------------------------------------------------- saying


HOLE_RE = re.compile(r"\{\*?\}")


def _compiled() -> List[Tuple["re.Pattern[str]", str]]:
    """The texts with holes: first the sentences that go after another, or that one would take them for its value; then those with more words of their own."""
    keys = sorted((k for k in ENGLISH if "{}" in k), key=lambda k: (not re.match(r"\{\} [A-ZÀ-Ý]", k), -len(k.replace("{}", ""))))
    return [(re.compile("(.*?)".join(re.escape(p) for p in k.split("{}")), re.S), ENGLISH[k]) for k in keys]


_templates = _compiled()


def _fill(english: str, values: Any) -> str:
    """`{}` takes a value as it is; `{*}`, one that is another text of the program."""
    left = iter(values)
    return HOLE_RE.sub(lambda m: _said(str(next(left))) if m[0] == "{*}" else str(next(left)), english)


@lru_cache(maxsize=20000)
def _said(text: str) -> str:
    if (known := ENGLISH.get(text)) is not None:
        return known
    if " · " in text:
        return " · ".join(map(_said, text.split(" · ")))
    for pattern, english in _templates:
        if m := pattern.fullmatch(text):
            return _fill(english, m.groups())
    # Many sentences together, or a rule of the engine made of two.
    for between in (r"(?<=\.) (?=[A-ZÀ-Ý])", r"(?<=[:;]) ", r"(?<=,) "):
        parts = re.split(between, text)
        if len(parts) > 1 and any(p.rstrip(":;,") in ENGLISH for p in parts):
            return " ".join(_said(p[:-1]) + p[-1] if p[-1:] in (":", ";", ",") else _said(p) for p in parts)
    return text


def say(text: str, *values: Any) -> str:
    """A text of the program in the language of the user. With `values`, they go in its `{}`."""
    if _language == "pt":
        return _fill(text, values) if values else text
    return _fill(ENGLISH.get(text, text), values) if values else _said(text)


def exact(text: str) -> str:
    """For a field that may also have what the user or the archive wrote: only a text that is whole in the list is changed."""
    return ENGLISH.get(text, text) if _language == "en" else text


def told(content: Any) -> Any:
    """An answer about to be sent, with the texts of `SPOKEN` in the language of the user."""
    if isinstance(content, dict):
        for key, value in content.items():
            if isinstance(value, (dict, list)):
                told(value)
            elif isinstance(value, str) and value:
                if key in SPOKEN:
                    content[key] = _said(value)
                elif key == "section_name":  # nearly always a heading of the book, which stays as it is
                    content[key] = SECTIONS.get(value, value)
    elif isinstance(content, list):
        for value in content:
            if isinstance(value, (dict, list)):
                told(value)
    return content


class Answer(JSONResponse):
    """What every route answers with."""

    def render(self, content: Any) -> bytes:
        return super().render(content if _language == "pt" else told(content))


def of(pt: str, en: str, language: Optional[Language] = None) -> str:
    """For what is not a text of the interface, as what is asked of a model."""
    return en if (language or _language) == "en" else pt
