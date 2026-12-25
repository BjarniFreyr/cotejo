import { Language, tr } from './lang';

export const DEPTHS: Record<string, { label: string; color: string }> = {
  central: { label: 'Central', color: '#9dc8f7' },
  substantive: { label: tr`Substantiva`, color: '#519ced' },
  supporting: { label: tr`De apoio`, color: '#2370cd' },
  passing: { label: tr`De passagem`, color: '#1757ac' },
  undetermined: { label: tr`Sem avaliação`, color: '#64748b' },
};

// Three hues that colour-blind readers can tell apart; everything else is grey.
const GREY = '#64748b';
/** What is cited, when it is not a work of the bibliography. */
export const SOURCE_KINDS: Record<string, { label: string }> = {
  work: { label: tr`Obra` },
  archive: { label: tr`Documento de arquivo` },
  letter: { label: tr`Carta ou ofício` },
  newspaper: { label: tr`Jornal` },
  'periodical piece': { label: tr`Texto de jornal ou revista` },
  report: { label: tr`Relatório` },
  law: { label: tr`Legislação` },
  parliament: { label: tr`Debates do parlamento` },
  'court case': { label: tr`Processo judicial` },
};

/** The ways a document may cite, as in the profile the program makes of it. */
export const SYSTEMS: Record<string, string> = {
  footnote: tr`Notas de rodapé`,
  chapter: tr`Notas no fim do capítulo`,
  endnote: tr`Notas no fim do livro`,
  linked: tr`Notas com link`,
  author_date: tr`Autor e data no texto`,
  numeric: tr`Números entre colchetes`,
};
export const LANGUAGES: Record<string, string> = { PT: tr`português`, EN: tr`inglês`, ES: tr`espanhol`, FR: tr`francês`, DE: tr`alemão`, IT: tr`italiano` };

export const STANCES: Record<string, { label: string; color: string }> = {
  builds_on: { label: tr`Apoia-se`, color: '#338ced' },
  criticizes: { label: tr`Critica`, color: '#e76624' },
  evidence: { label: tr`Usa como fonte`, color: '#00a888' },
  comparison: { label: tr`Compara`, color: GREY },
  cites: { label: tr`Cita`, color: GREY },
};

/** The colours of Zotero, so that a highlight made here looks the same there and on the tablet. */
export const HIGHLIGHT_COLORS: Record<string, string> = {
  '#ffd400': tr`Amarelo`, '#ff6666': tr`Vermelho`, '#5fb236': tr`Verde`, '#2ea8e5': tr`Azul`, '#a28ae5': tr`Roxo`, '#e56eee': 'Magenta', '#f19837': tr`Laranja`, '#aaaaaa': tr`Cinza`,
};
/** The colours of codes, the same as in the QDA Codes plugin. */
export const CODE_COLORS: Record<string, string> = {
  '#e5484d': tr`Vermelho`, '#f76b15': tr`Laranja`, '#e8a317': tr`Âmbar`, '#30a46c': tr`Verde`, '#12a594': tr`Turquesa`, '#3b82f6': tr`Azul`, '#6366f1': tr`Índigo`, '#a855f7': tr`Roxo`, '#ec4899': tr`Rosa`, '#64748b': tr`Cinza`, '#9a6b4b': tr`Marrom`,
};
export const HIGHLIGHT_KINDS: Record<string, string> = { highlight: tr`Destaque`, underline: tr`Sublinhado`, note: tr`Nota`, image: tr`Imagem destacada`, ink: tr`Desenho`, text: tr`Texto escrito na página` };

export const WORK_TYPES: Record<string, string> = { book: tr`Livro`, chapter: tr`Capítulo`, article: tr`Artigo`, thesis: tr`Tese`, other: tr`Outro` };

export const HYPOTHESIS_STATUS: Record<string, string> = {
  active: tr`Em aberto`,
  sharpened: tr`Refinada`,
  contested: tr`Contestada`,
  proven: tr`Confirmada`,
  killed: tr`Descartada`,
};

export const yearLabel = (year: number) => (year ? String(year) : 's.d.');
/** The number printed on the page is the one to cite; the PDF's own count is the fallback. An EPUB may only tell chapter and paragraph. */
export const pageLabel = (p: { page_num: number; printed_page?: string }) =>
  !p.printed_page ? tr`p. ${p.page_num} do PDF` : p.printed_page.includes('§') ? p.printed_page : `p. ${p.printed_page}`;

/** Opens a file in Zotero, at a page or at one of the user's own annotations. */
export const zoteroLink = (file: { zotero_key: string }, at: { page?: number; annotation?: string } = {}) => {
  const q = new URLSearchParams();
  if (at.page) q.set('page', String(at.page));
  if (at.annotation) q.set('annotation', at.annotation);
  return `zotero://open-pdf/library/items/${file.zotero_key}${q.size ? `?${q}` : ''}`;
};

export interface Author {
  id: number;
  name: string;
  works: number;
  cites: number;
  cited_by: number;
}

