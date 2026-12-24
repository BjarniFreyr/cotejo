import { CSSProperties, ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { CodePicker } from '../codes/CodePicker';
import { openCodesWindow } from '../codes/popout';
import { find, keysOf } from '../codes/shared';
import { tr } from '../lang';
import { Appearance, useLook, usePanelsOpen } from '../reader/Appearance';
import { BareNotePanel, BesideButton, CitationPanel, CitedForm, MissingPanel } from '../reader/CitationPanel';
import { ClosingDialog } from '../reader/Closing';
import { DocumentView } from '../reader/DocumentView';
import { Held } from '../reader/Held';
import { Colors, HighlightPanel, placeLabel, onText } from '../reader/HighlightPanel';
import { ALL_MARKS, HighlightList, JoinDialog, MarkFilter, NO_CODE, WITHOUT_CODE, passes, useFollowing } from '../reader/Marks';
import { Outline, Strip } from '../reader/Overview';
import { PageBox } from '../reader/PageBox';
import type { Target } from '../reader/PdfPages';
import { ProfileFields, howItCites } from '../reader/Profile';
import { Search } from '../reader/Search';
import { Trail } from '../reader/Trail';
import { Translation } from '../reader/Translation';
import { trailOf } from './Found';
import { DivisionButtons, Opened, Second } from '../reader/Second';
import { Direction, Splitter, usePanels } from '../reader/Splitter';
import { Point, Range, before, beginningOf, citedKey, doubtsOf, forgetPages, highlightsAt, isAway, loadPage, passageOf, pageNow, plainText, refreshPage, usePassage, whatIsAt, whereLeft } from '../reader/text';
import { useZoom } from '../reader/zoom';
import { go, goInPlace, href, useRoute } from '../route';
import { IDLE, announce, tellReader, useChanges, useOrders, useTellReader } from '../sync';
import { AiSuggestion, BareNote, Checking, Citation, Cited, Correction, HIGHLIGHT_COLORS, Highlight, HighlightChange, HighlightEdit, Note, PageContent, STANCES, Undoable, WorkDetail, WorkFile, pageLabel, yearLabel, zoteroLink } from '../types';
import { Dialog, Empty, ErrorNote, Loading, Tabs, useAction, useData } from '../ui';

const LAST = 'cotejo.leitor';

export function Reader() {
  const { id } = useRoute();
  const { data, error } = useData(() => api.works({ sort: 'title', held: true }), []);
  const readable = data?.items ?? [];
  useEffect(() => {
    if (id) localStorage.setItem(LAST, id);
    else if (readable.length) goInPlace('leitor', (readable.find((w) => String(w.id) === localStorage.getItem(LAST)) ?? readable.find((w) => w.has_file) ?? readable[0]).id);
  }, [id, data]);
  // For the window of codes, which shows what is open here and asks for passages.
  useEffect(() => { tellReader(IDLE); return () => tellReader(null); }, [id]);
  useOrders((o) => {
    if (o.do !== 'open' || !o.to.startsWith('#/leitor/')) return;
    location.hash = o.to;
    window.focus();
    return '';
  });

  if (!data) return <Loading error={error} />;
  if (!id && !readable.length) return <Empty title={tr`Nenhum arquivo para ler`}>{tr`Importe um PDF ou traga uma obra do Zotero, e ela abre aqui, ao lado das citações.`}</Empty>;
  const picker = (
    <select className="input flex-1 min-w-40" aria-label={tr`Obra`} value={id} onChange={(e) => go('leitor', e.target.value)}>
      {!readable.some((w) => String(w.id) === id) && <option value={id}>{tr`Escolha uma obra`}</option>}
      {readable.map((w) => <option key={w.id} value={w.id}>{w.title} ({yearLabel(w.year)})</option>)}
    </select>
  );
  return id ? <Book key={id} id={Number(id)} picker={picker} readable={(w) => readable.some((r) => r.id === w && r.has_file)} /> : null;
}

function Book({ id, picker, readable }: { id: number; picker: ReactNode; readable: (work: number) => boolean }) {
  const { reading, outbox } = useShared();
  // Read again when the queue moves on, as this may be the work it has just finished.
  const [version, setVersion] = useState(forgetPages);
  const first = useRef(true);
  useEffect(() => { if (first.current) first.current = false; else setVersion(forgetPages()); }, [reading?.read]);
  const work = useData(() => api.work(id), [id, version]);
  const highlights = useData(() => api.highlights(id), [id, version]);
  useChanges((c) => {
    if (c.what === 'marks' && (!c.work || c.work === id)) highlights.reload();
    else if (c.what === 'citations') work.reload();
  });
  // Zotero gives, with what it receives, what it had of new in the same highlight.
  const pending = (outbox?.waiting ?? 0) + (outbox?.stuck.length ?? 0);
  const before = useRef(pending);
  useEffect(() => { if (pending < before.current) highlights.reload(); before.current = pending; }, [pending]);
  if (!work.data || !highlights.data) return <><div className="flex px-3 py-2 border-b border-line">{picker}</div><Loading error={work.error || highlights.error} /></>;
  return <Desk work={work.data} marks={highlights.data} picker={picker} readable={readable} version={version} onWork={work.set} onMarks={highlights.set} onReread={() => setVersion(forgetPages())} />;
}

const SHOW = { all: tr`Todas`, marked: tr`Nos meus destaques`, coded: tr`Nos trechos codificados`, doubtful: tr`A conferir`, suggested: tr`Com sugestão da IA`, nowhere: tr`Sem posição`, reviewed: tr`Revistas por você`, sample: tr`Amostra para o gabarito` };
type Show = keyof typeof SHOW;
/** What the address may ask to see: `#/leitor/2?f=destaques`. */
const ASKED: Record<string, Show> = { conferir: 'doubtful', destaques: 'marked', codificados: 'coded' };
/** Where a citation stays after it is checked; from the other queues it leaves. */
const STAYS: Show[] = ['all', 'reviewed', 'marked', 'coded'];
const UNDO: Record<Undoable['action'], string> = {
  confirm: tr`a confirmação`, update: tr`a correção`, resize: tr`a mudança de trecho`, split: tr`a divisão`, merge: tr`a junção`, reject: tr`a exclusão`, create: tr`a citação criada`,
};
const UNDO_MARK: Record<HighlightEdit['action'], string> = { create: tr`o destaque criado`, update: tr`a mudança no destaque`, delete: tr`a exclusão do destaque`, code: tr`a mudança nos códigos`, join: tr`a junção de destaques` };
const LAST_COLOR = 'cotejo.cor';
const DIRECTION = 'cotejo.divisao';
/** Whether a file of the works can be shown: the text of an EPUB is kept once it is read. */
const rangeIn = (written: string | null): Range | null => {
  const [a, b, c, d] = (written ?? '').split('.').map(Number);
  return a && c && b >= 0 && d > 0 ? [[a, b], [c, d]] : null;
};
const showable = (d: WorkFile) => (d.format === 'pdf' && d.found) || (d.format === 'epub' && (d.found || d.status === 'read'));
type Marks = { items: Highlight[]; undoable: HighlightEdit | null };
const looks = (h: Highlight) => [h.text, h.comment, h.color, h.kind, h.sort_index].join('|');

function Desk({ work, marks: all, picker, readable, version, onWork, onMarks, onReread }: {
  work: WorkDetail; marks: Marks; picker: ReactNode; /** Whether a work has a PDF or an EPUB. */ readable: (work: number) => boolean; version: number; onWork: (w: WorkDetail) => void; onMarks: (m: Marks) => void; onReread: () => void;
}) {
  const highlights = all.items;
  const { params } = useRoute();
  const { refresh, watchReading, review, watchReview, outbox, watchOutbox, codes, watchCodes } = useShared();
  const isDoubtful = useMemo(() => doubtsOf(work.ai), [work.ai]);
  const suggestions = useMemo(() => new Map(work.ai.suggestions.filter((s) => s.event_id).map((s) => [s.event_id, s])), [work.ai]);
  const missing = useMemo(() => work.ai.suggestions.filter((s) => s.kind === 'add'), [work.ai]);
  const absent = missing.find((s) => s.id === Number(params.get('s'))) ?? null;
  // The model may be reading this very work.
  const latest = useRef(work);
  latest.current = work;
  useEffect(() => {
    if (review?.on && work.ai.read < work.ai.total) api.opinions(work.id).then((ai) => onWork({ ...latest.current, ai }), () => {});
  }, [review?.waiting]);
  const selected = work.citations.find((c) => c.id === Number(params.get('c'))) ?? null;
  const marked = highlights.find((h) => h.id === Number(params.get('h'))) ?? null;
  // What is in the highlights: it depends on the citations, on the highlights and on what Zotero has received.
  const [checking, setChecking] = useState<Checking | null>(null);
  const waiting = (outbox?.waiting ?? 0) + (outbox?.stuck.length ?? 0);
  const asked = useRef(0);
  const settleChecking = (c: Checking) => { asked.current++; setChecking(c); };
  useEffect(() => {
    const mine = ++asked.current;
    const timer = setTimeout(() => api.checking(work.id).then((c) => mine === asked.current && setChecking(c), () => {}), checking ? 150 : 0);
    return () => clearTimeout(timer);
  }, [work.citations, highlights, waiting]);
  const inMarks = useMemo(() => {
    const inside = { marked: new Set<number>(), coded: new Set<number>() };
    for (const h of highlights) for (const c of checking?.marks[h.id]?.citations ?? []) { inside.marked.add(c); if (keysOf(h).length) inside.coded.add(c); }
    return inside;
  }, [checking, highlights]);
  const bare = useMemo(() => (checking?.notes ?? []).filter((n) => !n.is_comment), [checking]);
  const comments = (checking?.notes ?? []).filter((n) => n.is_comment);
  const lone = checking?.notes.find((n) => n.id === Number(params.get('n'))) ?? null;
  const main = work.documents.find((d) => d.is_main);
  const files = work.documents.filter((d) => d.format === 'pdf' || d.format === 'epub');
  const file = files.find((d) => d.id === (marked?.document_id ?? (Number(params.get('d')) || selected?.document_id))) ?? main ?? files[0];
  const canShow = !!file && showable(file);
  const { data: doc, error: docError } = useData(() => (canShow ? api.document(file.id) : Promise.resolve(null)), [file?.id, canShow, version]);

  // ------------------------------------------------------------- filters

  const [show, setShow] = useState<Show>(ASKED[params.get('f') ?? ''] ?? 'all');
  const [q, setQ] = useState(params.get('q') ?? '');
  const [stance, setStance] = useState('');
  const [only, setOnly] = useState<MarkFilter>(ALL_MARKS);
  const words = useMemo(() => q.toLowerCase().split(/\s+/).filter(Boolean), [q]);
  const matches = (text: string) => words.every((w) => text.toLowerCase().includes(w));
  const kinds: Record<Show, (c: Citation) => boolean> = { all: () => true, marked: (c) => inMarks.marked.has(c.id), coded: (c) => inMarks.coded.has(c.id), doubtful: isDoubtful, suggested: (c) => !c.review && suggestions.has(c.id), nowhere: (c) => !c.start_page, reviewed: (c) => !!c.review, sample: (c) => work.sample.ids.includes(c.id) };
  const citations = useMemo(
    () => work.citations.filter((c) => kinds[show](c) && (!stance || c.stance === stance) && matches(`${c.cited_author_name} ${c.cited_title} ${c.quote_passage} ${c.note_text}`)),
    [work, words, stance, show, isDoubtful, inMarks],
  );
  const marks = useMemo(() => highlights.filter((h) => passes(h, only) && matches(`${h.text} ${h.comment} ${h.tags.join(' ')}`)), [highlights, words, only]);
  const onFile = useMemo(() => citations.filter((c) => c.document_id === file?.id), [citations, file?.id]);

  // ------------------------------------------------------------- where we are

  const [tab, setTab] = useState<'citations' | 'missing' | 'bare' | 'highlights'>(params.get('s') ? 'missing' : params.get('n') ? 'bare' : marked || (!params.get('f') && !work.citations.length && highlights.length) ? 'highlights' : 'citations');
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<Target | null>(null);
  const [note, setNote] = useState<Note | null>(null);
  const [selection, setSelection] = useState<Range | null>(null);
  /** The selection being translated: another one is not, until it is asked for. */
  const [toTranslate, setTranslating] = useState<Range | null>(null);
  const translating = selection && toTranslate === selection ? toTranslate : null;
  const view = useRef<HTMLDivElement>(null);
  const [creating, setCreating] = useState(false);
  /** The note a citation is being written from, when the program read none in it. */
  const [fromNote, setFromNote] = useState<number | null>(null);
  const [mode, setMode] = useState<'edit' | 'merge' | null>(null);
  const [found, setFound] = useState<Range | null>(null);
  const [trail, setTrail] = useState(() => trailOf(work.id));
  /** A stretch of the text asked for in the address, as `t=page.offset.page.offset`: a word found in a map. */
  const pointed = useMemo(() => rangeIn(params.get('t')), [params.get('t')]);
  const held = usePassage(marked && onText(marked) && !marked.embedded ? marked : null, version);
  const goingTo = useRef<Target | 'stay' | null>(null);
  const opened = useRef<number | undefined>(undefined);
  const jump = (p: number, offset: number | null) => setTarget({ place: [p, offset] });

  const select = (c: Citation | null, to: Target | 'stay' | null = null, inPlace = false) => {
    goingTo.current = to;
    (inPlace ? goInPlace : go)('leitor', work.id, c ? { c: c.id } : { d: file?.is_main ? null : file?.id });
  };
  const selectMark = (h: Highlight, to: 'stay' | null = null, inPlace = false) => {
    goingTo.current = to;
    (inPlace ? goInPlace : go)('leitor', work.id, { h: h.id });
  };
  const showMark = (m: Highlight) => loadPage(m.document_id, m.page_num, version).then((p) => {
    const h = p.highlights.find((x) => x.id === m.id);
    setTarget({ place: [m.page_num, h?.start ?? null], y: h?.boxes?.[0]?.[1] });
  }, () => {});
  useEffect(() => {
    let mine = true;
    const to = goingTo.current;
    goingTo.current = null;
    setMode(null);
    setFromNote(null);
    if (marked) {
      setNote(null);
      setTab('highlights');
      if (!to) showMark(marked);
    } else if (selected) {
      const passage = passageOf(selected);
      if (to && to !== 'stay') setTarget(to);
      else if (!to && passage) jump(...passage[0]);
      if (!selected.note_id) setNote(null);
      else api.note(selected.note_id).then((n) => {
        if (!mine) return;
        setNote(n);
        if (!to && !passage) jump(n.start_page, n.start_pos);
      }, () => mine && setNote(null));
      if (!to && !passage && !selected.note_id) jump(selected.page_num, null);
    } else if (absent) {
      api.note(absent.note_id).then((n) => {
        if (!mine) return;
        setNote(n);
        if (n.marker_page) jump(n.marker_page, n.marker_start);
        else jump(...beginningOf(n));
      }, () => mine && setNote(null));
    } else if (lone) {
      setTab('bare');
      api.note(lone.id).then((n) => { if (mine) setNote(n); }, () => mine && setNote(null));
      if (!to) jump(lone.marker_page, lone.marker_start);
    } else {
      if (!to) setNote(null);
      const left = file && opened.current !== file.id ? whereLeft(file) : null;
      if (pointed) jump(...pointed[0]);
      else if (Number(params.get('p'))) jump(Number(params.get('p')), null);
      else if (left) setTarget(left);
      else if (opened.current !== file?.id) setTarget(null);
    }
    opened.current = file?.id;
    return () => { mine = false; };
  }, [selected?.id, selected?.note_id, marked?.id, absent?.id, lone?.id, params.get('p'), params.get('t'), file?.id]);

  const onPageClick = (content: PageContent, offset: number | null, point?: Point) => {
    const at = offset == null ? null : whatIsAt(content, offset, onFile);
    // The number that calls a note goes to the note. Anywhere else the highlights come first, and clicking again brings what is under them.
    const calls = !!at?.note && at.note.marker_page === content.page_num && at.note.marker_start <= offset! && offset! < at.note.marker_end;
    const over = showHighlights && !calls ? highlightsAt(content, offset, point).map((x) => highlights.find((h) => h.id === x.id)).filter((h) => !!h) : [];
    const here = [...over.map((h) => ({ h, c: null })), ...(at?.citations ?? []).map((c) => ({ h: null, c })), ...(at?.note ? [{ h: null, c: null }] : [])];
    if (!here.length) return setNote(selected || lone ? note : null);
    setPanel(true); // what was clicked is only told there
    const now = here.findIndex(({ h, c }) => (marked ? h === marked : c ? c === selected : !h && note?.id === at!.note!.id));
    const next = here[(now + 1) % here.length];
    if (next.h) return next.h !== marked && selectMark(next.h, 'stay');
    if (next.c) return next.c !== selected && select(next.c, 'stay');
    if (!at?.note) return;
    const to: Target | 'stay' = at.to ? { place: at.to } : 'stay';
    const cited = selected?.note_id === at.note.id ? selected : work.citations.find((c) => c.note_id === at.note.id);
    if (cited && cited.id !== selected?.id) return select(cited, to);
    if (!cited) {
      const known = checking?.notes.find((n) => n.id === at.note!.id);
      if (known) { if (known !== lone) selectBare(known, to); }
      else if (selected || marked || lone) select(null, to);
      setNote(at.note);
    }
    if (to !== 'stay') setTarget(to);
  };

  // ------------------------------------------------------------- corrections

  const { busy, error, run } = useAction();
  const latestMarks = useRef(all);
  latestMarks.current = all;
  /** A change in the highlights. It never waits for another one, or a comment could be lost. */
  const mark = (change: () => Promise<HighlightChange>, then?: (r: HighlightChange) => void) => run(async () => {
    const r = await change();
    const order = (h: Highlight) => (h.document_id === main?.id ? -1 : h.document_id);
    const coded = [...latestMarks.current.items.filter((h) => r.keys.includes(h.zotero_key)), ...r.changed].some((h) => h.tags.length);
    const items = [...latestMarks.current.items.filter((h) => !r.keys.includes(h.zotero_key)), ...r.changed]
      .sort((a, b) => order(a) - order(b) || a.page_num - b.page_num || (a.sort_index < b.sort_index ? -1 : a.sort_index > b.sort_index ? 1 : a.id - b.id));
    latestMarks.current = { items, undoable: r.undoable };
    onMarks(latestMarks.current);
    watchOutbox();
    announce({ what: 'marks', work: work.id });
    if (coded) watchCodes(); // before or after: undoing a code may leave none
    then?.(r);
  });
  // The pages on the screen follow the list, whoever changed it.
  const drawn = useRef(highlights);
  useEffect(() => {
    const old = new Map(drawn.current.map((h) => [h.id, h]));
    const stale = new Set<string>();
    const touch = (h: Highlight) => { for (const n of [h.page_num, h.page_num + 1]) stale.add(`${h.document_id}/${n}`); };
    for (const h of highlights) {
      const was = old.get(h.id);
      if (!was || looks(was) !== looks(h)) { touch(h); if (was) touch(was); }
      old.delete(h.id);
    }
    old.forEach(touch);
    drawn.current = highlights;
    for (const s of stale) { const [d, n] = s.split('/').map(Number); refreshPage(d, n, version).catch(() => {}); }
  }, [highlights]);

  const highlight = (kind: string, color = localStorage.getItem(LAST_COLOR) ?? '#ffd400', code?: string, then?: (h: Highlight) => void) => {
    if (!selection || !shown?.in_zotero || busy) return;
    localStorage.setItem(LAST_COLOR, color);
    mark(() => api.createHighlight(shown.id, { start: selection[0], end: selection[1], kind, color, codes: code ? [code] : [] }), (r) => { setSelection(null); selectMark(r.changed[0], 'stay', true); then?.(r.changed[0]); });
  };
  const changeMark = (body: Parameters<typeof api.updateHighlight>[1]) => {
    const h = marked!;
    if (body.color) localStorage.setItem(LAST_COLOR, body.color);
    return mark(() => api.updateHighlight(h.id, body), () => { if (body.passage) setSelection(null); });
  };
  const deleteMark = () => !busy && !marked!.embedded && mark(() => api.deleteHighlight(marked!.id), () => select(null, 'stay', true));
  /** The neighbour in the list; the selected highlight may have just left it, as when it gets a code. */
  const nextMark = (by: number) => {
    const at = marked ? highlights.indexOf(marked) : -1;
    const places = marks.map((h) => highlights.indexOf(h));
    return marks[by > 0 ? places.findIndex((p) => p > at) : places.findLastIndex((p) => p < at)] ?? null;
  };
  const stepMark = (by: number) => { const next = nextMark(by); if (next) selectMark(next, null, true); };

  // ------------------------------------------------------------- codes

  const [picked, setPicked] = useState<Set<number>>(new Set());
  /** What the palette is open for: some highlights, or the passage just marked. */
  const [coding, setCoding] = useState<number[] | 'selection' | null>(null);
  const [joining, setJoining] = useState<{ ids: number[] | null } | null>(null);
  const [sequence, setSequence] = useState(false);
  const lastCode = find(codes, codes?.recent[0] ?? '')?.path;
  const codesOn = (ids: number[]) => {
    const each = highlights.filter((h) => ids.includes(h.id)).map((h) => new Set(keysOf(h)));
    return new Set([...(each[0] ?? [])].filter((k) => each.every((s) => s.has(k))));
  };
  /** Its citations that nobody has checked. */
  const uncheckedIn = (h: Highlight) => (checking?.marks[h.id]?.citations ?? []).filter((id) => work.citations.some((c) => c.id === id && !c.review));
  const onward = (next: Highlight | null) => { if (next) selectMark(next, null, true); else { setSequence(false); select(null, 'stay', true); } };
  /**
   * Puts a code, or takes it off when all have it. With many, puts them all. Coding in sequence, the next highlight without a code comes up; one with
   * citations to check stays until they are.
   */
  const putCode = (ids: number[], path: string | string[], again = false) => {
    if (busy) return;
    const paths = [path].flat();
    const key = paths[0].toLowerCase();
    const off = paths.length === 1 && codesOn(ids).has(key);
    const next = sequence && !again && !off && ids.length === 1 && !uncheckedIn(highlights.find((h) => h.id === ids[0])!).length ? nextMark(1) : undefined;
    mark(() => api.codeHighlights(ids, off ? { remove: [key] } : { add: paths }), () => {
      if (!again && ids.length > 1) setPicked(new Set());
      if (next !== undefined) onward(next);
    });
  };
  const saying = useRef(0);
  /** Codes dragged from the window of codes. They are only put on, never taken off, and what is selected here stays so. */
  const dropCode = (id: number, paths: string[]) => {
    const h = highlights.find((x) => x.id === id);
    const say = (text: string) => { clearTimeout(saying.current); setCopied(text); saying.current = window.setTimeout(() => setCopied(''), 4000); };
    if (!h) return;
    if (busy) return say(tr`O Leitor ainda está gravando a mudança anterior.`);
    if (h.embedded) return say(tr`Este destaque está dentro do arquivo PDF, e só pode ser visto.`);
    const missing = paths.filter((p) => !keysOf(h).includes(p.toLowerCase()));
    const name = (missing[0] ?? paths[0]).split('/').join(' › ');
    if (!missing.length) return say(paths.length > 1 ? tr`O destaque já tem estes códigos.` : tr`O destaque já tem o código “${name}”.`);
    if (h === marked) return putCode([id], missing); // which also goes on, when coding in sequence
    mark(() => api.codeHighlights([id], { add: missing }), () => say(missing.length > 1 ? tr`${missing.length} códigos foram aplicados ao destaque.` : tr`“${name}” foi aplicado ao destaque.`));
  };
  const codeSelection = (path: string, again = false) => highlight('highlight', undefined, path, (h) => { if (again) setCoding([h.id]); });
  const openCodes = () => { if (aim && !locked) setCoding(aim); };
  const repeatCode = (path = lastCode) => {
    if (!path) return;
    if (selection) codeSelection(path);
    else if (marked && !marked.embedded && !keysOf(marked).includes(path.toLowerCase())) putCode([marked.id], path);
  };
  const startSequence = (among = marks) => {
    setOnly({ ...WITHOUT_CODE, colors: among === marks ? only.colors : [] });
    setSequence(true);
    const queue = among.filter((h) => passes(h, WITHOUT_CODE));
    const next = queue.find((h) => h.document_id === file?.id && h.page_num >= page) ?? queue[0];
    if (next) selectMark(next, null, true);
  };
  const filterMarks = (f: MarkFilter) => { setOnly(f); setPicked(new Set()); if (f.coded !== NO_CODE) setSequence(false); };
  const following1 = marked && onText(marked) && !marked.embedded ? highlights[highlights.indexOf(marked) + 1] : undefined;
  const joinable = following1 && onText(following1) && !following1.embedded && following1.document_id === marked!.document_id ? following1 : undefined;
  const join = (groups: number[][]) => mark(() => api.joinHighlights(work.id, groups).then((r) => {
    if (r.left) { setCopied(tr`${r.left} não puderam ser juntados.`); setTimeout(() => setCopied(''), 4000); }
    return r;
  }), (r) => { setJoining(null); setPicked(new Set()); if (groups.length === 1 && marked) selectMark(r.changed[0], 'stay', true); });

  const closeTranslation = useCallback(() => setTranslating(null), []);
  const [copied, setCopied] = useState('');
  const copy = (text: () => Promise<string>) => run(async () => {
    await navigator.clipboard.writeText(await text());
    setCopied(tr`Copiado.`);
    setTimeout(() => setCopied(''), 1600);
  });
  const copyWithReference = (range: Range) => copy(async () => (await api.quote(file!.id, ...range)).with_reference);
  const chosenText = () => {
    const [from, to] = selection!;
    return Promise.all(Array.from({ length: to[0] - from[0] + 1 }, (_, i) => loadPage(file!.id, from[0] + i, version))).then((contents) => plainText(contents, selection!));
  };
  const correct = (change: () => Promise<Correction>, then?: (r: Correction) => void) => !busy && run(async () => {
    const r = await change();
    const touched = new Set([...r.removed, ...r.changed.map((c) => c.id)]);
    const all = [...work.citations.filter((c) => !touched.has(c.id)), ...r.changed].sort((a, b) => a.page_num - b.page_num || a.end_pos - b.end_pos || a.id - b.id);
    onWork({ ...work, citations: all, undoable: r.undoable, ai: r.ai });
    setMode(null);
    setSelection(null);
    setCreating(false);
    setFromNote(null);
    then?.(r);
    if (all.length !== work.citations.length) refresh();
  });
  /** The neighbour in the list; the selected citation may have just left it. */
  const neighbour = (by: number) => {
    const at = selected ? work.citations.indexOf(selected) : -1;
    const places = citations.map((c) => work.citations.indexOf(c));
    const i = by > 0 ? places.findIndex((p) => p > at) : places.findLastIndex((p) => p < at);
    return citations[i] ?? null;
  };
  const step = (by: number) => { const next = neighbour(by); if (next) select(next, null, true); };
  const inHighlights = show === 'marked' || show === 'coded';
  /** What comes after dealing with the selected citation. In the highlights the ones already checked are in the list too, and are skipped. */
  const nextToCheck = () => {
    if (!inHighlights) return neighbour(1);
    const at = selected ? work.citations.indexOf(selected) : -1;
    const left = citations.filter((c) => !c.review && c !== selected);
    return left.find((c) => work.citations.indexOf(c) > at) ?? left[0] ?? null;
  };
  /** In the queue of what is to be checked, dealing with a citation brings the next one. */
  const following = (change: (id: number) => Promise<Correction>) => {
    const next = nextToCheck();
    const leaves = change === api.rejectCitation;
    correct(() => change(selected!.id), () => { if (inHighlights || !STAYS.includes(show) || leaves) select(next, null, true); });
  };
  const confirm = () => following(api.confirmCitation);
  const reject = () => following(api.rejectCitation);
  const suggestion = selected ? suggestions.get(selected.id) : undefined;
  const mistake = (c: Citation, s: AiSuggestion) => JSON.stringify([c.cited_author_name, c.cited_title, s.cited]);
  const alike = useMemo(() => (selected && suggestion
    ? work.citations.filter((c) => c.id !== selected.id && !c.review && suggestions.get(c.id)?.kind === suggestion.kind && mistake(c, suggestions.get(c.id)!) === mistake(selected, suggestion)).length : 0), [work, selected, suggestion]);
  const accept = (everywhere = false) => {
    const next = nextToCheck();
    const leaves = suggestion!.kind === 'reject';
    correct(() => api.acceptSuggestion(suggestion!.id, everywhere), () => { if (inHighlights || !STAYS.includes(show) || leaves) select(next, null, true); });
  };

  // The notes in the highlights where the program read no citation.
  const selectBare = (n?: BareNote | null, to: Target | 'stay' | null = null) => { goingTo.current = to; goInPlace('leitor', work.id, { n: n?.id }); };
  const bareAfter = (by: number) => { const list = checking?.notes ?? []; const rest = by > 0 ? list.slice(list.indexOf(lone!) + 1) : list.slice(0, list.indexOf(lone!)).reverse(); return rest.find((n) => !n.is_comment) ?? null; };
  const stepBare = (by: number) => { const next = bareAfter(by); if (next) selectBare(next); };
  const createFrom = (n: { id: number }, { everywhere: _, ...cited }: Cited & { everywhere?: boolean }, then?: (r: Correction) => void) =>
    api.createFromNote(n.id, cited).then((r) => { correct(() => Promise.resolve(r), then); });
  const sayComment = (n: BareNote, is: boolean) => !busy && run(async () => {
    const next = n === lone && is ? bareAfter(1) : undefined;
    settleChecking(await api.sayComment(work.id, n.id, is));
    if (next !== undefined) selectBare(next, next ? null : 'stay');
  });

  // The citations of the selected highlight, dealt with there. In the sequence, the last one brings the next highlight.
  const checkHere = (c: Citation, change: Promise<Correction>) => change.then((r) => {
    const next = sequence && keysOf(marked!).length && uncheckedIn(marked!).every((id) => id === c.id) ? nextMark(1) : undefined;
    correct(() => Promise.resolve(r), () => { if (next !== undefined) onward(next); });
  });

  const [closing, setClosing] = useState(false);
  const setClosed = (closed: boolean) => run(async () => { settleChecking(await api.setClosed(work.id, closed)); if (closed) setClosing(false); });

  // What only the model saw. The suggestions of a note are made again when it changes, so the next one is known by what it says.
  const selectMissing = (s?: AiSuggestion | null) => goInPlace('leitor', work.id, { s: s?.id });
  const stepMissing = (by: number) => { const next = missing[missing.indexOf(absent!) + by]; if (next) selectMissing(next); };
  const afterMissing = (now: AiSuggestion[]) => {
    const wanted = missing[missing.indexOf(absent!) + 1];
    selectMissing(wanted && now.find((s) => s.kind === 'add' && s.note_id === wanted.note_id && s.cited.cited_author_name === wanted.cited.cited_author_name && s.cited.cited_title === wanted.cited.cited_title));
  };
  const createMissing = () => correct(() => api.acceptSuggestion(absent!.id), (r) => afterMissing(r.ai.suggestions));
  const dismissMissing = () => !busy && run(async () => { const ai = await api.dismissSuggestion(absent!.id); onWork({ ...work, ai }); afterMissing(ai.suggestions); });

  const markIsLast = !!all.undoable && (!work.undoable || all.undoable.at >= work.undoable.at);
  const undoLabel = markIsLast ? UNDO_MARK[all.undoable!.action] : work.undoable && (work.undoable.works > 1 ? tr`a correção em ${work.undoable.works} obras` : UNDO[work.undoable.action]);
  const undo = () => markIsLast ? !busy && mark(() => api.undoHighlight(all.undoable!.id), (r) => { if (r.changed.length > 10) return; if (r.changed[0]) selectMark(r.changed[0], null, true); else if (marked) select(null, 'stay', true); }) : work.undoable && correct(() => api.undoCorrection(work.undoable!.id), (r) => select(r.changed[0] ?? null, null, true));
  const splitAt = selection && selected && passageOf(selected) && before(passageOf(selected)![0], selection[0]) && before(selection[0], passageOf(selected)![1]) ? selection[0] : null;
  const split = (at: Range[0] | null) => correct(() => api.splitCitation(selected!.id, at), () => setMode('edit'));

  const startReview = (which: 'doubtful' | 'marked' | 'coded') => {
    setShow(which); setQ(''); setStance(''); setTab('citations'); setClosing(false); setPanel(true);
    const queue = work.citations.filter((c) => !c.review && kinds[which](c));
    select(queue.find((c) => c.page_num >= page) ?? queue[0], null, true);
  };

  const onKey = useRef<(e: KeyboardEvent) => void>(() => {});
  onKey.current = (e) => {
    const key = e.key.toLowerCase();
    const at = e.target as HTMLElement;
    if ((e.ctrlKey || e.metaKey) && key === 'f' && shown && !at.closest('dialog')) {
      e.preventDefault();
      setAside(true);
      return void setTimeout(() => document.querySelector<HTMLInputElement>('#busca-no-texto')?.select(), 30);
    }
    // The browser would make the whole program larger, and not the page.
    const zooming = e.key === '+' || e.key === '=' ? 1 : e.key === '-' ? -1 : e.key === '0' ? 0 : null;
    if ((e.ctrlKey || e.metaKey) && !e.altKey && zooming !== null && shown && !at.closest('dialog, textarea, input:not([type=checkbox])')) {
      e.preventDefault();
      return zooming ? zoom.step(zooming) : zoom.to(1);
    }
    // The shortcuts of the QDA Codes plugin, also while writing a comment.
    if ((e.ctrlKey || e.metaKey) && e.shiftKey && !at.closest('dialog') && (key === 'e' || key === 'd' || /^Digit[1-9]$/.test(e.code))) {
      e.preventDefault();
      if (key === 'e') openCodes();
      else repeatCode(key === 'd' ? undefined : find(codes, codes?.pinned[Number(e.code.slice(5)) - 1] ?? '')?.path ?? '');
      return;
    }
    if (e.altKey || at.closest('dialog') || (key !== 'escape' && at.closest('input, textarea, select'))) return;
    if (e.ctrlKey || e.metaKey) {
      if (e.shiftKey) return;
      if (key === 'c' && selection && getSelection()?.isCollapsed !== false) copy(chosenText);
      else if (key === 'z') undo();
      else return;
    } else if (key === 'e' && !creating && (selection || marked || (picked.size && tab === 'highlights' && !selected))) openCodes();
    else if (key === 'r' && (selection || marked)) repeatCode();
    else if (key === 'j') (lone ? stepBare : absent ? stepMissing : marked ? stepMark : step)(1);
    else if (key === 'k') (lone ? stepBare : absent ? stepMissing : marked ? stepMark : step)(-1);
    else if (key === 'escape') { if (creating) setCreating(false); else if (fromNote) setFromNote(null); else if (selection) setSelection(null); else if (mode) setMode(null); else if (selected || marked || note || absent || lone) { select(null, 'stay'); setNote(null); } }
    else if (lone && key === 'e') setFromNote(lone.id);
    else if (lone && key === 'x') { if (!lone.is_comment) sayComment(lone, true); }
    else if (absent && key === 'a') createMissing();
    else if (absent && key === 'x') dismissMissing();
    else if (selection && !creating && key === 't') setTranslating(translating ? null : selection);
    else if (selection && !creating && (key === 'h' || key === 'u')) highlight(key === 'h' ? 'highlight' : 'underline');
    else if (selection && !creating && /^[1-8]$/.test(key)) highlight('highlight', Object.keys(HIGHLIGHT_COLORS)[Number(key) - 1]);
    else if (marked && !marked.embedded && /^[1-8]$/.test(key)) changeMark({ color: Object.keys(HIGHLIGHT_COLORS)[Number(key) - 1] });
    else if (marked && !marked.embedded && onText(marked) && (key === 'h' || key === 'u')) changeMark({ kind: key === 'h' ? 'highlight' : 'underline' });
    else if (marked && key === 'c') { setPanel(true); setTimeout(() => document.getElementById('comentario')?.focus(), 30); }
    else if (marked && key === 'x') deleteMark();
    else if (!selected || mode) return;
    else if (key === 'a') { if (suggestion && !selected.review) accept(); }
    else if (key === 'c') { if (selected.review !== 'confirmed') confirm(); }
    else if (key === 'e') setMode('edit');
    else if (key === 'x') reject();
    else return;
    e.preventDefault();
  };
  useEffect(() => {
    const listen = (e: KeyboardEvent) => onKey.current(e);
    addEventListener('keydown', listen);
    return () => removeEventListener('keydown', listen);
  }, []);

  // ------------------------------------------------------------- the screen

  const { aside, panel, focus, setAside, setPanel, toggle, toggleFocus } = usePanelsOpen([...params.keys()].some((k) => k !== 'd' && k !== 'p' && k !== 't'));
  const { widths, setWidth, columns, halves } = usePanels();
  const [look, setLook] = useLook();
  // The second view: what it shows, and on which side it was last.
  const [second, setSecond] = useState<Opened | null>(null);
  const [direction, setDirection] = useState<Direction>(() => (localStorage.getItem(DIRECTION) === 'below' ? 'below' : 'beside'));
  const division = second && direction;
  const divide = (to: Direction | null) => {
    if (!to) return setSecond(null);
    localStorage.setItem(DIRECTION, to);
    setDirection(to);
    if (second) return;
    const left = whereLeft(shown!); // kept a moment after the scrolling stops, so it may still be of another page
    setSecond({ document: shown!.id, work: null, target: left?.place[0] === page ? left : { place: [page, null] }, note: null });
  };
  const noteBeside = (n: Note) => setSecond({ document: n.document_id, work: null, target: { place: beginningOf(n) }, note: n });
  const workBeside = (id: number) => run(async () => {
    const { title, documents } = await api.work(id);
    const d = documents.find((x) => x.is_main && showable(x)) ?? documents.find(showable);
    if (!d) throw new Error(tr`O arquivo da obra citada não está no caminho indicado.`);
    setSecond({ document: d.id, work: { id, title }, target: whereLeft(d), note: null });
  });
  // What is being written, and what went wrong, are only shown in the panel.
  useEffect(() => { if (error || mode || fromNote || creating) setPanel(true); }, [error, mode, fromNote, creating]);
  const [showHighlights, setShowHighlights] = useState(true);
  const [rereading, setRereading] = useState(false);
  const doubtful = work.citations.filter(isDoubtful).length;
  const nowhere = work.citations.filter((c) => !c.start_page).length;
  const counts: Record<Show, number> = { all: work.citations.length, marked: work.citations.filter(kinds.marked).length, coded: work.citations.filter(kinds.coded).length, doubtful, suggested: work.citations.filter(kinds.suggested).length, nowhere, reviewed: work.citations.filter((c) => c.review).length, sample: work.citations.filter(kinds.sample).length };
  const toCheck = work.citations.filter((c) => !c.review && inMarks.marked.has(c.id)).length;
  const shown = canShow && doc?.id === file.id ? doc : null;
  const zoom = useZoom(shown?.format === 'pdf');

  /** What a code would go to now: the passage just marked, the selected highlight, or those ticked in the list. */
  const ticked = tab === 'highlights' ? marks.filter((h) => picked.has(h.id)).map((h) => h.id) : [];
  const aim: number[] | 'selection' | null = selection ? 'selection' : marked ? [marked.id] : ticked.length ? ticked : null;
  const locked = aim === 'selection' ? (shown?.in_zotero ? '' : tr`Os destaques ficam no Zotero, e este arquivo não veio de lá.`) : aim && marked?.embedded ? tr`Este destaque está dentro do arquivo PDF, e só pode ser visto.` : '';
  const aimKey = aim === 'selection' ? `${file?.id}:${selection}` : `${aim}`;
  const aimText = aim === 'selection' ? shown && plainText(pagesOf(shown.id, selection!, version), selection!) : aim && aim.length === 1 && (highlights.find((h) => h.id === aim[0])?.text || marked?.comment);
  // A citation being written keeps the passage, and the code would take it away.
  useTellReader({
    work: work.id, title: work.title, sequence, busy, error, undo: markIsLast ? { id: all.undoable!.id, label: undoLabel || '' } : null,
    aim: aim && !creating ? { key: aimKey, marks: aim === 'selection' ? 0 : aim.length, text: (aimText || '').slice(0, 300), color: aim !== 'selection' && marked ? marked.color : '', codes: aim === 'selection' ? [] : [...codesOn(aim)], locked } : null,
  });
  useOrders((o) => {
    if (o.do === 'open') {
      if (!creating) setSelection(null);
      if (marked && o.to === href('leitor', work.id, { h: marked.id })) showMark(marked);
      return;
    }
    if (busy) return tr`O Leitor ainda está gravando a mudança anterior.`;
    if (o.do === 'undo') {
      if (!markIsLast || all.undoable!.id !== o.id) return tr`Já houve outra mudança no Leitor. Desfaça por lá.`;
      undo();
      return '';
    }
    if (!aim || locked || creating || aimKey !== o.aim) return tr`O que estava selecionado mudou no Leitor. Nada foi aplicado.`;
    if (aim === 'selection') codeSelection(o.path);
    else if (codesOn(aim).has(o.path.toLowerCase()) !== o.on) putCode(aim, o.path, o.stay || aim.length > 1); // those ticked stay so, for the next code
    return '';
  });
  const [systems, setSystems] = useState<Record<string, boolean>>({});
  const reread = () => run(async () => {
    if (Object.keys(systems).length) await api.setProfile(file!.id, systems);
    await api.reextract(work.id, file!.id);
    setRereading(false);
    setSystems({});
    onReread();
    watchReading();
    watchReview();
    await refresh();
  });
  const index = selected ? citations.indexOf(selected) : -1;

  return (
    <div className="h-full flex flex-col">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2 border-b border-line">
        <button className="btn" aria-pressed={aside} onClick={() => toggle('aside')}>{tr`Sumário`}</button>
        {picker}
        {files.length > 1 && (
          <select className="input max-w-52" aria-label={tr`Arquivo`} value={file?.id} onChange={(e) => go('leitor', work.id, { d: e.target.value })}>
            {files.map((d) => <option key={d.id} value={d.id}>{d.name}{d.is_main ? tr` (o das citações)` : ''}</option>)}
          </select>
        )}
        {shown?.format === 'pdf' && <PageBox pages={shown.pages} page={page} onGo={(p) => jump(p, null)} />}
        {shown && (
          <span className="inline-flex">
            <button className="btn rounded-r-none" onClick={() => zoom.step(-1)} disabled={!zoom.canStep(-1)} aria-label={tr`Diminuir`} title={tr`Diminuir (Ctrl+−, ou Ctrl e a roda do mouse)`}>−</button>
            <button className="btn rounded-none border-x-0 w-14 px-0 tabular-nums" onClick={() => zoom.to(1)} title={tr`Voltar a 100% (Ctrl+0)`}>{Math.round(zoom.zoom * 100)}%</button>
            <button className="btn rounded-l-none" onClick={() => zoom.step(1)} disabled={!zoom.canStep(1)} aria-label={tr`Aumentar`} title={tr`Aumentar (Ctrl++, ou Ctrl e a roda do mouse)`}>+</button>
          </span>
        )}
        {shown?.format === 'pdf' && <button className="btn" aria-pressed={zoom.fit} onClick={zoom.toggleFit} title={tr`A página ocupa toda a coluna, e acompanha quando ela muda de largura`}>{tr`Ajustar à largura`}</button>}
        {shown && <Appearance look={look} onLook={setLook} epub={shown.format === 'epub'} focus={focus} onFocus={toggleFocus} />}
        {shown && <DivisionButtons value={division} onChange={divide} />}
        <button className="btn" disabled={!undoLabel || busy} onClick={undo} title={undoLabel ? tr`Desfazer ${undoLabel} (Ctrl+Z)` : tr`Nada para desfazer`}>{tr`Desfazer`}</button>
        {inMarks.marked.size > 0 && <button className="btn btn-primary" disabled={!toCheck} onClick={() => startReview('marked')} title={tr`Uma de cada vez, só as citações que caem nos seus destaques`}>{tr`Conferir nos destaques ${toCheck || ''}`}</button>}
        <button className={`btn ${inMarks.marked.size ? '' : 'btn-primary'}`} disabled={!doubtful} onClick={() => startReview('doubtful')} title={tr`Uma de cada vez, só as citações em que o programa tem dúvida`}>{tr`Conferir dúvidas ${doubtful || ''}`}</button>
        {checking && highlights.length > 0 && <button className="btn" onClick={() => setClosing(true)} title={checking.closing.reopened && tr`Reabriu: ${checking.closing.reopened}`}>{!checking.closing.closed_at ? tr`Fechar a obra` : checking.closing.reopened ? tr`Obra reaberta` : tr`✓ Obra fechada`}</button>}
        <button className="btn" onClick={() => openCodesWindow()} title={tr`A árvore de códigos em uma janela ao lado, para codificar o que está selecionado aqui sem cobrir a página`}>{tr`Códigos em janela`}</button>
        <button className="btn" aria-pressed={panel} onClick={() => toggle('panel')} title={panel ? tr`Esconder as citações e os destaques, para só ler` : tr`Mostrar as citações e os destaques`}>{tr`Painel`}</button>
      </div>

      {trail && <Trail trail={trail} page={page} onClose={() => setTrail(null)} />}
      <div className="flex-1 min-h-0 grid max-lg:overflow-y-auto lg:grid-cols-(--columns)" style={{ '--columns': columns(aside, panel, division), '--left': `${widths.left}px`, '--right': `${widths.right}px` } as CSSProperties}>
        {aside && (
          <div className="flex flex-col min-h-0 min-w-0 max-lg:h-80">
            {shown ? (
              <Search doc={shown} page={page} onFound={(r) => { setFound(r); if (r) jump(...r[0]); }}>
                <Outline doc={shown} citations={onFile} page={page} onGo={jump} />
              </Search>
            ) : <div className="flex-1" />}
            <div className="border-t border-line p-3 space-y-2">
              <input className="input w-full" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Filtrar por autor, obra ou texto`} aria-label={tr`Filtrar`} />
              <select className="input w-full" aria-label={tr`Quais citações`} value={show} onChange={(e) => setShow(e.target.value as Show)}>
                {(Object.keys(SHOW) as Show[]).map((k) => <option key={k} value={k}>{SHOW[k]} ({counts[k]})</option>)}
              </select>
              <select className="input w-full" aria-label={tr`Atitude`} value={stance} onChange={(e) => setStance(e.target.value)}>
                <option value="">{tr`Qualquer atitude`}</option>
                {Object.entries(STANCES).map(([k, s]) => <option key={k} value={k}>{s.label}</option>)}
              </select>
              {shown?.profile && <button className="link text-xs text-left" onClick={() => setRereading(true)}>{howItCites(shown.profile)}</button>}
              {review?.on && work.ai.read < work.ai.total && (
                <p className="text-xs text-muted">{tr`A IA leu ${work.ai.read} das ${work.ai.total} notas desta obra.`} <button className="link" onClick={() => api.startAi(work.id).then(watchReview, () => {})}>{tr`Ler esta primeiro`}</button></p>
              )}
              {highlights.length > 0 && <label className="flex gap-2 text-xs text-muted"><input type="checkbox" checked={showHighlights} onChange={(e) => setShowHighlights(e.target.checked)} />{tr`Mostrar meus destaques`}</label>}
            </div>
          </div>
        )}
        {aside && <Splitter side="left" width={widths.left} second={division} onChange={setWidth} />}

        <div className="flex flex-col min-h-0 min-w-0 max-lg:h-[70vh]">
          {file && canShow && (file.status !== 'read' || (!!work.reading_only && !!file.is_main)) && (
            <p className="text-xs text-muted px-3 py-2 border-b border-line">
              {file.is_main ? whyNoCitations(work, file) : tr`As citações desta obra vêm de outro arquivo.`}{' '}
              {file.status !== 'reading' && <button className="link" onClick={() => setRereading(true)}>{tr`Ler as citações deste arquivo`}</button>}
            </p>
          )}
          <div className="flex-1 min-h-0 grid" style={halves(division)}>
          <div ref={view} className="relative flex flex-col min-h-0 min-w-0">
          {shown ? (
            <DocumentView key={shown.id} doc={shown} version={version} look={look} citations={onFile} isDoubtful={isDoubtful} selected={selected?.document_id === shown.id ? selected : null} note={note?.document_id === shown.id ? note : null}
              passage={selected?.document_id === shown.id ? passageOf(selected) : held} found={found ?? pointed} target={target} selection={selection} showHighlights={showHighlights} marked={marked?.id ?? null} zoom={zoom.zoom} fit={zoom.fit} onZoom={zoom.by} onFits={zoom.setFits} onPageChange={setPage}
              onSelection={(s) => { setSelection(s); if (!s) setCreating(false); }} onClick={onPageClick} onCode={dropCode}
              onResize={(r) => marked ? changeMark({ passage: { start: r[0], end: r[1] } }) : correct(() => api.resizeCitation(selected!.id, shown.id, ...r))} />
          ) : canShow ? <Loading error={docError} /> : <NoPages work={work} file={file} />}
          {!panel && selection && shown && (
            <div className="absolute bottom-12 left-1/2 -translate-x-1/2 z-20 card shadow-lg px-3 py-2 flex items-center gap-2" role="group" aria-label={tr`Trecho marcado`}>
              {shown.in_zotero && <><Colors disabled={busy} onPick={(c) => highlight('highlight', c)} /><button className="btn btn-primary" disabled={busy} onClick={() => setCoding('selection')}>{tr`Codificar`}</button></>}
              <button className="btn" aria-pressed={!!translating} onClick={() => setTranslating(translating ? null : selection)} title={tr`Traduzir o trecho (tecla T)`}>{tr`Traduzir`}</button>
              <button className="btn" onClick={() => setPanel(true)} title={tr`Sublinhar, copiar com referência, criar citação`}>{tr`Abrir o painel`}</button>
            </div>
          )}
          </div>
          {second && <Splitter key={direction} side={direction} width={widths[direction]} onChange={setWidth} />}
          {second && <Second opened={second} version={version} look={look} showHighlights={showHighlights} onClose={() => setSecond(null)} />}
          </div>
        </div>

        {panel && <Splitter side="right" width={widths.right} second={division} onChange={setWidth} />}
        {panel && <aside className="flex flex-col min-h-0 min-w-0 max-lg:h-[70vh]">
          {selection && shown && (
            <Selected doc={shown.id} version={version} range={selection}>
              {creating ? (
                <CitedForm work={work.id} onCancel={() => setCreating(false)} onSave={({ everywhere: _, ...cited }) =>
                  api.createCitation(work.id, { ...cited, document_id: shown.id, start: selection[0], end: selection[1] }).then((r) => { correct(() => Promise.resolve(r), () => { setTab('citations'); select(r.changed[0], 'stay'); }); })} />
              ) : (
                <>
                {shown.in_zotero ? (
                  <div className="flex flex-wrap items-center gap-2 mb-3">
                    <Colors disabled={busy} onPick={(c) => highlight('highlight', c)} />
                    <button className="btn" disabled={busy} onClick={() => highlight('underline')} title={tr`Com a última cor usada (tecla U)`}>{tr`Sublinhar`}</button>
                    <button className="btn btn-primary" disabled={busy} onClick={() => setCoding('selection')} title={tr`Destaca com a última cor usada e aplica um código (tecla E)`}>{tr`Codificar`}</button>
                  </div>
                ) : <p className="text-xs text-muted mb-3">{tr`Os destaques ficam no Zotero, e este arquivo não veio de lá.`}</p>}
                <div className="flex flex-wrap gap-1.5">
                  <button className="btn" disabled={busy} onClick={() => copyWithReference(selection)} title={tr`Ctrl+C copia só o texto`}>{tr`Copiar com referência`}</button>
                  <button className="btn" aria-pressed={!!translating} onClick={() => setTranslating(translating ? null : selection)} title={tr`Traduzir o trecho (tecla T)`}>{tr`Traduzir`}</button>
                  {marked && !marked.embedded && onText(marked) && <button className="btn" disabled={busy} onClick={() => changeMark({ passage: { start: selection[0], end: selection[1] } })}>{tr`Usar como trecho deste destaque`}</button>}
                  <button className="btn" onClick={() => setCreating(true)}>{tr`Nova citação`}</button>
                  {selected && <button className="btn" disabled={busy} onClick={() => correct(() => api.resizeCitation(selected.id, shown.id, ...selection))}>{tr`Usar como trecho desta citação`}</button>}
                  {splitAt && <button className="btn" disabled={busy} onClick={() => split(splitAt)}>{tr`Dividir a partir daqui`}</button>}
                  <button className="btn" onClick={() => setSelection(null)}>{tr`Cancelar`}</button>
                </div>
                </>
              )}
            </Selected>
          )}
          {selected && !creating ? (
            <CitationPanel work={work} citation={selected} note={note?.id === selected.note_id ? note : null} citations={citations} position={index < 0 ? tr`fora do filtro (${citations.length})` : tr`${index + 1} de ${citations.length}`}
              suggestion={suggestion} agreed={work.ai.agrees.includes(selected.id)} alike={alike} onAccept={accept}
              mode={mode} busy={busy} error={error} onMode={setMode} onSelect={(c) => select(c, c ? null : 'stay')} onStep={step} onConfirm={confirm} onReject={reject} onSplit={() => split(null)}
              onNoteBeside={noteBeside} onWorkBeside={selected.cited_work_id && selected.cited_work_id !== work.id && readable(selected.cited_work_id) ? () => workBeside(selected.cited_work_id!) : undefined}
              onMerge={(o) => correct(() => api.mergeCitation(selected.id, o.id))}
              onShow={(what) => what === 'passage' ? jump(selected.start_page, selected.start_pos) : what === 'note' ? jump(...beginningOf(note!)) : jump(note!.marker_page, note!.marker_start)}
              onSave={(body) => api.updateCitation(selected.id, body).then((r) => {
                const next = nextToCheck();
                correct(() => Promise.resolve(r), () => { if (inHighlights || !STAYS.includes(show)) select(next, null, true); });
              })} />
          ) : marked && !creating ? (
            <HighlightPanel key={marked.id} highlight={marked} file={files.find((d) => d.id === marked.document_id) ?? work.documents.find((d) => d.id === marked.document_id)!} busy={busy} error={error}
              position={marks.includes(marked) ? tr`${marks.indexOf(marked) + 1} de ${marks.length}` : tr`fora do filtro (${marks.length})`}
              onChange={(body) => changeMark(body)} onDelete={deleteMark} onList={() => { setSequence(false); select(null, 'stay'); }} onStep={stepMark} onShow={() => showMark(marked)}
              codes={codes} last={lastCode} onCode={() => setCoding([marked.id])} onUncode={(key) => mark(() => api.codeHighlights([marked.id], { remove: [key] }))} onRepeat={() => repeatCode()}
              onJoinNext={joinable && (() => setJoining({ ids: [marked.id, joinable.id] }))}
              onCopy={() => copy(async () => (held ? (await api.quote(marked.document_id, ...held)).with_reference : marked.text))}>
              <Held work={work.id} citations={work.citations.filter((c) => checking?.marks[marked.id]?.citations.includes(c.id))} bare={bare.filter((n) => checking?.marks[marked.id]?.missed.includes(n.id))} suggestions={suggestions}
                same={(c) => work.citations.filter((o) => o.id !== c.id && citedKey(o) === citedKey(c)).length} busy={busy}
                onConfirm={(c) => !busy && run(() => checkHere(c, api.confirmCitation(c.id)))} onReject={(c) => !busy && run(() => checkHere(c, api.rejectCitation(c.id)))}
                onSave={(c, body) => checkHere(c, api.updateCitation(c.id, body))} onCreate={createFrom} onComment={(n) => sayComment(n, true)} />
            </HighlightPanel>
          ) : lone && !creating ? (
            <BareNotePanel work={work.id} bare={lone} note={note?.id === lone.id ? note : null} position={lone.is_comment ? tr`só comentário` : tr`${bare.indexOf(lone) + 1} de ${bare.length}`} busy={busy} error={error}
              creating={fromNote === lone.id} onCreating={(on) => setFromNote(on ? lone.id : null)} onStep={stepBare} onClose={() => selectBare(null, 'stay')} format={file?.format} onNoteBeside={noteBeside} onComment={(is) => sayComment(lone, is)}
              onShow={(what) => what === 'note' ? jump(...beginningOf(note!)) : jump(lone.marker_page, lone.marker_start)}
              onCreate={(body) => { const next = bareAfter(1); return createFrom(lone, body, () => selectBare(next, next ? null : 'stay')); }} />
          ) : absent && !creating ? (
            <MissingPanel suggestion={absent} note={note?.id === absent.note_id ? note : null} position={tr`${missing.indexOf(absent) + 1} de ${missing.length}`} busy={busy} error={error}
              onStep={stepMissing} onClose={() => selectMissing(null)} onAccept={createMissing} onDismiss={dismissMissing} format={file?.format} onNoteBeside={noteBeside}
              onShow={(what) => what === 'note' ? jump(...beginningOf(note!)) : jump(note!.marker_page, note!.marker_start)} />
          ) : !creating && (
            <>
              <ErrorNote>{error}</ErrorNote>
              {note && (
                <div className={`p-3 border-b border-line overflow-y-auto shrink-0 ${fromNote === note.id ? 'max-h-[75%]' : 'max-h-48'}`}>
                  <p className="text-xs text-muted mb-1">{tr`Nota ${note.number === '?' ? tr`sem número legível` : note.number}. Nenhuma citação foi lida nela.`}</p>
                  <p className="text-xs mb-2">{note.text}</p>
                  {isAway(note, file?.format) && <p className="mb-2"><BesideButton onClick={() => noteBeside(note)} /></p>}
                  {fromNote === note.id ? <CitedForm key={note.id} work={work.id} about={note.text.slice(0, 120)} onCancel={() => setFromNote(null)} onSave={(body) => createFrom(note, body, (r) => select(r.changed[0], 'stay'))} />
                    : <button className="btn" onClick={() => setFromNote(note.id)}>{tr`Criar citação…`}</button>}
                </div>
              )}
              <div className="px-3 py-2 border-b border-line">
                <Tabs value={tab} onChange={setTab} options={{ citations: tr`Citações (${citations.length})`, ...(missing.length || tab === 'missing' ? { missing: tr`Só a IA viu (${missing.length})` } : {}), ...(checking?.notes.length || tab === 'bare' ? { bare: tr`Sem citação (${bare.length})` } : {}), highlights: tr`Meus destaques (${marks.length})` } as Record<typeof tab, string>} />
              </div>
              {tab === 'missing' ? (
                <div className="overflow-y-auto flex-1">
                  {!missing.length && <p className="text-muted p-4">{tr`Não há mais nenhuma citação que só a IA tenha visto nesta obra.`}</p>}
                  {missing.map((s) => (
                    <a key={s.id} className="row block border-b border-line px-3 py-2 rounded-none" href={href('leitor', work.id, { s: s.id })}>
                      <span className="block font-medium truncate">{s.cited.cited_author_name}</span>
                      <span className="block text-xs text-muted truncate">{s.cited.cited_title}{s.cited.cited_year ? `, ${s.cited.cited_year}` : ''}</span>
                    </a>
                  ))}
                </div>
              ) : tab === 'bare' ? (
                <div className="overflow-y-auto flex-1">
                  <p className="text-xs text-muted px-3 py-2 border-b border-line">{bare.length ? tr`Notas chamadas nos seus destaques em que nenhuma citação foi reconhecida. Podem ser só comentário.` : tr`Não há mais nenhuma nota para ver nos seus destaques.`}</p>
                  {bare.map((n) => <BareRow key={n.id} work={work.id} note={n} />)}
                  {comments.length > 0 && <details><summary className="text-xs text-muted px-3 py-2">{tr`Só comentário (${comments.length})`}</summary>{comments.map((n) => <BareRow key={n.id} work={work.id} note={n} />)}</details>}
                </div>
              ) : tab === 'citations' ? (
                <CitationList work={work} citations={citations} page={page} isDoubtful={isDoubtful}>
                  {!citations.length && <p className="text-muted p-4">{work.citations.length ? (show === 'doubtful' && !doubtful ? tr`Não há mais nada para conferir nesta obra.` : inHighlights && !counts[show] ? tr`Nenhuma citação cai nesses trechos.` : tr`Nenhuma citação com esse filtro.`) : whyNoCitations(work, main)}</p>}
                </CitationList>
              ) : (
                <HighlightList work={work} all={highlights} marks={marks} doc={file?.id} page={page} q={q} onQuery={setQ} filter={only} onFilter={filterMarks} picked={picked} onPicked={setPicked}
                  busy={busy} onCode={setCoding} onDropCode={dropCode} onSequence={() => startSequence()} onJoin={(ids) => setJoining({ ids: ids ?? null })}>
                  {!marks.length && <p className="text-muted p-4">{highlights.length ? tr`Nenhum destaque com esse filtro.` : work.zotero_key ? tr`Nenhum destaque ainda. Marque um trecho na página e escolha uma cor.` : tr`Os destaques ficam no Zotero, e esta obra não veio de lá.`}</p>}
                </HighlightList>
              )}
            </>
          )}
        </aside>}
      </div>
      <p role="status" className={copied ? 'fixed bottom-14 left-1/2 -translate-x-1/2 card px-4 py-2 z-20' : 'sr-only'}>{copied}</p>
      {translating && shown && <Translation key={String(translating)} doc={shown.id} range={translating} view={view} onClose={closeTranslation} />}
      {shown && <Strip doc={shown} citations={onFile} selected={selected} page={page} onGo={jump} />}

      {coding && (
        <CodePicker several applied={coding === 'selection' ? undefined : codesOn(coding)} onClose={() => setCoding(null)}
          title={coding === 'selection' ? tr`Codificar o trecho` : coding.length === 1 ? tr`Codificar o destaque` : tr`Codificar ${coding.length} destaques`}
          onPick={(path, again) => { if (!again) setCoding(null); if (coding === 'selection') codeSelection(path, again); else putCode(coding, path, again); }} />
      )}
      {joining && (
        <JoinDialog work={work.id} given={joining.ids && highlights.filter((h) => joining.ids!.includes(h.id))} page={page} doc={file?.id} version={version} busy={busy} error={error} onJoin={join} onClose={() => setJoining(null)} />
      )}

      {closing && checking && (
        <ClosingDialog checking={checking} unchecked={work.citations.filter((c) => !c.review).length - checking.closing.pending.length} busy={busy} error={error} onClose={() => setClosing(false)} onClosed={setClosed}
          onSequence={() => { setClosing(false); setPanel(true); setQ(''); setTab('highlights'); startSequence(highlights.filter((h) => checking.closing.uncoded.includes(h.id))); }}
          onCheck={() => startReview('coded')} onBare={() => { setClosing(false); setPanel(true); setTab('bare'); selectBare(null, 'stay'); }} />
      )}

      {rereading && file && (
        <Dialog title={shown?.profile ? tr`Como esta obra cita` : tr`Ler as citações deste arquivo?`} onClose={() => { setRereading(false); setSystems({}); }}>
          <p>{work.citations.length ? tr`As citações atuais desta obra são substituídas pelas deste arquivo. As que você confirmou ou corrigiu ficam.` : tr`O programa vai procurar as notas e as citações no texto.`}</p>
          {shown?.profile && <ProfileFields profile={shown.profile} said={systems} onChange={setSystems} />}
          <ErrorNote>{error}</ErrorNote>
          <button className="btn btn-primary mt-4" disabled={busy} onClick={reread}>{busy ? tr`Lendo…` : shown?.profile ? tr`Ler de novo` : tr`Ler`}</button>
        </Dialog>
      )}
    </div>
  );
}

function whyNoCitations(work: WorkDetail, main?: WorkFile) {
  if (!main) return tr`As citações são lidas de PDF ou de EPUB, e esta obra não tem nenhum dos dois.`;
  if (work.reading_only && main.status !== 'error') return tr`Esta obra está no acervo só para leitura: as citações não foram extraídas.${main.status === 'read' ? '' : tr` O texto dela ainda está na fila para ser lido.`}`;
  if (main.status === 'pending') return tr`As citações desta obra ainda não foram lidas: ela está na fila.`;
  if (main.status === 'reading') return tr`As citações desta obra estão sendo lidas agora.`;
  if (main.status === 'error') return tr`As citações não foram lidas. ${main.error}`;
  return tr`Nenhuma citação foi encontrada nesta obra.`;
}

function NoPages({ work, file }: { work: WorkDetail; file?: WorkFile }) {
  if (file) return <Empty title={tr`Arquivo não encontrado`}>{tr`O arquivo não está no caminho indicado. As citações e os destaques continuam ao lado.`}</Empty>;
  return (
    <Empty title={tr`Esta obra não tem PDF nem EPUB`}>
      {work.documents.length ? work.documents.filter((d) => d.zotero_key).map((d) => <a key={d.id} className="btn" href={zoteroLink(d)}>{tr`Abrir o ${d.format.toUpperCase()} no Zotero`}</a>) : tr`Só a referência está no acervo.`}
    </Empty>
  );
}

/** The pages of a range that were already fetched. */
const pagesOf = (doc: number, range: Range, version: number) =>
  Array.from({ length: range[1][0] - range[0][0] + 1 }, (_, i) => pageNow(doc, range[0][0] + i, version)).filter((p) => !!p);

/** What the user has just marked on the page. */
function Selected({ doc, version, range, children }: { doc: number; version: number; range: Range; children: ReactNode }) {
  const contents = pagesOf(doc, range, version);
  return (
    <div className="p-3 border-b border-line bg-raised/50 overflow-y-auto max-h-full">
      <p className="text-xs text-muted mb-1">{tr`Trecho marcado`}</p>
      <p className="quote line-clamp-4 mb-3">{plainText(contents, range)}</p>
      {children}
    </div>
  );
}

const BareRow = ({ work, note: n }: { work: number; note: BareNote }) => (
  <a className="row block border-b border-line px-3 py-2 rounded-none" href={href('leitor', work, { n: n.id })}>
    <span className="block font-medium">{tr`Nota ${n.number}`}</span>
    <span className="text-xs text-muted line-clamp-2">{n.text}</span>
  </a>
);

let lastSeen = 0;

function CitationList({ work, citations, page, isDoubtful, children }: { work: WorkDetail; citations: Citation[]; page: number; isDoubtful: (c: Citation) => boolean; children: ReactNode }) {
  const list = useFollowing(citations, page, lastSeen);
  return (
    <div ref={list} className="overflow-y-auto flex-1">
      {children}
      {citations.map((c) => (
        <a key={c.id} data-id={c.id} className="row block border-b border-line px-3 py-2 rounded-none" style={{ contentVisibility: 'auto', containIntrinsicSize: 'auto 54px' }}
          href={href('leitor', work.id, { c: c.id })} onClick={() => { lastSeen = c.id; }}>
          <span className="flex gap-2 items-baseline">
            <span className="font-medium flex-1 truncate">{c.cited_author_name || tr`Autor não identificado`}</span>
            <span className="text-muted text-xs whitespace-nowrap max-w-32 truncate">{pageLabel(c)}</span>
          </span>
          <span className="flex gap-2 text-xs text-muted">
            <span className="truncate flex-1">{c.cited_title}{c.cited_year ? `, ${c.cited_year}` : ''}</span>
            <span className="whitespace-nowrap">{[c.review ? tr`revista` : isDoubtful(c) && tr`a conferir`, !c.start_page && tr`sem posição`].filter(Boolean).join(' · ')}</span>
          </span>
        </a>
      ))}
    </div>
  );
}
