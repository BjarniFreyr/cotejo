"""The names of the codes, and the codebook the QDA Codes plugin and the tablet app also keep.

A code is a Zotero tag, `cod: theme/subtheme`, and nothing else ever goes in its name. What it has besides, a colour
and a memo, is in a note of the Zotero library with the tag `NOTE_TAG`, as JSON. Each program has its own copy of the
codebook and joins it with the note: codes are added up and, of each colour and memo, the latest `updatedAt` counts.
A deleted code stays in it as `removed`, so that the deletion reaches the others.

No database here (that is `codes.py`). Whatever changes must be the same as in `qda-codes.js`, of the plugin.
"""

import html
import json
import re
import time
from typing import Any, Collection, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

from app.services.names import strip_accents

PREFIX = "cod:"
NOTE_TAG = "_qda-codes-codebook"
MEMO_SEPARATOR = "\n\n---\n\n"
COLORS = {
    "#e5484d": "Red", "#f76b15": "Orange", "#e8a317": "Amber", "#30a46c": "Green", "#12a594": "Teal", "#3b82f6": "Blue",
    "#6366f1": "Indigo", "#a855f7": "Purple", "#ec4899": "Pink", "#64748b": "Slate", "#9a6b4b": "Brown",
}

Meta = Dict[str, Any]  # color, memo, updatedAt, removed (a deleted code) and revived, which is only ours: see `Book.join`


# --------------------------------------------------------------------------- names


def is_code(tag: str) -> bool:
    return len(tag) > len(PREFIX) and tag.lower().startswith(PREFIX)


def _parts(tag: str) -> List[str]:
    label = tag[len(PREFIX):].strip()
    parts = [p.strip() for p in label.split("/")]
    return parts if all(parts) else [label]


def path_of(tag: str) -> str:
    """`cod: theme/sub` is `theme/sub`."""
    return "/".join(_parts(tag))


def key_of(tag: str) -> str:
    """Two tags are one code when this is equal, whatever the capitals and the spaces."""
    return path_of(tag).lower()


def clean(name: str) -> str:
    """The path in what the user wrote."""
    name = name.strip()
    if name.lower().startswith(PREFIX):
        name = name[len(PREFIX):]
    return "/".join(p for part in name.split("/") if (p := re.sub(r"\s+", " ", part).strip()))


def above(path: str) -> List[str]:
    """The codes this one is under, from the top: `a/b/c` is under `a` and `a/b`."""
    parts = path.split("/")
    return ["/".join(parts[:n]) for n in range(1, len(parts))] if all(parts) else []


def under(key: str, parent: str) -> bool:
    return key == parent or key.startswith(f"{parent}/")


def listed(codes: Union[str, Iterable[str]]) -> List[str]:
    """The codes chosen, each once: one alone or many."""
    return [c for c in dict.fromkeys([codes] if isinstance(codes, str) else codes) if c]


def has_codes(keys: Collection[str], codes: Iterable[str], every: bool = False) -> bool:
    """Whether these keys have one of the codes or, with `every`, all of them. A code stands also for those under it."""
    return (all if every else any)(any(under(k, c) for k in keys) for c in codes)