export interface Work {
  id: number;
  bib_key: string;
  title: string;
  authors: string;
  year: number;
  venue: string;
  work_type: string;
  language: string;
  zotero_key: string;
  url: string;
  held: number;
  starred: number;
  has_file: number;
  /** 1 when only its text was read, because the user does not want its citations. */
  reading_only: number;
  declared_ref_count: number;
  extracted_ref_count: number;
  verification_status: string;
  cites: number;
  cited_by: number;
  /** The file its citations come from. */
  main_document?: number | null;
  /** Why it answers to a search. */
  found?: WorkFound;
}

/** Where the search of the library looks: everywhere, or in one place. */
export type FoundPlace = '' | 'title' | 'marks' | 'comments' | 'text' | 'notes';

/** A passage in pieces, each with whether it is what was looked for. */
export type FoundHit = { parts: [text: string, found: boolean][]; page_num: number; printed_page: string } & (
  | { kind: 'mark'; id: number; color: string; in_comment: boolean; codes: string[] }
  | { kind: 'page'; document_id: number; start: Place; end: Place; in_note: boolean }
);

export interface WorkFound {
  named: ('title' | 'author' | 'other')[];
  /** How many highlights and pages have all the words. */
  marks: number;
  pages: number;
  /** The words are in the text, but not together on a page. */
  apart: boolean;
  /** Its pages are files of an EPUB, which are chapters. */
  chapters: boolean;
  /** The title and the authors with what was looked for, if it is there. */
  title: FoundHit['parts'] | null;
  authors: FoundHit['parts'] | null;
  /** Some of the passages, for the first works, if they were asked for. */
  hits: FoundHit[];
}

export interface Citation {
  id: number;
  cited_work_id: number | null;
  cited_thinker_id: number | null;
  cited_author_name: string;
  cited_title: string;
  cited_year: number;
  cited_zotero_key: string;
  /** `work`, or the kind of primary source: see SOURCE_KINDS. */
  cited_kind: string;
  stance: string;
  engagement_depth: string;
  page_num: number;
  printed_page: string;
  document_id: number | null;
  /** Where the passage is; start_page is 0 when it was not found in the text. */
  start_page: number;
  start_pos: number;
  end_page: number;
  end_pos: number;
  note_id: number | null;
  confidence: 'high' | 'medium' | 'low';
  /** Empty while nobody has looked at it. */
  review: '' | 'confirmed' | 'corrected' | 'created';
  section_name: string;
  quote_passage: string;
  note_text: string;
  explanation: string;
  resolved: number;
}

/** A page and an offset in its text: every place in a document is one of these. */
export type Place = [page: number, offset: number];

export interface PageInfo {
  page_num: number;
  printed_page: string;
  width: number;
  height: number;
  /** Characters in its text. */
  length: number;
}

export interface OutlineEntry {
  level: number;
  title: string;
  page_num: number;
  offset: number;
}

/** How a document cites: the systems whose citations count, with how many there are of each, and those the program saw and left out. */
export interface Profile {
  language: string;
  systems: Record<string, number>;
  unused: Record<string, number>;
  /** Entries in its bibliography, and abbreviations it explains. */
  bibliography: number;
  siglas: number;
}

export interface DocumentInfo {
  id: number;
  work_id: number;
  format: string;
  is_read: boolean;
  /** Its highlights are kept in Zotero, so only a file that came from there can have them. */
  in_zotero: boolean;
  profile: Profile | null;
  pages: PageInfo[];
  outline: OutlineEntry[];
}

export interface Note {
  document_id: number;
  id: number;
  number: string;
  text: string;
  start_page: number;
  start_pos: number;
  /** Its stretches of text: a note may go on in the following pages. */
  parts: [start: Place, end: Place][];
  marker_page: number;
  marker_start: number;
  marker_end: number;
}

type Box = [x0: number, y0: number, x1: number, y1: number];

export interface PageContent {
  page_num: number;
  text: string;
  /** In a PDF, the place in the text and the box, in points, of each word. */
  words: [start: number, end: number, ...box: Box][];
  /** In an EPUB, how the text is formatted. */
  format: { title: string; marks: [start: number, end: number, kind: string][]; breaks: [offset: number, label: string][] } | null;
  /** The text without the running head and foot, and the notes that are taken out of it. */
  body?: [start: number, end: number];
  holes?: [start: number, end: number][];
  notes: Note[];
  highlights: { id: number; kind: string; color: string; comment: string; text: string; boxes?: Box[]; start?: number; end?: number }[];
}

export interface Undoable {
  id: number;
  action: 'confirm' | 'update' | 'resize' | 'split' | 'merge' | 'reject' | 'create';
  at: string;
  /** In how many works it was made, and will be undone. */
  works: number;
}

/** What a correction, or undoing one, did to the citations of the work. */
/** What the language model read in a note and the program did not. */
export interface AiSuggestion {
  id: number;
  note_id: number;
  /** The citation it is about; none for `add`. */
  event_id: number | null;
  kind: 'fix' | 'reject' | 'add';
  cited: Partial<Cited> & { begins?: string };
}
export interface AiOpinions {
  /** Notes of the work, and how many the model has read. */
  total: number;
  read: number;
  /** Citations it read in the same way as the program. */
  agrees: number[];
  suggestions: AiSuggestion[];
}
export interface AiProgress {
  on: boolean;
  running: boolean;
  waiting: number;
  works: number;
  /** Why it stopped. */
  problem: string;
}
export interface Correction {
  ai: AiOpinions;
  changed: Citation[];
  removed: number[];
  undoable: Undoable | null;
}

