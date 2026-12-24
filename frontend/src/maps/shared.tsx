import { ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import * as d3 from 'd3';
import { api } from '../api';
import { useShared } from '../App';
import { CodeChoice } from '../codes/CodeChoice';
import { listOf } from '../codes/shared';
import { EvidenceButton } from '../components/Evidence';
import { WHOLE } from '../focus';
import { tr, trn } from '../lang';
import { go, goInPlace, href, useRoute } from '../route';
import { Row, saveCsv } from '../csv';
import { CitationLimit, CodeLimit, CurrentNode, MapPassage, MapPassages, MapWork, pageLabel, Reviewed, Scope, STANCES, yearLabel } from '../types';
import { ErrorNote, Loading, Stance, useAction, useData } from '../ui';

export const BLUE = '#338ced';
export const ORANGE = '#e76624';
export const INK = '#e8ecf3';
export const MUTED = '#98a2b5';
export const LINE = '#272d3b';
export const SURFACE = '#11141a';

/** More is lighter, on the dark surface. */
export const shade = (max: number) => {
  const color = d3.scaleSequentialSqrt(d3.interpolateRgbBasis(['#17335c', '#1757ac', '#2370cd', '#519ced', '#9dc8f7'])).domain([1, Math.max(2, max)]);
  return (n: number) => color(n);
};
export const inkOn = (color: string) => (d3.lab(color).l > 55 ? SURFACE : INK);

const SUFFIXES = /^(jr\.?|sr\.?|júnior|junior|filho|neto|sobrinho|i{2,3})$/i;
export const surname = (author: string) => {
  const words = author.replace(',', '').split(' ').filter(Boolean);
  return words.length > 2 && SUFFIXES.test(words[words.length - 1]) ? words.slice(-2).join(' ') : words[words.length - 1] ?? '';
};
export const cut = (s: string, n: number) => (s.length <= n ? s : `${s.slice(0, n - 1).trimEnd()}…`);
export const shortWork = (w: MapWork) => `${surname(w.author) || cut(w.title, 18)} ${yearLabel(w.year)}`;
/** For what is taken away, where there is room for all of it. */
export const fullWork = (w: MapWork) => `${w.author || tr`Sem autor`}, ${w.title}${w.year ? ` (${w.year})` : ''}`;
export const times = (n: number, one = tr`citação`, many = tr`citações`) => `${n} ${n === 1 ? one : many}`;

/** The state of a map lives in the address, also for the lists of the dissertation. What is chosen in it is not a step for the back button. */
export function useMap() {
  const { area, id, params } = useRoute();
  const change = (values: Record<string, string | number | null>, step = false) => (step ? go : goInPlace)(area, id, { ...Object.fromEntries(params), ...values });
  return { params, chosen: params.get('s') ?? '', change, choose: (s: string | null) => change({ s }) };
}

export function useWidth<T extends HTMLElement>() {
  const [width, setWidth] = useState(0);
  const watching = useRef<ResizeObserver | null>(null);
  const ref = useCallback((el: T | null) => {
    watching.current?.disconnect();
    if (!el) return;
    watching.current = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)));
    watching.current.observe(el);
  }, []);
  return [ref, width] as const;
}

