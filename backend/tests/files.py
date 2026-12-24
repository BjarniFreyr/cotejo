"""Small invented files to read: a PDF book with endnotes, an EPUB whose notes are links, and a chapter in .docx."""

import io
import zipfile
from typing import Dict, List, Sequence

import pymupdf

AUTHORS = ["Ana Prado", "Bento Lima", "Carla Nunes", "David Hale", "Elisa Rocha", "Fábio Dias", "Gilda Reis", "Hugo Leal", "Iara Melo", "Joana Paz"]


def pdf_pages(pages: Sequence[Sequence[str]], outline: Sequence[Sequence] = (), rotation: int = 0) -> bytes:
    """A PDF with these lines on each page. In a line, ^3^ is a superscript 3."""
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=420, height=600)
        for n, line in enumerate(lines):
            x = 40.0
            for i, piece in enumerate(line.split("^")):
                size, rise = (6, 4) if i % 2 else (10, 0)
                page.insert_text((x, 50 + 16 * n - rise), piece, fontsize=size)
                x += pymupdf.get_text_length(piece, fontsize=size)
        page.set_rotation(rotation)
    if outline:
        doc.set_toc([list(o) for o in outline])
    return doc.tobytes()


OUTLINE = [(1, "Os maestros", 1), (1, "Notas", 5)]