/** A note called in a highlight and where the program read no citation. */
export interface BareNote {
  id: number;
  number: string;
  text: string;
  marker_page: number;
  marker_start: number;
  /** The user said so, or rejected what had been read in it. */
  is_comment: boolean;
}

/** When a work was closed, and why it is open again: `reopened` is empty while it stays closed. */
export interface Closed { closed_at: string; reopened: string }

/** A work to be taken to MAXQDA. `why` says what changed since the last time or, in one still open, why it is so. */
export interface MaxqdaWork { id: number; title: string; author: string; year: number; marks: number; why: string; taken_at: string; documents: string[] }
export interface MaxqdaProgress { running: boolean; done: number; total: number; doing: string; error: string }
export interface MaxqdaApplied {
  at: string;
  project: string;
  /** The project as it was before, when it was changed in its place. */
  backup: string;
  matched: number; created: number; memos_created: number; memos_preserved: number; docs_grouped: number;
  unmatched_count: number; orphans_count: number;
  up_to_date: boolean;
  left: { tipo: string; documento: string; pagina: string; codigos: string; trecho: string }[];
}
export interface MaxqdaExport {
  id: number;
  made_at: string;
  folder: string;
  /** Whether the folder still has what is needed to give the codes. */
  there: boolean;
  documents: { work_id: number; name: string; marks: number }[];
  problems: { work_id: number; title: string; what: string; highlight_id: number; text: string }[];
  /** Documents of MAXQDA to delete before importing the new ones. */
  replaced: string[];
  applied: MaxqdaApplied | null;
}
export interface Maxqda {
  new: MaxqdaWork[]; changed: MaxqdaWork[]; same: MaxqdaWork[]; open: MaxqdaWork[];
  synced_at: string;
  /** Whether the program that makes the documents is in its folder. */
  tool: boolean;
  exports: MaxqdaExport[];
  progress: MaxqdaProgress;
}

/** `here`, in the tablet; `behind`, there, with something newer in Koofr; `waiting`, only in Koofr; empty, in neither. */
export type TabletState = 'here' | 'behind' | 'waiting' | '';
export type TabletAction = 'send' | 'update' | 'remove';
export interface TabletWork { id: number; title: string; author: string; year: number; size: number; state: TabletState; /** Empty if it is not in Koofr. */ sent_at: string }
export interface TabletProgress {
  running: boolean; action: TabletAction | '';
  /** The one that is going: how many went before it, and how much of it went, from 0 to 1. */
  work: number; title: string; done: number; total: number; part: number;
  /** What came of it, when it ended. A work that had not changed is in neither. */
  error: string; sent: number[]; failed: { work: number; title: string; what: string }[];
}
export interface Tablet {
  /** Whether the program that prepares the books is in its folder. */
  tool: boolean;
  looked_at: string;
  /** When the tablet said what it has. */
  told_at: string;
  works: TabletWork[];
  /** Corrections of citations asked there that wait here. */
  asked: number;
  /** Bytes in Koofr. */
  used: number;
  progress: TabletProgress;
}

interface AskedCited { author: string; title: string; year: number; kind: string }
type AskedCitation = AskedCited & { page_num: number; printed_page: string; review: Citation['review']; quote_passage: string };
/** A correction asked in the tablet: `ready` to be made, to `undo` as it was taken back there, to `choose` as the citation is not as it was, or of a book that is `nowhere` here. */
export interface AskedItem {
  id: string; state: 'ready' | 'undo' | 'choose' | 'nowhere'; problem: string; withdrawn: boolean; what: 'confirm' | 'reject' | 'update' | 'resize' | 'create'; /** Of `resize`: what the passage said, and what it says now; of `create`, `was` is empty. */ passage: { was: string; text: string } | null;
  work_id: number | null; book: string; event_id: number | null;
  /** How many citations it is about, how many are as they were, how many are not here any more, and how many changed, with the first of them. */
  count: number; fits: number; missing: number; changed_count: number; changed: (AskedCitation & { id: number })[];
  was: AskedCitation; cited: AskedCited | null;
}
export interface AskedDone { id: string; at: string; edit_id: number; work_id: number; book: string; what: AskedItem['what']; count: number; event_id: number | null; was: AskedCitation; now: AskedCitation | null }
export interface Asked { /** When the tablet wrote them. */ at: string; items: AskedItem[]; done: AskedDone[]; applied?: number }

/** What there is to check in the highlights of a work, by the id of each highlight. */
export interface Checking {
  marks: Record<number, { citations: number[]; missed: number[] }>;
  /** Highlights whose passage is not in the text the citations were read from. */
  unplaced: number[];
  notes: BareNote[];
  /** What is missing to close it: highlights without a code, citations not checked in those that have one, changes Zotero has not received. */
  closing: Closed & { marks: number; uncoded: number[]; pending: number[]; unsent: number; reading: boolean };
}