/** A map and, beside it, what was chosen in it. */
export function WithPanel({ children, panel }: { children: ReactNode; panel: ReactNode }) {
  const { chosen } = useMap();
  const aside = useRef<HTMLElement>(null);
  // In a narrow window the panel is below the map, where nobody would see it change.
  useEffect(() => {
    if (chosen && aside.current!.getBoundingClientRect().top > innerHeight * 0.7) aside.current!.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [chosen]);
  return (
  <div className="grid xl:grid-cols-[minmax(0,1fr)_400px] gap-4 items-start">
    {children}
    <aside ref={aside} className="card p-4 xl:sticky xl:top-4 xl:max-h-[calc(100vh-175px)] overflow-y-auto min-w-0">{panel}</aside>
  </div>
  );
}

/** What the mouse or the keyboard is on, in a fixed place, so that it never covers the map. */
export const Hint = ({ children, action }: { children: ReactNode; action?: ReactNode }) => (
  <div className="flex items-start gap-3 text-xs text-muted min-h-8 px-3 py-2 border-b border-line"><p className="flex-1 min-w-0" aria-live="polite">{children}</p>{action}</div>
);

/** How much of what is on the screen the user has checked, so that a map is not taken for more than it is. */
export function Checked({ of: { citations, checked }, className = 'mt-2' }: { of: Reviewed; className?: string }) {
  const { reviewed } = useCitationLimit();
  if (!citations) return null;
  const percent = Math.round((100 * checked) / citations);
  return (
    <p className={`text-xs text-muted ${className}`}>
      {reviewed ? tr`Só aparecem aqui citações que você conferiu: ${citations}.` : !checked ? tr`Você ainda não conferiu nenhuma das ${times(citations)} que aparecem aqui: tudo está como o programa leu.`
        : checked === citations ? tr`Você conferiu todas as citações que aparecem aqui.`
          : tr`Você conferiu ${checked} das ${times(citations)} que aparecem aqui (${percent || tr`menos de 1`}%). As outras estão como o programa leu.`}
    </p>
  );
}

// --------------------------------------------------------------------------- filters

/** The codes a map is limited to, in the address: a code in each line, and whether they are crossed. */
export const CODE_PARAMS = ['codigo', 'combina'];
/** The same, with what is asked of the citations themselves. */
export const CITATION_PARAMS = [...CODE_PARAMS, 'conferidas', 'atitude'];
const SCOPED = ['colecao', 'corrente', 'de', 'ate', ...CITATION_PARAMS];

export function useCodeLimit(): CodeLimit {
  const { params } = useRoute();
  const code = listOf(params.get('codigo'));
  return code.length ? { code, match: code.length > 1 && params.get('combina') === 'e' ? 'and' : undefined } : {};
}
export function useCitationLimit(): CitationLimit {
  const { params } = useRoute();
  const stance = params.get('atitude') ?? '';
  return { ...useCodeLimit(), reviewed: !!params.get('conferidas') || undefined, stance: stance in STANCES ? stance : undefined };
}
export const codeParams = ({ code, match }: CodeLimit) => ({ codigo: code?.join('\n') || null, combina: match ? 'e' : null });
/** To load again only when the codes change. */
export const codeKey = ({ code = [], match }: CodeLimit) => [match ?? '', ...code].join('\n');
export const citationParams = (limit: CitationLimit) => ({ ...codeParams(limit), conferidas: limit.reviewed ? 1 : null, atitude: limit.stance || null });
export const citationKey = (limit: CitationLimit) => [limit.reviewed ?? '', limit.stance ?? '', codeKey(limit)].join('|');
/** Whether some citations are left out. */
export const isLimited = (limit: Scope) => !!(limit.code || limit.reviewed || limit.stance || limit.collection);
/** What the highlights must have, in a sentence. */
export const theseCodes = ({ code = [], match }: CodeLimit) => (code.length < 2 ? tr`este código` : match ? tr`todos estes códigos` : tr`algum destes códigos`);
/** The title of a map that came empty. */
export const nothingWith = (limit: Scope) => tr`Nada com ${limit.reviewed || limit.stance || limit.collection ? tr`estes filtros` : theseCodes(limit)}`;

/** The collection a screen shows: that of its address or, when it says none, the focus of the library. Empty for all the works. */
export function useCollection(): string {
  const { focus } = useShared();
  const asked = useRoute().params.get('colecao');
  return asked === WHOLE ? '' : asked || focus?.key || '';
}

export function useScope(): Scope {
  const { params } = useRoute();
  return {
    ...useCitationLimit(), collection: useCollection(), current: Number(params.get('corrente')) || undefined,
    year_from: Number(params.get('de')) || undefined, year_to: Number(params.get('ate')) || undefined,
  };
}
export const scopeKey = (s: Scope) => [s.collection, s.current, s.year_from, s.year_to, citationKey(s)].join('|');

const flat = (nodes: CurrentNode[], level = 0): { node: CurrentNode; level: number }[] => nodes.flatMap((node) => [{ node, level }, ...flat(node.children, level + 1)]);
const indent = (level: number) => '\u00a0\u00a0\u00a0'.repeat(level);

/** The collections, for a `<select>`. */
export function CollectionOptions() {
  const { collections } = useShared();
  return <>{collections.map((c) => <option key={c.key} value={c.key}>{indent(c.level)}{c.name} ({c.works})</option>)}</>;
}

/** Chooses the collection of a screen. It begins with the focus of the library, and what is chosen here is only for this screen. */
export function CollectionFilter() {
  const { collections, focus } = useShared();
  const { change } = useMap();
  const value = useCollection();
  if (!collections.length) return <span>{tr`Para filtrar por coleção,`} <a className="link" href={href('biblioteca', 'zotero')}>{tr`sincronize com o Zotero`}</a>.</span>;
  return (
    <select className="input max-w-64" aria-label={tr`Coleção do Zotero`} title={focus ? tr`O foco do acervo é “${focus.name}”. Outra coleção escolhida aqui vale só nesta área` : undefined} value={value}
      onChange={(e) => change({ colecao: e.target.value === (focus?.key ?? '') ? null : e.target.value || WHOLE, s: null })}>
      <option value="">{tr`Todas as coleções`}</option>
      <CollectionOptions />
    </select>
  );
}

/** Says that only the collection in focus is here, where there is no filter to show it. */
export function FocusNote({ children, className = '' }: { children: string; className?: string }) {
  const { focus, setFocus } = useShared();
  return focus && <p className={`text-xs text-muted ${className}`}>{children} <strong className="text-accent font-medium">{focus.name}</strong>{tr`, o foco do acervo.`} <button type="button" className="link" onClick={() => setFocus('')}>{tr`Usar todo o acervo`}</button></p>;
}

/** Chooses among the codes that some highlight here has. */
export function CodeSelect({ value, empty, onChange }: { value: CodeLimit; empty: string; onChange: (codes: CodeLimit) => void }) {
  const { codes } = useShared();
  const used = (codes?.codes ?? []).filter((c) => c.total).map((c) => ({ key: c.key, path: c.path, n: c.total }));
  return <CodeChoice options={used} first={{ '': empty }} codes={value.code ?? []} every={!!value.match} onChange={(code, every) => onChange({ code, match: every ? 'and' : undefined })} />;
}

/** Limits a map to the citations in the highlights with a code, or with many. */
export function CodeFilter() {
  const { change } = useMap();
  const limit = useCodeLimit();
  return (
    <>
      <CodeSelect value={limit} empty={tr`Todas as citações, com ou sem código`} onChange={(codes) => change({ ...codeParams(codes), s: null })} />
      {limit.code && <span className="order-last basis-full text-xs text-muted">{tr`Só contam as citações dos destaques com ${theseCodes(limit)}${limit.match ? tr`. Um código vale também pelos que estão dentro dele.` : limit.code.length > 1 ? tr`, ou com um dos que estão dentro deles.` : tr`, ou com um dos que estão dentro dele.`}`}</span>}
    </>
  );
}

/** Limits a map to some of the citations: by the codes of the highlights they are in, by whether they were checked, and by stance. */
export function CitationFilters() {
  const { change } = useMap();
  const { reviewed, stance } = useCitationLimit();
  return (
    <>
      <CodeFilter />
      <select className="input" aria-label={tr`Atitude da citação`} title={tr`A atitude é a que o programa leu, até você conferir a citação`} value={stance ?? ''} onChange={(e) => change({ atitude: e.target.value, s: null })}>
        <option value="">{tr`Qualquer atitude`}</option>
        {Object.entries(STANCES).map(([k, { label }]) => <option key={k} value={k}>{tr`Atitude: ${label}`}</option>)}
      </select>
      <label className="flex items-center gap-1.5 text-xs text-muted" title={tr`Só as que você confirmou, corrigiu ou criou no Leitor`}><input type="checkbox" checked={!!reviewed} onChange={(e) => change({ conferidas: e.target.checked ? 1 : null, s: null })} />{tr`Só citações conferidas`}</label>
    </>
  );
}

/** `citations` is false where highlights are counted: nothing is asked of the citations, and the codes are chosen in another way. */
export function Filters({ citations = true }: { citations?: boolean }) {
  const { params, change } = useMap();
  const { data } = useData(api.mapFilters, []);
  if (!data) return null;
  const keys = citations ? SCOPED : SCOPED.filter((k) => !CITATION_PARAMS.includes(k));
  const on = keys.some((k) => params.get(k));
  const set = (key: string, value: string) => change({ [key]: value, s: null });
  const year = (key: 'de' | 'ate', label: string, empty: number) => (
    <input key={`${key}${params.get(key) ?? ''}`} className="input w-20" type="number" aria-label={label} placeholder={String(empty || '')} defaultValue={params.get(key) ?? ''}
      onBlur={(e) => e.target.value !== (params.get(key) ?? '') && set(key, e.target.value)} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />
  );
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
      <CollectionFilter />
      {data.currents.length > 0 && (
        <select className="input max-w-64" aria-label={tr`Corrente dos autores`} value={params.get('corrente') ?? ''} onChange={(e) => set('corrente', e.target.value)}>
          <option value="">{tr`Todas as correntes`}</option>
          {flat(data.currents).map(({ node, level }) => <option key={node.id} value={node.id}>{indent(level)}{node.name}</option>)}
        </select>
      )}
      {citations && <CitationFilters />}
      <span className="inline-flex items-center gap-2">{trn`Obras de ${year('de', tr`Ano da obra, a partir de`, data.years[0])} a ${year('ate', tr`Ano da obra, até`, data.years[1])}`}</span>
      {on && <button className="btn" onClick={() => change({ ...Object.fromEntries(keys.map((k) => [k, null])), s: null })}>{tr`Tirar filtros`}</button>}
    </div>
  );
}

