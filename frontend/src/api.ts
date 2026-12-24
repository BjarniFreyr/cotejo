import { tr } from './lang';

import type {
  AgesMap, ApudMap, AiOpinions, AiProgress, Answer, AskKind, Asked, AuthorDetail, BookBy, BookMap, BookSearch, Bootstrap, Bridge, Bundle, ChapterPlace, ChapterWords, Checking, CitationLimit, Cited, CitedDetail, CitedSummary, Closed, CodedPassages, CodeLimit, CodeMatrix, CodeQuestion, CodeTree, CodesTogether, Correction, CouplingMap, Coverage, CrossReadings, CitedPerson, CurrentDetail, CurrentNode, CurrentsCrossed, Dissertation, DocumentInfo, Excerpts, FocusMap, FoundHit, FoundPlace, Gaps, GroupBy, Highlight,
  HighlightChange, HighlightEdit, Hypothesis, JoinGroup, Ledger, MapFilters, MapPassages, MatrixBy, Maxqda, MaxqdaApplied, MaxqdaProgress, NetworkMap, Note, Outbox, PageContent, People, Place, Reading, Review, Scope, Settings, SharedUniverse, Side, SourcesMap, StreamEvent, Suggestion, Support, SyncResult, Tablet, TabletAction, TabletProgress, ThemesBy, ThemesMap, Told, Translation, Tried, Universe, UnusedCodes, Vocabulary, VocabularyBy, VocabularyKind, VocabularyPassages, Work, WorkDetail, WorkGroup, ZoteroItem, ZoteroOverview,
} from './types';

async function send(url: string, method: string, body?: unknown, signal?: AbortSignal): Promise<Response> {
  const isForm = body instanceof FormData;
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      signal,
      headers: body && !isForm ? { 'Content-Type': 'application/json' } : undefined,
      body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (e) {
    if (signal?.aborted) throw e;
    throw new Error(tr`O programa não respondeu. Veja se a janela do start.ps1 continua aberta.`);
  }
  if (!res.ok) {
    const { detail } = await res.json().catch(() => ({ detail: null }));
    throw new Error(typeof detail === 'string' ? detail : tr`O pedido falhou (erro ${res.status}).`);
  }
  return res;
}

const call = async <T>(url: string, method = 'GET', body?: unknown): Promise<T> => (await send(url, method, body)).json();

/** A list goes as the same parameter many times. */
const query = (params: object) =>
  new URLSearchParams(Object.entries(params).flatMap(([k, v]) => (Array.isArray(v) ? v : [v]).filter((x) => x || x === 0).map((x) => [k, String(x)]))).toString();

async function stream(url: string, body: unknown, onEvent: (ev: StreamEvent) => void, signal: AbortSignal): Promise<void> {
  const res = await send(url, 'POST', body, signal);
  const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
  for (let buffer = ''; ; ) {
    const { value, done } = await reader.read();
    if (done) return;
    const blocks = (buffer + value).split('\n\n');
    buffer = blocks.pop()!;
    blocks.forEach((b) => onEvent(JSON.parse(b.slice(5))));
  }
}