export interface Cited {
  cited_work_id: number | null;
  cited_author_name: string;
  cited_title: string;
  cited_year: number;
  cited_zotero_key: string;
  cited_kind?: string;
  stance?: string;
  engagement_depth?: string;
}

export interface Suggestion {
  work_id: number | null;
  zotero_key: string;
  title: string;
  year: number;
  author: string;
  source: 'acervo' | 'obra' | 'zotero';
}

export interface WorkFile {
  id: number;
  source: 'upload' | 'zotero';
  zotero_key: string;
  format: string;
  is_main: number;
  status: 'pending' | 'reading' | 'read' | 'error' | 'stored';
  error: string;
  name: string;
  found: boolean;
}

export interface Highlight {
  id: number;
  document_id: number;
  zotero_key: string;
  kind: string;
  text: string;
  comment: string;
  color: string;
  page_num: number;
  page_label: string;
  sort_index: string;
  tags: string[];
  /** It is inside the PDF file, made by another program, and Zotero does not let it be changed. */
  embedded: number;
  /** Zotero has not received it as it is here. */
  waiting: number;
}

export interface HighlightEdit {
  id: number;
  action: 'create' | 'update' | 'delete' | 'code' | 'join';
  at: string;
}

/** What a change did: a key that is not among the changed ones is of a highlight that was deleted. */
export interface HighlightChange {
  changed: Highlight[];
  keys: string[];
  undoable: HighlightEdit | null;
}

/** Highlights that look like pieces of one, in the order of the text. */
export interface JoinGroup {
  ids: number[];
  document_id: number;
  page_num: number;
  color: string;
  pieces: string[];
  /** A sentence is cut between two of them. */
  cut: boolean;
}

export interface Code {
  key: string;
  /** `theme/subtheme`, as the user wrote it. */
  path: string;
  color: string;
  memo: string;
  /** Highlights with this very code, with it or one under it, and in works of Zotero that are not here. */
  own: number;
  total: number;
  elsewhere: number;
}
export interface CodeTree {
  /** In order, each after the one it is under. */
  codes: Code[];
  pinned: string[];
  recent: string[];
  undoable: { id: number; action: 'create' | 'describe' | 'rename' | 'join' | 'delete'; label: string; at: string } | null;
  synced: boolean;
  /** The code that was just made or changed. */
  key: string;
}
export interface CodeQuestion extends Scope { every: string[]; some: string[]; none: string[]; branch: boolean; work_id?: number }
export interface CodedPassages {
  total: number;
  groups: { work: MapWork; total: number; items: (Omit<Excerpt, 'tags'> & { codes: string[] })[] }[];
}

interface HighlightVersion { text: string; comment: string; color: string; kind: string; tags: string[] }

/** The changes in the highlights that go to Zotero. */
export interface Outbox {
  waiting: number;
  /** Whether codes, besides those on highlights, wait too. */
  codes: boolean;
  state: 'ready' | 'closed' | 'disabled' | 'permission' | 'error';
  message: string;
  /** What the user must settle: both sides changed it, or Zotero refused it. None on a side means deleted there. */
  stuck: {
    key: string;
    highlight_id: number | null;
    work_id: number | null;
    title: string;
    problem: string;
    text: string;
    both: boolean;
    mine: HighlightVersion | null;
    theirs: HighlightVersion | null;
    clashes: ('passage' | 'kind' | 'color' | 'comment')[];
  }[];
}

export interface BookSearch {
  total: number;
  hits: { start: Place; end: Place; page_num: number; printed_page: string; before: string; match: string; after: string }[];
}

export interface WorkDetail extends Work {
  doi: string;
  people: { id: number | null; name: string; role: string }[];
  documents: WorkFile[];
  citations: Citation[];
  undoable: Undoable | null;
  ai: AiOpinions;
  /** Picked by chance, to measure how well the program reads. */
  sample: { ids: number[]; done: number; total: number };
  cited_in: { id: number; work_id: number; title: string; year: number; page_num: number; printed_page: string; quote_passage: string }[];
}

export interface Bundle {
  id: number;
  name: string;
  description: string;
  items: (Work & { note: string })[];
}

/** A collection of Zotero; `works` counts those of the collections inside it too. */
export interface Collection { key: string; name: string; level: number; works: number }

export interface Bootstrap {
  /** That of the program. A server from before there were two says nothing, and is in Portuguese. */
  language?: Language;
  /** The program was changed since the server started. A server from before this was told says nothing. */
  outdated?: boolean;
  counts: { works: number; held: number; citations: number; hypotheses: number };
  /** Of the collection asked for. */
  in_focus: { key: string; works: number; citations: number } | null;
  /** Those with works, each after the one it is in. */
  collections: Collection[];
  authors: Author[];
  bundles: Bundle[];
  ai: boolean;
}

export interface Memo {
  id: number;
  title: string;
  content_markdown: string;
  model_used: string;
  updated_at: string;
}

