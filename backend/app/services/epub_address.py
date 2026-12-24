"""Where a passage of an EPUB is, as Zotero writes it: `epubcfi(/6/12!/4/2/4,/7:267,/7:296)`.

`epub.py` keeps the text of each file of the book without its HTML, and an address needs the HTML. What
joins the two is that the nth character that is not a space is the same in both.

Zotero does not count exactly as the standard says, and neither does this:
  - among the children of an element, elements are 2, 4, 6… and texts are 1, 3, 5…, each counted apart;
  - a comment splits a text in two;
  - `style`, `title` and links to style sheets are taken out before counting;
  - offsets are in UTF-16 units.
"""

import html
import posixpath
import re
import zipfile
from bisect import bisect_left
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Tuple, Union
from urllib.parse import unquote
from xml.etree import ElementTree
from xml.parsers import expat

from app.services.epub import SKIPPED

BLANK = re.compile(r"[\s\xad\u200b]")  # what `epub.py` may drop or change
XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}


class AddressError(ValueError):
    """The place cannot be told; the message is for the user."""


class _Element:
    __slots__ = ("name", "attrs", "children", "parent")

    def __init__(self, name: str, attrs: Dict[str, str], parent: Optional["_Element"]):
        self.name, self.attrs, self.parent = name, attrs, parent
        self.children: List[Union["_Element", "_Text", None]] = []  # None: a comment


class _Text:
    __slots__ = ("data", "parent")

    def __init__(self, data: str, parent: _Element):
        self.data, self.parent = data, parent


def _utf16(text: str) -> int:
    return len(text) + sum(c > "\uffff" for c in text)


def _from_utf16(text: str, units: int) -> int:
    seen = 0
    for i, c in enumerate(text):
        if seen >= units:
            return i
        seen += 1 + (c > "\uffff")
    return len(text)


def _parse(raw: bytes) -> _Element:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    text = re.sub(r"&(\w+);", lambda m: m[0] if m[1] in XML_ENTITIES else html.unescape(m[0]), text)
    text = re.sub(r"&(?!#?\w+;)", "&amp;", text)
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text)
    text = re.sub(r"<!DOCTYPE[^>\[]*(\[.*?\])?\s*>", "", text, flags=re.S)
    root = here = _Element("", {}, None)

    def start(name: str, attrs: Dict[str, str]) -> None:
        nonlocal here
        element = _Element(name.rpartition(":")[2].lower(), attrs, here)
        here.children.append(element)
        here = element

    def end(_: str) -> None:
        nonlocal here
        here = here.parent or root

    def characters(data: str) -> None:
        last = here.children[-1] if here.children else None
        if isinstance(last, _Text):
            last.data += data
        else:
            here.children.append(_Text(data, here))

    parser = expat.ParserCreate("utf-8")
    parser.buffer_text = True
    parser.StartElementHandler, parser.EndElementHandler, parser.CharacterDataHandler = start, end, characters
    parser.CommentHandler = lambda _: here.children.append(None)
    parser.ProcessingInstructionHandler = lambda *_: here.children.append(None)
    parser.Parse(text.strip().encode(), True)
    _drop_unseen(root)
    return root


def _drop_unseen(element: _Element) -> None:
    def goes(child: Any) -> bool:
        return isinstance(child, _Element) and (
            child.name in ("style", "title") or child.name == "link" and "stylesheet" in child.attrs.get("rel", "").lower()
        )

    element.children = [c for c in element.children if not goes(c)]
    for child in element.children:
        if isinstance(child, _Element):
            _drop_unseen(child)


def _texts(element: _Element, skipping: bool = False) -> Iterator[Tuple[_Text, bool]]:
    """Every text in order, with whether `epub.py` reads it."""
    for child in element.children:
        if isinstance(child, _Text):
            yield child, not skipping
        elif isinstance(child, _Element):
            yield from _texts(child, skipping or child.name in SKIPPED)


def _path(node: Union[_Element, _Text]) -> List[int]:
    steps: List[int] = []
    while node.parent and node.parent.parent:  # up to the <html>, which has no step of its own
        kind = _Text if isinstance(node, _Text) else _Element
        place = next(i for i, c in enumerate(c for c in node.parent.children if isinstance(c, kind)) if c is node)
        steps.insert(0, 2 * place + (1 if kind is _Text else 2))
        node = node.parent
    return steps


class Address(NamedTuple):
    cfi: str
    sort_index: str  # the order of the annotations: file from 0, and characters before in it


