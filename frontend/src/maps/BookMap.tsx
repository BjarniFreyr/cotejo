import { useMemo, useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { href } from '../route';
import { BookBy, BookMap as Data, CitationLimit } from '../types';
import { Empty, Loading, Tabs, useData } from '../ui';
import { Checked, CitationFilters, citationKey, cut, Hint, inkOn, isLimited, nothingWith, ORANGE, Passages, shade, surname, times, useCitationLimit, useEscape, useMap, WithPanel, WorkPicker } from './shared';

const BY: Record<BookBy, string> = { author: tr`Autores`, work: tr`Obras`, primary: tr`Fontes primárias` };
const SPLITS: Record<string, string> = { 1: tr`partes ou capítulos do sumário`, 2: tr`sumário até o 2º nível`, 3: tr`sumário até o 3º nível`, secoes: tr`títulos das notas`, paginas: tr`trechos de páginas` };

/** In which chapter each author sustains the argument. */
export function BookMap() {
  const { params, change } = useMap();
  const work = Number(params.get('obra'));
  const by = (params.get('por') ?? 'author') as BookBy;
  const split = params.get('linhas') ?? '';
  const limit = useCitationLimit();
  return (
    <>
      <div className="flex flex-wrap items-center gap-4 mb-4">
        <WorkPicker value={work} onPick={(obra) => change({ obra, linhas: null, s: null }, true)} />
        {work > 0 && <Tabs value={by} options={BY} onChange={(por) => change({ por, s: null })} />}
        {work > 0 && <CitationFilters />}
      </div>
      {work ? <Matrix key={`${work}${by}${split}|${citationKey(limit)}`} work={work} by={by} split={split} limit={limit} /> : <Empty title={tr`Escolha uma obra`}>{tr`O mapa mostra em que capítulos ela cita cada autor.`}</Empty>}
    </>
  );
}

function Matrix({ work, by, split, limit }: { work: number; by: BookBy; split: string; limit: CitationLimit }) {
  const { params, change, chosen, choose } = useMap();
  const { data, error } = useData(() => api.bookMap(work, by, split, limit), [work, by, split, citationKey(limit)]);
  const [over, setOver] = useState<{ row: number; column: number } | null>(null);
  useEscape(() => chosen && choose(null));
  const byPlace = params.get('ordem') === 'lugar';
  const max = useMemo(() => Math.max(1, ...(data?.cells ?? []).map((c) => c.ids.length)), [data]);
  const color = useMemo(() => shade(max), [max]);
  const at = useMemo(() => new Map((data?.cells ?? []).map((c) => [`${c.row}-${c.column}`, c])), [data]);
  const columns = useMemo(() => {
    const all = (data?.columns ?? []).map((c, index) => ({ ...c, index }));
    return byPlace ? all.sort((a, b) => a.first - b.first) : all;
  }, [data, byPlace]);
  if (!data) return <Loading error={error} />;
  if (!data.cells.length && isLimited(limit)) return <Empty title={nothingWith(limit)}>{tr`Nesta obra, nenhuma citação de ${by === 'primary' ? tr`fonte primária` : tr`obra`} passa pelos filtros escolhidos acima.`}</Empty>;
  if (!data.cells.length) return <Empty title={by === 'primary' ? tr`Esta obra não cita fontes primárias` : tr`Esta obra ainda não tem citações lidas`} />;

  // What was chosen: a cell, or a whole row or column.
  const picked = (() => {
    const [, kind, a, b] = /^([clo])(\d+)(?:-(\d+))?$/.exec(chosen) ?? [];
    const cells = kind === 'c' ? [at.get(`${a}-${b}`)] : data.cells.filter((c) => (kind === 'l' ? c.row === Number(a) : kind === 'o' && c.column === Number(a)));
    const ids = cells.flatMap((c) => c?.ids ?? []);
    if (!ids.length) return null;
    const row = data.chapters[Number(a)]?.title;
    return kind === 'l' ? { title: row, note: tr`com as colunas do mapa`, ids } : { title: nameOf(data.columns[Number(kind === 'c' ? b : a)]), note: kind === 'c' ? row : tr`no livro todo`, ids };
  })();
  const hint = over && at.get(`${over.row}-${over.column}`);

  return (
    <WithPanel panel={picked ? <Passages {...picked} onBack={() => choose(null)} /> : <Listing data={data} by={by} />}>
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 px-3 py-2 border-b border-line text-xs text-muted">
          <label>{tr`Linhas:`} <select className="input ml-1" value={data.split} onChange={(e) => change({ linhas: e.target.value, s: null })}>{data.splits.map((s) => <option key={s} value={s}>{SPLITS[s]}</option>)}</select></label>
          <label>{tr`Colunas:`} <select className="input ml-1" value={byPlace ? 'lugar' : ''} onChange={(e) => change({ ordem: e.target.value })}><option value="">{tr`do mais ao menos citado`}</option><option value="lugar">{tr`na ordem em que aparecem`}</option></select></label>
          {data.all_columns > data.columns.length && <span>{tr`${by === 'author' ? tr`Os ${data.columns.length} mais citados` : tr`As ${data.columns.length} mais citadas`}, de ${data.all_columns}.`}</span>}
          {data.cells.some((c) => c.critical > 0) && <span className="inline-flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: ORANGE }} />{tr`há crítica`}</span>}
        </div>
        <Hint>{hint && over ? <><b className="text-[#e8ecf3]">{nameOf(data.columns[over.column])}</b> {tr`em “${cut(data.chapters[over.row].title, 80)}”: ${times(hint.ids.length)}${hint.critical > 0 && tr`, ${hint.critical} com crítica`}.`}</> : tr`O número é o de citações. Clique num quadrado, num capítulo ou num nome para ler os trechos.`}</Hint>
        <div className="overflow-auto max-h-[calc(100vh-220px)]">
          <table className="border-separate border-spacing-0.5 text-[11px]" onMouseLeave={() => setOver(null)}>
            <thead>
              <tr>
                <th className="sticky left-0 top-0 z-20 bg-card" />
                <th className="sticky top-0 z-10 bg-card align-bottom font-normal text-muted text-right pr-1">Total</th>
                {columns.map((c) => (
                  <th key={c.key} className={`sticky top-0 z-10 bg-card align-bottom p-0 font-normal ${over?.column === c.index ? 'text-white' : 'text-muted'}`}>
                    <button className="[writing-mode:vertical-rl] rotate-180 max-h-36 overflow-hidden text-ellipsis whitespace-nowrap py-1 w-6 leading-6 hover:text-white" title={`${nameOf(c)}: ${times(c.count)}`} onClick={() => choose(`o${c.index}`)}>{headOf(c, by)}</button>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.chapters.map((chapter, row) => (
                <tr key={row}>
                  <th className="sticky left-0 z-10 bg-card font-normal text-left min-w-56 w-56 max-w-56 pr-2 py-0.5">
                    <button className={`text-left line-clamp-2 hover:text-white ${over?.row === row ? 'text-white' : ''}`} title={chapter.title} onClick={() => choose(`l${row}`)}>{chapter.title}</button>
                  </th>
                  <td className="text-right text-muted tabular-nums pr-1">{chapter.count}</td>
                  {columns.map((c) => {
                    const cell = at.get(`${row}-${c.index}`);
                    if (!cell) return <td key={c.key} className="w-6 min-w-6 h-6 bg-page rounded-sm" onMouseEnter={() => setOver({ row, column: c.index })} />;
                    const fill = color(cell.ids.length);
                    const here = chosen === `c${row}-${c.index}`;
                    return (
                      <td key={c.key} className="p-0 h-6">
                        <button className="relative w-6 h-full min-h-6 rounded-sm tabular-nums" style={{ background: fill, color: inkOn(fill), outline: here ? '2px solid #fff' : undefined }}
                          aria-label={`${nameOf(c)}, ${chapter.title}: ${times(cell.ids.length)}${cell.critical ? tr`, com crítica` : ''}`} onClick={() => choose(`c${row}-${c.index}`)}
                          onMouseEnter={() => setOver({ row, column: c.index })} onFocus={() => setOver({ row, column: c.index })}>
                          {cell.ids.length}
                          {cell.critical > 0 && <span className="absolute top-0 right-0 w-2 h-2 rounded-full border border-card" style={{ background: ORANGE }} />}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Checked of={data.reviewed} className="px-3 py-2 border-t border-line" />
      </div>
    </WithPanel>
  );
}

const nameOf = (c: Data['columns'][number]) => (c.year ? `${c.detail}, ${c.label} (${c.year})` : c.detail && !c.detail.startsWith(c.label) ? `${c.label} · ${c.detail}` : c.label);
const headOf = (c: Data['columns'][number], by: BookBy) => (by === 'work' ? `${surname(c.detail)}, ${cut(c.label, 24)}` : by === 'author' ? cut(c.label, 26) : cut(c.label, 26));

/** The chapters, to go straight to one in the Reader. */
function Listing({ data, by }: { data: Data; by: BookBy }) {
  const { choose } = useMap();
  return (
    <>
      <h2 className="title">{data.work.title}</h2>
      <p className="text-xs text-muted mt-1 mb-3">{tr`${data.work.author} · ${times(data.total)} de ${by === 'primary' ? tr`fontes primárias` : tr`obras`}, sem contar a bibliografia final`}</p>
      <h3 className="font-semibold mb-1">{tr`Em cada parte, o mais citado`}</h3>
      {data.chapters.map((c, row) => {
        const best = data.cells.filter((x) => x.row === row).sort((a, b) => b.ids.length - a.ids.length).slice(0, 3);
        return (
          <div key={row} className="border-t border-line py-2 text-xs">
            {c.page ? <a className="link" href={href('leitor', data.work.id, { p: c.page })}>{c.title}</a> : <span>{c.title}</span>}
            <div className="text-muted mt-0.5">{best.length ? best.map((x, i) => <span key={x.column}>{i > 0 && ', '}<button className="hover:text-white" onClick={() => choose(`c${row}-${x.column}`)}>{data.columns[x.column].label} ({x.ids.length})</button></span>) : tr`Nada do que está no mapa.`}</div>
          </div>
        );
      })}
    </>
  );
}