export interface UniverseNode {
  key: string;
  thinker_id: number | null;
  name: string;
  events: number;
  texts_count: number;
  works_cited: number;
  first_year: number;
  deepest_engagement: string;
  stances: Record<string, number>;
  dominant_stance: string;
  top_work_title: string;
}

export interface Universe {
  thinker: { id: number; name: string };
  summary: { total_events: number; checked_events: number; total_references: number; total_persons: number; texts_held: number };
  nodes: UniverseNode[];
  essay: Memo | null;
}

export interface SharedPerson {
  key: string;
  thinker_id: number | null;
  name: string;
  a_events: number;
  a_depth: string;
  b_events: number;
  b_depth: string;
  min_events: number;
  log_ratio: number;
}

export interface SharedUniverse {
  thinker_a: { id: number; name: string };
  thinker_b: { id: number; name: string };
  summary_a: Universe['summary'];
  summary_b: Universe['summary'];
  cross_citations: { a_cites_b_events: number; b_cites_a_events: number };
  jaccard: { persons_pct: number; shared_persons_total: number };
  same_works: boolean;
  only_a: UniverseNode[];
  only_b: UniverseNode[];
  shared_persons: SharedPerson[];
  essay: Memo | null;
}

export interface Ledger {
  source: { id: number; name: string };
  target_name: string;
  total_events: number;
  texts: {
    work_id: number;
    title: string;
    year: number;
    events: { id: number; cited_title: string; cited_year: number; stance: string; page_num: number; printed_page: string; quote_passage: string; explanation: string }[];
  }[];
  cited_back: { events: number };
  memo: Memo | null;
}

export interface AuthorDetail {
  id: number;
  name: string;
  affiliation: string;
  works: Work[];
  coauthors: { id: number | null; name: string; works: number }[];
  currents: { id: number; name: string; color: string }[];
  most_cited: UniverseNode[];
  cited_in: { work_id: number; title: string; year: number; citations: number }[];
  memos: Memo[];
}

export interface CurrentNode {
  id: number;
  name: string;
  description: string;
  color: string;
  parent_id: number | null;
  authors: number;
  children: CurrentNode[];
}

export interface CurrentDetail extends Omit<CurrentNode, 'authors' | 'children'> {
  /** Without an `id` are those who are only cited, with no work here. `works` are the ones that cite them. */
  members: { id: number | null; name: string; school_id: number; school_name: string; works: number; citations: number }[];
  citing_works: { work_id: number; title: string; year: number; citations: number }[];
}

/** An author there is to put in a current, and how many works cite them; in a suggestion, `with_it` of these also cite the current. */
export interface CitedPerson { name: string; works: number; citations: number; with_it?: number }

/** Which works cite two currents: `sides` has whom each cites of the first and of the second. */
export interface CurrentsCrossed {
  currents: { id: number; name: string; authors: number; uncited: string[] }[];
  /** They are in both currents, and stay out. */
  in_both: string[];
  read: number;
  works: (MapWork & {
    sides: { name: string; sources: { key: string; title: string; year: number; ids: number[] }[] }[][];
    /** Whether the author of the work is in each of them. */
    wrote: boolean[];
    /** The pages, or the notes, that cite both. */
    near: { places: number; ids: number[] };
  })[];
  reviewed: Reviewed;
}

export interface Evidence {
  /** Null for a highlight. */
  event_id: number | null;
  /** The key of a highlight in Zotero, its id here while it is there, and the code or codes it was found by. */
  highlight?: string;
  highlight_id?: number | null;
  origin?: string;
  comment?: string;
  work_id: number;
  title: string;
  year: number;
  page_num: number;
  printed_page: string;
  quote: string;
}

export type Side = 'supports' | 'contradicts';

export interface Hypothesis {
  id: number;
  code: string;
  title: string;
  claim: string;
  falsification_criterion: string;
  competing_explanations: string;
  status: string;
  kill_reason: string;
  supports: Evidence[];
  contradicts: Evidence[];
}

export interface Passage extends Omit<Evidence, 'event_id'> {
  /** None for a page found by its words, which has no citation. */
  event_id: number | null;
  section_name: string;
  cited: { author: string; title: string }[];
}

export interface Answer {
  text: string;
  model_used: string;
  passages: Passage[];
  /** The name of the collection it was looked for in; empty for all the library. */
  collection?: string;
  /** Only in the answers of before, which also listed works without a passage. */
  works?: { work_id: number; title: string; year: number; excerpt: string }[];
}

export interface StreamEvent extends Partial<Answer> {
  type: 'step' | 'heartbeat' | 'text_delta' | 'done' | 'error';
  title?: string;
  status?: string;
  detail?: string;
  delta?: string;
  seconds?: number;
}

export interface ZoteroCollection {
  key: string;
  name: string;
  parent_key: string | null;
  items: number;
}

export interface ZoteroOverview {
  folder: string;
  items: number;
  collections: ZoteroCollection[];
  followed: { key: string; name: string; reading_only: number }[];
  synced_at: string;
}

export interface ZoteroItem {
  key: string;
  title: string;
  authors: string;
  year: number;
  work_type: string;
  bib_key: string;
  tags: string[];
  formats: string[];
  work_id: number | null;
}