export const api = {
  bootstrap: (collection: string) => call<Bootstrap>(`/api/bootstrap?${query({ collection })}`),
  works: (params: Record<string, string | number | boolean | null>) => call<{ items: Work[]; types: string[]; author_ids: number[]; also?: string[]; suggestion?: string; broader?: string }>(`/api/works?${query(params)}`),
  /** Every passage of a work that answers to the search of the library. */
  foundIn: (id: number, asked: { q: string; place: FoundPlace; wide: boolean }) => call<{ marks: FoundHit[]; pages: FoundHit[]; left_out: number }>(`/api/works/${id}/found?${query(asked)}`),
  prepareSearch: () => call('/api/search/ready'),
  work: (id: number) => call<WorkDetail>(`/api/works/${id}`),
  star: (id: number) => call(`/api/works/${id}/star`, 'POST'),
  highlights: (id: number) => call<{ items: Highlight[]; undoable: HighlightEdit | null }>(`/api/works/${id}/highlights`),
  reextract: (id: number, document_id?: number) => call<{ events_created: number }>(`/api/works/${id}/reextract?${query({ document_id })}`, 'POST'),
  deleteWork: (id: number) => call<{ title: string; citations_removed: number; pdf_removed: boolean }>(`/api/works/${id}`, 'DELETE'),
  starWorks: (works: number[], starred: boolean) => call('/api/works/starred', 'PUT', { works, starred }),
  /** They go to the reading queue, and the answer does not wait for them. */
  rereadWorks: (works: number[]) => call<{ queued: number; reading: Reading }>('/api/works/reread', 'POST', { works }),
  deleteWorks: (works: number[]) => call<{ deleted: number }>('/api/works/delete', 'POST', { works }),
  author: (id: number) => call<AuthorDetail>(`/api/authors/${id}`),

  document: (id: number) => call<DocumentInfo>(`/api/documents/${id}`),
  setProfile: (id: number, systems: Record<string, boolean>) => call(`/api/documents/${id}/profile`, 'PUT', { systems }),
  page: (id: number, page: number) => call<PageContent>(`/api/documents/${id}/pages/${page}`),
  search: (id: number, q: string) => call<BookSearch>(`/api/documents/${id}/search?${query({ q })}`),
  quote: (id: number, start: Place, end: Place) => call<{ text: string; with_reference: string }>(`/api/documents/${id}/quote`, 'POST', { start, end }),
  /** `source` is the language the user says it is in; empty leaves it to the translator, and null to the program. */
  translate: (id: number, start: Place, end: Place, source: string | null) => call<Translation>(`/api/documents/${id}/translate`, 'POST', { start, end, source }),
  createHighlight: (document_id: number, body: { start: Place; end: Place; kind: string; color: string; codes?: string[] }) => call<HighlightChange>(`/api/documents/${document_id}/highlights`, 'POST', body),
  updateHighlight: (id: number, body: { kind?: string; color?: string; comment?: string; passage?: { start: Place; end: Place } }) => call<HighlightChange>(`/api/highlights/${id}`, 'PATCH', body),
  deleteHighlight: (id: number) => call<HighlightChange>(`/api/highlights/${id}`, 'DELETE'),
  undoHighlight: (edit: number) => call<HighlightChange>(`/api/highlight-edits/${edit}/undo`, 'POST'),
  /** Puts codes, by name, and takes them off, by key. */
  codeHighlights: (ids: number[], body: { add?: string[]; remove?: string[] }) => call<HighlightChange>('/api/highlight-codes', 'POST', { ids, ...body }),
  joins: (work: number) => call<JoinGroup[]>(`/api/works/${work}/joins`),
  joinHighlights: (work: number, groups: number[][]) => call<HighlightChange & { left: number }>(`/api/works/${work}/joins`, 'POST', { groups }),
  outbox: () => call<Outbox>('/api/highlight-queue'),
  askZotero: () => call<Outbox>('/api/highlight-queue/permission', 'POST'),
  retryHighlights: () => call<Outbox>('/api/highlight-queue/retry', 'POST'),
  chooseHighlight: (key: string, side: 'mine' | 'theirs') => call<Outbox>(`/api/highlight-queue/${key}/choose`, 'POST', { side }),
  giveUpHighlight: (key: string) => call<Outbox>(`/api/highlight-queue/${key}`, 'DELETE'),
  note: (id: number) => call<Note>(`/api/notes/${id}`),
  pageImage: (id: number, page: number, width: number) => `/api/documents/${id}/pages/${page}/image?width=${width}`,
  suggestions: (work: number, q: string) => call<Suggestion[]>(`/api/works/${work}/suggestions?${query({ q })}`),
  confirmCitation: (id: number) => call<Correction>(`/api/citations/${id}/confirm`, 'POST'),
  rejectCitation: (id: number) => call<Correction>(`/api/citations/${id}/reject`, 'POST'),
  updateCitation: (id: number, body: Partial<Cited> & { everywhere: boolean }) => call<Correction>(`/api/citations/${id}`, 'PATCH', body),
  resizeCitation: (id: number, document_id: number, start: Place, end: Place) => call<Correction>(`/api/citations/${id}/passage`, 'PUT', { document_id, start, end }),
  splitCitation: (id: number, at: Place | null) => call<Correction>(`/api/citations/${id}/split`, 'POST', { at }),
  mergeCitation: (id: number, other_id: number) => call<Correction>(`/api/citations/${id}/merge`, 'POST', { other_id }),
  createCitation: (work: number, body: Cited & { document_id: number; start: Place; end: Place }) => call<Correction>(`/api/works/${work}/citations`, 'POST', body),
  acceptSuggestion: (id: number, everywhere = false) => call<Correction>(`/api/opinions/${id}/accept`, 'POST', { everywhere }),
  dismissSuggestion: (id: number) => call<AiOpinions>(`/api/opinions/${id}/dismiss`, 'POST'),
  opinions: (work: number) => call<AiOpinions>(`/api/works/${work}/opinions`),
  ai: () => call<AiProgress>('/api/ai'),
  startAi: (work_id = 0) => call<AiProgress>('/api/ai/start', 'POST', { work_id }),
  aiModels: () => call<{ name: string; sees: boolean }[]>('/api/ai/models'),
  createFromNote: (note: number, body: Partial<Cited>) => call<Correction>(`/api/notes/${note}/citations`, 'POST', body),
  checking: (work: number) => call<Checking>(`/api/works/${work}/checking`),
  sayComment: (work: number, note: number, is_comment: boolean) => call<Checking>(`/api/works/${work}/notes/${note}/comment`, 'PUT', { is_comment }),
  setClosed: (work: number, closed: boolean) => call<Checking>(`/api/works/${work}/closed`, 'PUT', { closed }),
  /** The works that were closed, by id. */
  closed: () => call<Record<number, Closed>>('/api/closed'),
  /** What was known the last time; `lookTablet` asks. */
  tablet: () => call<Tablet>('/api/tablet'),
  lookTablet: () => call<Tablet>('/api/tablet/look', 'POST'),
  tabletProgress: () => call<TabletProgress>('/api/tablet/progress'),
  startTablet: (action: TabletAction, works: number[]) => call<TabletProgress>('/api/tablet', 'POST', { action, works }),
  tabletRequests: () => call<Asked>('/api/tablet/requests'),
  bringTabletRequests: (said: object) => call<Asked>('/api/tablet/requests', 'POST', said),
  applyTabletRequests: () => call<Asked>('/api/tablet/requests/apply', 'POST'),
  chooseTabletRequest: (id: string, side: 'tablet' | 'here') => call<Asked>(`/api/tablet/requests/${id}/choose`, 'POST', { side }),
  maxqda: (collection = '') => call<Maxqda>(`/api/maxqda?${query({ collection })}`),
  maxqdaProgress: () => call<MaxqdaProgress>('/api/maxqda/progress'),
  maxqdaProjects: () => call<{ path: string; saved_at: string }[]>('/api/maxqda/projects'),
  exportMaxqda: (works: number[], unused: boolean, collection: string) => call<MaxqdaProgress>('/api/maxqda', 'POST', { works, unused, collection }),
  openMaxqda: (id: number) => call(`/api/maxqda/${id}/open`, 'POST'),
  applyMaxqda: (id: number, project: string, in_place: boolean) => call<MaxqdaApplied>(`/api/maxqda/${id}/apply`, 'POST', { project, in_place }),
  mostCited: (q: string) => call<{ total: number; sources: CitedSummary[] }>(`/api/cited?${query({ q })}`),
  /** By any of its citations. */
  citedWork: (event: number) => call<CitedDetail>(`/api/cited/${event}`),
  correctEverywhere: (ids: number[], cited: Partial<Cited>) => call<{ edit_id: number; citations: number; works: number; example: number }>('/api/cited', 'POST', { ids, ...cited }),
  undoCorrection: (id: number) => call<Correction>(`/api/corrections/${id}/undo`, 'POST'),

  createBundle: (name: string) => call<Bundle>('/api/bundles', 'POST', { name }),
  deleteBundle: (id: number) => call(`/api/bundles/${id}`, 'DELETE'),
  putInBundle: (id: number, work_id: number, note = '') => call<Bundle>(`/api/bundles/${id}/items`, 'PUT', { work_id, note }),
  putManyInBundle: (id: number, works: number[]) => call<Bundle>(`/api/bundles/${id}/items`, 'POST', { works }),
  removeFromBundle: (id: number, workId: number) => call<Bundle>(`/api/bundles/${id}/items/${workId}`, 'DELETE'),
  exportBundle: (id: number) => call<{ name: string; markdown: string; bibtex: string }>(`/api/bundles/${id}/export`),

  /** Those with citations, whom the maps of authors can start from. */
  citingAuthors: (scope: Scope) => call<{ id: number; name: string; cites: number }[]>(`/api/universe?${query(scope)}`),
  universe: (id: number, limit: Scope) => call<Universe>(`/api/universe/${id}?${query(limit)}`),
  shared: (a: number, b: number, limit: Scope) => call<SharedUniverse>(`/api/universe/${a}/shared/${b}?${query(limit)}`),
  ledger: (source: number, target: { thinker_id: number | null; name: string }, limit: Scope) =>
    call<Ledger>(`/api/ledger/${source}?${query({ target_thinker_id: target.thinker_id, target_author_name: target.name, ...limit })}`),
  streamMemo: (body: { kind: string; source_thinker_id: number; target_thinker_id?: number | null }, on: (ev: StreamEvent) => void, signal: AbortSignal) =>
    stream('/api/memos/stream', body, on, signal),

  mapFilters: () => call<MapFilters>('/api/maps/filters'),
  mapPassages: (ids: number[]) => call<MapPassages>('/api/maps/passages', 'POST', { ids }),
  network: (scope: Scope) => call<NetworkMap>(`/api/maps/network?${query(scope)}`),
  coupling: (scope: Scope, least: number) => call<CouplingMap>(`/api/maps/coupling?${query({ ...scope, least })}`),
  groups: (scope: Scope, by: GroupBy) => call<{ groups: WorkGroup[] }>(`/api/maps/groups?${query({ ...scope, by })}`),
  apud: (scope: Scope) => call<ApudMap>(`/api/maps/apud?${query(scope)}`),
  /** The codes in the rows are those of the scope; with `each`, every code there is under them. */
  codeMatrix: (scope: Scope, by: MatrixBy, each: boolean) => call<CodeMatrix>(`/api/maps/matrix?${query({ ...scope, by, each: String(each) })}`),
  codesTogether: (scope: Scope, near: 'highlight' | 'page', each: boolean) => call<CodesTogether>(`/api/maps/together?${query({ ...scope, near, each: String(each) })}`),
  ages: (scope: Scope) => call<AgesMap>(`/api/maps/ages?${query(scope)}`),
  /** With `whole`, here and below, all the rows and not only the first. */
  crossReadings: (scope: Scope, kind: 'work' | 'primary', q: string, whole = false) => call<CrossReadings>(`/api/maps/cross?${query({ ...scope, kind, q, whole })}`),
  sources: (scope: Scope) => call<SourcesMap>(`/api/maps/sources?${query(scope)}`),
  themes: (scope: Scope, by: ThemesBy, whole = false) => call<ThemesMap>(`/api/maps/themes?${query({ ...scope, by, whole })}`),
  bookMap: (work: number, by: BookBy, split: string, limit: CitationLimit) => call<BookMap>(`/api/maps/book/${work}?${query({ by, split, ...limit })}`),
  focus: (event: number) => call<FocusMap>(`/api/maps/focus/${event}`),
  focusStart: (work_id: number) => call<{ event_id: number }>(`/api/maps/focus?${query({ work_id })}`),

  currents: () => call<CurrentNode[]>('/api/currents'),
  current: (id: number) => call<CurrentDetail>(`/api/currents/${id}`),
  createCurrent: (body: { name: string; parent_id: number | null }) => call<CurrentDetail>('/api/currents', 'POST', body),
  updateCurrent: (id: number, body: Partial<CurrentNode>) => call<CurrentDetail>(`/api/currents/${id}`, 'PATCH', body),
  deleteCurrent: (id: number) => call(`/api/currents/${id}`, 'DELETE'),
  addToCurrent: (id: number, names: string[]) => call<CurrentDetail>(`/api/currents/${id}/members`, 'POST', { names }),
  removeFromCurrent: (id: number, name: string) => call<CurrentDetail>(`/api/currents/${id}/members?${query({ name })}`, 'DELETE'),
  /** Cited authors with a name like this, and those with a work here. */
  findPeople: (q: string) => call<CitedPerson[]>(`/api/currents/people?${query({ q })}`),
  suggestedPeople: (id: number) => call<CitedPerson[]>(`/api/currents/${id}/suggestions`),
  crossCurrents: (a: number, b: number, scope: Scope) => call<CurrentsCrossed>(`/api/maps/currents?${query({ ...scope, a, b })}`),

  vocabulary: (scope: Scope, kind: VocabularyKind, by: VocabularyBy, notes: boolean) => call<Vocabulary>(`/api/vocabulary?${query({ ...scope, kind, by, notes: String(notes) })}`),
  /** Puts in the list the suggestions it does not have. */
  startVocabulary: (kind: VocabularyKind) => call(`/api/vocabulary/start?${query({ kind })}`, 'POST'),
  addVocabulary: (body: { kind: VocabularyKind; name: string; variants: string[] }) => call(`/api/vocabulary`, 'POST', body),
  updateVocabulary: (id: number, body: { kind: VocabularyKind; name: string; variants: string[] }) => call(`/api/vocabulary/${id}`, 'PUT', body),
  deleteVocabulary: (id: number) => call(`/api/vocabulary/${id}`, 'DELETE'),
  /** What these ways of writing would find, before they are saved. */
  tryVocabulary: (way: string[], notes: boolean) => call<Tried>(`/api/vocabulary/try?${query({ way, notes: String(notes) })}`),
  vocabularyPassages: (id: number, work_id: number, notes: boolean) => call<VocabularyPassages>(`/api/vocabulary/${id}/passages?${query({ work_id, notes: String(notes) })}`),

  codes: () => call<CodeTree>('/api/codes'),
  createCode: (name: string) => call<CodeTree>('/api/codes', 'POST', { name }),
  /** With `children`, the colour goes also to the codes under it. */
  describeCode: (key: string, body: { color?: string; memo?: string; children?: boolean; pinned?: boolean }) => call<CodeTree>('/api/codes', 'PATCH', { key, ...body }),
  renameCode: (key: string, to: string) => call<CodeTree>('/api/codes/rename', 'POST', { key, to }),
  /** Inside another, by its path, or at the first level, with none; with `join`, they become one with it. */
  moveCodes: (keys: string[], to: string, join: boolean) => call<CodeTree>('/api/codes/move', 'POST', { keys, to, join }),
  deleteCodes: (keys: string[]) => call<CodeTree>('/api/codes/delete', 'POST', { keys }),
  undoCode: (edit: number) => call<CodeTree>(`/api/codes/undo/${edit}`, 'POST'),
  marks: (ids: number[]) => call<CodedPassages>('/api/codes/marks', 'POST', { ids }),
  codedPassages: (question: CodeQuestion) => call<CodedPassages>('/api/codes/passages', 'POST', question),

  hypotheses: () => call<Hypothesis[]>('/api/hypotheses'),
  createHypothesis: (body: { title: string; claim: string }) => call<Hypothesis>('/api/hypotheses', 'POST', body),
  updateHypothesis: (id: number, body: Partial<Hypothesis>) => call<Hypothesis>(`/api/hypotheses/${id}`, 'PATCH', body),
  deleteHypothesis: (id: number) => call(`/api/hypotheses/${id}`, 'DELETE'),
  setEvidence: (id: number, event_id: number, side: Side | null) => call<Hypothesis>(`/api/hypotheses/${id}/evidence`, 'POST', { event_id, side }),

  /** Many highlights at once; those already there stay where they are. */
  addHighlights: (id: number, ids: number[], side: Side, origin: string) => call<{ hypothesis: Hypothesis; added: string[]; already: number }>(`/api/hypotheses/${id}/highlights`, 'POST', { ids, side, origin }),
  removeHighlights: (id: number, highlights: string[]) => call<Hypothesis>(`/api/hypotheses/${id}/highlights/remove`, 'POST', { highlights }),

  ask: (kind: AskKind, text: string, collection: string, on: (ev: StreamEvent) => void, signal: AbortSignal) => stream('/api/ask/stream', { kind, text, collection }, on, signal),
  askHistory: () => call<(Answer & { id: number; role: string })[]>('/api/ask/history'),
  clearAskHistory: () => call('/api/ask/history', 'DELETE'),

  bridge: (a: string, b: string, limit: CitationLimit, whole = false) => call<Bridge>(`/api/bridge?${query({ a, b, ...limit, whole })}`),
  coverage: (scope: Scope) => call<Coverage>(`/api/coverage?${query(scope)}`),
  gaps: (scope: Scope, whole = false) => call<Gaps>(`/api/gaps?${query({ ...scope, whole })}`),
  excerpts: (params: CodeLimit & { work_id?: number; collection?: string; q?: string; highlights: boolean; passages: boolean }) => call<Excerpts>(`/api/excerpts?${query({ ...params, highlights: String(params.highlights), passages: String(params.passages) })}`),
  /** With `cites`, the document also says what each excerpt cites. */
  exportExcerpts: async (title: string, ids: string[], cites: boolean) => (await send('/api/excerpts/export', 'POST', { title, ids, cites })).blob(),
  dissertation: () => call<Dissertation>('/api/dissertation'),
  chooseDissertation: (body: { folder?: string; order?: string[]; off?: string[]; divide?: string }) => call<Dissertation>('/api/dissertation', 'PUT', body),
  dissertationPeople: () => call<People>('/api/dissertation/people'),
  personPlaces: (key: string) => call<(ChapterPlace & { told: Told })[]>(`/api/dissertation/people/places?${query({ key })}`),
  sayOfPerson: (name: string, what: 'hidden' | 'known' | 'added', on: boolean) => call('/api/dissertation/people', 'POST', { name, what, on }),
  dissertationWords: (kind: VocabularyKind, notes: boolean) => call<ChapterWords>(`/api/dissertation/words?${query({ kind, notes: String(notes) })}`),
  dissertationWordPlaces: (id: number, chapter: string, notes: boolean) => call<{ chapter: string; places: ChapterPlace[] }[]>(`/api/dissertation/words/${id}?${query({ chapter, notes: String(notes) })}`),
  dissertationSupport: () => call<Support>('/api/dissertation/support'),
  dissertationCodes: (codes: CodeLimit, chapter: string) => call<UnusedCodes>(`/api/dissertation/support/codes?${query({ ...codes, chapter })}`),
  reviews: () => call<{ id: number; name: string; reviewed_at: string }[]>('/api/manuscripts'),
  review: (id: number) => call<Review>(`/api/manuscripts/${id}`),
  reviewChapter: (file: File) => { const form = new FormData(); form.set('file', file); return call<Review>('/api/manuscripts', 'POST', form); },
  dismissFinding: (id: number, key: string, dismissed: boolean) => call<string[]>(`/api/manuscripts/${id}/dismiss`, 'POST', { key, dismissed }),
  forgetReview: (id: number) => call(`/api/manuscripts/${id}`, 'DELETE'),

  zotero: () => call<ZoteroOverview>('/api/zotero'),
  zoteroItems: (q: string, collection: string) => call<{ total: number; items: ZoteroItem[] }>(`/api/zotero/items?${query({ q, collection })}`),
  zoteroImport: (body: { items?: string[]; collections?: string[]; reading_only: boolean }) => call<SyncResult>('/api/zotero/import', 'POST', body),
  zoteroSync: () => call<SyncResult>('/api/zotero/sync', 'POST'),
  zoteroUnfollow: (key: string) => call(`/api/zotero/collections/${key}`, 'DELETE'),
  reading: () => call<Reading>('/api/reading'),
  pauseReading: (paused: boolean) => call<Reading>('/api/reading/pause', 'POST', { paused }),
  retryReading: () => call<Reading>('/api/reading/retry', 'POST'),

  importPdf: (form: FormData) =>
    call<{ work_id: number; title: string; citation_extraction: { events_created: number } }>('/api/ingest/pdf', 'POST', form),
  importBibtex: (bibtex: string) => call<{ imported_count: number }>('/api/ingest/bibtex', 'POST', { bibtex }),
  importOpenAlex: (body: { query: string; entity_type: string; max_works: number; harvest_citations: boolean }) =>
    call<{ works_added: number; citing_edges_added: number; thinker_name: string }>('/api/ingest/openalex', 'POST', body),
  settings: () => call<Settings>('/api/settings'),
  saveSettings: (body: Partial<Settings>) => call<Settings>('/api/settings', 'POST', body),
};
