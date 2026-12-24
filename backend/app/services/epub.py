"""Reads an EPUB straight from the HTML inside it: its text, its outline, and its notes, which are links.

Each file of the book becomes a `Page`. What a page of a PDF tells by position, one of these tells by
format, in the JSON of `Page.layout`:
  title   the chapter, as the outline names it
  marks   [start, end, kind], where kind is h (heading), i, b, sup, quote or note (the number that calls a note)
  breaks  [offset, number] where a page of the printed edition begins: see `_page_breaks`
"""

import json
import posixpath
import re
import zipfile
from collections import Counter
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote
from xml.etree import ElementTree

from app.services.pages import Page, Position

BLOCKS = {
    "p", "div", "li", "ul", "ol", "dl", "dt", "dd", "blockquote", "section", "article", "aside", "header", "footer", "figure", "figcaption",
    "table", "tr", "caption", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "pre", "body", "nav", "center",
}
MARKS = {**{f"h{n}": "h" for n in range(1, 7)}, "i": "i", "em": "i", "cite": "i", "b": "b", "strong": "b", "sup": "sup", "blockquote": "quote"}
VOID = {"br", "hr", "img", "meta", "link", "input", "col", "area", "base", "wbr", "source", "image"}
SKIPPED = {"head", "script", "style", "svg", "math"}
NUMBER_RE = re.compile(r"[\[(]?(\d{1,4}|\*{1,4})[\])]?\.?")
MAX_FILE = 60 * 1024 * 1024


@dataclass
class Link:
    start: Position
    end: Position
    target: Tuple[str, str]  # file, id
    is_noteref: bool
    text: str = ""


@dataclass
class LinkedNote:
    number: str
    marker: Tuple[Position, Position]
    start: Position  # of its text, without the number
    end: Position


class _Reader(HTMLParser):
    """The text of one file, a paragraph per line, with what is known about each stretch of it."""

    def __init__(self, num: int, name: str):
        super().__init__(convert_charrefs=True)
        self.num, self.name = num, name
        self.text = ""
        self.marks: List[List[Any]] = []
        self.breaks: List[List[Any]] = []  # those the book marks as such
        self.page_ids: List[Dict[str, Any]] = []  # and what only has an id such as `page_83`
        self.anchors: Dict[str, int] = {}
        self.links: List[Link] = []
        self._open: List[Tuple[str, Optional[str], int, Optional[Link], Optional[Dict[str, Any]]]] = []
        self._waiting: List[str] = []  # ids seen where no text has come yet
        self._skip = 0

    def _new_line(self) -> None:
        self.text = self.text.rstrip(" ")
        if self.text and not self.text.endswith("\n"):
            self.text += "\n"

    def handle_startendtag(self, tag: str, attrs: Any) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in VOID:
            self.handle_endtag(tag)

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag in SKIPPED:
            self._skip += tag not in VOID
        if self._skip:
            return
        if tag in BLOCKS:
            self._new_line()
        if tag in ("br", "td", "th") and self.text and not self.text[-1].isspace():
            self.text += " "
        self._not_empty()
        numbered = None
        if "page" in a.get("id", "").lower() and a["id"] not in ("pagetop", "pagebottom"):
            numbered = {"offset": len(self.text), "label": re.sub(r"^.*_", "", re.sub(r"page[-_]?", "", a["id"], count=1, flags=re.I)), "empty": True}
            self.page_ids.append(numbered)
        kind = f"{a.get('epub:type', '')} {a.get('role', '')}"
        for name in {a.get("id"), a.get("name") if tag == "a" else None} - {None, ""}:
            self._waiting.append(name)
        if "pagebreak" in kind:
            label = a.get("title") or a.get("aria-label") or (re.findall(r"\d+$", a.get("id", "")) or [""])[0]
            label = re.sub(r"^(?:page|página|pág\.|p\.)\s*", "", label.strip(" ."), flags=re.I)
            if label:
                self.breaks.append([len(self.text), label])
        if tag in VOID:
            return
        link = None
        if tag == "a" and "#" in a.get("href", ""):
            file, _, anchor = a["href"].partition("#")
            target = posixpath.normpath(posixpath.join(posixpath.dirname(self.name), unquote(file))) if file else self.name
            link = Link((self.num, -1), (self.num, -1), (target, unquote(anchor)), "noteref" in kind)
        self._open.append((tag, MARKS.get(tag), len(self.text), link, numbered))

    def _not_empty(self) -> None:
        if self._open and self._open[-1][4]:
            self._open[-1][4]["empty"] = False

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip or not any(o[0] == tag for o in self._open):
            return
        while self._open:  # what was left open inside it closes too
            name, kind, start, link, _ = self._open.pop()
            end = len(self.text)
            while start < end and self.text[start].isspace():
                start += 1
            while end > start and self.text[end - 1].isspace():
                end -= 1
            if end > start:
                if kind:
                    self.marks.append([start, end, kind])
                if link:
                    link.start, link.end, link.text = (self.num, start), (self.num, end), self.text[start:end]
                    self.links.append(link)
            if name == tag:
                break
        if tag in BLOCKS:
            self._new_line()

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        self._not_empty()
        data = re.sub(r"\s+", " ", data.replace("\xad", "").replace("\u200b", ""))
        if not self.text or self.text[-1].isspace():
            data = data.lstrip(" ")
        if not data:
            return
        for name in self._waiting:
            self.anchors.setdefault(name, len(self.text))
        self._waiting.clear()
        self.text += data

    def close(self) -> None:
        super().close()
        for name in self._waiting:
            self.anchors.setdefault(name, len(self.text))
        self.text = self.text.rstrip()

    def line_at(self, offset: int) -> Tuple[int, int]:
        """The paragraph around an offset."""
        start = self.text.rfind("\n", 0, offset) + 1
        end = self.text.find("\n", offset)
        return start, end if end >= 0 else len(self.text)