def order(path: str) -> List[Any]:
    """To sort as people do: without accents and capitals, `2` before `10`."""
    return [[(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", part) if p] for part in strip_accents(path).lower().split("/")]


def spelled(path: str, known: Iterable[str]) -> str:
    """A path with what it has of codes there are written as in them: `TEMA/novo` is `Tema/novo`."""
    names = {p.lower(): p for tag in known for p in [path_of(tag)]}
    for start in [path, *reversed(above(path))]:
        if start.lower() in names:
            return names[start.lower()] + path[len(start):]
    return path


def head(tags: Iterable[str]) -> str:
    """Whether this library writes `cod: theme` or `cod:theme`."""
    tags = list(tags)
    spaced = sum(t[len(PREFIX):len(PREFIX) + 1] == " " for t in tags)
    return PREFIX + (" " if not tags or spaced > len(tags) / 2 else "")


# --------------------------------------------------------------------------- the codebook


def _color(value: Any) -> str:
    return value.lower() if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value) else ""


def _meta(value: Any) -> Optional[Meta]:
    if not isinstance(value, dict):
        return None
    at = value.get("updatedAt")
    removed = bool(value.get("removed"))
    memo = value.get("memo")
    return {
        "color": "" if removed else _color(value.get("color")), "memo": memo if isinstance(memo, str) and not removed else "",
        "updatedAt": int(at) if isinstance(at, (int, float)) else 0, "removed": removed, "revived": 0,
    }


def _written(meta: Meta) -> Dict[str, Any]:
    return {
        **({"color": meta["color"]} if meta["color"] else {}), **({"memo": meta["memo"]} if meta["memo"] else {}),
        "updatedAt": meta["updatedAt"], **({"removed": True} if meta["removed"] else {}),
    }


def alike(a: Optional[Meta], b: Optional[Meta]) -> bool:
    """The same colour and memo, whenever they were written."""
    def said(m: Optional[Meta]) -> Tuple[Any, ...]:
        return (m["color"], m["memo"], bool(m["removed"])) if m else ()

    return said(a) == said(b)


class Book:
    """The codes, used or not, and what is known of each."""

    def __init__(self, codes: Iterable[str] = (), meta: Optional[Mapping[str, Meta]] = None):
        self.codes: Set[str] = set(codes)  # tags
        self.meta: Dict[str, Meta] = dict(meta or {})  # by key

    def all(self, used: Iterable[str] = ()) -> List[str]:
        """Every code, with those that exist only as the parent of another: `cod: a` when there is only `cod: a/b`."""
        found: Dict[str, str] = {}
        for tag in sorted(self.codes | set(used)):
            found.setdefault(key_of(tag), tag)
        start = head(found.values())
        for tag in list(found.values()):
            for path in above(path_of(tag)):
                found.setdefault(path.lower(), start + path)
        return [found[k] for k in sorted(found, key=order)]

    def tag_for(self, name: str, used: Iterable[str] = ()) -> str:
        """The tag of a code by its name: the one there is, or a new one written as the others."""
        path = clean(name)
        if not path:
            raise ValueError("Escreva o nome do código.")
        known = self.all(used)
        return next((t for t in known if key_of(t) == path.lower()), head(known) + spelled(path, known))

    def live(self, key: str) -> Optional[Meta]:
        meta = self.meta.get(key)
        return meta if meta and not meta["removed"] else None

    def _put(self, key: str, color: str = "", memo: str = "", removed: bool = False) -> None:
        last = self.meta.get(key) or {"updatedAt": 0, "removed": False}
        revived = 2 if not removed and (last["removed"] or last.get("revived")) else 0
        self.meta[key] = {"color": color, "memo": memo, "updatedAt": max(int(time.time() * 1000), last["updatedAt"] + 1), "removed": removed, "revived": revived}

    def remember(self, tags: Iterable[str]) -> None:
        """These codes exist, even if they had been deleted."""
        for tag in tags:
            self.codes.add(tag)
            if self.meta.get(key_of(tag), {}).get("removed"):
                self._put(key_of(tag))

    def keep_parents(self, keys: Iterable[str], used: Iterable[str] = ()) -> None:
        """A parent with a colour, a memo or a pin stays when what is under it goes."""
        wanted, stored = set(keys), {key_of(t) for t in self.codes}
        self.remember(t for t in self.all(used) if key_of(t) in wanted - stored)

    def describe(self, key: str, color: Optional[str] = None, memo: Optional[str] = None, used: Iterable[str] = ()) -> None:
        now = self.live(key) or {"color": "", "memo": ""}
        color = now["color"] if color is None else _color(color)
        memo = now["memo"] if memo is None else re.sub(r"\r\n?", "\n", memo).strip()
        if (color, memo) != (now["color"], now["memo"]):
            self._put(key, color, memo)
            if color or memo:
                self.keep_parents([key], used)

    def rename(self, renames: Mapping[str, str], used: Iterable[str] = ()) -> None:
        """
        Changes the names of codes, all at once, as `a/b` may become `a` while `a/b/b` becomes `a/b`. One that gets
        the name of another joins it: the colour of the other counts, and both memos stay.
        """
        moves: Dict[str, str] = {}
        for old, new in renames.items():
            if key_of(old) != key_of(new):
                moves.setdefault(key_of(old), key_of(new))
        results: Dict[str, Dict[str, str]] = {}
        for old, new in moves.items():
            target = results.get(new) or (None if new in moves else self.live(new)) or {"color": "", "memo": ""}
            source = self.live(old) or {"color": "", "memo": ""}
            memos = [m for m in dict.fromkeys((target["memo"], source["memo"])) if m]
            results[new] = {"color": target["color"] or source["color"], "memo": MEMO_SEPARATOR.join(memos)}
        self.codes = {renames.get(t, t) for t in self.codes}
        left = self._keys_after(renames, used)
        for old in moves:
            if old not in results and old not in left:
                self._put(old, removed=True)
        for new, meta in results.items():
            self._put(new, meta["color"], meta["memo"])

    def delete(self, tags: Iterable[str], used: Iterable[str] = ()) -> None:
        gone = set(tags)
        self.codes -= gone
        left = self._keys_after(dict.fromkeys(gone, ""), used)
        for key in {key_of(t) for t in gone} - left:
            self._put(key, removed=True)

    def _keys_after(self, renames: Mapping[str, str], used: Iterable[str]) -> Set[str]:
        after = {renames.get(t, t) for t in used} - {""}
        return {key_of(t) for t in self.all(after)}

    # ----------------------------------------------------------------------- the note

    def section(self) -> Dict[str, Any]:
        """What the note says of the codes with this prefix."""
        return {"codes": sorted(self.codes), "meta": {k: _written(self.meta[k]) for k in sorted(self.meta)}}

    def join(self, section: Any, used: Iterable[str] = ()) -> bool:
        """
        Takes what a note has and we do not. True when the note needs to be written again.

        When the plugin finds in use a code it had as deleted, it gives it an empty record with the time of that moment,
        before it reads the note. So the colour and the memo of a code that came back here (renamed, undone) would
        be lost to a later record that nobody wrote. The first empty one over a `revived` code is taken as that.
        """
        if not isinstance(section, dict):
            return False
        again = False
        for key, value in (section.get("meta") or {}).items():
            theirs, ours = _meta(value), self.meta.get(key)
            if not key or not theirs or (ours and theirs["updatedAt"] <= ours["updatedAt"]):
                continue
            self.meta[key] = theirs
            if ours and ours.get("revived") and (ours["color"] or ours["memo"]) and not (theirs["color"] or theirs["memo"] or theirs["removed"]):
                self._put(key, ours["color"], ours["memo"])
                self.meta[key]["revived"] = 0  # a second one is somebody who erased it
                again = True
        def removed(tag: str) -> bool:
            return bool(self.meta.get(key_of(tag), {}).get("removed"))

        self.codes |= {t for t in section.get("codes") or [] if isinstance(t, str) and is_code(t) and not removed(t)}
        self.codes -= {t for t in self.codes - set(used) if removed(t)}
        self.keep_parents([k for k, m in self.meta.items() if m["color"] or m["memo"]], used)
        return again

    def reviving(self) -> List[str]:
        """The codes that came back and whose colour or memo the note does not have yet."""
        return [k for k, m in self.meta.items() if m.get("revived") == 2 and (m["color"] or m["memo"])]

    def renew(self) -> None:
        """Dates them now, after the codes on the highlights, so that they count over the empty record of the plugin."""
        for key in self.reviving():
            self._put(key, self.meta[key]["color"], self.meta[key]["memo"])
            self.meta[key]["revived"] = 1


def same_section(a: Any, b: Any) -> bool:
    def plain(section: Any) -> Tuple[List[str], Dict[str, Any]]:
        section = section if isinstance(section, dict) else {}
        return sorted(set(section.get("codes") or [])), {k: _written(m) for k, v in (section.get("meta") or {}).items() if (m := _meta(v))}

    return plain(a) == plain(b)


def read_note(note: str) -> Dict[str, Any]:
    """The data in the note, by prefix; empty when there is none. The editor of notes may take the mark off the <pre>."""
    blocks = re.findall(r"<pre\b[^>]*data-qdacodes-store[^>]*>(.*?)</pre>", note, re.S | re.I) + re.findall(r"<pre\b[^>]*>(.*?)</pre>", note, re.S | re.I)
    for block in blocks:
        try:
            data = json.loads(html.unescape(re.sub(r"<[^>]*>", "", re.sub(r"<br\s*/?>", "\n", block, flags=re.I))).strip())
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("qdaCodesCodebook"):
            return data["prefixes"] if isinstance(data.get("prefixes"), dict) else {}
    return {}


def write_note(book: Book, prefixes: Mapping[str, Any], used: Sequence[str] = ()) -> str:
    """The note as the plugin writes it. What it has of other prefixes stays."""
    codes = book.all(used)
    rows = []
    for tag in codes:
        meta = book.live(key_of(tag)) or {"color": "", "memo": ""}
        color = f" <em>({_escape(COLORS.get(meta['color'], meta['color']))})</em>" if meta["color"] else ""
        memo = "<br/>" + _escape(meta["memo"]).replace("\n", "<br/>") if meta["memo"] else ""
        rows.append(f"<li><strong>{_escape(' › '.join(_parts(tag)))}</strong>{color}{memo}</li>")
    data = json.dumps({"qdaCodesCodebook": 1, "prefixes": {**prefixes, PREFIX: book.section()}}, ensure_ascii=False, separators=(",", ":"))
    listed = "<ul>\n" + "\n".join(rows) + "\n</ul>\n" if rows else "<p><em>No codes yet.</em></p>\n"
    return (
        "<h1>QDA Codes — Codebook (do not delete)</h1>\n"
        "<p>This note is kept up to date by the QDA Codes plugin. It stores the codebook (including codes no annotation uses yet), code colors "
        "and code memos, so they sync to your other computers and group members. Edit codes in the Codes panel: changes made here are overwritten.</p>\n"
        f"<h2>Codes with the prefix “{PREFIX}” ({len(codes)})</h2>\n{listed}"
        f'<p>Data used by the plugin:</p>\n<pre data-qdacodes-store="1">{_escape(data)}</pre>'
    )


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
