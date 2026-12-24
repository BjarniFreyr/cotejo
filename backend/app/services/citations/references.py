"""Tells what a note cites: which works and sources, in whatever style it is written.

`split_references` cuts a note into one stretch per reference, and `parse_reference` interprets one of them:

  SILVA, José da. Título. Rio de Janeiro: Editora, 1990, p. 5.      ABNT, and also with the surname in lower case
  José da Silva, Título, Rio de Janeiro, Editora, 1990, p. 5.        Brazilian, French and Italian use
  José da Silva. Título. Rio de Janeiro: Editora, 1990, p. 5.        the same with full stops, or with dashes
  John Smith, Title (New York: Press, 1990), 5.                      Chicago
  Smith, Title, 5.  /  SILVA, J. Op. cit., p. 5.  /  Ibid., 5.       short forms, which only others can explain
  X apud Y                                                           two works: the one cited and where it was read

Letters, newspapers, laws, reports, parliament, court cases and archives are primary sources. Every citation
says which rule found it (`rule`), which is what the confidence and the explanation shown to the user rest on.
Finding which work a short form stands for is the work of resolve.py.
"""

import re
import unicodedata
from dataclasses import dataclass, field, replace
from typing import List, Optional, Tuple

from app.services.citations.notes import LO, UP, squeeze

YEAR = r"(?:1[4-9]\d\d|20[0-4]\d)"
YEAR_RE = re.compile(rf"(?<![\d.,/])({YEAR})(?![\d])")
MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|Jan\.?|Feb\.?|Mar\.?|Apr\.?|Aug\.?|Sept?\.?|Oct\.?|Nov\.?|Dec\.?|"
    r"janeiro|fevereiro|março|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro|jan\.?|fev\.?|mar\.?|abr\.?|mai\.?|jun\.?|jul\.?|ago\.?|set\.?|out\.?|nov\.?|dez\.?|"
    r"enero|febrero|marzo|mayo|junio|julio|septiembre|octubre|noviembre|diciembre)"
)
DATE_RE = re.compile(
    rf"\b(?:{MONTH}\s+\d{{1,2}},?\s+{YEAR}|\d{{1,2}}[ºo°]?\s+(?:de\s+)?{MONTH},?\s+(?:de\s+)?{YEAR}|\d{{1,2}}[/.\-]\d{{1,2}}[/.\-](?:{YEAR}|\d\d)\b|{MONTH}\s+(?:de\s+)?{YEAR})", re.I
)

PARTICLE = r"(?:de|da|do|dos|das|del|della|di|du|van|von|der|den|la|le|ten|ter|d['’])"
NAME = rf"(?:(?:[DOdLl]['’])?[{UP}][{LO}'’]+(?:[{UP}][{LO}]+)?(?:-[{UP}{LO}][{LO}]+)*|[{UP}]\.(?:\s?-?[{UP}]\.)*)"
SUFFIX = r"(?:,?\s+(?:Jr\.?|Sr\.?|II|III|IV)(?![\w]))?"
PERSON = rf"{NAME}(?:(?:\s+{PARTICLE})*(?:\s+|(?<=[.'’])){NAME}){{0,5}}(?:(?:\s+{PARTICLE})*\s+(?:Mc|Mac)?[{UP}][{UP}'’\-]*[{UP}]{{2}}(?![{LO}]))?{SUFFIX}"
ROLE = r"(?:\s*[,(]*\s*(?i:eds?\.?|orgs?\.?|org[s]?|comps?\.?|coords?\.?|dirs?\.?|editors?|organizadora?|organizadores|trans\.?|trad\.?)\s*\)?)"
AND = r"(?:,?\s+(?:and|e|y|et|und|&)\s+|;\s+|,\s+)"
PEOPLE_RE = re.compile(rf"(?P<people>{PERSON}(?:{AND}{PERSON}){{0,4}}(?:,?\s+(?:et\.?\s+al(?:ii|\.)?|e outros))?)(?P<role>{ROLE}(?=[\s,.:]))?")

CAPS = rf"[{UP}][{UP}'’\-]*[{UP}](?:\s+(?:(?:DE|DA|DO|DOS|DAS|E|DEL|VAN|VON|Mc|de|da|do|dos|das)\s+)?[{UP}][{UP}'’\-]*[{UP}])*"
WORD_NAME = rf"(?:[DOdLl]['’])?[{UP}][{LO}'’]+(?:[{UP}][{LO}]+)?(?:-[{UP}{LO}][{LO}]+)*"
INITIALS = rf"[{UP}]\.(?:\s?-?[{UP}]\.)*"
# After initials comes the title: `BARROSO, G. Coração da Cidade`.
GIVEN = rf"(?:{WORD_NAME}(?:\s+(?:{PARTICLE}\s+)*{WORD_NAME}(?!\w)){{0,5}}(?:\s+(?:{PARTICLE}\s+)?{INITIALS})?|{INITIALS})(?:\s*{PARTICLE}(?![\w])){{0,3}}"
ABNT_RE = re.compile(rf"(?:{CAPS}){SUFFIX}(?:(?:,|\.(?=\s+{NAME}(?:\s|\.)))\s*{GIVEN})?")
ABNT_AND = re.compile(rf"\s*(?:;|,?\s(?:e|and|y|et|&)\s|,(?=\s)|\.\s(?={CAPS},\s))\s*")
BODY_RE = re.compile(rf"(?:BRA[SZ]IL|[{UP}]{{4,}}(?:\s[{UP}]{{2,}}){{0,3}} \((?:Estado|Prov[íi]ncia|Imp[ée]rio)\)|IMP[ÉE]RIO DO BRA[SZ]IL)\.\s+(?P<body>(?:Minist[ée]rio|Secretaria|Marinha|Ex[ée]rcito|Senado|C[âa]mara|Congresso|Assembl[ée]ia|Tribunal|Diretoria|Arquivo|Estado-Maior|Presid[êe]ncia)[^.,;:(\d]{0,80})", re.I)
# With the surname in lower case it takes a full name after the comma, and a full stop after it.
INVERTED = rf"(?:{PARTICLE}\s+)?(?:[{UP}][{LO}'’]+(?:[{UP}][{LO}]+)?(?:[\s-][{UP}][{LO}'’]+){{0,2}}|[{LO}]{{3,}}(?:\s[{LO}]{{3,}})?)(?:\s+(?:Jr|Filho|Neto|Júnior)\.?)?,\s+{GIVEN.replace('{0,5}', '{0,2}')}"
AFTER_NAME_RE = re.compile(r"\s*(?:\((?:org|ed|coord|dir)|,\s*\d{4}\b(?!\s*[-–])|[.,]?\s*et\.? al|\.|(?<=\.)\s)", re.I)
INVERTED_RE = re.compile(rf"{INVERTED}(?:\s*(?:;|&|\se\s|\sand\s|,\s(?:and|e)\s)\s*{INVERTED})*")