interface Named { work_id: number; title: string }

export interface SyncResult {
  added: Named[];
  updated: (Named & { changes: string[] })[];
  unchanged: number;
  gone: Named[];
}

/** The queue that reads the citations of each file. */
export interface Reading {
  paused: boolean;
  reading: string;
  waiting: number;
  read: number;
  errors: (Named & { id: number; path: string; error: string })[];
  missing: (Named & { id: number; path: string })[];
}

export interface Settings {
  /** Empty until the program is first opened. */
  language: Language | '';
  llm_provider: string;
  llm_model: string;
  ollama_base_url: string;
  /** `1` when Ollama is opened with the program. */
  ollama_start: string;
  /** `1` when the model also reads the notes. */
  ai_review: string;
  /** What translates in the Reader: `none`, `ollama` or `deepl`. */
  translator: string;
  translator_model: string;
  /** What it translates into; empty, the language of the interface. */
  translator_target: string;
  /** Sent when it is typed; what comes is only `1`, when there is one. */
  deepl_key: string;
  openalex_email: string;
  zotero_dir: string;
  zotero_attachments: string;
}

/** With one or a few words comes the translation of their sentence too. */
export interface Translation { text: string; translation: string; sentence: string; source: string; target: string; engine: string }

export type AskKind = 'question' | 'claim' | 'hypothesis';

/** Only what has some of these codes or, with `match`, all of them. A code stands also for those under it. */
export interface CodeLimit { code?: string[]; match?: 'and' }
/** Which citations count: of the codes, only those the user has checked, only those with a stance (see STANCES). */
export interface CitationLimit extends CodeLimit { reviewed?: boolean; stance?: string }
/** What a map can be limited to; empty values do not count. */
export interface Scope extends CitationLimit { collection?: string; current?: number; year_from?: number; year_to?: number }

export interface MapFilters {
  collections: Collection[];
  currents: CurrentNode[];
  years: [from: number, to: number];
}

export interface MapWork {
  id: number;
  title: string;
  year: number;
  /** The first of its authors. */
  author: string;
}

/** A citation as the maps show it. */
/** How many of the citations of a map the user has reviewed. */
export interface Reviewed { citations: number; checked: number }

export interface MapPassage {
  id: number;
  work_id: number;
  cited_author_name: string;
  cited_title: string;
  cited_year: number;
  cited_kind: string;
  stance: string;
  page_num: number;
  printed_page: string;
  section_name: string;
  quote_passage: string;
  context_before: string;
  context_after: string;
  note_text: string;
  review: Citation['review'];
}

export interface MapPassages {
  works: MapWork[];
  passages: MapPassage[];
}

export interface NetworkMap {
  nodes: (MapWork & { was_read: number; cites: number; cited_by: number })[];
  edges: { source: number; target: number; ids: number[]; stances: Record<string, number> }[];
  reviewed: Reviewed;
}

/** Which works cite the same works. Only the pairs with enough in common, and what they share. */
export interface CouplingMap {
  /** `references` is how many works each cites, and `coupled` with how many others it is tied. */
  nodes: (NetworkMap['nodes'][number] & { references: number; coupled: number })[];
  sources: { key: string; author: string; title: string; year: number; by_work: { work: number; ids: number[] }[] }[];
  /** `shared` are positions in `sources`. */
  edges: { source: number; target: number; shared: number[] }[];
  /** The most that two works have in common, whatever the least asked for. */
  most: number;
  reviewed: Reviewed;
}

export type GroupBy = 'collection' | 'current';
/** Works together: by collection or current. The key is empty for those in none; `more` is whether there are others inside it. */
export interface WorkGroup { key: string; label: string; works: number[]; more: boolean }

/** `library`, with its file; `record`, here without it; `zotero`; or nowhere. */
export type Whereabouts = 'library' | 'record' | 'zotero' | '';
export interface ApudSource { key: string; kind: string; author: string; title: string; year: number; where: Whereabouts; work_id: number | null; zotero_key: string }
/** What is cited through another work. A pair points at its original and its intermediary by position. */
export interface ApudMap {
  total: number;
  originals: ApudSource[];
  vias: ApudSource[];
  pairs: { original: number; via: number; works: number[]; ids: number[] }[];
  /** Those that cite. */
  works: MapWork[];
  reviewed: Reviewed;
}

/** The words and places counted in the text of the works. */
export type VocabularyKind = 'term' | 'place';
export type VocabularyBy = 'work' | GroupBy;
interface Form { form: string; count: number }
export interface VocabularyEntry {
  id: number;
  name: string;
  /** The ways it is written. */
  variants: string[];
  /** By the id of the work; those without it are not here. */
  counts: Record<number, number>;
  forms: Form[];
}
export interface Vocabulary {
  works: (MapWork & { words: number })[];
  columns: WorkGroup[];
  rows: VocabularyEntry[];
  /** How many works have no text to count. */
  unread: number;
}
export interface Tried { total: number; works: number; forms: Form[]; all_forms: number }
export interface VocabularyPassages {
  total: number;
  hits: { start: Place; end: Place; page_num: number; printed_page: string; in_note: boolean; before: string; match: string; after: string }[];
}