def book(extra: str = "", first_page: bool = False) -> bytes:
    """Ten notes over four pages, three on each; `extra` is a sentence that a later edition of the file has before the others."""
    body: List[List[str]] = [["Os maestros do palco"], ["12 Os maestros"], ["Os maestros 13"], ["14 Os maestros"]]
    for n in range(1, 11):
        name = AUTHORS[n - 1].split()[-1]
        body[(n - 1) // 3] += [f"A frase de número {n} trata do trabalho em cena,", f"como mostrou {name}.^{n}^"]
    if extra:
        body[0].insert(1, extra)
    notes = ["Notas"] + [f"{n}. {AUTHORS[n - 1]}, Livro {n} do som (Rio: Editora, {1980 + n}), {n}0." for n in range(1, 11)]
    pages = [*body, notes]
    outline = OUTLINE
    if first_page:
        pages, outline = [["Folha de rosto"], *pages], [(level, title, page + 1) for level, title, page in OUTLINE]
    return pdf_pages(pages, outline)


def footnoted_pdf(pages: Sequence[Sequence[Sequence[str]]]) -> bytes:
    """A PDF with, on each page, lines of text and, at its foot and in smaller type, lines of notes."""
    font = pymupdf.Font("helv")
    doc = pymupdf.open()
    for body, notes in pages:
        page = doc.new_page(width=520, height=600)
        for lines, top, usual, pitch in ((body, 50, 10, 16), (notes, 600 - 40 - 11 * len(notes), 7.5, 11)):
            for n, line in enumerate(lines):
                x = 40.0
                for i, piece in enumerate(line.split("^")):
                    size, rise = (6, 4) if i % 2 else (usual, 0)
                    page.insert_text((x, top + pitch * n - rise), piece, fontsize=size)
                    x += font.text_length(piece, fontsize=size)
    return doc.tobytes()


def scanned(pdf: bytes, raised: float = 6) -> bytes:
    """The same document as a photograph of each page, on grey paper, with a text that took the small numbers for `^`."""
    doc = pymupdf.open()
    for page in pymupdf.open(stream=pdf, filetype="pdf"):
        copy = doc.new_page(width=page.rect.width, height=page.rect.height)
        picture = page.get_pixmap(dpi=200, colorspace=pymupdf.csGRAY)
        picture.tint_with(0x202020, 0xA0A0A0)
        copy.insert_image(copy.rect, pixmap=picture)
        above = [line["spans"] for block in page.get_text("dict")["blocks"] for line in block["lines"]]
        for spans in above:
            for s in spans:
                text = "^" * len(s["text"]) if s["size"] <= raised and s["origin"][1] < 400 else s["text"]
                copy.insert_text(s["origin"], text, fontsize=s["size"], render_mode=3)
    return doc.tobytes()


def epub(chapters: Dict[str, str], toc: Sequence[Sequence[str]] = ()) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="O/b.opf"/></rootfiles></container>')
        items = "".join(f'<item id="{n}" href="{n}.xhtml" media-type="application/xhtml+xml"/>' for n in chapters)
        spine = "".join(f'<itemref idref="{n}"/>' for n in chapters)
        z.writestr("O/b.opf", f'<package xmlns="http://www.idpf.org/2007/opf"><metadata/><manifest>{items}<item id="nav" href="nav.xhtml" properties="nav"/></manifest><spine>{spine}</spine></package>')
        entries = "".join(f'<li><a href="{href}">{title}</a></li>' for title, href in toc)
        z.writestr("O/nav.xhtml", f'<html xmlns:epub="x"><body><nav epub:type="toc"><ol>{entries}</ol></nav></body></html>')
        for n, body in chapters.items():
            z.writestr(f"O/{n}.xhtml", f'<html xmlns:epub="x"><head><title>x</title></head><body>{body}</body></html>')
    return out.getvalue()


def linked_book(page_breaks: bool = False, comments: bool = False) -> bytes:
    page = '<span epub:type="pagebreak" id="p{0}" title="{0}"/>'
    text = "".join(
        f"<p>{page.format(20 + n) if page_breaks else ''}Primeira frase do parágrafo {n}. A <i>segunda</i> cita {AUTHORS[n - 1]}{f' ({AUTHORS[n - 1].split()[-1]}, {1980 + n})' if comments else ''}.<sup><a id=\"r{n}\" href=\"n.xhtml#n{n}\">{n}</a></sup> Fim.</p>\n"
        for n in range(1, 7)
    )
    notes = "".join(f'<p id="n{n}"><a href="c.xhtml#r{n}">{n}</a>. {AUTHORS[n - 1]}, Livro {n} do som (Rio: Editora, {1980 + n}), 5.</p>' for n in range(1, 7))
    if comments:
        notes = "".join(f'<p id="n{n}"><a href="c.xhtml#r{n}">{n}</a>. Voltarei a isto mais adiante.</p>' for n in range(1, 7))
    return epub({"c": f"<h1>O palco</h1>{text}", "n": f"<h1>Notas</h1>{notes}"}, [("Capítulo do palco", "c.xhtml"), ("Notas", "n.xhtml")])


def unlinked_book(listed: bool = False) -> bytes:
    """Four chapters, and at the end their notes, with no number and no link; with `listed`, a bibliography of each chapter instead."""
    names = ["Zulmira Prado", "Bento Lima", "Rui Nunes", "Abel Moraes"]
    chapters, notes = {}, ""
    for c in range(1, 5):
        body, items = "", ""
        for n, name in enumerate(names):
            surname = name.split()[-1]
            body += f"<p>Um parágrafo sem nada entre aspas, que fala do teatro e do trabalho {c}{n}, e que nota nenhuma sustenta.</p>"
            body += f"<p>O palco mudava depressa. {surname} escreveu que “o som {c}{n} não espera ninguém”. Depois tudo seguiu.</p>"
            items += f"<div>{name}, <i>Livro {c}{n} do som</i> (Rio: Editora, {1950 + 10 * c + n}), {20 + n}.</div>"
        if listed:
            items = "".join(f"<div>{name.split()[-1]}, {name.split()[0]}. <i>Livro {c} do som</i>. Rio: Editora, {1950 + c}.</div>" for name in sorted(names, key=lambda x: x.split()[-1]))
        else:
            items += "<div>Carta citada em Dora Alves, <i>Papéis avulsos</i> (Rio: Editora, 1999), 7.</div>"
        chapters[f"c{c}"] = f"<h1>{c}. Capítulo do palco {c}</h1>{body}"
        notes += f"<h2>Capítulo {c}</h2>{items}"
    pictures = "<h1>Lista de ilustrações</h1>" + "".join(f"<p>Vista do teatro (Santos, {1850 + n})</p>" for n in range(6))
    more = "<h2>Para ler mais</h2><p>Souza, Ana. <i>Outro livro</i>. Rio: Editora, 1980.</p>"
    toc = [("Lista de ilustrações", "p.xhtml"), *((f"{c}. Capítulo do palco {c}", f"c{c}.xhtml") for c in range(1, 5)), ("Referências", "n.xhtml")]
    return epub({"p": pictures, **chapters, "n": f"<h1>Referências</h1>{notes}{more}"}, toc)


def chapter(paragraphs: Sequence[Sequence[str]], notes: Sequence[str] = ()) -> bytes:
    """A .docx from (style, text): `Heading1`, `Quote`, `TOC1`, or none. In a text, ^1^ calls note 1, and ~words~ were deleted."""
    paragraphs, notes = [(style, text.replace("&", "&amp;")) for style, text in paragraphs], [n.replace("&", "&amp;") for n in notes]
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'

    def runs(text: str) -> str:
        out = ""
        for i, piece in enumerate(text.split("^")):
            if i % 2:
                out += f'<w:r><w:footnoteReference w:id="{int(piece) + 1}"/></w:r>'
                continue
            for j, part in enumerate(piece.split("~")):
                out += f"<w:del><w:r><w:delText>{part}</w:delText></w:r></w:del>" if j % 2 else f'<w:r><w:t xml:space="preserve">{part}</w:t></w:r>'
        return out

    body = "".join(f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>{runs(text)}</w:p>' for style, text in paragraphs)
    foot = '<w:footnote w:type="separator" w:id="0"><w:p/></w:footnote>' + "".join(f'<w:footnote w:id="{n + 1}"><w:p>{runs(" " + text)}</w:p></w:footnote>' for n, text in enumerate(notes, 1))
    styles = "".join(
        f'<w:style w:type="paragraph" w:styleId="{i}"><w:name w:val="{name}"/>{more}</w:style>'
        for i, name, more in (("Heading1", "heading 1", ""), ("TOC1", "toc 1", ""), ("Quote", "Recuo", '<w:pPr><w:ind w:left="2268"/></w:pPr>'))
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", f"<w:document {w}><w:body>{body}</w:body></w:document>")
        z.writestr("word/footnotes.xml", f"<w:footnotes {w}>{foot}</w:footnotes>")
        z.writestr("word/styles.xml", f"<w:styles {w}>{styles}</w:styles>")
    return out.getvalue()