IBID_RE = re.compile(r"^(?:ibid(?:em)?|ib(?=\.)|idem|id(?=\.)|mesm[oa] (?:autora?|obra)|ivi)\b[.,;:]*\s*", re.I)
OP_CIT_RE = re.compile(r"\b(?:op(?:us|era|\.)?\s*,?\s*c[il1]t(?:\.|ato|atum|ada)?|obr?a?\.?\s+cit(?:\.|ada)|loc(?:o|\.)?\s*cit\.?|art(?:igo|\.)?\s*,?\s*cit(?:\.|ado)|livro citado|(?<=[,.…]\s)cit\.)", re.I)
VIA_RE = re.compile(
    r"\s*[,;.(]?\s*\b(?:apud|(?:as )?(?:quoted|cited|reprinted) (?:in|by)|(?:quoted|cited) from|qtd\.? in|cit(?:ad[oa]s?|\.) (?:em|por|in|apud|de)|mencionad[oa] (?:em|na|no|por)|transcrit[oa] (?:em|por|in)|citato in|cité (?:par|dans)|citado en)\b:?\s+",
    re.I,
)
CUE_RE = re.compile(
    r"^(?:(?:and|also|but|or|e|y|ou|mas|et|see(?: also| especially| generally| further|,? e\.g\.,?|,? for (?:example|instance),?| in particular)?|for (?:example|instance),|e\.g\.,?|"
    r"cf\.?|cfr\.?|conf\.|confira(?:-se)?|confrontar|compare|contrast|in|em|en|ver(?: também| tb\.| ainda| especialmente| sobretudo| entre outros| por exemplo)?|v\.|veja(?:-se)?(?: também)?|vide|vid\.|tb\.|também|ainda|"
    r"consultar|according to|segundo|conforme|como em|respectivamente|entre outros|por exemplo|sobretudo|especialmente|principalmente|véase(?: también)?|voir(?: aussi)?|vgl\.|siehe|originally published in|"
    r"[ao]s? (?:livros?|obras?|artigos?|trabalhos?|textos?|estudos?|ensaios?) de|de|por|by)(?:\s*[:,]\s*|\s+))+",
    re.I,
)
# The end of a comment that leads to a reference: “Sobre o tema, ver”, “On this, see”.
LEAD_RE = re.compile(
    r"(?:\b(?:see(?: also| especially| generally| further)?|cf\.|cfr\.|ver(?: também| tb\.| ainda| sobretudo)?|vide|veja(?:-se)?(?: também)?|confira|consultar|véase|voir|"
    r"citad[oa]s? (?:em|por)|quoted in|cited in|apud|entre outros|por exemplo|tais como|bem como)\b[,:]?|\b(?:livros?|obras?|artigos?|trabalhos?|estudos?|ensaios?|textos?|tese|dissertação|book|article|study|work) (?:de|by|of)|:)\s+(?=\S)",
    re.I,
)

PLACES = (
    r"(?:São Paulo|S\. ?Paulo|SP|S[ãa]o Lu[ií]s|Rio de Janeiro|R\. ?de Janeiro|Rio|RJ|Bras[ií]lia|Belo Horizonte|Porto Alegre|Recife|Salvador|Bahia|Curitiba|Petr[óo]polis|Campinas|Niter[óo]i|Fortaleza|Bel[ée]m|Florian[óo]polis|"
    r"Vassouras|Bauru|Rio Grande|Vit[óo]ria|Natal|Macei[óo]|Juiz de Fora|Santa Maria|S[ãa]o Leopoldo|Passo Fundo|"
    r"Lisboa|Lisbon|Porto|Coimbra|Madri[d]?|Barcelona|Sevilla|M[ée]xico(?: D\.? ?F\.?)?|Buenos Aires|Montevid[ée]u|Montevideo|Assun[çc][ãa]o|Asunci[óo]n|Santiago|Bogot[áa]|Lima|Caracas|La Habana|Havana|"
    r"Paris|Par[ií]s|Londres|London|Oxford|Cambridge|Edinburgh|Manchester|Leicester|Harmondsworth|Aldershot|Liverpool|Dublin|Glasgow|Roma|Rome|Turim|Torino|Mil[ãa]o|Milano|Floren[çc]a|Firenze|Bolonha|Bologna|Veneza|Venezia|N[áa]poles|Napoli|Modena|"
    r"Berlim|Berlin|Leipzig|Munique|M[üu]nchen|Munich|Frankfurt|Hamburgo?|Hamburg|G[öo]ttingen|T[üu]bingen|Stuttgart|K[öo]ln|Viena|Wien|Vienna|Basil[ée]ia|Basel|Zurique|Z[üu]rich|Genebra|Gen[èe]ve|Amsterdam|Amsterd[ãa]|Leiden|Haia|The Hague|Bruxelas|Bruxelles|Copenhague|"
    r"N(?:ew|ova|ueva) York|N\. ?Y\.|NY|Boston|Chicago|Philadelphia|Filad[ée]lfia|Washington(?:,? D\. ?C\.)?|Baltimore|Princeton|New Haven|Ithaca|Berkeley|Los Angeles|Stanford|Chapel Hill|Durham|Athens|Annapolis|Baton Rouge|Urbana|Bloomington|Lexington|Norman|Lincoln|Austin|Albuquerque|Westport|Hanover|Newport|Nashville|Knoxville|Kent|Columbus|Charlottesville|Richmond|Gainesville|Tuscaloosa|Madison|Minneapolis|Ann Arbor|Toronto|"
    r"Cranbury|Mystic|New Brunswick|College Station|Kingston|Calcutta|Delhi|New Delhi)"
)
# Some places are also surnames.
IS_PLACE_RE = re.compile(rf"(?!(?:Lima|Porto|Natal|Salvador|Santiago|Lincoln|Norman|Austin|Madison|Kent|Durham|Boston|London|Paris|Vit[óo]ria|Bahia|Lexington|Columbus)\.?$){PLACES}\.?$")
CITY_RE = re.compile(rf"{PLACES}\.?$")
PLACE_RE = re.compile(rf"(?:^|[,.;:(–—-]\s*){PLACES}(?=\s*[:;,/–—-]|\s*\(|\.\s|\s\d{{4}}|\.?$)")
IMPRINT_RE = re.compile(rf"{PLACES}\s*(?:[:–—,]|\.\s)")
PUB_PAREN_RE = re.compile(rf"\((?P<pub>[^()]*?(?P<year>{YEAR})[a-z]?[^()]*)\)")
PAGE_RE = re.compile(r"(?:^|[\s,.;:(])(?:p{1,2}|pgs?|p[áa]gs?|fls?|ff?|fol[s]?|vols?|v|t|tomo|livro|caps?|chaps?|cap[ií]tulos?|chapters?|n|n[ºo°]|nota|cols?|art|sec)\s?\.?\s*[\divxlc]+", re.I)
QUOTED_RE = re.compile(r"[“\"«‘']{1,2}\s?(?P<title>(?:[^”\"»“«]){3,400}?)\s?[,.]?(?:[”\"»]{1,2}|['’]{1,2}(?=[\s,.;:?!)]|$))")

