"""Reads and writes .docx files with nothing but the standard library.

`read` gives the paragraphs of a manuscript: what each one says, what it is (heading, long quotation, entry of the table
of contents), and where the notes are called. `write` makes a document with the few styles the dissertation needs.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple
from xml.etree import ElementTree
from xml.sax.saxutils import escape

Run = Tuple[str, str]  # text, style: any of the letters b (bold) and i (italic)
MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
OFFICE = "http://schemas.openxmlformats.org"

# As ABNT asks: size 12 with a line and a half between lines; long quotations 4 cm in, size 10, single-spaced.
_STYLES = f"""{XML}
<w:styles xmlns:w="{W}">
<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:eastAsia="Times New Roman" w:cs="Times New Roman"/><w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="pt-BR"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="360" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/><w:pPr><w:ind w:firstLine="709"/><w:jc w:val="both"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="360"/><w:ind w:firstLine="0"/><w:jc w:val="center"/></w:pPr><w:rPr><w:b/><w:caps/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:keepNext/><w:spacing w:before="360" w:after="180"/><w:ind w:firstLine="0"/><w:jc w:val="left"/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Citao"><w:name w:val="Citação longa"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:before="120" w:after="240" w:line="240" w:lineRule="auto"/><w:ind w:left="2268" w:firstLine="0"/></w:pPr><w:rPr><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Comentrio"><w:name w:val="Comentário"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="240"/></w:pPr></w:style>
<w:style w:type="paragraph" w:styleId="Referncia"><w:name w:val="Referência"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="240" w:line="240" w:lineRule="auto"/><w:ind w:firstLine="0"/><w:jc w:val="left"/></w:pPr></w:style>
</w:styles>"""
STYLES = {"text": "Normal", "title": "Title", "heading": "Heading1", "quote": "Citao", "comment": "Comentrio", "reference": "Referncia"}
_FORBIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")  # what OCR sometimes leaves and XML refuses


def _run(text: str, style: str) -> str:
    marks = "".join(f"<w:{m}/>" for m in "bi" if m in style)
    return f'<w:r>{f"<w:rPr>{marks}</w:rPr>" if marks else ""}<w:t xml:space="preserve">{escape(_FORBIDDEN.sub("", text))}</w:t></w:r>'


def write(paragraphs: Iterable[Tuple[str, Sequence[Run]]]) -> bytes:
    """A document from (kind of paragraph, its runs), the kinds being those of STYLES."""
    body: List[str] = [f'<w:p><w:pPr><w:pStyle w:val="{STYLES[kind]}"/></w:pPr>{"".join(_run(t, s) for t, s in runs)}</w:p>' for kind, runs in paragraphs]
    page = '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1701" w:right="1134" w:bottom="1134" w:left="1701" w:header="709" w:footer="709" w:gutter="0"/></w:sectPr>'
    parts = {
        "[Content_Types].xml": f'{XML}<Types xmlns="{OFFICE}/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="{MIME}.main+xml"/>'
        '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>',
        "_rels/.rels": f'{XML}<Relationships xmlns="{OFFICE}/package/2006/relationships"><Relationship Id="rId1" Type="{OFFICE}/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels": f'{XML}<Relationships xmlns="{OFFICE}/package/2006/relationships"><Relationship Id="rId1" Type="{OFFICE}/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>',
        "word/styles.xml": _STYLES,
        "word/document.xml": f'{XML}<w:document xmlns:w="{W}"><w:body>{"".join(body)}{page}</w:body></w:document>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in parts.items():
            z.writestr(name, content)
    return out.getvalue()


# --------------------------------------------------------------------------- reading

MAX_PART = 60 * 1024 * 1024
Q = f"{{{W}}}"
SKIPPED = {"del", "moveFrom", "Fallback", "txbxContent", "pPr", "rPr", "instrText", "delText"}  # what was deleted, copies, text boxes, codes of fields
LONG_QUOTE_INDENT = 1700  # in twentieths of a point: 3 cm, as few get the 4 of ABNT exactly right


@dataclass
class Paragraph:
    text: str
    kind: str = ""  # heading | quote | contents
    section: str = ""  # the heading it is under
    note: int = 0  # the number of the note it belongs to; 0 in the text
    calls: List[Tuple[int, int]] = field(default_factory=list)  # (offset, number) of the notes called in it
    in_table: bool = False
    level: int = 0  # of a heading, from 0


@dataclass
class _Style:
    name: str
    base: str
    indent: Optional[int]
    level: Optional[int]


def _value(element: Optional[ElementTree.Element], name: str = "val") -> str:
    return element.get(Q + name, "") if element is not None else ""


def _indent(properties: Optional[ElementTree.Element]) -> Optional[int]:
    ind = properties.find(f"{Q}ind") if properties is not None else None
    if ind is None:
        return None
    left = _value(ind, "left") or _value(ind, "start")
    return int(float(left)) if re.fullmatch(r"-?\d+(?:\.\d+)?", left) else None


class _Styles:
    def __init__(self, root: Optional[ElementTree.Element]):
        self.by_id: Dict[str, _Style] = {}
        for s in root.iter(f"{Q}style") if root is not None else ():
            properties = s.find(f"{Q}pPr")
            level = _value(properties.find(f"{Q}outlineLvl")) if properties is not None else ""
            self.by_id[s.get(f"{Q}styleId", "")] = _Style(_value(s.find(f"{Q}name")).lower(), _value(s.find(f"{Q}basedOn")), _indent(properties), int(level) if level.isdigit() else None)

    def chain(self, style_id: str) -> Iterator[_Style]:
        for _ in range(12):
            if style_id not in self.by_id:
                return
            yield self.by_id[style_id]
            style_id = self.by_id[style_id].base

    def kind(self, p: ElementTree.Element) -> str:
        properties = p.find(f"{Q}pPr")
        chain = list(self.chain(_value(properties.find(f"{Q}pStyle")))) if properties is not None else []
        names = [s.name for s in chain]
        if any(re.match(r"(?:toc|sum[áa]rio|table of figures|[íi]ndice)\b", n) for n in names):
            return "contents"
        own = _value(properties.find(f"{Q}outlineLvl")) if properties is not None else ""
        if own.isdigit() and int(own) < 9 or any(s.level is not None and s.level < 9 for s in chain) or any(re.match(r"(?:heading|t[íi]tulo|title)\b", n) for n in names):
            return "heading"
        if any(re.search(r"cita[çc]|quote", n) for n in names):
            return "quote"
        listed = properties is not None and properties.find(f"{Q}numPr") is not None or any(re.search(r"list|caption|legenda", n) for n in names)
        indent = next((i for i in (_indent(properties), *(s.indent for s in chain)) if i is not None), 0)
        return "quote" if indent >= LONG_QUOTE_INDENT and not listed else ""


    def level(self, p: ElementTree.Element) -> int:
        """Of a heading: what the paragraph says, or its style, or the name of the style."""
        properties = p.find(f"{Q}pPr")
        own = _value(properties.find(f"{Q}outlineLvl")) if properties is not None else ""
        if own.isdigit():
            return int(own)
        chain = list(self.chain(_value(properties.find(f"{Q}pStyle")))) if properties is not None else []
        said = next((s.level for s in chain if s.level is not None), None)
        return said if said is not None else next((int(m[1]) - 1 for s in chain if (m := re.search(r"([1-9])$", s.name))), 0)


def _paragraphs(element: ElementTree.Element, in_table: bool = False) -> Iterator[Tuple[ElementTree.Element, bool]]:
    for child in element:
        name = child.tag.rpartition("}")[2]
        if name == "p":
            yield child, in_table
        elif name not in SKIPPED:
            yield from _paragraphs(child, in_table or name == "tbl")


def _text(p: ElementTree.Element, numbers: Dict[Tuple[str, str], int]) -> Tuple[str, List[Tuple[int, int]]]:
    parts: List[str] = []
    calls: List[Tuple[int, int]] = []

    def walk(element: ElementTree.Element) -> None:
        for child in element:
            name = child.tag.rpartition("}")[2]
            if name in SKIPPED:
                continue
            if name == "t":
                parts.append(child.text or "")
            elif name in ("tab", "br", "cr"):
                parts.append(" ")
            elif name == "noBreakHyphen":
                parts.append("-")
            elif name in ("footnoteReference", "endnoteReference"):
                if number := numbers.get((name[:-9], child.get(f"{Q}id", ""))):
                    calls.append((sum(map(len, parts)), number))
            else:
                walk(child)

    walk(p)
    return "".join(parts).replace("\xa0", " ").replace("\xad", ""), calls


def read(content: bytes) -> List[Paragraph]:
    """The paragraphs of the text and then those of the notes, without the empty ones."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            names = set(z.namelist())

            def part(name: str) -> Optional[ElementTree.Element]:
                if name not in names:
                    return None
                if z.getinfo(name).file_size > MAX_PART:
                    raise ValueError("Este documento é grande demais.")
                return ElementTree.fromstring(z.read(name))

            document, styles = part("word/document.xml"), _Styles(part("word/styles.xml"))
            notes = {kind: part(f"word/{kind}s.xml") for kind in ("footnote", "endnote")}
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError, RuntimeError) as e:
        raise ValueError("Não consegui ler este arquivo. Ele precisa ser um documento do Word (.docx), sem senha.") from e
    if document is None:
        raise ValueError("Este arquivo não é um documento do Word (.docx).")

    numbers: Dict[Tuple[str, str], int] = {}  # numbered as Word shows them: in the order they are called
    for call in document.iter():
        name = call.tag.rpartition("}")[2]
        if name in ("footnoteReference", "endnoteReference"):
            kind = name[:-9]
            numbers.setdefault((kind, call.get(f"{Q}id", "")), 1 + sum(k == kind for k, _ in numbers))
    found: List[Paragraph] = []
    section = ""
    sections: Dict[int, str] = {}
    for p, in_table in _paragraphs(document):
        text, calls = _text(p, numbers)
        if not text.strip():
            continue
        kind = styles.kind(p)
        if kind == "heading":
            section = re.sub(r"\s+", " ", text).strip()
        sections.update({number: section for _, number in calls})
        found.append(Paragraph(text, kind, section, 0, calls, in_table, styles.level(p) if kind == "heading" else 0))
    for kind, root in notes.items():
        for note in root if root is not None else ():
            number = numbers.get((kind, note.get(f"{Q}id", "")))
            for p, _ in _paragraphs(note) if number else ():
                text = _text(p, {})[0]
                if text.strip():
                    found.append(Paragraph(text.strip(), "", sections.get(number, ""), number))
    return found
