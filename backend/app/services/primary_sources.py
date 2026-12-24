"""Where a primary source is kept, or what series it belongs to, read from the text of the reference.

`path_of` gives the steps from the general to the particular: Arquivos > Arquivo Nacional > Série Justiça > XM 1138.
A letter or a lawsuit whose reference names an archive goes under it too: what matters there is where the paper is.
Nothing is saved, so a better rule here needs no new reading of the books.
"""

import re
from collections import Counter, defaultdict
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from app.language import exact, say
from app.services.names import strip_accents


class Step(NamedTuple):
    level: str  # tipo | arquivo | fundo | série | caixa | título | ano
    label: str


Path = Tuple[Step, ...]

KINDS = {
    "archive": "Arquivos e coleções", "letter": "Cartas sem arquivo indicado", "court case": "Processos sem arquivo indicado", "newspaper": "Jornais e revistas",
    "periodical piece": "Jornais e revistas", "report": "Relatórios", "law": "Legislação", "parliament": "Debates e atas do parlamento",
}
UNPLACED = "Sem arquivo indicado"
# Labels that gather what the reference does not tell apart: two books under one of them do not share a source.
VAGUE = {UNPLACED, "Outros", "Outros relatórios", "Outras atas", "Outros atos", "Arquivos e fontes oficiais", "Diary", "Journal Entry", "Log Entry", "Diary Entry", "Letter", "Ministério não indicado"}