NAME_STOPWORDS = {
    "with", "fonte", "fontes", "art", "artigo", "dissertação", "tese", "special", "orders", "diario", "diarios", "memorias", "reminiscencias", "viagem", "viagens", "relato", "anais", "annaes", "diary", "voyage", "travels", "memoirs", "narrative",
    "the", "a", "an", "in", "on", "see", "also", "for", "and", "of", "to", "as", "but", "cf", "letter", "diary", "speech", "report", "journal", "papers", "collection", "records",
    "quoted", "cited", "ibid", "ibidem", "idem", "id", "this", "these", "that", "it", "note", "notes", "chapter", "table", "figure", "part", "according", "both", "most", "some", "many", "while", "although", "however",
    "o", "os", "as", "um", "uma", "no", "na", "nos", "nas", "ao", "aos", "ver", "vide", "sobre", "segundo", "conforme", "para", "esta", "este", "essa", "esse", "estas", "estes", "essas", "esses", "isto", "carta", "cartas", "ofício", "oficio", "ofícios", "relatório",
    "relatorio", "relatórios", "anais", "annaes", "decreto", "lei", "leis", "aviso", "arquivo", "biblioteca", "museu", "instituto", "ministério", "coleção", "collecção", "nota", "notas", "dados", "tabela", "quadro", "capítulo", "parte", "livro", "processo", "série", "caixa", "códice", "maço",
    "pg", "pgs", "p", "pp", "pag", "cap", "vol", "em", "de", "do", "da", "dos", "das", "por", "como", "quando", "apesar", "embora", "nas", "entre", "op", "loc", "el", "los", "las", "la", "en", "le", "les", "il", "secretary", "department", "congress", "senate", "house", "navy", "army", "marinha", "armada", "brasil", "brazil", "estados", "united",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december", "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
}
ACRONYM_OR_BODY = re.compile(r"^(?:AN|BN|APE[A-Z]*|AHU|ACD|AS|RPP|RMG|RMM|HCA|ANA|OR|ORN|RG|NA|NARA|IHGB|SDM|DPHDM|BNL|PRO|ADM|CO|FO|LC|MHS|NYHS|ACI|AHI|AGN|APM|CLB|CLIB)$")

LETTER_RE = re.compile(
    rf"^(?P<from>[^;“”]{{2,90}}?)\s+(?:to|ao|à|aos|para o|para a|para|al|a)\s+(?=[{UP}])(?P<to>[^;“”]{{2,110}}?),?\s*[,.]?\s+(?:[^;“”]{{0,60}}?[,.]\s+)?(?:em\s+)?(?={DATE_RE.pattern})", re.I
)
LETTER_WORD_RE = re.compile(rf"^(?:carta|cartas|of[íi]cios?|letter|requerimento|peti[çc][ãa]o|telegrama|telegram|informe|correspond[êe]ncia)\b[^;“”]{{0,220}}?{YEAR}", re.I)
HONORIFIC_RE = re.compile(r"^(?:(?:Hon|Capt|Captain|Gen|General|Col|Colonel|Lt|Maj|Major|Sgt|Pvt|Dr|Mr|Mrs|Rev|Gov|Sen|Rep|Adj|Brig|Lieut|Corp|Adm|Admiral|Sr|Tenente|Coronel|Capit[ãa]o|Almirante|Conselheiro)\.?\s+)+")
LAW_RE = re.compile(
    r"^(?:(?:art(?:igo|\.)?s?\.?\s*[\dº°.]+[^,;]{0,20}(?:,|\s)\s*(?:do|da)\s+)?(?:decreto(?:[- ]lei)?|decretos|decis[ãa]o|decis[õo]es|lei|leis|aviso|avisos|alvar[áa]|portaria|carta r[ée]gia|provis[ãa]o|resolu[çc][ãa]o|regulamento|regimento|instru[çc][õo]es|constitui[çc][ãa]o|c[óo]digo|"
    r"cole[cç][cç]?(?:[ãa]o|[õo]es) d[aeo]s?\s+(?:leis|decis[õo]es)|colec[çc][õo]es das|atos do poder|actos do poder|act of|\d+ stat(?:utes|\.)|\d+ u\.? ?s\.? stat)\b|CLIB?\b)",
    re.I,
)
REPORT_RE = re.compile(r"^(?:relat[óo]rios?|relatorio|report of|annual report|mensagem|message of|fal(?:l)?a (?:do|d['’]|com que)|RMM\b|RMG\b|RPP\b|RMNM\b|RMJ\b|RMI\b)", re.I)
PARLIAMENT_RE = re.compile(r"^(?:ana?es|annaes|anais|actas?|atas?|di[áa]rios? (?:da c[âa]mara|do congresso|da assembl)|ACD\b|AS\b(?=,)|APB\b|congressional (?:globe|record)|cong\. globe|annals of congress|journal of the (?:house|senate|continental)|hansard|parliamentary (?:papers|debates)|(?:house|senate|[HS]\.) (?:ex(?:ec)?|misc|report|doc|journal))", re.I)
ARCHIVE_RE = re.compile(
    r"\b(?:ORN?|BN|Papers|Collection|Records|Archives?|Library|Historical Society|Manuscripts?|MSS?\.?|Diary|Letter ?[Bb]ook|Logbook|Box|Folder|Entry|RG\s?\d+|Record Group|Microfilm|Microcopy|Roll|Reel|compiled service record|Official Records|Rebellion Records|"
    r"Arquivo|Archivo|Archives|Archiv|Biblioteca Nacional|Se[çc][ãa]o de Manuscritos|Acervo|Fundo|Caixa|[Cc]x\.?|C[óo]dices?|[Cc][óo]d\.|Ma[çc]os?|Pacotilha|S[ée]rie|Sub-?s[ée]rie|Requerimentos?|[Ll]ata|Livro de|Testamentos?|Invent[áa]rios?|Matr[íi]culas?|"
    r"AN|APERJ|APESP|APEB|APEC|APERS|AHU|AHI|IHGB|SDM|DPHDM|BNRJ|BNL|NARA|HCA \d|CO \d|ADM \d|PRO|ANA[- ][A-Z]+|AGN|AESP|ACMRJ|ACMSRJ|ASCMS?[A-Z]*)\b(?![{lo}])".replace("{lo}", LO)
)
NEWSPAPER_NAME = (
    r"(?:Times|Tribune|Herald|Gazette|Post|Sun|Globe|Inquirer|Register|Courier|Advertiser|Chronicle|Daily [A-Z]\w+|Weekly [A-Z]\w+|Repository|Enquirer|Observer|Telegraph|Intelligencer|Bulletin|Star|News|Press|Republican|Democrat|Whig|Examiner|Standard|Mercury|Recorder|Patriot|Argus|Banner|"
    r"Gazeta|Jornal|Di[áa]rio|Correio|Semanario|Semana|Nacional|Naci[óo]n|Tribuna|Cearense|Constitucional|Mercantil|Commercio)"
)
NEWSPAPER_RE = re.compile(rf"(?P<paper>(?:[OA]\s)?(?:[{UP}][\w.’'\-]*\s+){{0,5}}{NEWSPAPER_NAME}(?:\s+(?:(?:of|the|and|&|de|do|da|dos)\s+)*[{UP}][\w.’'\-]+){{0,3}})")
# O Sete de Abril, 27.07.1836
DATED_PAPER_RE = re.compile(rf"(?P<paper>(?:[{UP}][\w’'\-]*|de|da|do|of|the)(?:\s(?:[{UP}][\w’'\-]*|de|da|do|of|the|e|and)){{1,5}})(?:\s?\([^)]{{2,30}}\)|,\s[^,\d]{{3,25}})?,\s(?:n[.ºo°]*\s?\d+,\s)?(?:em\s)?{DATE_RE.pattern}[^{LO}]{{0,40}}\.?$", re.I)
COURT_RE = re.compile(rf"(?:(?-i:\b[{UP}][\w.’']+(?:\s+(?:and\s+)?[{UP}][\w.’']+)*\s+v\.\s+[{UP}]))|^(?:processos?(?: criminal| crime| c[íi]vel| n)|apela[çc][ãa]o|libelo|habeas corpus|conselhos? de guerra)", re.I)
COLLECTION_RE = re.compile(rf"((?:[{UP}][\w.’'\-]*\s+){{1,6}}(?:Papers|Collection|Records|Diary|Letters|Archives?|Library|Society))")
ARCHIVE_NAME_RE = re.compile(rf"\b((?:Arquivo|Archivo|Biblioteca|Museu|Instituto|Casa|Santa Casa)(?:\s+(?:(?:de|da|do|das|dos|e)\s+)*[{UP}][\w’'\-]+){{1,7}})")
SIGLA_RE = re.compile(r"\b([A-Z]{2,8})\b")