def read_epub(file: Path) -> Dict[str, Any]:
    try:
        with zipfile.ZipFile(file) as z:
            return _read(z)
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError) as e:
        raise ValueError("Não consegui ler este EPUB: está danificado ou protegido.") from e


def _read(z: zipfile.ZipFile) -> Dict[str, Any]:
    def text_of(name: str) -> str:
        if z.getinfo(name).file_size > MAX_FILE:
            raise ValueError("Não consegui ler este EPUB: um dos arquivos dele é grande demais.")
        raw = z.read(name)
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return raw.decode("cp1252", "replace")

    def xml(name: str) -> ElementTree.Element:
        z.getinfo(name)
        # A lone & is a common mistake in these files, and it is not worth refusing the book for it.
        return ElementTree.fromstring(re.sub(rb"&(?!#?\w+;)", b"&amp;", z.read(name)))

    if "META-INF/encryption.xml" in z.namelist() and b"xmlenc#aes" in z.read("META-INF/encryption.xml"):
        raise ValueError("Não consegui ler este EPUB: está protegido (DRM).")
    opf_name = next(e.attrib["full-path"] for e in xml("META-INF/container.xml").iter() if e.tag.endswith("rootfile"))
    opf = xml(opf_name)
    base = posixpath.dirname(opf_name)
    manifest = {
        e.attrib["id"]: (posixpath.normpath(posixpath.join(base, unquote(e.attrib["href"]))), e.attrib.get("properties", ""), e.attrib.get("media-type", ""))
        for e in opf.iter()
        if e.tag.endswith("}item")
    }
    names = set(z.namelist())
    spine = [manifest[e.attrib["idref"]][0] for e in opf.iter() if e.tag.endswith("}itemref") and e.attrib.get("idref") in manifest]
    readers: List[_Reader] = []
    for num, name in enumerate(spine, 1):  # every one counts, as Zotero refers to them by their order
        r = _Reader(num, name)
        r.feed(text_of(name) if name in names else "")
        r.close()
        readers.append(r)
    if not any(r.text for r in readers):
        raise ValueError("Não consegui ler este EPUB: não há texto nele.")

    by_name = {r.name: r for r in readers}
    outline = _outline(manifest, names, text_of, xml, by_name)
    notes = _notes(readers, by_name)
    for n in notes:
        (page, start), (_, end) = n.marker
        readers[page - 1].marks.append([start, end, "note"])

    pages, printed, title = [], "", ""
    breaks = _page_breaks(readers)
    for r, here_breaks in zip(readers, breaks):
        here = [t for _, t, page, _ in outline if page == r.num]
        heading = next((r.text[a:b] for a, b, kind in sorted(r.marks, key=lambda m: m[0]) if kind == "h"), "")
        title = here[0] if here else heading or title
        layout = json.dumps({"title": title, "marks": sorted(r.marks, key=lambda m: (m[0], -m[1])), "breaks": here_breaks}, ensure_ascii=False)
        pages.append(Page(r.num, r.text, printed=printed, layout=layout.encode()))
        if here_breaks:
            printed = here_breaks[-1][1]
    return {"pages": pages, "outline": outline, "notes": notes}


PAGE_LABEL_RE = re.compile(r"\d{1,4}|[ivxlcdm]{1,8}", re.I)


def _page_breaks(readers: List[_Reader]) -> List[List[List[Any]]]:
    """
    Where the pages of the printed edition begin, in each file, found as Zotero does, so that both cite the same page:
    empty elements with an id such as `page_83`, any element with one, or those marked as page breaks. Each way counts
    only if half of the files have it and it reads like numbers of pages, and the one with the most pages is taken.
    Unlike Zotero, page breaks that are marked as such count even when they are in few files.
    """
    marked = [r.breaks for r in readers]
    ways = [[[[p["offset"], p["label"]] for p in r.page_ids if p["label"] and (p["empty"] or not empty)] for r in readers] for empty in (True, False)] + [marked]
    good = [way for way in ways if _like_pages(way)]
    return max(good, key=lambda way: sum(map(len, way)), default=marked)