# Archives often cited by historians of the nineteenth century, by name and by the abbreviations historians use for them. The first that is found wins, so the
# particular comes before the general. Small capitals often come out of a PDF in lower case: `an, Série Justiça, xm 1138`.
_ARCHIVES: Sequence[Tuple[str, str]] = (
    (r"Arquivo Nacional da Torre|Torre do Tombo|\bANTT\b", "Arquivo Nacional da Torre do Tombo"),
    (r"Archivo Nacional de Asunci[óo]n|\bANA(?=[-, ]+(?:CRB|SH|SCJ|SNE|Colecci))", "Archivo Nacional de Asunción"),
    (r"Archivo General de la Naci[óo]n|\bAGN\b", "Archivo General de la Nación"),
    (r"\bMHM(?=\b|-)|Museo Hist[óo]rico Militar", "Museo Histórico Militar (Asunción)"),
    (r"Arquivo Hist[óo]rico (?:do )?Itamarat[iy]|\bAHI\b", "Arquivo Histórico do Itamaraty"),
    (r"Arquivo Hist[óo]rico Ultramarino|\bAHU\b", "Arquivo Histórico Ultramarino"),
    (r"Arquivo Hist[óo]rico do Ex[ée]rcito|\bAHEx\b", "Arquivo Histórico do Exército"),
    (r"Arquivo P[úu]blico do Estado do Rio de Janeiro|\bAPERJ\b|\baperj\b", "Arquivo Público do Estado do Rio de Janeiro"),
    (r"Arquivo (?:P[úu]blico )?do Estado de S[ãa]o Paulo|\bA(?:P)?ESP\b", "Arquivo Público do Estado de São Paulo"),
    (r"Arquivo P[úu]blico (?:do Estado )?da Bahia|\bAPE?B(?:a)?\b(?!-)", "Arquivo Público do Estado da Bahia"),
    (r"Arquivo P[úu]blico (?:do Estado )?do Cear[áa]|\bAPEC\b", "Arquivo Público do Estado do Ceará"),
    (r"Arquivo P[úu]blico (?:do Estado )?do Rio Grande do Sul|\bAPERS\b", "Arquivo Público do Estado do Rio Grande do Sul"),
    (r"Arquivo Hist[óo]rico do Rio Grande do Sul|\bAHRS\b|\bAHRGS\b", "Arquivo Histórico do Rio Grande do Sul"),
    (r"Arquivo P[úu]blico Mineiro|\bAPM\b", "Arquivo Público Mineiro"),
    (r"Arquivo da Santa Casa d[ae] Miseric[óo]rdia da Bahia|Santa Casa da Bahia|\bASCMS\b", "Santa Casa de Misericórdia da Bahia"),
    (r"Arquivo (?:Geral )?da C[úu]ria|\bACMS?RJ\b", "Arquivo da Cúria do Rio de Janeiro"),
    (r"Servi[çc]o de Documenta[çc][ãa]o (?:Geral )?da Marinha|Diretoria do Patrim[ôo]nio Hist[óo]rico e Documenta[çc][ãa]o da Marinha|Arquivo da Marinha|\bSDM\b|\bDPHDM\b|\bSDGM\b", "Arquivo da Marinha"),
    (r"Instituto Hist[óo]rico e Geogr[áa]fico Brasileiro|\bIHGB\b", "Instituto Histórico e Geográfico Brasileiro"),
    (r"Biblioteca Nacional de (?:Portugal|Lisboa)|\bBNL\b", "Biblioteca Nacional de Portugal"),
    (r"Biblioteca Nacional\b|\bBNRJ\b|\bBN\b", "Biblioteca Nacional"),
    (r"Arquivo Nacional\b|\bAN(?:RJ)?\b|(?:^|[,(;] ?|\bin )an(?=, ?(?:S[ée]rie|Fundo|SPE|IG|xm\b|x m\b|cx|c[óo]d|ma[çc]o|\w{2,4} ?\d))", "Arquivo Nacional"),
    (r"Official Records of the Union and Confed\S*(?: ?erate)? Navies|\bORN\b|\bOR ?\.? ?N\b|\bNOR\b", "Official Records of the Navies"),
    (r"War of the Rebellion|Official Records(?! of the (?:Union and Confed\S*|\w+) Nav)|\bOR(?=,? (?:ser|vol|[IVX\d]))", "Official Records of the Armies"),
    (r"\bLibrary of Congress\b|\bLC\b|\bLOC\b", "Library of Congress"),
    (r"\b(?:HCA|ADM|CO|SP|WO|FO|T) ?\d{1,3}/\d+|Public Record Office|\bPRO\b(?!\s[a-z])", "National Archives (Reino Unido)"),
    (r"National Archives|\bNARA?\b|\bRG[ -]?\d+|Record Group \d+|, NA(?=[.;)\s]*$)", "National Archives (EUA)"),
    (r"Massachusetts Historical Society|\bMHS\b", "Massachusetts Historical Society"),
    (r"New[- ]York Historical Society|\bNYHS\b", "New-York Historical Society"),
)
ARCHIVES = [(re.compile(pattern), name) for pattern, name in _ARCHIVES]
CAP = r"[A-ZÀ-Ý][\w.’'&\-]*"
OF = r"(?:(?:de|da|do|das|dos|del|e|of|the|and|for)\s+)"
# Any other place that says it keeps papers.
KEEPER_RE = re.compile(
    rf"\b(?:(?:Arquivo|Archivo|Biblioteca|Museu|Museo)(?:\s+{OF}*{CAP}){{1,6}}"
    rf"|(?:{CAP}\s+){{1,5}}(?:Historical Society|State Library|State Archives|University Library|Public Library|Libraries|Library|Archives|Museum)\b(?:\s+of\s+(?:the\s+)?{CAP}(?:\s{CAP})?)?)"
)
COLLECTION_RE = re.compile(rf"\b((?:{CAP}\s+){{1,5}}(?:Papers|Collection|Family Letters|Letters|Diary|Diaries|Journal|Log|Logbook|Records|MSS\.?)|Diary of (?:{CAP}\s?){{1,4}})(?=[\s,.;:()]|$)")
# Words that only say what kind of papers they are: `The Diary` names nothing, `Yost Diary` does.
KIND_WORDS = set("the a an of and his her in family naval civil war papers paper collection letters letter diary diaries journal log logbook book records mss historical society public private state".split())
# An archive by an abbreviation only its book explains: `Crowninshield Family Papers, MS 54, PEM`.
SIGLA_AT_END_RE = re.compile(r"[,;] ([A-Z]{3,6})[.)\s]*$")
NOT_ARCHIVE = {"USN", "USS", "USA", "CSN", "CSA", "CSS", "III", "VII", "VIII", "XII", "XIII", "XIV", "XVI", "XVII", "XVIII", "BRASIL", "BRAZIL"}
NOT_COLLECTION_RE = re.compile(r"^(?:Official Records|Log Entry|Congressional|Historical|Journal of|Entry)", re.I)