/** The tables of codes count highlights, and `marks` are their ids. */
export type MatrixBy = 'work' | GroupBy;
export interface CodeMatrix {
  highlights: number;
  works: MapWork[];
  columns: (WorkGroup & { highlights: number })[];
  /** `share` is of the coded highlights of the column. */
  rows: { key: string; marks: number[]; cells: { column: number; marks: number[]; share: number }[] }[];
}
interface CodeCount { key: string; count: number; marks: number[] }
export interface CodesTogether {
  highlights: number;
  /** Those whose page is not known. */
  lost: number;
  rows: CodeCount[];
  /** The codes that come with no other. */
  alone: CodeCount[];
  /** Each pair once, with `row` before `column`. */
  cells: { row: number; column: number; count: number; marks: number[] }[];
}

export interface AgesMap {
  /** `median` is of the years cited, each work once; `unknown` are the citations without a year. */
  works: (MapWork & { median: number; sources: number; unknown: number; years: { year: number; sources: number; ids: number[] }[] })[];
  undated: MapWork[];
  reviewed: Reviewed;
}

export type BookBy = 'author' | 'work' | 'primary';

export interface BookMap {
  reviewed: Reviewed;
  work: MapWork;
  /** The ways to divide it: `1` to `3` are depths of the outline, then `secoes` and `paginas`. */
  splits: string[];
  split: string;
  /** `page` is 0 in the row of the citations whose place is not known. */
  chapters: { title: string; level: number; page: number; offset: number; count: number }[];
  columns: { key: string; label: string; detail: string; year: number; count: number; first: number }[];
  all_columns: number;
  cells: { row: number; column: number; ids: number[]; critical: number }[];
  total: number;
}

export interface FocusMap {
  centre: MapPassage;
  work: MapWork;
  note: MapPassage[];
  paragraph: MapPassage[];
  same: MapPassage[];
  elsewhere: (MapWork & { ids: number[] })[];
}

export interface CrossReadings {
  total: number;
  /** `inner` counts what several works share inside it, in an archive; `citing` are the ids of the works. */
  sources: { key: string; author: string; title: string; year: number; works: number; citing: number[]; ids: number[]; inner: number }[];
  works: MapWork[];
  reviewed: Reviewed;
}

export type ThemesBy = 'author' | 'work' | 'primary';

/** Whom each code cites. */
export interface ThemesMap {
  reviewed: Reviewed;
  /** Of the highlights with these codes: how many there are, how many have a citation, and how many were not found in the text. */
  highlights: number;
  citing: number;
  lost: number;
  citations: { work: number; primary: number };
  /** The first codes; with one chosen, those right under it, and itself for what is in none of them; with many, they themselves. */
  columns: { key: string; highlights: number; ids: number[] }[];
  /** Those without a citation of this kind. */
  silent: { key: string; highlights: number }[];
  total: number;
  /** `depth` is that of a fund or series in its archive, and `year` that of a work. */
  rows: { key: string; label: string; detail: string; year: number; works: number; depth: number; ids: number[]; cells: { column: number; ids: number[] }[] }[];
}

export interface SourceNode {
  key: string;
  label: string;
  /** Whether it gathers sources the references do not tell apart: two works under it do not share one. */
  vague: boolean;
  level: string;
  count: number;
  works: [work_id: number, count: number][];
  /** Its own citations, without those of its children. */
  ids: number[];
  children: SourceNode[];
}

export interface SourcesMap {
  reviewed: Reviewed;
  tree: SourceNode[];
  works: MapWork[];
  total: number;
}

/** A work that others cite, whether or not it is in the library. */
export interface CitedWork {
  key: string;
  author: string;
  title: string;
  year: number;
  works: number;
  ids: number[];
}
/** The same, with the ids of the works that cite it. */
export interface SharedWork extends CitedWork { citing: number[] }

/** One of the most cited works, with how many of its citations were checked and in how many ways it was written. */
export interface CitedSummary extends CitedWork { checked: number; spellings: number }
export interface CitedDetail extends Omit<CitedSummary, 'spellings'> {
  /** `key` begins with `w` for a work of the library, and with `z` for one of Zotero. */
  spellings: { key: string; author: string; title: string; year: number; ids: number[]; works: number; checked: number }[];
  /** Others that may be the same work. */
  near: CitedSummary[];
}

export interface Bridge {
  reviewed: Reviewed;
  /** `read` are the works with citations, and `counted` those with some that the filters let in. */
  a: { works: number; read: number; counted: number };
  b: { works: number; read: number; counted: number };
  /** Left out, as they would make the two sides look alike. */
  in_both: MapWork[];
  /** Those of both sides, but the ones left out. */
  works: (MapWork & { in_a: boolean })[];
  /** `a` and `b` count the works of each side that cite it. */
  shared: (SharedWork & { a: number; b: number })[];
  all_shared: number;
  only: { total: number; sources: SharedWork[] }[];
  authors: { key: string; name: string; a: number; b: number; titles: number; citing: number[]; ids: number[] }[];
  all_authors: number;
  links: { source: number; target: number; ids: number[]; from_a: boolean }[];
}