/** Takes away what is on the screen, with these filters, for Excel or R. `rows` may ask for what the screen leaves out, and `part` says that a choice of the screen itself, as a search, leaves something out. */
export function ExportCsv({ name, rows, part = false, label = tr`Exportar CSV`, className = '' }: { name: string; rows: () => Row[] | Promise<Row[]>; part?: boolean; label?: string; className?: string }) {
  const { busy, error, run } = useAction();
  const filtered = Object.values(useScope()).some(Boolean) || part;
  return (
    <>
      <button className={`btn ${className}`} disabled={busy} title={tr`Planilha para o Excel ou o R, com os filtros desta tela`} onClick={() => run(async () => saveCsv(filtered ? tr`${name}-filtrado` : name, await rows()))}>{label}</button>
      <ErrorNote>{error}</ErrorNote>
    </>
  );
}

/** The books that have citations, for the maps of a single one. */
export function WorkPicker({ value, onPick }: { value: number; onPick: (id: number) => void }) {
  const collection = useCollection();
  const { data } = useData(() => api.network({ collection }), [collection]);
  const works = (data?.nodes ?? []).filter((w) => w.was_read).sort((a, b) => a.title.localeCompare(b.title, 'pt'));
  return (
    <select className="input max-w-md" aria-label={tr`Obra`} value={value || ''} onChange={(e) => onPick(Number(e.target.value))}>
      <option value="" disabled>{tr`Escolha uma obra…`}</option>
      <OutsideOption works={data && works} value={value} />
      {works.map((w) => <option key={w.id} value={w.id}>{cut(w.title, 70)} — {shortWork(w)}</option>)}
    </select>
  );
}