PRIMARY_LABELS = {
    "letter": "carta", "newspaper": "jornal", "periodical piece": "periódico", "court case": "processo judicial", "archive": "arquivo",
    "law": "legislação", "report": "relatório", "parliament": "anais e atas",
}


@dataclass
class Citation:
    kind: str  # full | primary | short | ibid | idem (same author, another work)
    authors: List[str]  # as people are called: given names first
    title: str
    year: int
    raw: str
    rule: str = ""
    container: str = ""
    resolved: bool = True
    primary_type: str = ""
    via: Optional["Citation"] = None  # where it was read, in an apud
    sure: bool = True  # False when the rule guesses
    letter: str = ""  # of the year, in 2010a


# --------------------------------------------------------------------------- small pieces


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c)).lower()


def years_in(s: str) -> List[int]:
    return [int(y) for y in YEAR_RE.findall(s)]


def surname_of(name: str) -> str:
    n = re.sub(r",?\s+(?:Jr\.?|Sr\.?|II|III|IV)$", "", name.strip())
    tokens = n.split()
    if len(tokens) > 1 and fold(tokens[-1]).strip(".") in {"filho", "neto", "junior", "sobrinho"}:
        return tokens[-2].strip(",.")
    return tokens[-1].strip(",.") if tokens else n


def _proper(surname: str) -> str:
    """SILVA E SOUZA -> Silva e Souza."""
    if surname != surname.upper() and surname != surname.lower():
        return surname
    return " ".join(w if w in {"de", "da", "do", "dos", "das"} else w.lower() if fold(w) in {"de", "da", "do", "dos", "das", "e", "del", "van", "von"} else "-".join(p[:1].upper() + p[1:].lower() for p in w.split("-")) for w in surname.split())


def _is_name(name: str) -> bool:
    tokens = name.split()
    if not tokens or len(tokens) > 8 or IS_PLACE_RE.match(name) or fold(tokens[0]).strip(".,") in {fold(w) for w in NAME_STOPWORDS}:
        return False
    return not all(re.fullmatch(rf"(?:[{UP}]\.-?)+", t) for t in tokens)


def _direct_names(people: str) -> List[str]:
    people = re.sub(r",?\s+(?:et\.?\s+al(?:ii|\.)?|e outros)\s*$", "", people.strip())
    names: List[str] = []
    for part in re.split(r",?\s+(?:and|e|y|et|und|&)\s+|;\s+|,\s+", people):
        part = part.strip(" ,")
        if re.fullmatch(r"(?:Jr\.?|Sr\.?|II|III|IV)", part) and names:
            names[-1] += f", {part}"
        elif part:
            *given, last = squeeze(part).split()
            names.append(" ".join([*given, _proper(last)]) if len(re.sub(r"\W", "", last)) > 2 else squeeze(part))
    return names


def _inverted_name(text: str) -> str:
    surname, _, given = text.partition(",") if "," in text else text.partition(".")
    given = squeeze(given).strip(" ,;")
    return squeeze(f"{given} {_proper(surname.strip())}")


@dataclass
class Authors:
    names: List[str]
    end: int  # where they end in the text
    style: str  # abnt | inverted | direct | surname
    editors: bool = False


def match_authors(s: str) -> Optional[Authors]:
    """The authors a reference begins with, in any of the ways of writing them."""
    if body := BODY_RE.match(s):
        return Authors([f"Brasil. {_proper(squeeze(body['body']))}" if re.match("bra|imp", s, re.I) else squeeze(body[0])], body.end(), "abnt")
    m = ABNT_RE.match(s)
    if m and len(re.sub(rf"[^{UP}]", "", re.split(r"[,.]", m[0])[0])) >= 3 and not ACRONYM_OR_BODY.match(re.split(r"[,.\s]", m[0])[0]):
        names, end = [m[0]], m.end()
        given = re.split(r"[,.]\s*", m[0], maxsplit=1)[1:]
        if given and IS_PLACE_RE.match(given[0]) or IS_PLACE_RE.match(_proper(m[0])):
            return None
        while (sep := ABNT_AND.match(s, end)) and (more := ABNT_RE.match(s, sep.end())) and len(re.split(r"[,.]", more[0])[0]) >= 3 and ("," in more[0] or "." in more[0]):
            names.append(more[0])
            end = more.end()
        if any("," in n or "." in n for n in names):
            role = re.compile(ROLE).match(s, end)
            etal = re.compile(r"[\s,;]*(?:et\.?\s+al(?:ii|\.)?|e outros)", re.I).match(s, end)
            end = role.end() if role else etal.end() if etal else end
            if re.match(r"\s*(?:$|[.,;:(“\"–—\-/]|\d{4}|in\b)", s[end:], re.I) or s[end - 1:end] == ".":
                return Authors([_inverted_name(n) for n in names], end, "abnt", bool(role))
        alone = re.split(r"[,.]", names[0])[0] if len(names) == 1 else names[0]
        end = m.start() + len(alone)
        if re.match(rf"\s*[,.(]\s*(?:{YEAR}|op|ob|loc|p)", s[end:], re.I) or len(alone) >= 4 and re.match(r"[,.]\s", s[end:]):
            return Authors([_proper(alone)], end, "surname")  # MILLER, Emigrants and Exiles, p. 5
    m = INVERTED_RE.match(s)
    if m and (m.end() == len(s) or AFTER_NAME_RE.match(s, m.end())) and len(m[0]) < 160:
        names = [_inverted_name(n) for n in re.split(r"\s*;\s*|\s+&\s+|\s+(?:e|and)\s+(?=[^,]+,)", m[0])]
        role = re.compile(ROLE).match(s, m.end())
        if _is_name(m[0].split(",")[0]) and all(_is_name(n) for n in names):
            etal = re.compile(r"[\s,;.]*(?:et\.?\s+al(?:ii|\.)?|e outros)", re.I).match(s, m.end())
            return Authors(names, role.end() if role else etal.end() if etal else m.end(), "inverted", bool(role))
    m = PEOPLE_RE.match(s)
    if m:
        people, end = m["people"], m.end()
        # A list of people runs into a title in capitals (`Kett, Rites, 50`): what follows decides how many are names.
        while True:
            if (last := re.match(rf".*?\s(?:and|&|und|et|y|e)\s+(?:(?!,\s).)+", people)) and last.end() < len(people) and ";" not in people:
                people = people[:last.end()]  # nobody comes after the `and`: `Pawson and Buisseret, Port Royal, Jamaica`
            names = _direct_names(people)
            if len(names) > 1 and people == m["people"] and not m["role"] and not re.search(r";|\s(?:and|e|y|et|und|&)\s|et\.? al|outros", people):
                people = people[:people.index(",")]  # commas alone do not list authors: `Martin Bernal, Black Athena: ...`
                names = _direct_names(people)
            after = s[len(people):] if not m["role"] or people != m["people"] else s[end:]
            if names and all(_is_name(n) for n in names) and re.match(r"\s*(?:$|[.,:;(]|[–—-]\s|[“\"«])", after):
                whole = all(len(n.split()) > 1 for n in names)
                if whole or len(names) == 1:
                    return Authors(names, end if people == m["people"] else len(people), "direct" if whole else "surname", bool(m["role"]) and people == m["people"])
                if all(len(n.split()) == 1 for n in names) and not re.search(r",\s+(?!Jr|Sr|II|IV)", people):
                    return Authors(names, end if people == m["people"] else len(people), "surname")
            cut = max(people.rfind(","), people.rfind(";"), *(x.start() for x in re.finditer(r"\s+(?:and|e|y|et|und|&)\s+", people)), -1)
            if cut <= 0:
                break
            people = people[:cut]
    return None


