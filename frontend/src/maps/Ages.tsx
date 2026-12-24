import { useMemo, useRef, useState } from 'react';
import * as d3 from 'd3';
import { api } from '../api';
import { tr } from '../lang';
import { AgesMap } from '../types';
import { Empty, Loading, saveSvg, useData } from '../ui';
import { Checked, cut, Hint, INK, LINE, MUTED, ORANGE, Passages, pressable, scopeKey, shade, shortWork, SURFACE, times, useEscape, useMap, useScope, useWidth, WithPanel } from './shared';

type Row = AgesMap['works'][number];
const ROW = 18;
const LEFT = 170;
const RIGHT = 62;
const TOP = 26;
const OLD = 34; // the column of the years too old for the axis
const ORDERS = { ano: tr`Ano da obra`, idade: tr`Idade da bibliografia`, autor: tr`Autor` };
type Order = keyof typeof ORDERS;
const ageOf = (w: Row) => (w.sources ? Math.round(w.year - w.median) : -1);
/** The median of three or four works says nothing about a bibliography. */
const fewOf = (w: Row) => w.sources < 5;

/** The year of each work against the years of what it cites: whether its bibliography is recent or old. */
export function Ages() {
  const scope = useScope();
  const { data, error } = useData(() => api.ages(scope), [scopeKey(scope)]);
  if (!data) return <Loading error={error} />;
  if (!data.works.length) return <Empty title={tr`Nenhuma obra com citações datadas`}>{tr`Mude os filtros ou importe obras com notas.`}</Empty>;
  return <Drawing data={data} />;
}