/** Keeps in a list of works the one that is chosen and that the collection does not have: without it, the list would show another. */
export const OutsideOption = ({ works, value }: { works: { id: number }[] | null | undefined; value: number }) => (value && works && !works.some((w) => w.id === value) ? <option value={value}>{tr`Uma obra que não está nesta lista`}</option> : null);

// --------------------------------------------------------------------------- passages

const AT_ONCE = 500;

/** Loads the passages of any number of citations. */
export async function loadPassages(ids: number[]): Promise<MapPassages> {
  const parts = await Promise.all(d3.range(0, ids.length, AT_ONCE).map((i) => api.mapPassages(ids.slice(i, i + AT_ONCE))));
  const works = new Map(parts.flatMap((p) => p.works).map((w) => [w.id, w]));
  return { works: [...works.values()].sort((a, b) => a.year - b.year || a.id - b.id), passages: parts.flatMap((p) => p.passages) };
}

const says = (p: MapPassage) => p.quote_passage || p.note_text;

export function PassageCard({ p, focus = true }: { p: MapPassage; focus?: boolean }) {
  return (
    <article className="border-t border-line py-3">
      <div className="flex items-center gap-3 mb-1.5">
        <a className="link" href={href('leitor', p.work_id, { c: p.id })}>{pageLabel(p)}</a>
        <Stance value={p.stance} />
        {p.review && <span className="text-xs text-muted ml-auto">{tr`conferida`}</span>}
      </div>
      <p className={p.quote_passage ? 'quote' : 'text-xs text-muted'}>{cut(says(p), 900) || tr`Sem trecho extraído.`}</p>
      <p className="text-muted text-xs my-2">{[p.cited_author_name, cut(p.cited_title, 160)].filter(Boolean).join(', ')}{p.cited_year ? ` (${p.cited_year})` : ''}</p>
      <div className="flex items-center gap-3">
        <EvidenceButton eventId={p.id} />
        {focus && <a className="link text-xs" href={href('mapas', 'foco', { c: p.id })}>{tr`Pôr em foco`}</a>}
      </div>
    </article>
  );
}