export interface Gaps {
  reviewed: Reviewed;
  total: number;
  sources: CitedWork[];
  /** Whether Zotero could be read, to leave out what is there. */
  zotero: boolean;
}

/** How much of what is cited of each author the user has. `here`, `zotero` and `missing` count citations. */
export interface Coverage {
  reviewed: Reviewed;
  authors: CoveredAuthor[];
  /** Citations with a single name, which are in no author. */
  nameless: number;
  zotero: boolean;
}
export type Holding = 'here' | 'zotero' | 'missing';
export interface CoveredAuthor extends Record<Holding, number> {
  key: string;
  name: string;
  works: number;
  citations: number;
  sources: { key: string; title: string; year: number; works: number; ids: number[]; place: Holding }[];
  /** Those that do not say which work. */
  vague: { ids: number[] };
}

export interface Chapter { key: string; name: string; file: string; words: number; citations: number }
/** The folder of the dissertation, read where it is. */
export interface Dissertation {
  folder: string;
  /** The folder that was chosen is not there any more. */
  missing: boolean;
  files: { name: string; on: boolean; error: string; chapters: number }[];
  chapters: Chapter[];
  references: number;
  /** Changes when any of the files does. */
  version: string;
  is_example: boolean;
  /** Where the example is, or empty. */
  example: string;
}
export type Told = '' | 'role' | 'after' | 'dates';
export interface NamedPerson {
  key: string;
  name: string;
  forms: { form: string; count: number }[];
  /** Someone the dissertation cites. */
  is_author: boolean;
  /** What the user said, as it was said, or empty: that no introduction is needed, and that it is not a person. */
  known: string;
  hidden: string;
  counts: Record<string, number>;
  total: number;
  first: string;
  /** Which of the places tells who it is, or -1. */
  told_at: number;
  told: Told;
  returns: { at: number; words: number }[];
}
export interface People { chapters: Chapter[]; people: NamedPerson[]; added: string[]; far: number }
export interface ChapterPlace { chapter: string; section: string; note: number; before: string; hit: string; after: string }
export interface ChapterWords { chapters: Chapter[]; rows: { id: number; name: string; variants: string[]; counts: Record<string, number> }[] }
export interface SupportWork {
  key: string;
  author: string;
  title: string;
  year: number;
  place: 'here' | 'zotero' | 'missing' | 'source';
  work_id: number | null;
  zotero_key: string;
  group: string;
  counts: Record<string, number>;
  citations: number;
  quotes: number;
  places: (ChapterPlace & { page: string })[];
}
export interface Support {
  chapters: Chapter[];
  works: SupportWork[];
  /** `top` is the key of the work the section cites most, `most` times. */
  sections: { chapter: string; name: string; words: number; citations: number; works: number; top: string; most: number }[];
  groups: { key: string; label: string }[];
  unused: { key: string; label: string; total: number; works: MapWork[] }[];
  divide: string;
  options: { key: string; name: string }[];
  zotero: boolean;
  lean: number;
}
export interface UnusedCodes { total: number; used: number; works: (MapWork & { used: number[]; left: number[]; cited: number })[] }

export interface Excerpt {
  /** `h12` is a highlight and `c345` a passage with a citation. */
  id: string;
  work_id: number;
  text: string;
  comment: string;
  color: string;
  tags: string[];
  page_num: number;
  printed_page: string;
  cites: string;
  /** A highlight that is inside the PDF file, and cannot be changed. */
  embedded?: number;
}
export interface Excerpts {
  total: number;
  groups: { work: MapWork; items: Excerpt[] }[];
}

export interface ReviewPlace {
  section: string;
  /** The number of the note; 0 in the text. */
  note: number;
  before: string;
  hit: string;
  after: string;
  better: string;
}
export type FindingKind = 'no_reference' | 'other_year' | 'maybe_reference' | 'unclear_note' | 'not_cited' | 'no_page' | 'no_source' | 'citation_format' | 'reference_format' | 'apud';
export interface Finding {
  kind: FindingKind;
  key: string;
  title: string;
  detail: string;
  /** The reference by ABNT, in runs of text: `b` is bold and `i`, italic. */
  suggestion: [text: string, style: string][];
  places: ReviewPlace[];
  work_id: number | null;
  page_num: number;
  zotero_key: string;
}
export interface CheckedQuote {
  key: string;
  text: string;
  citation: string;
  section: string;
  note: number;
  cited_page: string;
  /** `slight` differs only by a letter or two; `absent` means there is no text to compare with. */
  status: 'same' | 'slight' | 'words' | 'page' | 'missing' | 'translated' | 'absent';
  wrong_page?: boolean;
  work_id: number | null;
  title: string;
  page_num: number;
  page: string;
  original: string;
  differences: { yours: string; original: string; slight: boolean }[];
  remark: string;
}
export interface Review {
  id: number;
  name: string;
  reviewed_at: string;
  dismissed: string[];
  counts: { words: number; citations: number; works: number; references: number; notes: number; quotations: number };
  zotero: boolean;
  findings: Finding[];
  quotes: CheckedQuote[];
}