function Drawing({ data }: { data: AgesMap }) {
  const { params, chosen, choose, change } = useMap();
  const [ref, width] = useWidth<HTMLDivElement>();
  const svg = useRef<SVGSVGElement>(null);
  const [over, setOver] = useState<{ row: Row; year: number } | null>(null);
  const order = (params.get('ordem') ?? 'ano') as Order;
  useEscape(() => chosen && choose(null));

  const rows = useMemo(() => [...data.works].sort((a, b) => (order === 'idade' ? Number(fewOf(a)) - Number(fewOf(b)) || ageOf(b) - ageOf(a) : order === 'autor' ? shortWork(a).localeCompare(shortWork(b), 'pt') : a.year - b.year || a.id - b.id)), [data, order]);
  const { from, to, most } = useMemo(() => {
    const years = data.works.flatMap((w) => w.years.filter((y) => y.year <= w.year).flatMap((y) => Array<number>(y.sources).fill(y.year)));
    const oldest = d3.quantile(years, 0.08) ?? d3.min(data.works, (w) => w.year)!;
    return { from: Math.floor(oldest / 10) * 10, to: d3.max(data.works, (w) => w.year)!, most: d3.max(data.works, (w) => d3.max(w.years, (y) => y.sources)) ?? 1 };
  }, [data]);
  const W = Math.max(620, width);
  const H = TOP + rows.length * ROW + 10;
  const x = d3.scaleLinear([from, to + 1], [LEFT + OLD + 10, W - RIGHT]);
  const cell = Math.max(2, x(from + 1) - x(from) - 1);
  const color = useMemo(() => shade(most), [most]);

  /** The cells of a work: the old years are one. A year after that of the work is a mistake. */
  const cells = (w: Row) => {
    const old = w.years.filter((y) => y.year < from);
    const all = w.years.filter((y) => y.year >= from).map((y) => ({ key: `w${w.id}-${y.year}`, year: y.year, x: x(Math.min(y.year, to)), width: cell, sources: y.sources, ids: y.ids, wrong: y.year > w.year }));
    return old.length ? [{ key: `w${w.id}-0`, year: 0, x: LEFT + 2, width: OLD - 6, sources: d3.sum(old, (y) => y.sources), ids: old.flatMap((y) => y.ids), wrong: false }, ...all] : all;
  };
  const row = chosen ? data.works.find((w) => w.id === Number(chosen.slice(1).split('-')[0])) : undefined;
  const picked = row && cells(row).find((c) => c.key === chosen);
  const years = (c: { year: number }) => (c.year ? String(c.year) : tr`antes de ${from}`);
  const hint = over && cells(over.row).find((c) => c.year === over.year);

  const ticks = x.ticks(Math.floor((W - LEFT - RIGHT) / 60)).filter((t) => t % 1 === 0);
  const axis = (
    <g fill={MUTED} textAnchor="middle">
      <text x={LEFT + OLD / 2 - 6} y={16}>{tr`antes`}</text>
      {ticks.filter((t) => x(t) > LEFT + OLD + 30).map((t) => <text key={t} x={x(t)} y={16}>{t}</text>)}
      <text x={W - 8} y={16} textAnchor="end">{tr`mediana`}</text>
    </g>
  );

  return (
    <WithPanel panel={row ? (
      <Passages title={picked ? `${shortWork(row)}: ${picked.year ? tr`de ${picked.year}` : years(picked)}` : shortWork(row)} ids={picked ? picked.ids : row.years.flatMap((y) => y.ids)} onBack={() => choose(null)}
        note={picked?.wrong ? tr`O ano é posterior ao da própria obra: a leitura ou a ficha está errada.` : row.title} />
    ) : (
      <>
        <h2 className="title mb-2">{tr`Idade da bibliografia`}</h2>
        <p className="text-xs text-muted">{tr`Cada linha é uma obra e cada quadrado, um ano: mais claro quer dizer mais obras citadas daquele ano. O traço branco é o ano da própria obra e o losango, a mediana do que ela cita. À direita, quantos anos separam os dois, em cinza apagado quando há menos de cinco obras com ano.`}</p>
        <p className="text-xs text-muted mt-3">{tr`Cada obra citada conta uma vez, por mais que se repita. O ano é o da edição citada, então um clássico em edição nova aparece como recente. As fontes primárias ficam de fora.`}</p>
        <p className="text-xs text-muted mt-3"><span className="inline-block w-2.5 h-2.5 mr-1.5" style={{ background: ORANGE }} />{tr`Ano posterior ao da obra: só pode ser erro de leitura ou da ficha. Clique para conferir.`}</p>
        <p className="text-xs text-muted mt-3">{tr`Clique num quadrado para ler as citações, ou no nome da obra para ver todas.`}</p>
        {data.undated.length > 0 && <p className="text-xs text-muted mt-3">{tr`Fora do desenho, por não terem ano na ficha:`} {data.undated.map((w) => cut(w.title, 40)).join('; ')}.</p>}
      </>
    )}>
      <div className="card overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 px-3 py-2 border-b border-line text-xs text-muted">
          <label>{tr`Ordenar por`} <select className="input ml-1" value={order} onChange={(e) => change({ ordem: e.target.value })}>{Object.entries(ORDERS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <button className="btn ml-auto" onClick={() => saveSvg(svg.current!, tr`idade-das-bibliografias`)}>{tr`Salvar SVG`}</button>
        </div>
        <Hint>{hint ? <><b className="text-[#e8ecf3]">{shortWork(over!.row)}</b> {tr`cita ${times(hint.sources, tr`obra`, tr`obras`)} ${hint.year ? tr`de ${hint.year}` : years(hint)}, em ${times(hint.ids.length)}.`}</>
          : over ? <><b className="text-[#e8ecf3]">{over.row.author}, {cut(over.row.title, 90)}</b>. {times(over.row.sources, tr`obra citada`, tr`obras citadas`)} {tr`com ano`}{over.row.unknown > 0 && tr` e ${times(over.row.unknown)} sem ano`}.</> : tr`Aponte para um quadrado para ver quantas obras são daquele ano.`}</Hint>
        <div ref={ref} className="overflow-auto max-h-[calc(100vh-220px)]">
          {width > 0 && <svg width={W} height={TOP} className="sticky top-0 z-10 block" style={{ marginBottom: -TOP }} aria-hidden fontSize="11"><rect width={W} height={TOP} fill={SURFACE} />{axis}</svg>}
          {width > 0 && (
            <svg ref={svg} width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block" fontFamily="Inter Variable, sans-serif" fontSize="11" onMouseLeave={() => setOver(null)}>
              <rect width={W} height={H} fill={SURFACE} />
              {ticks.map((t) => <line key={t} x1={x(t)} x2={x(t)} y1={TOP - 4} y2={H} stroke={LINE} strokeOpacity={0.6} />)}
              {axis}
              {rows.map((w, i) => {
                const y = TOP + i * ROW;
                return (
                  <g key={w.id}>
                    <rect x={0} y={y} width={W} height={ROW} fill={row?.id === w.id || over?.row === w ? '#1a1f2b' : 'transparent'} onMouseEnter={() => setOver({ row: w, year: -1 })} />
                    <text x={LEFT - 8} y={y + 13} textAnchor="end" fill={INK} {...pressable(tr`${shortWork(w)}: todas as citações com ano`, () => choose(`w${w.id}`))} onMouseEnter={() => setOver({ row: w, year: -1 })}>{cut(shortWork(w), 26)}</text>
                    {cells(w).map((c) => (
                      <rect key={c.key} x={c.x} y={y + 2} width={c.width} height={ROW - 4} rx={1.5} fill={c.wrong ? ORANGE : color(c.sources)} stroke={chosen === c.key ? '#ffffff' : 'none'}
                        className="cursor-pointer" onClick={() => choose(c.key)} onMouseEnter={() => setOver({ row: w, year: c.year })} />
                    ))}
                    <line x1={x(w.year) + cell / 2} x2={x(w.year) + cell / 2} y1={y + 1} y2={y + ROW - 1} stroke="#ffffff" strokeWidth={2} pointerEvents="none" />
                    {w.sources > 0 && w.median >= from && <path d={`M${x(w.median) + cell / 2},${y + ROW / 2 - 5}l5,5l-5,5l-5,-5Z`} fill="#ffffff" stroke={SURFACE} strokeWidth={1.5} pointerEvents="none" />}
                    <text x={W - 8} y={y + 13} textAnchor="end" fill={MUTED} fillOpacity={fewOf(w) ? 0.5 : 1}>{w.sources ? tr`${ageOf(w)} anos` : ''}</text>
                  </g>
                );
              })}
            </svg>
          )}
        </div>
        <Checked of={data.reviewed} className="px-3 py-2 border-t border-line" />
      </div>
    </WithPanel>
  );
}