def _like_pages(way: List[List[List[Any]]]) -> bool:
    labels = [label for file in way for _, label in file]
    if sum(1 for file in way if file) < len(way) / 2 or not labels:
        return False
    if sum(1 for label in labels if PAGE_LABEL_RE.fullmatch(label)) < 0.9 * len(labels):
        return False  # ids such as `page_header`
    return not any(n > 1 and re.fullmatch(r"\D{2,}", label) for label, n in Counter(labels).items())


def page_of_cfi(position: str) -> int:
    """The file where a Zotero annotation is, from an address such as epubcfi(/6/14!/4/2); 0 when it does not say."""
    found = re.search(r"epubcfi\(/6/(\d+)", position)
    return int(found[1]) // 2 if found else 0


def _outline(manifest: Any, names: Any, text_of: Any, xml: Any, by_name: Dict[str, _Reader]) -> List[Tuple[int, str, int, int]]:
    """(level, title, page, offset) from the navigation file of EPUB 3 or, failing that, the NCX of EPUB 2."""
    found: List[Tuple[int, str, int, int]] = []

    def add(level: int, title: str, source: str, href: str) -> None:
        file, _, anchor = unquote(href).partition("#")
        r = by_name.get(posixpath.normpath(posixpath.join(posixpath.dirname(source), file)))
        title = re.sub(r"\s+", " ", title).strip()
        if r and title:
            found.append((level, title, r.num, r.anchors.get(anchor, 0)))

    for name, properties, _ in manifest.values():
        if "nav" in properties.split() and name in names:
            nav = re.search(r"<nav\b[^>]*(?:epub:type|role)\s*=\s*[\"'](?:doc-)?toc[\"'].*?</nav>", text_of(name), re.S)
            level = 0
            for m in re.finditer(r"<(/?)ol\b|<a\b[^>]*href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", nav[0] if nav else "", re.S):
                if m[2] is None:
                    level += -1 if m[1] else 1
                else:
                    plain = _Reader(0, "")
                    plain.feed(m[3])
                    add(level, plain.text, name, m[2])
    if not found:
        for name, _, kind in manifest.values():
            if kind == "application/x-dtbncx+xml" and name in names:
                def walk(node: ElementTree.Element, level: int) -> None:
                    for e in node:
                        if e.tag.endswith("}navPoint"):
                            title = next((t.text or "" for t in e.iter() if t.tag.endswith("}text")), "")
                            href = next((c.attrib.get("src", "") for c in e if c.tag.endswith("}content")), "")
                            add(level, title, name, href)
                            walk(e, level + 1)

                for e in xml(name):
                    if e.tag.endswith("}navMap"):
                        walk(e, 1)
    return sorted(found, key=lambda o: (o[2], o[3]))


def _notes(readers: List[_Reader], by_name: Dict[str, _Reader]) -> List[LinkedNote]:
    """
    The links that call a note. Going the other way there is often a link too, from the number of the note
    back to the text, so a call is what does not begin its paragraph and leads to one that begins with its number.
    """
    found: List[Tuple[str, Link, _Reader, int]] = []
    for r in readers:
        for link in r.links:
            number = NUMBER_RE.fullmatch(link.text.strip())
            there = by_name.get(link.target[0])
            if not number or not there or link.target[1] not in there.anchors:
                continue
            if r.line_at(link.start[1])[0] == link.start[1]:
                continue
            at = there.anchors[link.target[1]]
            start, end = there.line_at(at)
            if start == end:  # the id was on an empty element just before the note
                start, end = there.line_at(min(at + 1, len(there.text)))
            begins = NUMBER_RE.match(there.text[start:end].lstrip())
            if (begins and begins[1] == number[1]) or (link.is_noteref and at - start <= 6):
                found.append((number[1], link, there, start))

    starts: Dict[int, List[int]] = {}
    for _, _, there, start in found:
        starts.setdefault(there.num, []).append(start)
    notes, seen = [], set()
    for number, link, there, start in found:
        if (there.num, start) in seen:
            continue  # the same note called twice
        seen.add((there.num, start))
        following = min((s for s in starts[there.num] if s > start), default=None)
        end = there.line_at(start)[1]
        if following is not None:  # a note may have more paragraphs, but it ends where a heading begins
            headings = [a for a, _, kind in there.marks if kind == "h" and start < a < following]
            end = max(end, min(headings + [following]) - 1)
        prefix = re.match(rf"\s*[\[(]?{re.escape(number)}[\])]?[.\-–—:\s]*", there.text[start:end])
        if start + (prefix.end() if prefix else 0) >= end:
            continue
        notes.append(LinkedNote(number, (link.start, link.end), (there.num, start + (prefix.end() if prefix else 0)), (there.num, end)))
    return notes