class Section:
    """One of the files of the book."""

    def __init__(self, raw: bytes, base: str, index: int):
        self.base, self.index = base, index
        try:
            self._root = _parse(raw)
        except expat.ExpatError as e:
            raise AddressError("Não consegui localizar este trecho no EPUB: o capítulo tem erros de formatação.") from e
        found = list(_texts(self._root))
        self._nodes = [node for node, _ in found]
        self._order = {id(node): n for n, node in enumerate(self._nodes)}
        self._read = [read for _, read in found]
        self._page: Tuple[str, List[int]] = ("", [])

    @cached_property
    def _solid(self) -> List[Tuple[_Text, int]]:
        """Text and offset of every character that is not a space."""
        return [(node, i) for node, read in zip(self._nodes, self._read) if read for i, c in enumerate(node.data) if not BLANK.match(c)]

    @cached_property
    def _places(self) -> List[Tuple[int, int]]:
        return [(self._order[id(node)], i) for node, i in self._solid]

    def matches(self, text: str) -> bool:
        """Whether this is the text of the page, of which it keeps where the characters that are not spaces are."""
        if not text or self._page[0] != text:  # a chapter may have hundreds of highlights to find
            if "".join(node.data[i] for node, i in self._solid) != BLANK.sub("", text):
                return False
            self._page = (text, [i for i, c in enumerate(text) if not BLANK.match(c)])
        return True

    def address(self, text: str, start: int, end: int) -> Address:
        """The address of `text[start:end]`, where `text` is the page `epub.py` made of this file."""
        if not self.matches(text):
            raise AddressError("O arquivo do EPUB mudou desde que foi lido. Sincronize com o Zotero e tente de novo.")
        first = len(BLANK.sub("", text[:start]))
        last = first + len(BLANK.sub("", text[start:end])) - 1
        if last < first:
            raise AddressError("O trecho está vazio.")
        (a, i), (b, j) = self._solid[first], self._solid[last]
        from_, to = _path(a), _path(b)
        shared = 0
        while shared < len(from_) - 1 and shared < len(to) - 1 and from_[shared] == to[shared]:
            shared += 1  # the last step never goes to the part in common

        def steps(path: List[int]) -> str:
            return "".join(f"/{s}" for s in path)

        before = sum(_utf16(n.data) for n in self._nodes[:self._order[id(a)]]) + _utf16(a.data[:i])
        return Address(
            f"epubcfi({self.base}!{steps(from_[:shared])},{steps(from_[shared:])}:{_utf16(a.data[:i])},{steps(to[shared:])}:{_utf16(b.data[:j + 1])})",
            f"{self.index:05}|{before:08}",
        )

    def _at(self, steps: str) -> Optional[Tuple[int, int]]:
        """The place a path leads to, as the number of the text and an offset in it."""
        path, _, offset = steps.partition(":")
        here: Any = next((c for c in self._root.children if isinstance(c, _Element)), None)
        for step in map(int, re.findall(r"/(\d+)", path)):
            if not isinstance(here, _Element):
                return None
            same = [c for c in here.children if isinstance(c, _Text if step % 2 else _Element)]
            place = step // 2 if step % 2 else step // 2 - 1
            if not 0 <= place < len(same):
                return None
            here = same[place]
        return (self._order[id(here)], _from_utf16(here.data, int(offset or 0))) if isinstance(here, _Text) else None

    def find(self, text: str, cfi: str) -> Optional[Tuple[int, int]]:
        """Where an address is in the page `epub.py` made of this file: the opposite of `address`."""
        m = re.fullmatch(r"epubcfi\([^!]*!([^,]*),([^,]*),([^,]*)\)", re.sub(r"\[[^\]]*\]", "", cfi))
        start, end = (self._at(m[1] + m[2]), self._at(m[1] + m[3])) if m else (None, None)
        if not start or not end or not self.matches(text):
            return None
        first, last = bisect_left(self._places, start), bisect_left(self._places, end) - 1
        if last < first:
            return None
        solid = self._page[1]
        return solid[first], solid[last] + 1


@lru_cache(maxsize=64)
def _section(file: Path, _changed: int, num: int) -> Section:
    try:
        with zipfile.ZipFile(file) as z:
            def xml(name: str) -> ElementTree.Element:
                return ElementTree.fromstring(re.sub(rb"&(?!#?\w+;)", b"&amp;", z.read(name)))

            opf_name = next(e.attrib["full-path"] for e in xml("META-INF/container.xml").iter() if e.tag.endswith("rootfile"))
            opf = xml(opf_name)
            manifest = {e.attrib["id"]: e.attrib["href"] for e in opf.iter() if e.tag.endswith("}item")}
            at, spine = next((i, e) for i, e in enumerate(opf) if e.tag.endswith("}spine"))
            files = [e.attrib["idref"] for e in spine if e.tag.endswith("}itemref") and e.attrib.get("idref") in manifest]
            name = posixpath.normpath(posixpath.join(posixpath.dirname(opf_name), unquote(manifest[files[num - 1]])))
            return Section(z.read(name), f"/{2 * at + 2}/{2 * num}", num - 1)
    except (zipfile.BadZipFile, KeyError, IndexError, StopIteration, ElementTree.ParseError, OSError) as e:
        raise AddressError("Não consegui abrir este EPUB para localizar o trecho.") from e


def section(file: Path, num: int) -> Section:
    """The file of the book that is page `num`."""
    try:
        return _section(file, file.stat().st_mtime_ns, num)
    except OSError as e:
        raise AddressError("O EPUB não está no caminho indicado.") from e
