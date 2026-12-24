import { ReactNode, useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { CodeChoice } from '../codes/CodeChoice';
import { Chip, above, find, hasCodes, isCode, keyOf, keysOf, pathOf } from '../codes/shared';
import { href } from '../route';
import { HIGHLIGHT_COLORS, HIGHLIGHT_KINDS, Highlight, JoinGroup, WorkDetail } from '../types';
import { Dialog, ErrorNote, Loading, useData } from '../ui';
import { placeLabel } from './HighlightPanel';

/** Back from an item, the list is where it was left; as the pages go by, it goes along. */
export function useFollowing(items: { id: number; page_num: number }[], page: number, lastSeen: number) {
  const list = useRef<HTMLDivElement>(null);
  const first = useRef(true);
  useEffect(() => {
    if (!list.current) return; // a work without highlights shows no list
    const id = first.current && items.some((i) => i.id === lastSeen) ? lastSeen : items.find((i) => i.page_num >= page)?.id;
    const item = list.current.querySelector<HTMLElement>(`[data-id="${id}"]`);
    if (item) list.current.scrollTop = item.offsetTop - list.current.offsetTop;
    first.current = false;
  }, [page]);
  return list;
}

let lastMark = 0;

/** Those of a colour and, by code, those with some of `codes` (all, with `every`) or, with none chosen, what `coded` says. */
export interface MarkFilter { color: string; coded: string; codes: string[]; every: boolean }
/** Values of `coded`. They cannot be codes, as nothing comes before the colon. */
export const NO_CODE = ':none', ANY_CODE = ':any';
export const ALL_MARKS: MarkFilter = { color: '', coded: '', codes: [], every: false };
export const WITHOUT_CODE: MarkFilter = { ...ALL_MARKS, coded: NO_CODE };
export const passes = (h: Highlight, { color, coded, codes, every }: MarkFilter) => {
  if (color && h.color !== color) return false;
  const keys = keysOf(h);
  if (codes.length) return hasCodes(keys, codes, every);
  return coded === NO_CODE ? !keys.length && !h.embedded : coded === ANY_CODE ? !!keys.length : true;
};

/** The codes in these highlights and those they are under, in the order of the tree, with how many highlights each stands for. */
function codesOf(highlights: Highlight[]) {
  const counts = new Map<string, number>();
  const paths = new Map<string, string>();
  for (const h of highlights) {
    const here = h.tags.filter(isCode).map(pathOf).flatMap((p) => [...above(p), p]);
    for (const p of here) if (!paths.has(p.toLowerCase())) paths.set(p.toLowerCase(), p);
    for (const k of new Set(here.map((p) => p.toLowerCase()))) counts.set(k, (counts.get(k) ?? 0) + 1);
  }
  const inOrder = (a: string[], b: string[]) => {
    const at = a.findIndex((part, i) => part !== b[i]);
    return at < 0 ? a.length - b.length : at >= b.length ? 1 : a[at].localeCompare(b[at], 'pt', { numeric: true });
  };
  return [...counts].map(([key, n]) => ({ key, path: paths.get(key)!, n, parts: key.split('/') })).sort((a, b) => inOrder(a.parts, b.parts));
}

/** The user's highlights in a work: filtered, chosen one by one or many, and coded together. */
export function HighlightList({ work, all, marks, doc, page, q, onQuery, filter, onFilter, picked, onPicked, busy, onCode, onSequence, onJoin, children }: {
  work: WorkDetail;
  all: Highlight[];
  /** Those that pass the filters. */
  marks: Highlight[];
  doc?: number;
  page: number;
  q: string;
  onQuery: (q: string) => void;
  filter: MarkFilter;
  onFilter: (f: MarkFilter) => void;
  picked: Set<number>;
  onPicked: (ids: Set<number>) => void;
  busy: boolean;
  onCode: (ids: number[]) => void;
  onSequence: () => void;
  /** With some highlights, to make one of them; without, to see the suggestions. */
  onJoin: (ids?: number[]) => void;
  children: ReactNode;
}) {
  const { codes } = useShared();
  const list = useFollowing(marks.filter((h) => h.document_id === doc), page, lastMark);
  const colors = useMemo(() => [...new Set(all.map((h) => h.color).filter(Boolean))], [all]);
  const used = useMemo(() => codesOf(all), [all]);
  const without = useMemo(() => all.filter((h) => passes(h, WITHOUT_CODE)).length, [all]);
  const waiting = marks.filter((h) => !h.embedded && !keysOf(h).length).length;
  const narrowed = !!(q.trim() || filter.color || filter.coded || filter.codes.length);
  const chosen = picked.size ? marks.filter((h) => picked.has(h.id)) : [];
  const free = (hs: Highlight[]) => hs.filter((h) => !h.embedded).map((h) => h.id);
  const last = useRef(-1);
  const toggle = (i: number, on: boolean, range: boolean) => {
    const next = new Set(picked);
    const from = range && last.current >= 0 ? last.current : i;
    for (const h of marks.slice(Math.min(from, i), Math.max(from, i) + 1)) if (!h.embedded) (on ? next.add(h.id) : next.delete(h.id));
    last.current = i;
    onPicked(next);
  };
  if (!all.length) return <div className="overflow-y-auto flex-1">{children}</div>;
  return (
    <>
      <div className="px-3 py-2 border-b border-line space-y-2">
        <div className="flex flex-wrap gap-2 items-center">
          <input className="input flex-1 min-w-32" type="search" value={q} onChange={(e) => onQuery(e.target.value)} placeholder="Filtrar pelo texto" aria-label="Filtrar os destaques pelo texto" />
          <CodeChoice className="flex-1 min-w-32" options={used} first={{ '': 'Com e sem código', [NO_CODE]: `Sem código (${without})`, [ANY_CODE]: 'Com código' }}
            special={filter.coded} codes={filter.codes} every={filter.every} onChange={(codes, every, coded) => onFilter({ ...filter, codes, every, coded })} />
        </div>
        {colors.length > 1 && (
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Cor">
            {colors.map((c) => (
              <button key={c} className={`w-4 h-4 rounded-sm ${c === filter.color ? 'ring-2 ring-white' : ''}`} style={{ background: c }} title={`Só esta cor (${HIGHLIGHT_COLORS[c] ?? c})`} aria-label={HIGHLIGHT_COLORS[c] ?? `Cor ${c}`} aria-pressed={c === filter.color}
                onClick={() => onFilter({ ...filter, color: c === filter.color ? '' : c })} />
            ))}
          </div>
        )}
        <div className="flex flex-wrap gap-1.5 items-center">
          {chosen.length ? (
            <>
              <button className="btn btn-primary" disabled={busy} onClick={() => onCode(chosen.map((h) => h.id))} title="Tecla E">Codificar {chosen.length === 1 ? 'o marcado' : `os ${chosen.length} marcados`}</button>
              {chosen.length > 1 && chosen.every((h) => h.document_id === chosen[0].document_id) && <button className="btn" disabled={busy} onClick={() => onJoin(chosen.map((h) => h.id))}>Juntar</button>}
              <button className="btn" onClick={() => onPicked(new Set())}>Desmarcar</button>
            </>
          ) : (
            <>
              <button className="btn btn-primary" disabled={!waiting} onClick={onSequence} title="Um destaque sem código de cada vez, a partir desta página">Codificar em sequência {waiting ? `(${waiting})` : ''}</button>
              {narrowed && free(marks).length > 0 && <button className="btn" disabled={busy} onClick={() => onCode(free(marks))} title="Aplica um código a todos os que passam no filtro">Codificar todos ({free(marks).length})</button>}
              <button className="btn" onClick={() => onJoin()} title="Destaques partidos em vários, da mesma cor e um logo depois do outro">Juntar pedaços…</button>
            </>
          )}
        </div>
      </div>
      <div ref={list} className="overflow-y-auto flex-1">
        {children}
        {marks.map((h, i) => (
          <div key={h.id} data-id={h.id} className="row flex border-b border-line rounded-none" style={{ contentVisibility: 'auto', containIntrinsicSize: 'auto 64px' }}>
            <label className="pl-3 pt-3 pr-1">
              <input type="checkbox" className="block" disabled={!!h.embedded} checked={picked.has(h.id)} aria-label="Marcar" title="Shift marca até aqui" onChange={(e) => toggle(i, e.target.checked, (e.nativeEvent as MouseEvent).shiftKey)} />
            </label>
            <a className="block flex-1 min-w-0 pl-1 pr-3 py-2.5" href={href('leitor', work.id, { h: h.id })} onClick={() => { lastMark = h.id; }}>
              <span className="block border-l-4 pl-2.5" style={{ borderColor: h.color || 'var(--color-line)' }}>
                <span className="flex gap-2 text-xs text-muted">
                  <span className="flex-1">{h.kind !== 'highlight' && HIGHLIGHT_KINDS[h.kind]}</span>
                  <span className="whitespace-nowrap">{placeLabel(h, work.documents.find((d) => d.id === h.document_id)!)}</span>
                </span>
                {h.text && <span className="block line-clamp-3">{h.text}</span>}
                {h.comment && <span className="block text-xs mt-1 text-accent line-clamp-2">{h.comment}</span>}
                {h.tags.length > 0 && (
                  <span className="flex flex-wrap gap-1 mt-1.5">
                    {h.tags.map((t) => (isCode(t) ? <Chip key={t} path={pathOf(t)} code={find(codes, keyOf(t))} /> : <span key={t} className="text-xs text-muted py-0.5">{t}</span>))}
                  </span>
                )}
              </span>
            </a>
          </div>
        ))}
      </div>
    </>
  );
}

const TABLET = 'Se você destacou ou codificou no tablet, sincronize-o com o Zotero antes de juntar. Uma mudança feita lá, e ainda não enviada, num destaque que some na junção se perde.';

/** Joins pieces of highlights: the ones given, or the ones the program found and the user accepts. */
export function JoinDialog({ work, given, page, doc, version, busy, error, onJoin, onClose }: {
  work: number;
  given: Highlight[] | null;
  page: number;
  doc?: number;
  version: unknown;
  busy: boolean;
  error: string;
  onJoin: (groups: number[][]) => void;
  onClose: () => void;
}) {
  const { data, error: failed } = useData<JoinGroup[]>(() => (given ? Promise.resolve([]) : api.joins(work)), [work, !given, version]);
  const [where, setWhere] = useState<'work' | 'page'>('work');
  const [which, setWhich] = useState<'cut' | 'all'>('cut');
  const [out, setOut] = useState<Set<number>>(new Set());
  if (given) return (
    <Dialog title="Juntar estes destaques?" onClose={onClose}>
      <Pieces pieces={given.map((h) => h.text)} color={given[0].color} />
      <p className="my-3">Fica um só, do começo do primeiro ao fim do último, com os códigos e os comentários de todos.</p>
      <p className="text-xs text-muted mb-4">{TABLET}</p>
      <ErrorNote>{error}</ErrorNote>
      <button className="btn btn-primary" disabled={busy} onClick={() => onJoin([given.map((h) => h.id)])}>{busy ? 'Juntando…' : 'Juntar'}</button>
    </Dialog>
  );
  const here = (g: JoinGroup) => g.document_id === doc && g.page_num === page;
  const cut = (g: JoinGroup) => g.cut || which === 'all';
  const shown = (data ?? []).filter((g) => cut(g) && (where === 'work' || here(g)));
  const chosen = shown.filter((g) => !out.has(g.ids[0]));
  const count = (test: (g: JoinGroup) => boolean) => (data ?? []).filter(test).length;
  const toggle = (g: JoinGroup) => setOut((before) => { const next = new Set(before); if (!next.delete(g.ids[0])) next.add(g.ids[0]); return next; });
  return (
    <Dialog title="Juntar pedaços de destaques" onClose={onClose} wide>
      <p>Destaques da mesma cor, um logo depois do outro no mesmo parágrafo. Cada grupo aceito vira um destaque só, com os códigos e os comentários de todos.</p>
      <p className="border border-line rounded px-3 py-2 my-3 text-xs">{TABLET}</p>
      {!data ? <Loading error={failed} /> : !data.length ? <p className="text-muted">Não há pedaços para juntar nesta obra.</p> : (
        <>
          <div className="flex flex-wrap gap-2 items-center mb-2">
            <select className="input" aria-label="Quais" value={which} onChange={(e) => setWhich(e.target.value as typeof which)}>
              <option value="cut">Cortados no meio da frase ({count((g) => g.cut)})</option>
              <option value="all">Também frases inteiras em seguida ({count(() => true)})</option>
            </select>
            <select className="input" aria-label="Onde" value={where} onChange={(e) => setWhere(e.target.value as typeof where)}>
              <option value="work">Na obra toda ({count(cut)})</option>
              <option value="page">Só na página aberta ({count((g) => cut(g) && here(g))})</option>
            </select>
            <button className="btn" onClick={() => setOut(chosen.length ? new Set([...out, ...shown.map((g) => g.ids[0])]) : new Set())}>{chosen.length ? 'Desmarcar todos' : 'Marcar todos'}</button>
          </div>
          <div className="max-h-[50vh] overflow-y-auto border-y border-line">
            {shown.map((g) => (
              <label key={g.ids[0]} className="flex gap-3 py-2.5 border-b border-line last:border-0" style={{ contentVisibility: 'auto', containIntrinsicSize: 'auto 80px' }}>
                <input type="checkbox" className="mt-1.5" checked={!out.has(g.ids[0])} onChange={() => toggle(g)} />
                <Pieces pieces={g.pieces} color={g.color} />
              </label>
            ))}
            {!shown.length && <p className="text-muted py-3">Nada para juntar com essa escolha.</p>}
          </div>
          <ErrorNote>{error}</ErrorNote>
          <button className="btn btn-primary mt-4" disabled={busy || !chosen.length} onClick={() => onJoin(chosen.map((g) => g.ids))}>{busy ? 'Juntando…' : `Juntar ${chosen.length === 1 ? '1 grupo' : `${chosen.length} grupos`}`}</button>
        </>
      )}
    </Dialog>
  );
}

const Pieces = ({ pieces, color }: { pieces: string[]; color: string }) => (
  <span className="quote block min-w-0 flex-1">
    {pieces.map((p, i) => <span key={i}>{i > 0 && ' '}<span className="rounded-sm" style={{ borderBottom: `2px solid ${color}` }}>{p}</span>{i < pieces.length - 1 && <span className="text-muted" aria-hidden> ┊</span>}</span>)}
  </span>
);