NUMBER = r"(?:n[.ºo°]{0,2}\s*)?([A-Z]{0,3}[.\- ]?\d[\w./\-]*)"
FUND_RES = (
    re.compile(r"\b(RG[ -]?\d+|Record Group \d+)"),
    re.compile(r"\b(HCA|ADM|CO|SP|WO|FO)(?= ?\d{1,3}/\d)"),
    re.compile(rf"\b[Ff]und?o:?\s+((?:{OF}*{CAP}\s*){{1,6}})"),
    re.compile(rf"\b((?:Cole[çc][ãa]o|Colecci[óo]n)(?:\s+{OF}*{CAP}){{1,5}})"),
    re.compile(r"\b(CRB|SH|SCJ|SNE|CGA|SPE|APVRB)(?=\b)"),
)
SERIES_RES = (
    re.compile(rf"\b(?:[Ss][ée]rie|Se[çc][ãa]o)(?:\s+de)?:?\s+((?:{OF}*{CAP}\s*){{1,5}}|[IVX]+\b|\d+\b)"),
    re.compile(r"\b(?:ser\.|series)\s*([IVX\d]+)\b", re.I),
    re.compile(r"\b(?:Entry|E)[ -](\d+)\b"),
    re.compile(r"\b(?:HCA|ADM|CO|SP|WO|FO) ?(\d{1,3})(?=/\d)"),
    re.compile(r"\b(IG[ -]?\d+)\b"),
    re.compile(r"\bCRB[ ,]+(I-\d+)"),
)
# What holds the papers, the bigger before the smaller: the first found is the step of the tree.
BOX_RES = (
    ("Lata", re.compile(rf"\blatas?\s+{NUMBER}", re.I)),
    ("Caixa", re.compile(rf"\b(?:caixas?|cx)\b\.?\s*{NUMBER}", re.I)),
    ("Box", re.compile(rf"\bbox(?:es)?\s+{NUMBER}", re.I)),
    ("Rolo", re.compile(rf"\b(?:roll|reel|rolo)\s+{NUMBER}", re.I)),
    ("XM", re.compile(r"\bx ?m[ -]?(\d+)", re.I)),
    ("", re.compile(r"\b([IVX]{1,4} ?[MJGN][ -]?\d+)\b")),
    ("Códice", re.compile(rf"\bc[óo]d(?:ices?|\.)?\s*{NUMBER}", re.I)),
    ("Vol.", re.compile(r"\b(?:SH|SNE|SCJ)[ ,]+(?:vol\.? ?)?(\d+)")),
    ("Maço", re.compile(rf"\bma[çc]os?\s+{NUMBER}", re.I)),
    ("Carpeta", re.compile(rf"\bcarpeta\s+{NUMBER}", re.I)),
    ("Pacote", re.compile(rf"\b(?:pacote|pacotilha)\s+{NUMBER}", re.I)),
    ("Pasta", re.compile(rf"\b(?:pasta|folder)\s+{NUMBER}", re.I)),
    ("Livro", re.compile(rf"\blivro\s+{NUMBER}", re.I)),
    ("", re.compile(r"\b(?:HCA|ADM|CO|SP|WO|FO) ?\d{1,3}/(\d+)")),
)
VOLUME_RE = re.compile(r"\b(?:vol\.?|volume|v\.|pt\.)\s*([IVXL\d]+)\b|\b(\d{1,3}):\s?\d", re.I)