# --------------------------------------------------------------------------- one stretch per reference

ABBREVIATION_RE = re.compile(
    rf"(?:\b[{UP}]|\b(?:Cf|Cfr|Conf|Vid|Tb|tb|Ob|Op|ed|eds|vol|vols|no|nos|n|nn|nº|chap|chaps|ch|p|pp|pg|pgs|pag|pág|págs|trans|repr|rev|Jr|Sr|St|Mt|Ft|Co|Gen|Capt|Col|Hon|Dr|Dra|Mr|Mrs|Rev|Lt|Gov|Sen|Rep|Cong|sess|Jan|Feb|Mar|Apr|Aug|Sept|Sep|Oct|Nov|Dec|"
    rf"jan|fev|mar|abr|mai|jun|jul|ago|set|out|nov|dez|v|vs|ca|cf|cfr|al|esp|Mass|Penn|Va|Md|Pa|Ky|Tenn|Miss|Ala|Ga|Fla|La|Ark|Mo|Ill|Ind|Conn|Wis|Mich|Minn|Del|Doc|Exec|Ex|Misc|Ibid|Id|org|orgs|coord|dir|trad|cap|caps|t|tb|"
    rf"Dept|Govt|Inc|Ltd|Bros|Univ|Ms|Mss|fol|fols|fl|fls|op|loc|ob|cit|art|cx|cód|doc|docs|est|liv|séc|ex|tip|typ|Cia|Imp|Mons|Pe|D|S|Sta|Sto|Exmo|Ilmo|In|et|Et|ser|num|núm|supl|suppl|col|cols|tomo|coll|colab|introd|pref|rev))$",
)


def _is_prose(s: str) -> bool:
    """A long run of words without capitals."""
    run = 0
    for w in s.split():
        run = run + 1 if re.match(rf"[{LO}]", w) and not re.search(r"[.,;:]$", w) else 0
        if run >= 7:
            return True
    return False


ANOTHER_RE = re.compile(r"(?:See|Cf\.|Ver|Vide|Veja|Compare|Confira)(?:,? (?:also|too|ainda|tamb[ée]m))?,?\s")


def split_references(note: str) -> List[str]:
    """
    Cuts a note at each `;` and at the full stops that end a reference or a comment. A full stop inside a
    reference (`SILVA, J. Título. Rio: Editora, 1990`) does not cut it: it is not over before its year or page.
    """
    spans: List[str] = []
    depth, quote, begin, i = 0, False, 0, 0
    inside_authors = 0  # up to here, a `;` separates authors

    def cut(upto: int, following: int) -> None:
        nonlocal begin, inside_authors, i
        spans.append(note[begin:upto])
        begin = i = following
        inside_authors = _authors_until(note, begin)

    cut(0, 0)
    spans.clear()
    while i < len(note):
        ch = note[i]
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        elif ch in "“«":
            quote = True
        elif ch in "”»":
            quote = False
        elif ch in "nNmM" and depth == 0 and (book := IN_RE.match(note, i - 1)):
            inside_authors = max(inside_authors, _authors_until(note, book.end()))
        elif ch == ";" and (depth == 0 and not quote) and i >= inside_authors and not re.match(r"\s*(?:or|ou),?\s", note[i + 1:]):
            cut(i, i + 1)
            continue
        elif ch in ".!?" and depth == 0 and note[i + 1:i + 2] in (" ", "") and (not quote or i - begin > 600):
            current, rest = note[begin:i], note[i + 1:].lstrip()
            if rest and re.match(rf"[“\"‘«]?[{UP}]|[“\"‘«]", rest) and not ABBREVIATION_RE.search(current) and i >= inside_authors:
                last = next(reversed(list(VIA_RE.finditer(current))), None)  # what comes after `apud` is another reference
                done = _is_over(current[last.end():] if last else current) and not IMPRINT_RE.match(rest) or ANOTHER_RE.match(rest)
                if done or _begins_reference(rest) and (len(current) > 60 or _is_prose(current)):
                    cut(i + 1, i + 1)
                    continue
        i += 1
    spans.append(note[begin:])
    joined: List[str] = []
    for span in (squeeze(s) for s in spans):
        if joined and _goes_on(joined[-1], span):
            joined[-1] = f"{joined[-1]} {span}"
        elif span:
            joined.append(span)
    return joined


IN_RE = re.compile(r"(?:(?<=[\s.,”\"(])|^)(?:in|em)(?:\.?:\.?|\.|(?=\s[A-ZÀ-Ý]{3,},))\s*", re.I)
WHERE_RE = re.compile(rf"(?:(?:C[óo]dices?|[Cc]aixas?|[Cc]x\.|Ma[çc]os?|S[ée]ries?|Lata|Fundo|Cole[çc][ãa]o|Livro|[Dd]oc\.|[Ff]ls?\.|Pasta|Pacotilha|Se[çc][ãa]o|Sess[ãa]o)\s|(?:Arquivo|Archivo|Biblioteca) [{UP}]|(?:AN|APE[A-Z]+|AHU|AHI|IHGB|SDM|BN|BNRJ|DPHDM|AGN)\b|[IVXLC]{{1,5}}[ \-]?M\b)")
SENT_RE = re.compile(rf"[{UP}][^;“”]{{2,90}}?\s(?:to|ao|à|aos|para|a)\s(?:o\s|a\s)?[{UP}][^;“”]{{2,110}}$")


AUTHOR_YEAR_RE = re.compile(rf"\({YEAR}[a-z]?(?:/{YEAR})?\)\.$")