function Some({ passages, first }: { passages: MapPassage[]; first: number }) {
  const [shown, setShown] = useState(first);
  return (
    <>
      {passages.slice(0, shown).map((p) => <PassageCard key={p.id} p={p} />)}
      {passages.length > shown && <button className="btn w-full" onClick={() => setShown(shown + 20)}>{tr`Mostrar mais (${passages.length - shown})`}</button>}
    </>
  );
}

function usePassages(ids: number[]) {
  const { data, error } = useData(() => loadPassages(ids), [ids.join()]);
  const of = d3.group(data?.passages ?? [], (p) => p.work_id);
  return { error, groups: data && data.works.map((w) => ({ work: w, passages: of.get(w.id) ?? [] })) };
}

/** What is behind a point of a map: its citations, by the work they are in. */
export function Passages({ title, note, ids, onBack, back = tr`Fechar` }: { title: ReactNode; note?: ReactNode; ids: number[]; onBack: () => void; back?: string }) {
  const { groups, error } = usePassages(ids);
  return (
    <>
      <button className="btn float-right ml-2" onClick={onBack}>{back}</button>
      <h2 className="title">{title}</h2>
      <p className="text-muted text-xs mt-1">{times(ids.length)}{note && <> · {note}</>}</p>
      {!groups ? <Loading error={error} /> : groups.map(({ work, passages }) => (
        <section key={work.id} className="mt-4">
          {groups.length > 1 && <h3 className="font-semibold mb-2">{work.title} <span className="text-muted font-normal">({yearLabel(work.year)})</span></h3>}
          <Some key={ids.join()} passages={passages} first={groups.length > 3 ? 3 : 15} />
        </section>
      ))}
    </>
  );
}

/** The same source as each work uses it, one work in each column. */
export function SideBySide({ ids }: { ids: number[] }) {
  const { groups, error } = usePassages(ids);
  if (!groups) return <Loading error={error} />;
  return (
    <div className="flex gap-3 overflow-x-auto pb-2" tabIndex={0} aria-label={tr`O que cada obra diz`}>
      {groups.map(({ work, passages }) => (
        <section key={work.id} className="card p-3 w-80 shrink-0 max-h-[calc(100vh-240px)] overflow-y-auto">
          <h3 className="font-semibold leading-snug">{surname(work.author) || tr`Sem autor`} <span className="text-muted font-normal">{yearLabel(work.year)}</span></h3>
          <p className="text-xs text-muted mb-1">{work.title}</p>
          <p className="text-xs text-muted mb-3">{times(passages.length)}</p>
          <Some key={ids.join()} passages={passages} first={5} />
        </section>
      ))}
    </div>
  );
}

/** Makes a shape of a drawing work as a button. */
export const pressable = (label: string, onPress: () => void) => ({
  tabIndex: 0, role: 'button', 'aria-label': label, onClick: onPress, className: 'cursor-pointer',
  onKeyDown: (e: React.KeyboardEvent) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPress(); } },
});

/** Calls back on Escape, unless a dialog is open. */
export function useEscape(run: () => void) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && !document.querySelector('dialog[open]') && run();
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  });
}