REPEATS_RE = re.compile(r"\b(?:ibid|ibidem|idem|op\. ?cit)\b", re.I)
YEAR_RE = re.compile(r"(?<![\d.])(1[4-9]\d\d|20[0-2]\d)(?!\d)")
REPORTS = (
    (r"\bRPP\b|presidentes? d[ae]s? prov[íi]ncia|prov[íi]ncia d|president of the province", "Presidentes de província"),
    (r"\bRMN?M\b|marinha|secretary of the navy|navy department", "Marinha"),
    (r"\bRMG\b|guerra|secretary of war|war department", "Guerra"),
    (r"\bRMJ\b|justi[çc]a", "Justiça"),
    (r"\bRMI\b|(?:minist[ée]rio|ministro|neg[óo]cios) do imp[ée]rio", "Império"),
    (r"\bRMAC?\b|agricultura", "Agricultura"),
    (r"es?strangeiros", "Estrangeiros"),
    (r"relat[óo]rio d[oe] (?:\S+ )?presidente|mensagem d\S+ (?:\S+ )?(?:vice-)?presidente", "Presidentes de província"),
    (r"assembl[ée]\S+ geral", "Ministério não indicado"),
)
PARLIAMENTS = (
    (r"\bACD\b|\bAPB\b|c[âa]mara dos (?:srs?\.? |senhores )?deputados|anais do parlamento|annaes do parlamento", "Anais da Câmara dos Deputados"),
    (r"\bAS\b|\bASI\b|senado", "Anais do Senado"),
    (r"conselho de estado", "Atas do Conselho de Estado"),
    (r"annals of congress", "Annals of Congress"),
    (r"cong(?:ressional|\.)? globe", "Congressional Globe"),
    (r"congressional record", "Congressional Record"),
    (r"parliamentary|hansard", "Parliamentary Papers"),
    (r"\b(?:house|h\.|senate|s\.) ?(?:ex|misc|doc|rep|journal)", "Documentos do Congresso dos EUA"),
)
LAWS = (
    (r"c[óo]digo", "Códigos"), (r"cole[cç]|colec|CLI?B", "Coleção das Leis"), (r"constitui", "Constituição"), (r"decreto", "Decretos"), (r"alvar", "Alvarás"),
    (r"\bavisos?\b", "Avisos"), (r"decis", "Decisões"), (r"instru", "Instruções"), (r"regulamento|regimento", "Regulamentos"), (r"carta r", "Cartas régias"), (r"\bleis?\b", "Leis"), (r"\bact\b|stat", "Leis dos EUA"),
)


# Where the program gathers what the references say, in names of its own. Elsewhere only these are.
GATHERED = {KINDS["report"], KINDS["law"], KINDS["parliament"]}
OWN = {UNPLACED, "Outros", "Sem título", "Arquivos e fontes oficiais", "Processos judiciais", "Série I", "Série II", "Série III", "Série IV"}


def shown(kind: str, label: str) -> str:
    """A label of the tree in the language of the user. `kind` is the first of its path. Archives, funds, series and newspapers keep their names."""
    if kind == KINDS["law"]:
        label = re.sub(r"^(n\. \S+) de (?=\d)", lambda m: f"{m[1]}{say(' de ')}", label)
    return exact(label) if kind in GATHERED or label in OWN else label