def _goes_on(before: str, span: str) -> bool:
    """Whether two sentences are one reference: X. Apud Y; Silva, J. (1999). Título; a letter: who to whom, place and date, where it is kept."""
    if VIA_RE.match(span) and len(before) < 400:
        return True
    if AUTHOR_YEAR_RE.search(before) and (authors := match_authors(before)) and authors.end >= len(before) - 12:
        return True
    if SENT_RE.match(before) and not YEAR_RE.search(before) and not _is_prose(before) and DATE_RE.search(span[:60]):
        return True
    if not WHERE_RE.match(span) or _is_prose(span):
        return False
    return bool(WHERE_RE.match(before) or LETTER_WORD_RE.match(before) or REPORT_RE.match(before) or PARLIAMENT_RE.match(before) or LETTER_RE.match(before)) and not _is_prose(before)


def _authors_until(note: str, begin: int) -> int:
    """Up to where a `;` separates the authors of the reference that begins there."""
    rest = CUE_RE.sub("", note[begin:].lstrip())
    authors = match_authors(rest)
    return len(note) - len(rest) + authors.end if authors and authors.style in ("abnt", "inverted") else 0


def _opening(s: str) -> Tuple[str, Optional[Authors]]:
    """Where the reference begins, after a comment such as “Sobre o tema, ver”, and its authors."""
    s = CUE_RE.sub("", s.strip())
    if authors := match_authors(s):
        return s, authors
    for lead in LEAD_RE.finditer(s):
        rest = CUE_RE.sub("", s[lead.end():])
        if not _is_after_place(s, lead) and (authors := match_authors(rest)):
            return rest, authors
    return s, None


def _is_after_place(s: str, lead: re.Match) -> bool:
    return lead[0].startswith(":") and bool(re.search(rf"{PLACES}\s*$", s[:lead.start()]))


def _is_over(current: str) -> bool:
    """Whether what was read up to a full stop is a whole reference, or a sentence."""
    if IBID_RE.match(CUE_RE.sub("", current.lstrip())):
        return True
    opening, authors = _opening(current)
    said = opening[authors.end:] if authors else current
    if OP_CIT_RE.search(said):
        return True
    if not authors:
        return True
    if authors.style in ("direct", "surname") and re.search(r"[,:]\s?\d{1,3}(?:\s?[-–]\s?\d{1,3})?$", said):
        return True  # Smith, Title, 45
    if re.search(rf"(?:[,:(\s]{YEAR}[a-z]?\)?|(?:p{{1,2}}|pgs?|p[áa]gs?|caps?|chaps?|ch)\.?\s*\d[\d\s,–-]*(?:ss|ff)?)\s*$", said):
        return True
    tail = re.search(rf"[,:(]\s*(?:\w+\.?\s+)?{YEAR}", re.sub(rf"\([^()]*{YEAR}\s*[-–][^()]*\)|{YEAR}\s*[-–]\s*\d+", "", said))
    if tail and (PLACE_RE.search(said) or PUB_PAREN_RE.search(said)):
        return True
    return _is_prose(said) and authors.style in ("direct", "surname") and len(said) > 120


def _begins_reference(rest: str) -> bool:
    if IBID_RE.match(rest) or re.match(r"(?:See|Ver|Cf|Cfr|Vide|Veja|Confira|Also|Apud)\b", rest):
        return True
    authors = match_authors(rest)
    return bool(authors and authors.style in ("abnt", "inverted") and ("," in rest[:authors.end] or len(rest.split(".")[0]) >= 5))


# --------------------------------------------------------------------------- one reference


def clean_title(t: str) -> str:
    t = re.sub(r",?\s+(?:eds?\.|ed\. by|trans\.|translated by|org\.|orgs\.|comp\.|trad\.|tradução de)\s.*$", "", t)
    t = re.sub(r",?\s+(?:\d+\s+)?vols?\..*$", "", t)
    t = re.sub(r"\s*[.,]?\s*\d+\s?[ªa°.º]*\s*(?:ed\.|edição).*$", "", t)
    return squeeze(t).strip(" ,.;:“”\"«»–—-(")


def _publication_year(s: str) -> int:
    """The year of a publication is the last one before the pages, outside any span such as 1822-1889."""
    s = re.sub(rf"\(?{YEAR}\s?[-–/]\s?\d{{2,4}}\)?", " ", s)
    s = re.split(r"\b(?:Acess(?:o|ado)|Dispon[íi]vel|accessed|available)\b", s, flags=re.I)[0]
    pages = PAGE_RE.search(s, 0)
    before = years_in(s[:pages.start()]) if pages else []
    found = before or years_in(s)
    return found[-1] if found else 0


def _title_and_rest(rest: str, style: str, separator: str) -> Tuple[str, str]:
    """Where the title ends, which depends on what separates the parts of the reference."""
    if quoted := QUOTED_RE.match(rest):
        return quoted["title"], rest[quoted.end():]
    paren = PUB_PAREN_RE.search(rest)
    if paren and not re.fullmatch(rf"\(?{YEAR}\s?[-–].*", paren["pub"]) and not re.search(rf"[^\s.]{{2}}\.\s+[{UP}]", rest[:paren.start()].rstrip()):
        if ":" in paren["pub"] or "," in paren["pub"] or re.fullmatch(rf"\s*{YEAR}\s*", paren["pub"]) or PLACE_RE.search(f",{paren['pub']}") or paren["pub"].strip().endswith(paren["year"]) and re.match(r"\s*(?:[,.;:]|$)", rest[paren.end():]):
            return rest[:paren.start()], rest[paren.start():]
    ends = []
    if separator != ",":
        for m in re.finditer(rf"(?<=[^\s.][^\s.])[.?!…]+(?:[”\"»])?\s+(?=[{UP}\d(“\"«])|\s+[–—]\s+(?={PLACES}\b)|,\s*(?={YEAR}\b(?!\s?[-–/]\s?\d))", rest):
            if m[0].startswith((",", " ")) or not ABBREVIATION_RE.search(rest[:m.start()]):
                ends.append(m.start())
                break
    place = PLACE_RE.search(rest)
    if place and place.start() > 2:
        ends.append(place.start())
    if ends:
        return rest[:min(ends)], rest[min(ends):]
    year = re.search(rf"[,.(]\s*(?:\w+\.?\s+(?:de\s+)?)?{YEAR}(?!\s*[-–]\s*\d)", rest)
    pages = re.search(r"[,.]\s*(?:pp?|pgs?|p[áa]gs?|vols?|v|t|cap|chaps?|esp|fls?|n)\s?\.?\s*[\divxlc]|,\s*\d+(?=\s*[-–,.;]|\s*$)", rest, re.I)
    marks = [m.start() for m in (year, pages) if m]
    if not marks:
        stop = re.search(r"\.(?:\s|$)", rest)
        return (rest[:stop.start()], rest[stop.start():]) if stop else (rest, "")
    title = rest[:min(marks)]
    if year and marks and min(marks) == year.start() and separator == ",":
        parts = title.split(",")  # Title, Publisher, 1990: without a known place, the last part is the publisher
        if len(parts) > 1 and len(parts[-1].split()) <= 4:
            title = ",".join(parts[:-1])
    return title, rest[min(marks):]


def _with_authors(s: str, raw: str) -> Optional[Citation]:
    authors = match_authors(s)
    if not authors:
        return None
    rest = s[authors.end:]
    separator = (re.match(r"\s*([.,:;–—(\-])", rest) or [None, "." if s[authors.end - 1:authors.end] == "." else ","])[1] or ","
    if separator == "(" or QUOTED_RE.match(rest.lstrip()):
        separator = ","
    rest = re.sub(r"^\s*[.,:;–—\-]*\s*", "", rest)
    names = authors.names

    # SILVA, J. 1999. Op. cit. / Silva, J. (1999). Título
    first_year = re.match(rf"\(?({YEAR})[a-z]?\)?[.,:;]?\s*", rest)
    year = int(first_year[1]) if first_year and not re.match(r"\s*[-–]\s*\d", rest[first_year.end():]) else 0
    if year:
        rest = rest[first_year.end():]  # type: ignore[index]
    if cited := OP_CIT_RE.search(rest[:200]):
        hint = quoted["title"] if (quoted := QUOTED_RE.match(rest)) else re.split(rf"\s+[Ii]n:?\s+(?=[{UP}]{{3}})", rest[:cited.start()])[0]
        hint = clean_title(re.sub(r"[,.…\s(]+$", "", hint))
        if not _is_prose(hint) and (not hint or re.match(rf"[{UP}\d]|[{LO}]['’][{UP}]", hint)):
            later = years_in(rest[cited.end():cited.end() + 14])
            return Citation("short", names, hint, year or (later[0] if later else 0), raw, "op. cit.", resolved=False)
    if not year and authors.style != "direct" and re.match(r"(?:(?:pp?|pgs?|p[áa]gs?|cap|chap|v|vol|t)\s?\.?\s*[\divxlc]+|[IVX]+,\s*\d|\d)[\divxlc\s,.:–-]*$", rest):
        return Citation("short", names, "", 0, raw, "autor e página", resolved=False)
    if year and (not rest or re.match(r"(?:pp?|pgs?|p[áa]gs?|cap|chap|v|vol|t)\s?\.?\s*[\divxlc]|\d+[\d\s,–-]*\.?$", rest, re.I)):
        return Citation("short", names, "", year, raw, "autor e ano", resolved=False)
    if not rest or not re.match(rf"[{UP}\d“\"«‘'¿¡\[(]|[{LO}]['’][{UP}]", rest):
        return None

    title, after = _title_and_rest(rest, authors.style, separator)
    quoted = bool(QUOTED_RE.match(rest))
    title = clean_title(title)
    if DATE_RE.search(title) and len(title) < 60 and not quoted or re.match(rf"(?:{MONTH}\s\d{{1,2}}|\d{{1,2}}\s{MONTH})\b", title) or IS_PLACE_RE.match(title):
        return None
    if len(title) < 3 or not re.search(r"[^\W\d]{2}", title) or 0 <= title.find(")") < (title.find("(") if "(" in title else len(title)):
        return None
    if authors.style == "surname":  # what comes after a short form is another sentence
        after = re.split(rf"(?<=[{LO}\d”’]{{2}})\.\s+(?=[{UP}][{LO}]+\s+[{LO}])", after)[0]
    published = year or _publication_year(after)
    evidence = bool(PLACE_RE.search(after) or PUB_PAREN_RE.search(after) or re.search(r"\b(?:Press|Editora?|Ed\.|Edi[çc][õo]es|Tese|Disserta|PhD|Ph\. ?D|thesis|diss\.|Revista|Journal|Review|Quarterly|Annales|In:|Typ|Universi)", after))
    if published and quoted and (date := DATE_RE.search(after[:140])) and not re.search(r"\(", after[:date.start()]):
        paper = NEWSPAPER_RE.search(after[:120])
        if paper and authors.style in ("direct", "surname"):
            return Citation("primary", names, title, published, raw, "peça de periódico", squeeze(paper["paper"]), primary_type="periodical piece")
    if published and (authors.style in ("abnt", "inverted") or evidence or quoted or authors.style == "direct" and separator in ",." and len(title.split()) <= 25 and not _is_prose(title)):
        if authors.style == "surname" and not evidence and not quoted:
            return Citation("short", names, title, published, raw, "forma curta", resolved=False)
        container = squeeze(re.split(r"\s*\(|\s+\d|\s*,\s*(?:v|n|vol)\.", re.sub(r"^[\s,.;]*(?:in|em|en|dans)?:?\s*", "", after, flags=re.I), maxsplit=1)[0]).strip(" ,.") if quoted else ""
        rule = {"abnt": "ABNT", "inverted": "sobrenome, nome"}.get(authors.style) or ("artigo entre aspas" if quoted else "livro com imprenta entre parênteses" if PUB_PAREN_RE.match(after.strip()) else "nome, título, imprenta")
        return Citation("full", names, title, published, raw, rule, container[:160], sure=authors.style != "surname" and (evidence or quoted or authors.style == "abnt"))
    if published:
        return None
    if authors.style in ("abnt", "inverted") and (evidence or len(title) >= 8):
        return Citation("full", names, title, 0, raw, "ABNT sem ano" if authors.style == "abnt" else "sobrenome, nome", resolved=True, sure=evidence)
    # Kett, Rites of Passage, 50.  /  Goldin and Sokoloff, “Women,” 12.
    brief = len(title.split()) <= 14 and not _is_prose(title)
    at_page = bool(re.match(r"[\s,.:;”\"]*(?:$|(?:pp?|pgs?|p[áa]gs?|vols?|v|t|caps?|chaps?|esp|especially|passim|nota|note|fl|n)\b|[\divxlc]+\s*(?:[:,;.–-]|$))", after, re.I))
    if brief and (at_page or quoted):
        return Citation("short", names, title, 0, raw, "forma curta", resolved=False, sure=authors.style == "surname" or quoted)
    return None