def _clean(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip(" ,.;:()[]“”\"‘’'_-")


def _fold(label: str) -> str:
    return re.sub(r"[\W_]+", " ", strip_accents(label)).lower().strip()


def _first(patterns: Iterable[Tuple[str, str]], text: str, otherwise: str) -> str:
    return next((name for pattern, name in patterns if re.search(pattern, text, re.I if name != "Anais do Senado" else 0)), otherwise)


def _archive(text: str) -> str:
    for pattern, name in ARCHIVES:
        if pattern.search(text):
            return name
    if keeper := KEEPER_RE.search(text):
        return _clean(keeper[0])
    sigla = SIGLA_AT_END_RE.search(text)
    return sigla[1] if sigla and sigla[1] not in NOT_ARCHIVE else ""


def _own_words(label: str) -> List[str]:
    return [w for w in _fold(label).split() if w not in KIND_WORDS]


def _collection(text: str) -> str:
    for m in COLLECTION_RE.finditer(text):
        name = _clean(re.sub(r"^(?:(?:See|In|The|Entry|From|Ver|Diary Entry|Log Entry|Journal Entry)\s+)+", "", m[1]))
        if not NOT_COLLECTION_RE.match(name) and _own_words(name):
            return name
    return ""


def _inside(text: str, archive: str) -> List[Step]:
    """Fund, series and box, as far as the reference tells them."""
    steps: List[Step] = []
    if archive.startswith("Official Records"):
        if series := re.search(r"\b(?:ser(?:ies|\.)?)\s*([IVX\d]+)|\bOR\S*,\s([IV]{1,3})\b", text, re.I):
            number = (series[1] or series[2]).upper()
            steps.append(Step("série", f"Série {({'1': 'I', '2': 'II', '3': 'III', '4': 'IV'}).get(number, number)}"))
        if volume := VOLUME_RE.search(text):
            steps.append(Step("caixa", f"Vol. {(volume[1] or volume[2]).upper()}"))
        return steps
    fund = next((m[1] for r in FUND_RES if (m := r.search(text))), "") or _collection(text)
    if fund:
        fund = re.sub(r"^(?:Record Group |RG[ -]?)", "RG ", _clean(fund))
        steps.append(Step("fundo", fund))
    if series := next((m[1] for r in SERIES_RES if (m := r.search(text))), ""):
        # `Série Justiça. XVIIM 4664`: the numbering of the papers is not part of the name.
        label = _clean(re.split(r"\.\s|\s(?=[IVXL]{1,6} ?[MJGN]\b)|\s(?=C[óo]dices?\b|Ma[çc]os?\b|Caixas?\b)", series)[0])
        if label and _fold(label) != _fold(fund):
            steps.append(Step("série", label if fund in ("HCA", "ADM", "CO", "SP", "WO", "FO") or re.match(r"I[G-]", label) else f"Série {label}"))
    for name, pattern in BOX_RES:
        if box := pattern.search(text):
            number = _clean(box[1]).upper()
            steps.append(Step("caixa", f"{name} {number}".strip()))
            break
    return steps


def _by_year(text: str, year: int) -> List[Step]:
    found = str(year) if year else (m[1] if (m := YEAR_RE.search(text)) else "")
    return [Step("ano", found)] if found else []


@lru_cache(maxsize=50000)
def path_of(kind: str, name: str, text: str, year: int = 0) -> Path:
    """The steps of a source. `name` is the archive, newspaper or body it was read as coming from; `text`, its reference."""
    whole = f"{text} | {name}"
    top = Step("tipo", KINDS.get(kind, "Arquivos e coleções"))
    if kind in ("archive", "letter", "court case"):
        archive = _archive(text) or _archive(name)
        if archive:
            return (Step("tipo", KINDS["archive"]), Step("arquivo", archive), *_inside(text, archive))
        if collection := _collection(text) or (_collection(f"{name} ") if kind == "archive" else ""):
            return (Step("tipo", KINDS["archive"]), Step("arquivo", UNPLACED), Step("fundo", collection), *(s for s in _inside(text, "") if s.level == "caixa"))
        inside = _inside(text, "")
        if inside:
            return (Step("tipo", KINDS["archive"]), Step("arquivo", UNPLACED), *inside)
        if kind == "archive":
            return (top, Step("arquivo", UNPLACED), Step("título", _clean(name)[:80] or "Outros"))
        if kind == "court case":
            name = re.sub(r"^(?:ibid\w*|idem)\W+(?:[^|]*\| )?", "", text, flags=re.I)
        return (top, Step("título", _clean(name)[:80] or "Outros"))
    if kind in ("newspaper", "periodical piece"):
        return (top, Step("título", _clean(name)[:80] or "Outros"), *_by_year(text, year))
    if kind in ("report", "parliament"):
        names, others = (REPORTS, "Outros relatórios") if kind == "report" else (PARLIAMENTS, "Outras atas")
        body = _first(names, whole, others)
        return (top, Step("título", body), *([Step("título", _clean(name)[:80] or "Sem título")] if body == others else _by_year(text, year)))
    sort = _first(LAWS, text[:60], "Outros atos")
    number = re.search(r"\bn\S{0,3}\s*(\d[\d.]*)", text)
    label = " de ".join(filter(None, [f"n. {number[1].strip('.')}" if number else "", str(year or "")]))
    return (top, Step("título", sort), *([Step("ano", label)] if label else []))


def _same(label: str) -> str:
    """What makes two labels one: `O Globo` and `Globo`, `Relatório.` and `Relatório`."""
    return re.sub(r"^(?:o|a|os|as|the|el|la|le) (?=\w)", "", _fold(label))


def paths(rows: Sequence[Mapping[str, Any]]) -> Dict[int, Path]:
    """
    The path of each citation of a primary source, by its id. A collection cited in full once (`Henneberry Papers, Chicago
    Historical Society`) lends its archive to the times the same book cites it alone (`Henneberry Papers`).
    """
    found: Dict[int, Path] = {}
    keeper: Dict[Tuple[int, str], Counter] = defaultdict(Counter)

    def owner(label: str) -> str:
        return (_own_words(label) or [""])[-1]

    for r in rows:
        path = path_of(r["cited_kind"], r["cited_author_name"], reference_of(r), r["cited_year"] or 0)
        found[r["id"]] = path
        if len(path) > 2 and path[2].level == "fundo" and path[1].label != UNPLACED:
            keeper[(r["citing_work_id"], owner(path[2].label))][path[1].label, path[2].label] += 1
    for r in rows:
        path = found[r["id"]]
        if len(path) > 2 and path[1].label == UNPLACED and path[2].level == "fundo" and (known := keeper.get((r["citing_work_id"], owner(path[2].label)))):
            (archive, fund), _ = known.most_common(1)[0]
            if len({a for a, _ in known}) > 1:  # the papers of that family are in more than one place
                continue
            found[r["id"]] = (path[0], Step("arquivo", archive), Step("fundo", fund), *path[3:])
    return found


def reference_of(row: Mapping[str, Any]) -> str:
    """The text of the reference: as it was read or, once the user wrote it, as they did. `Ibid., maço 3` needs what it repeats."""
    if row["review"] in ("corrected", "created") or not row["raw"]:
        return row["cited_title"]
    return f"{row['raw']} | {row['cited_title']}" if REPEATS_RE.search(row["raw"]) else row["raw"]


def tree(rows: Sequence[Mapping[str, Any]], placed: Optional[Mapping[int, Path]] = None) -> List[Dict[str, Any]]:
    """
    The sources as nested nodes: label, level, how many citations, which works use each, and the ids of the citations that
    stop there. `vague` are those that gather different sources. The most used come first, but years and boxes keep their order. `placed` are their `paths`, when these are only
    some of the citations of the books.
    """
    root: Dict[str, Any] = {"children": {}}
    placed = paths(rows) if placed is None else placed
    for r in rows:
        node = root
        for step in placed[r["id"]]:
            node = node["children"].setdefault(_same(step.label) or step.label, {"labels": Counter(), "level": step.level, "count": 0, "works": Counter(), "ids": [], "children": {}})
            node["labels"][step.label] += 1
            node["count"] += 1
            node["works"][r["citing_work_id"]] += 1
        node["ids"].append(r["id"])

    def natural(text: str) -> List[Any]:
        return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in re.split(r"(\d+)", text) if p]

    def finished(node: Dict[str, Any], path: str) -> List[Dict[str, Any]]:
        out = []
        for key, child in node["children"].items():
            here = f"{path}/{key}" if path else key
            out.append({
                "key": here, "label": (label := child["labels"].most_common(1)[0][0]), "vague": label in VAGUE, "level": child["level"], "count": child["count"],
                "works": child["works"].most_common(), "ids": child["ids"], "children": finished(child, here),
            })
        return sorted(out, key=lambda n: (n["label"] == UNPLACED, natural(n["label"].lower())) if n["level"] in ("ano", "caixa") else (n["label"] == UNPLACED, [(0, -len(n["works"]), ""), (0, -n["count"], "")]))

    def named(nodes: List[Dict[str, Any]], kind: str = "") -> List[Dict[str, Any]]:
        for n in nodes:
            named(n["children"], kind or n["label"])
            n["label"] = shown(kind, n["label"]) if kind else say(n["label"])
        return nodes

    return named(finished(root, ""))


def ids_under(node: Mapping[str, Any]) -> List[int]:
    return [*node["ids"], *(i for child in node["children"] for i in ids_under(child))]


def institution(path: Path) -> Optional[str]:
    """The archive, newspaper or body: what is worth a column in the map of a book."""
    if len(path) < 2:
        return None
    return path[2].label if path[1].label == UNPLACED and len(path) > 2 else path[1].label