def _primary(s: str, raw: str) -> Optional[Citation]:
    years = years_in(s)
    dated = years_in(re.sub(r"[/.\-]", " ", date[0])) if (date := DATE_RE.search(s)) else []
    year = (dated or years or [0])[0]
    named = match_authors(s)
    inverted = bool(named and named.style in ("abnt", "inverted") and "," in s[:named.end])
    head = squeeze(re.split(r"[,.;:]\s", s, maxsplit=1)[0])[:120]
    title = squeeze(s[:200])

    if LAW_RE.match(s) and re.search(r"\d", s):
        return Citation("primary", ["Legislação"], title, year, raw, "legislação", primary_type="law")
    if REPORT_RE.match(s) and (year or len(s) < 160):
        return Citation("primary", [head if len(head.split()) <= 12 else squeeze(" ".join(head.split()[:12]))], title, years[-1] if years else 0, raw, "relatório", primary_type="report")
    if PARLIAMENT_RE.match(s) and re.search(r"\d", s):
        return Citation("primary", [head], title, year, raw, "anais e atas", primary_type="parliament")
    letter = None if inverted else LETTER_RE.match(s)
    if letter and not _is_prose(letter["from"]) and not _is_prose(letter["to"]) and re.match(rf"[{UP}]", s):
        sender = HONORIFIC_RE.sub("", squeeze(letter["from"]))
        if len(sender.split()) <= 9 and not COURT_RE.search(sender):
            return Citation("primary", [sender], title, year, raw, "carta", primary_type="letter")
    if LETTER_WORD_RE.match(s) and not _is_prose(s):
        return Citation("primary", [_archive_in(s) or head], title, year, raw, "carta", primary_type="letter")
    if not inverted and COURT_RE.search(s) and not _is_prose(s) and (year or ARCHIVE_RE.search(s)):
        case = re.split(r",\s*\d|\s+\d+\s", s, maxsplit=1)[0]
        return Citation("primary", ["Processos judiciais"], squeeze(case)[:160], year, raw, "processo judicial", primary_type="court case")
    paper = NEWSPAPER_RE.match(re.sub(r"^[“\"«][^”\"»]{3,300}[”\"»][,.]?\s*(?:in|em)?\s*", "", s))
    if paper and (DATE_RE.search(s) or re.search(rf"\bed\.?\s*\d+.*{YEAR}", s)) and not _is_prose(re.sub(QUOTED_RE, "", s)):
        quoted = QUOTED_RE.match(s)
        return Citation("primary", [squeeze(paper["paper"])], quoted["title"] if quoted else title, year, raw, "jornal", squeeze(paper["paper"]), primary_type="newspaper")
    if (quoted := QUOTED_RE.match(s)) and (paper := DATED_PAPER_RE.match(re.sub(r"^[\s,.]*(?:(?:in|em)\s)?", "", s[quoted.end():]))):
        return Citation("primary", [squeeze(paper["paper"])], clean_title(quoted["title"]), year, raw, "matéria e data", squeeze(paper["paper"]), primary_type="newspaper")
    if (paper := DATED_PAPER_RE.match(s)) and not inverted and not IS_PLACE_RE.match(squeeze(paper["paper"])):
        return Citation("primary", [squeeze(paper["paper"])], title, year, raw, "título e data", squeeze(paper["paper"]), primary_type="newspaper", sure=False)
    if ARCHIVE_RE.search(s) and (year or re.search(r"\d", s)) and not _is_prose(s):
        return Citation("primary", [_archive_in(s) or (head if len(head.split()) <= 8 and re.match(rf"[{UP}]", head) else "Arquivos e fontes oficiais")], title, year, raw, "arquivo", primary_type="archive", sure=bool(_archive_in(s)))
    return None


def _archive_in(s: str) -> str:
    if named := ARCHIVE_NAME_RE.search(s):
        return squeeze(named[1])
    if collection := COLLECTION_RE.search(s):
        return squeeze(collection[1])
    return next((m[1] for m in SIGLA_RE.finditer(s) if ARCHIVE_RE.fullmatch(m[1])), "")


def parse_reference(span: str) -> Optional[Citation]:
    """What one stretch of a note cites, or None when it is a comment."""
    raw = squeeze(span)
    s = CUE_RE.sub("", raw).strip()
    if len(s) < 3:
        return None
    if via := VIA_RE.search(s):  # X apud Y
        second = parse_reference(s[via.end():].rstrip(")"))
        if second:
            second.raw = raw
            first = parse_reference(s[:via.start()].rstrip(" .,(")) if via.start() > 3 else None
            if first and first.kind != "ibid":
                first.raw, first.via, first.rule = raw, second, f"{first.rule}, por meio de outra obra"
                return first
            return second
    if found := _at_start(s, raw):
        return found
    # A comment before it: “Sobre o assunto, ver João José Reis, ...”
    for lead in LEAD_RE.finditer(s):
        if _is_after_place(s, lead):
            continue
        found = _at_start(CUE_RE.sub("", s[lead.end():]).strip(), raw)
        if found and lead[0].startswith(":") and found.kind != "primary" and found.rule != "op. cit." and (found.kind == "short" or not found.authors or len(found.authors[0].split()) == 1):
            continue  # the second part of a title
        if found and found.kind != "ibid":
            return found
    # Inside a sentence: “Trabalhos sobre o tema incluem Fulano de Tal, Título. São Paulo: Editora, 1979”
    for m in INSIDE_RE.finditer(s):
        rest = s[m.end():]
        authors = match_authors(rest)
        if authors and authors.style == "direct":
            found = _with_authors(rest, raw)
            if found and (found.kind == "full" and found.sure or found.rule == "op. cit."):
                return replace(found, rule=f"{found.rule}, no meio da frase")
    return None


INSIDE_RE = re.compile(rf"(?<=[{LO},:(])\s(?=[{UP}][\w.]+\s)")


def _at_start(s: str, raw: str) -> Optional[Citation]:
    if ibid := IBID_RE.match(s):
        rest = IBID_RE.sub("", s[ibid.end():]).strip()
        is_idem = re.match(r"id", ibid[0], re.I) and rest == s[ibid.end():].strip()
        if is_idem and not OP_CIT_RE.match(rest) and re.match(rf"[“\"«{UP}]", rest) and not PAGE_RE.match(rest) and not re.match(r"[IVXLC]+\b", rest):
            # The same author, another work.
            other = _with_authors(f"Fulano Sicrano, {rest}", raw)
            if other and other.kind in ("full", "short"):
                return replace(other, kind="idem", authors=[], resolved=other.kind == "full", rule="idem, outra obra")
        return Citation("ibid", [], "", 0, raw, "ibidem")
    is_primary = _primary(s, raw)
    found = _with_authors(s, raw)
    if is_primary and is_primary.primary_type in ("law", "report", "parliament", "letter", "court case"):
        # `Fragoso, História da Guerra entre a Tríplice Aliança e o Paraguai, Rio, 1934` has the shape of a letter, but is a book.
        is_book = is_primary.primary_type in ("letter", "court case") and found and found.kind == "full" and found.sure and not DATE_RE.search(s)
        return found if is_book else is_primary
    if found and is_primary and (found.kind == "short" and found.rule != "op. cit." or not found.sure) and is_primary.sure:
        return is_primary
    if found:
        return found
    if is_primary:
        return is_primary
    # Without an author: “Título”, em Revista, 5 (1990)
    quoted = QUOTED_RE.match(s)
    if quoted and (inside := re.match(r"[^;]{0,60}?\b(?:in|em):?\s+(?=\S)", s[quoted.end():])) and (book := _with_authors(s[quoted.end() + inside.end():], raw)):
        return replace(book, rule=f"{book.rule}, onde está o texto")
    if quoted and (year := _publication_year(s[quoted.end():])) and re.match(r"[\s,.]*(?:in|em)?\s*[“\"«]?[{0}]".format(UP), s[quoted.end():]):
        container = squeeze(re.split(r"\s*\(|,|\s+\d", re.sub(r"^[\s,.]*(?:in|em)?\s*", "", s[quoted.end():], flags=re.I), maxsplit=1)[0]).strip(" ,.")
        if container and not DATE_RE.match(container) and not re.match(rf"{MONTH}\b", container):
            return Citation("full", [container], clean_title(quoted["title"]), year, raw, "título sem autor", container[:160], sure=False)
    return None


def parse_note(text: str) -> List[Citation]:
    """Every citation of a note, in order. One read through another comes as two: the work cited and where it was read."""
    found: List[Citation] = []
    before = ""
    for span in split_references(text):
        citation = parse_reference(span)
        if citation and citation.primary_type == "newspaper" and before.endswith(".") and len(before.split()) <= 20 and not _is_prose(before):
            citation.title, citation.raw = clean_title(before), f"{before} {citation.raw}"  # Título da matéria. Jornal, data.
        before = "" if citation else span
        if citation:
            found.append(citation)
            if citation.via:
                found.append(citation.via)
    return found
