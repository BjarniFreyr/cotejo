import { useEffect, useMemo, useRef, useState } from 'react';
import * as d3 from 'd3';
import { api } from '../api';
import { fold } from '../codes/shared';
import { listed, Row } from '../csv';
import { tr } from '../lang';
import { href } from '../route';
import { CouplingMap, GroupBy, MapWork, NetworkMap, Reviewed, STANCES, WorkGroup, yearLabel } from '../types';
import { Empty, Loading, saveSvg, Tabs, useData } from '../ui';
import { BLUE, Checked, cut, ExportCsv, fullWork, Hint, INK, LINE, MUTED, ORANGE, Passages, pressable, scopeKey, shortWork, SURFACE, times, useEscape, useMap, useScope, useWidth, WithPanel } from './shared';

const MODES = { '': tr`Quem cita quem`, comum: tr`Referências em comum` };
const LEAST = [2, 3, 5, 10, 20, 50];
const COLORS: Record<GroupBy, string> = { current: tr`Cores por corrente`, collection: tr`Cores por coleção` };
const FILTER = { current: 'corrente', collection: 'colecao' };

/** Six that can be told apart by those who do not see some colours, each from any other and from the grey; more than these there are not. */
export const PALETTE = ['#53a9f5', '#e05a2b', '#f0cf4e', '#8b55e8', '#00ac82', '#f4a9c0'];
export const GREY = '#64748b';

/** A work, with what decides its size, `weight`, and how many lines it has. */
interface Node extends MapWork { was_read: number; cites: number; cited_by: number; references: number; weight: number; lines: number }
/** `n` are citations or, between works with references in common, how many they are. */
interface Edge { key: string; source: number; target: number; n: number }
/** Either of the two networks, as they are drawn. `of` is where what is behind a line is. */
type Net = { nodes: Node[]; edges: Edge[]; reviewed: Reviewed } & ({ coupled: false; of: NetworkMap } | { coupled: true; of: CouplingMap });
type Placed = Node & { x: number; y: number; r: number; label: { x: number; y: number; anchor: 'start' | 'end' | 'middle' } | null };
type Painted = WorkGroup & { color: string };

const lineOf = (e: { source: number; target: number }, n: number): Edge => ({ key: `e${e.source}-${e.target}`, source: e.source, target: e.target, n });
const ofCitations = (of: NetworkMap): Net => ({ coupled: false, of, reviewed: of.reviewed, nodes: of.nodes.map((n) => ({ ...n, references: 0, weight: n.cited_by, lines: n.cites + n.cited_by })), edges: of.edges.map((e) => lineOf(e, e.ids.length)) });
const ofCoupling = (of: CouplingMap): Net => ({ coupled: true, of, reviewed: of.reviewed, nodes: of.nodes.map((n) => ({ ...n, weight: n.coupled, lines: n.coupled })), edges: of.edges.map((e) => lineOf(e, e.shared.length)) });

const H = 600;
const TOP = 16;
const BOTTOM = H - 34;

/** Each year is one step from the last, longer for years with many works and for a gap, but never as long as the gap: a library has a few old books and many recent ones. */
function yearScale(years: number[], from: number, to: number) {
  const count = d3.rollup(years, (v) => v.length, (y) => y);
  const distinct = [...count.keys()].sort((a, b) => a - b);
  let at = 0;
  const steps = distinct.map((y, i) => (at += i ? Math.sqrt(Math.min(25, y - distinct[i - 1])) * 0.9 + (Math.sqrt(count.get(y)!) + Math.sqrt(count.get(distinct[i - 1])!)) / 2 : 0));
  const scale = d3.scaleLinear([0, at || 1], [from, to]);
  return new Map(distinct.map((y, i) => [y, distinct.length > 1 ? scale(steps[i]) : (from + to) / 2]));
}

/** `loose`: with many lines and none that leads, the works are kept apart more than they are drawn together. */
function layout(nodes: Node[], edges: Edge[], width: number, loose: boolean) {
  const dated = nodes.filter((n) => n.year);
  const undated = dated.length < nodes.length;
  const x = yearScale(dated.map((n) => n.year), undated ? 110 : 40, width - 60);
  const most = d3.max(nodes, (n) => n.weight) || 1;
  const placed = nodes.map((n, i) => ({ ...n, r: 5 + 13 * Math.sqrt(n.weight / most), fx: n.year ? x.get(n.year)! : 40, x: 0, y: H / 2 + ((i * 97) % 300) - 150 }));
  const sim = d3.forceSimulation(placed as d3.SimulationNodeDatum[])
    .force('link', d3.forceLink(edges.map((e) => ({ source: e.source, target: e.target }))).id((n) => (n as Node).id).distance(0).strength(loose ? 0.004 : 0.03))
    .force('middle', d3.forceY(H / 2).strength(0.012))
    .force('apart', d3.forceManyBody().strength(loose ? -500 : -150).distanceMax(loose ? 400 : 220))
    .force('collide', d3.forceCollide((n) => (n as Placed).r + 7).iterations(4))
    .stop();
  for (let i = 0; i < 260; i++) {
    sim.tick();
    for (const n of placed) n.y = Math.max(TOP + n.r, Math.min(BOTTOM - n.r, n.y));
  }

  // The names of the most cited first, each where it covers nothing; the others show when pointed at.
  const taken = placed.map((n) => ({ id: n.id, x0: n.x - n.r, x1: n.x + n.r, y0: n.y - n.r, y1: n.y + n.r }));
  const named = new Map<number, Placed['label']>();
  for (const n of [...placed].sort((a, b) => b.weight - a.weight || b.lines - a.lines)) {
    const w = shortWork(n).length * 6 + 4;
    const spots = [[n.r + 5, 4, 'start'], [-n.r - 5, 4, 'end'], [0, -n.r - 5, 'middle'], [0, n.r + 13, 'middle']] as const;
    for (const [dx, dy, anchor] of spots) {
      const x0 = n.x + dx - (anchor === 'start' ? 0 : anchor === 'end' ? w : w / 2);
      const box = { id: -1, x0, x1: x0 + w, y0: n.y + dy - 10, y1: n.y + dy + 3 };
      if (box.x0 < 2 || box.x1 > width - 2 || box.y0 < 2 || taken.some((t) => t.id !== n.id && t.x0 < box.x1 && t.x1 > box.x0 && t.y0 < box.y1 && t.y1 > box.y0)) continue;
      taken.push(box);
      named.set(n.id, { x: n.x + dx, y: n.y + dy, anchor });
      break;
    }
  }
  // Years written where they fit.
  const ticks: { year: string; x: number }[] = undated ? [{ year: 's.d.', x: 40 }] : [];
  for (const [year, at] of x) if (!ticks.length || at - ticks[ticks.length - 1].x > 34) ticks.push({ year: String(year), x: at });
  return { nodes: new Map(placed.map((n) => [n.id, { ...n, label: named.get(n.id) ?? null } as Placed])), ticks };
}

/** From the work that cites to the one it cites, stopping at the edge of the circle, with room for the arrow. */
function curve(a: Placed, b: Placed, arrow: boolean) {
  const [dx, dy] = [b.x - a.x, b.y - a.y];
  const length = Math.hypot(dx, dy) || 1;
  const [cx, cy] = [(a.x + b.x) / 2 - dy * 0.14, (a.y + b.y) / 2 + dx * 0.14];
  const end = Math.hypot(b.x - cx, b.y - cy) || 1;
  const gap = length > b.r ? b.r + (arrow ? 6 : 0) : 0;
  return `M${a.x},${a.y}Q${cx},${cy} ${b.x - ((b.x - cx) / end) * gap},${b.y - ((b.y - cy) / end) * gap}`;
}

const slice = d3.arc();
const slices = d3.pie<string>().value(1).sort(null);

/** A work: in the colours of its groups, one slice for each, and hollow when nothing was read in it. */
function Mark({ n, colors, chosen }: { n: Placed; colors: string[]; chosen: boolean }) {
  const [only = GREY] = colors;
  return (
    <>
      <circle cx={n.x} cy={n.y} r={Math.max(12, n.r)} fill="transparent" />
      {colors.length < 2 ? <circle cx={n.x} cy={n.y} r={n.r} fill={n.was_read ? only : SURFACE} stroke={n.was_read ? SURFACE : only} strokeWidth={2} /> : (
        <g transform={`translate(${n.x},${n.y})`}>
          <circle r={n.r + 1} fill={SURFACE} />
          {slices(colors).map((s, i) => <path key={i} d={slice({ startAngle: s.startAngle, endAngle: s.endAngle, innerRadius: n.was_read ? 0 : n.r - 2.5, outerRadius: n.r })!} fill={colors[i]} stroke={SURFACE} strokeWidth={1} />)}
        </g>
      )}
      {chosen && <circle cx={n.x} cy={n.y} r={n.r + 1} fill="none" stroke="#ffffff" strokeWidth={2} />}
    </>
  );
}

/** The groups of the works, with their colours. These are given before the filters by year and code, so that a filter does not paint the works again. */
function useGroups(by: GroupBy | null): Painted[] {
  const { collection, current } = useScope();
  const { data } = useData(() => (by ? api.groups({ collection, current }, by).then((d) => d.groups) : Promise.resolve([])), [by, collection, current]);
  return useMemo(() => {
    const largest = (data ?? []).filter((g) => g.key).sort((a, b) => b.works.length - a.works.length).slice(0, PALETTE.length);
    // In the order they are listed in, and not by size, so that the first colours are the first of the legend.
    const painted = (data ?? []).filter((g) => largest.includes(g)).map((g) => g.key);
    return (data ?? []).map((g) => ({ ...g, color: painted.includes(g.key) ? PALETTE[painted.indexOf(g.key)] : GREY }));
  }, [data]);
}

/** The drawing goes to a page where the legend of the screen is not. */
function save(svg: SVGSVGElement, groups: Painted[], name: string) {
  const copy = svg.cloneNode(true) as SVGSVGElement;
  const W = svg.width.baseVal.value;
  let [x, y] = [14, H + 14];
  for (const g of groups) {
    const wide = g.label.length * 6.4 + 34;
    if (x > 14 && x + wide > W) [x, y] = [14, y + 20];
    const entry = d3.create('svg:g');
    entry.append('circle').attr('cx', x).attr('cy', y - 4).attr('r', 5).attr('fill', g.color);
    entry.append('text').attr('x', x + 10).attr('y', y).attr('fill', INK).text(g.label);
    copy.append(entry.node()!);
    x += wide;
  }
  if (groups.length) {
    const tall = y + 12;
    copy.setAttribute('height', String(tall));
    copy.setAttribute('viewBox', `0 0 ${W} ${tall}`);
    copy.querySelector('rect')!.setAttribute('height', String(tall));
  }
  saveSvg(copy, name);
}

// The names of the columns that Gephi looks for are in English, and it wants them so.

/** Every work, also those tied to no other. */
const nodesSheet = (data: Net, by: GroupBy | null, groups: WorkGroup[]): Row[] => [
  ['Label', 'Id', tr`Autor`, tr`Título`, tr`Ano`, ...(data.coupled ? [tr`Obras que cita`, tr`Obras com referências em comum`] : [tr`Obras do acervo que cita`, tr`Obras do acervo que a citam`]), tr`Citações lidas`, ...(by ? [by === 'collection' ? tr`Coleções` : tr`Correntes`] : [])],
  ...data.nodes.map((n) => [
    shortWork(n), n.id, n.author, n.title, n.year || null, ...(data.coupled ? [n.references, n.lines] : [n.cites, n.cited_by]), n.was_read ? tr`sim` : tr`não`,
    ...(by ? [listed(groups.filter((g) => g.key && g.works.includes(n.id)).map((g) => g.label))] : []),
  ]),
];

function edgesSheet(data: Net): Row[] {
  const names = new Map(data.nodes.map((n) => [n.id, fullWork(n)]));
  if (data.coupled) {
    const { sources, edges } = data.of;
    return [
      ['Type', 'Source', 'Target', 'Weight', tr`Primeira obra`, tr`Segunda obra`, tr`Obras citadas pelas duas`],
      ...edges.map((e) => ['Undirected', e.source, e.target, e.shared.length, names.get(e.source), names.get(e.target), listed(e.shared.map((i) => fullWork({ ...sources[i], id: 0 })))]),
    ];
  }
  return [
    ['Type', 'Source', 'Target', 'Weight', tr`Obra que cita`, tr`Obra citada`, ...Object.values(STANCES).map((s) => s.label)],
    ...data.of.edges.map((e) => ['Directed', e.source, e.target, e.ids.length, names.get(e.source), names.get(e.target), ...Object.keys(STANCES).map((s) => e.stances[s] ?? 0)]),
  ];
}

/** The works of the library, from the oldest to the newest, and what ties them: that one cites the other, or that they cite the same works. */
export function Network() {
  const scope = useScope();
  const { params, chosen, change } = useMap();
  const coupled = params.get('modo') === 'comum';
  const least = Number(params.get('minimo')) || LEAST[0];
  const by = (Object.keys(COLORS) as GroupBy[]).find((k) => FILTER[k] === params.get('cor')) ?? null;
  const [typed, setTyped] = useState('');
  const groups = useGroups(by);
  const { data, error } = useData(() => (coupled ? api.coupling(scope, least).then(ofCoupling) : api.network(scope).then(ofCitations)), [scopeKey(scope), coupled, coupled && least]);
  const most = data?.coupled ? data.of.most : 0;
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 mb-4 text-xs text-muted">
        <Tabs value={coupled ? 'comum' : ''} options={MODES} onChange={(modo) => change({ modo: modo || null, s: chosen.startsWith('n') ? chosen : null })} />
        {coupled && (
          <label className="flex items-center gap-1.5">{tr`Ligar com`}
            <select className="input" value={least} onChange={(e) => change({ minimo: Number(e.target.value) === LEAST[0] ? null : e.target.value, s: chosen.startsWith('n') ? chosen : null })}>
              {[...new Set([...LEAST.filter((n) => n <= most), LEAST[0], least])].sort((a, b) => a - b).map((n) => <option key={n} value={n}>{tr`${n} ou mais`}</option>)}
            </select>
          </label>
        )}
        <select className="input" aria-label={tr`Cores`} value={by ? FILTER[by] : ''} onChange={(e) => change({ cor: e.target.value || null })}>
          <option value="">{tr`Sem cores`}</option>
          {(Object.keys(COLORS) as GroupBy[]).map((k) => <option key={k} value={FILTER[k]}>{COLORS[k]}</option>)}
        </select>
        <input className="input w-56" type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={tr`Achar autor ou título`} aria-label={tr`Achar uma obra na rede`} aria-describedby="rede-achadas"
          onKeyDown={(e) => {
            if (e.key === 'Escape') { e.nativeEvent.stopImmediatePropagation(); setTyped(''); }
            if (e.key === 'Enter') document.querySelector<HTMLButtonElement>('#rede-achadas button')?.click();
          }} />
      </div>
      {!data ? <Loading error={error} /> : !data.nodes.length ? <Empty title={tr`Nenhuma obra com esses filtros`} /> : <Drawing data={data} by={by} groups={by ? groups : []} typed={typed} onFound={() => setTyped('')} />}
    </>
  );
}

function Drawing({ data, by, groups: all, typed, onFound }: { data: Net; by: GroupBy | null; groups: Painted[]; typed: string; onFound: () => void }) {
  const { chosen, choose, change } = useMap();
  const [ref, width] = useWidth<HTMLDivElement>();
  const svg = useRef<SVGSVGElement>(null);
  const [over, setOver] = useState('');
  const [held, setHeld] = useState<string | null>(null); // the group clicked in the legend
  useEffect(() => { setHeld(null); setOver(''); }, [by, all]);
  useEscape(() => (chosen ? choose(null) : setHeld(null)));

  const linked = useMemo(() => data.nodes.filter((n) => n.lines), [data]);
  const alone = useMemo(() => data.nodes.filter((n) => !n.lines), [data]);
  const W = Math.max(640, width);
  const file = data.coupled ? tr`referencias-em-comum` : tr`rede-do-acervo`;
  const { nodes, ticks } = useMemo(() => layout(linked, data.edges, W, data.coupled), [linked, data, W]);
  const groups = useMemo(() => {
    const here = new Set(linked.map((n) => n.id));
    return all.map((g) => ({ ...g, works: g.works.filter((w) => here.has(w)) })).filter((g) => g.works.length);
  }, [all, linked]);
  // Many small groups are all grey, and one slice says it.
  const colors = useMemo(() => new Map(linked.map((n) => [n.id, [...new Set(groups.filter((g) => g.works.includes(n.id)).map((g) => g.color))]])), [groups, linked]);

  const words = fold(typed).split(/\s+/).filter(Boolean);
  const found = words.length ? data.nodes.filter((n) => { const text = fold(`${n.author} ${n.title} ${n.year || ''}`); return words.every((w) => text.includes(w)); }) : null;

  // What stands out: what the mouse is on, then what is being looked for, what was chosen, and the group of the legend.
  const [at] = (over || (found ? '' : chosen)).split('\n');
  const node = at.startsWith('n') ? nodes.get(Number(at.slice(1))) : undefined;
  const edge = data.edges.find((e) => e.key === at);
  const lead = over.startsWith('g') ? over.slice(1) : !node && !edge && !found ? held : null;
  const group = groups.find((g) => g.key === lead);
  const near = node ? new Set([node.id, ...data.edges.flatMap((e) => (e.source === node.id ? [e.target] : e.target === node.id ? [e.source] : []))])
    : edge ? new Set([edge.source, edge.target]) : group ? new Set(group.works) : found ? new Set(found.map((n) => n.id)) : null;
  const edgeColor = (e: Edge) => (e === edge || (node && (e.source === node.id || (data.coupled && e.target === node.id))) ? BLUE : node && e.target === node.id ? ORANGE : '');
  const lit = data.edges.filter(edgeColor);
  const inCommon = (n: number) => times(n, tr`referência em comum`, tr`referências em comum`);
  const labelOf = (e: Edge) => { const [a, b] = [nodes.get(e.source)!, nodes.get(e.target)!].map(shortWork); return data.coupled ? tr`${a} e ${b}: ${inCommon(e.n)}` : tr`${a} cita ${b}: ${times(e.n)}`; };
  const most = d3.max(data.edges, (e) => e.n) || 1;
  const thick = (e: Edge) => (data.coupled ? 1 + 5 * Math.sqrt(e.n / most) : 1 + Math.log2(e.n) * 0.4);
  const says = (n: Node) => (data.coupled ? tr`cita ${times(n.references, tr`obra`, tr`obras`)}, e tem referências em comum com ${n.lines}` : tr`cita ${n.cites}, citada por ${n.cited_by}`);

  const pick = (n: Node) => {
    choose(`n${n.id}`);
    onFound();
    // Only in a narrow window is the drawing wider than its place.
    svg.current?.querySelector(`[data-work="${n.id}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' });
  };
  return (
    <WithPanel panel={found ? <Found works={found} nodes={nodes} onPick={pick} /> : <Panel data={data} nodes={nodes} />}>
      <div className="min-w-0">
        <div className="card overflow-hidden">
          <div className="flex flex-wrap items-center gap-x-5 gap-y-1 px-3 py-2 border-b border-line text-xs text-muted">
            {data.coupled ? <span className="flex-1 min-w-64">{tr`Cada círculo é uma obra, no ano dela. Uma linha liga duas que citam as mesmas obras, mais grossa quanto mais têm em comum; quanto maior o círculo, com mais obras ele se liga.`}</span>
              : <span className="flex-1 min-w-64">{tr`Cada círculo é uma obra, no ano dela; quanto maior, mais obras do acervo a citam; vazado, sem citações lidas. O eixo encurta os períodos sem obras.`}</span>}
            {!data.coupled && <><Key color={BLUE}>{tr`o que a obra cita`}</Key><Key color={ORANGE}>{tr`quem a cita`}</Key></>}
            <span className="ml-auto flex flex-wrap gap-2">
              <ExportCsv name={tr`${file}-nos`} label={tr`Exportar CSV: obras`} rows={() => nodesSheet(data, by, all)} />
              {data.edges.length > 0 && <ExportCsv name={tr`${file}-arestas`} label={tr`Exportar CSV: ligações`} rows={() => edgesSheet(data)} />}
              {linked.length > 0 && <button className="btn" onClick={() => save(svg.current!, groups, file)}>{tr`Salvar SVG`}</button>}
            </span>
          </div>
          {by && groups.length > 0 && (
            <div className="flex flex-wrap items-center gap-1 px-3 py-1.5 border-b border-line text-xs" role="group" aria-label={tr`Legenda das cores`}>
              {groups.map((g) => (
                <span key={g.key} className="inline-flex items-center" onMouseEnter={() => setOver(`g${g.key}`)} onMouseLeave={() => setOver('')}>
                  <button className="row inline-flex items-center gap-1.5 px-1.5 py-1 aria-pressed:bg-line" aria-pressed={held === g.key} title={tr`Destacar na rede`} onClick={() => { setHeld(held === g.key ? null : g.key); if (chosen) choose(null); }} onFocus={() => setOver(`g${g.key}`)} onBlur={() => setOver('')}>
                    <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: g.color }} />{cut(g.label, 40)}<span className="text-muted tabular-nums">{g.works.length}</span>
                  </button>
                  {g.more && <button className="text-muted hover:text-white px-1" aria-label={tr`Abrir ${g.label}`} title={by === 'collection' ? tr`Só as obras desta coleção, nas cores das que estão dentro dela` : tr`Só as obras desta corrente, nas cores das que estão dentro dela`} onClick={() => change({ [FILTER[by]]: g.key, s: null }, true)}>▾</button>}
                </span>
              ))}
              {groups.length > PALETTE.length + 1 && <span className="text-muted">{tr`As menores ficam em cinza: aponte para o nome para ver onde estão.`}</span>}
            </div>
          )}
          {linked.length === 0 ? (
            <p className="p-6 text-muted">{data.coupled ? (data.of.most ? tr`Nenhuma obra tem tantas referências em comum com outra: o máximo aqui é ${data.of.most}.` : tr`Nenhuma obra cita o mesmo que outra, com esses filtros.`) : tr`Nenhuma obra cita outra, com esses filtros.`}</p>
          ) : (
            <>
              <Hint>{node ? <><b className="text-[#e8ecf3]">{node.author || tr`Sem autor`}, {cut(node.title, 110)}</b> ({yearLabel(node.year)}): {says(node)}.</> : edge ? labelOf(edge) : group ? <><b className="text-[#e8ecf3]">{group.label}</b>{tr`: ${times(group.works.length, tr`obra ligada`, tr`obras ligadas`)} a outras.`}</> : tr`Aponte para uma obra para ver as ligações dela. Clique para fixar.`}</Hint>
              <div ref={ref} className="overflow-x-auto">
                {width > 0 && (
                  <svg ref={svg} width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="block" fontFamily="Inter Variable, sans-serif" fontSize="11" onClick={(e) => { if (e.target === e.currentTarget) { choose(null); setHeld(null); } }}>
                    <rect width={W} height={H} fill={SURFACE} pointerEvents="none" />
                    <defs>
                      {[BLUE, ORANGE].map((c) => <marker key={c} id={`seta${c.slice(1)}`} viewBox="0 0 8 8" refX="1" refY="4" markerWidth="7" markerHeight="7" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,0L8,4L0,8Z" fill={c} /></marker>)}
                    </defs>
                    {ticks.map((t) => (
                      <g key={t.year} pointerEvents="none">
                        <line x1={t.x} x2={t.x} y1={TOP} y2={BOTTOM + 6} stroke={LINE} strokeOpacity={0.6} />
                        <text x={t.x} y={H - 10} textAnchor="middle" fill={MUTED}>{t.year}</text>
                      </g>
                    ))}
                    {data.edges.map((e) => (
                      <g key={e.key} onClick={() => choose(e.key)} onMouseEnter={() => setOver(e.key)} onMouseLeave={() => setOver('')} className="cursor-pointer">
                        <path d={curve(nodes.get(e.source)!, nodes.get(e.target)!, false)} fill="none" stroke="#56627a" strokeOpacity={near ? 0.18 : 0.5} strokeWidth={thick(e)} />
                        <path d={curve(nodes.get(e.source)!, nodes.get(e.target)!, false)} fill="none" stroke="transparent" strokeWidth={9} />
                      </g>
                    ))}
                    {lit.map((e) => (
                      <path key={e.key} pointerEvents="none" d={curve(nodes.get(e.source)!, nodes.get(e.target)!, !data.coupled)} fill="none" stroke={edgeColor(e)} strokeWidth={thick(e) + 0.5} markerEnd={data.coupled ? undefined : `url(#seta${edgeColor(e).slice(1)})`} />
                    ))}
                    {[...nodes.values()].map((n) => (
                      <g key={n.id} data-work={n.id} {...pressable(`${shortWork(n)}: ${says(n)}`, () => choose(`n${n.id}`))} opacity={!near || near.has(n.id) ? 1 : 0.25}
                        onMouseEnter={() => setOver(`n${n.id}`)} onMouseLeave={() => setOver('')} onFocus={() => setOver(`n${n.id}`)} onBlur={() => setOver('')}>
                        <Mark n={n} colors={colors.get(n.id) ?? []} chosen={node?.id === n.id || !!found?.includes(n)} />
                      </g>
                    ))}
                    <g pointerEvents="none" paintOrder="stroke" stroke={SURFACE} strokeWidth={3} strokeLinejoin="round">
                      {[...nodes.values()].filter((n) => (near ? near.has(n.id) : n.label)).map((n) => {
                        const l = n.label ?? { x: n.x, y: n.y - n.r - 5, anchor: 'middle' as const };
                        return <text key={n.id} x={l.x} y={l.y} textAnchor={l.anchor} fill={INK}>{shortWork(n)}</text>;
                      })}
                    </g>
                  </svg>
                )}
              </div>
            </>
          )}
          <Checked of={data.reviewed} className="px-3 py-2 border-t border-line" />
        </div>
        {alone.length > 0 && (
          <details className="card p-3 mt-4 text-xs">
            <summary className="text-muted">{tr`${times(alone.length, tr`obra`, tr`obras`)} sem ligação com as outras`}</summary>
            <ul className="mt-2 columns-1 md:columns-2 gap-6">
              {alone.map((n) => <li key={n.id} className="py-0.5 break-inside-avoid"><a className="link" href={href('biblioteca', n.id)}>{shortWork(n)}, {cut(n.title, 60)}</a>{!n.was_read && <span className="text-muted"> {tr`· sem citações lidas`}</span>}</li>)}
            </ul>
          </details>
        )}
      </div>
    </WithPanel>
  );
}

export const Key = ({ color, children }: { color: string; children: React.ReactNode }) => (
  <span className="inline-flex items-center gap-1.5 whitespace-nowrap"><span className="w-3 h-0.5" style={{ background: color }} />{children}</span>
);

/** What is being looked for: Enter picks the first. */
function Found({ works, nodes, onPick }: { works: Node[]; nodes: Map<number, Placed>; onPick: (n: Node) => void }) {
  const [here, outside] = [works.filter((n) => nodes.has(n.id)), works.filter((n) => !nodes.has(n.id))];
  const name = (n: Node) => <>{shortWork(n)}<span className="block truncate text-muted">{n.title}</span></>;
  return (
    <div id="rede-achadas">
      <h2 className="title mb-2" aria-live="polite">{works.length ? times(works.length, tr`obra achada`, tr`obras achadas`) : tr`Nenhuma obra com esse nome`}</h2>
      {here.map((n) => <button key={n.id} className="row block w-full text-left text-xs px-1.5 py-1.5" onClick={() => onPick(n)}>{name(n)}</button>)}
      {outside.length > 0 && <h3 className="font-semibold mt-3 mb-1">{tr`Sem ligação com as outras`}</h3>}
      {outside.map((n) => <a key={n.id} className="row block text-xs px-1.5 py-1.5" href={href('biblioteca', n.id)}>{name(n)}</a>)}
    </div>
  );
}

function Panel({ data, nodes }: { data: Net; nodes: Map<number, Placed> }) {
  const { chosen, choose } = useMap();
  const [at, source] = chosen.split('\n');
  const n = data.edges.findIndex((e) => e.key === at);
  if (n >= 0) {
    const [a, b] = [nodes.get(data.edges[n].source)!, nodes.get(data.edges[n].target)!];
    if (!data.coupled) return <Passages title={tr`${shortWork(a)} cita ${shortWork(b)}`} note={b.title} ids={data.of.edges[n].ids} onBack={() => choose(`n${a.id}`)} back={tr`Voltar`} />;
    return <InCommon a={a} b={b} sources={data.of.edges[n].shared.map((i) => data.of.sources[i])} line={at} open={source} />;
  }
  const node = chosen.startsWith('n') ? nodes.get(Number(chosen.slice(1))) : undefined;
  if (!node) {
    const order = [...nodes.values()].sort((a, b) => b.weight - a.weight || b.lines - a.lines);
    if (!order.length) return <p className="text-muted">{tr`Nenhuma obra ligada.`}</p>;
    return (
      <>
        <h2 className="title mb-2">{tr`Obras ligadas`}</h2>
        <table className="w-full text-xs">
          <thead className="text-muted text-left"><tr><th className="font-normal py-1">{tr`Obra`}</th><th className="font-normal text-right pl-2">{data.coupled ? tr`Ligada a` : tr`Citada por`}</th><th className="font-normal text-right pl-2">{data.coupled ? tr`Obras que cita` : tr`Cita`}</th></tr></thead>
          <tbody>
            {order.map((n) => (
              <tr key={n.id} className="border-t border-line hover:bg-raised">
                <td className="py-1.5"><button className="link" onClick={() => choose(`n${n.id}`)}>{shortWork(n)}</button><div className="text-muted">{cut(n.title, 60)}</div></td>
                <td className="text-right tabular-nums">{n.weight}</td><td className="text-right tabular-nums">{data.coupled ? n.references : n.cites}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data.coupled && <p className="text-xs text-muted mt-3">{tr`Quem cita muitas obras tem mais em comum com qualquer outra. As fontes primárias não entram: veja`} <a className="link" href={href('mapas', 'fontes')}>{tr`o mapa delas`}</a>.</p>}
      </>
    );
  }
  const list = (title: string, edges: Edge[]) => edges.length > 0 && (
    <section className="mt-4">
      <h3 className="font-semibold mb-1">{title}</h3>
      {edges.map((e) => ({ e, n: nodes.get(e.source === node.id ? e.target : e.source)! })).sort((a, b) => b.e.n - a.e.n).map(({ e, n }) => (
        <button key={n.id} className="row w-full flex gap-2 text-left text-xs px-1.5 py-1.5" onClick={() => choose(e.key)}>
          <span className="flex-1 min-w-0">{shortWork(n)}<span className="block truncate text-muted">{n.title}</span></span><span className="text-muted whitespace-nowrap">{data.coupled ? tr`${e.n} em comum` : times(e.n)}</span>
        </button>
      ))}
    </section>
  );
  return (
    <>
      <button className="btn float-right ml-2" onClick={() => choose(null)}>{tr`Fechar`}</button>
      <h2 className="title">{node.title}</h2>
      <p className="text-muted text-xs mt-1">{node.author || tr`Sem autor`}, {yearLabel(node.year)}{data.coupled && tr` · cita ${times(node.references, tr`obra`, tr`obras`)}`}</p>
      <p className="flex gap-4 mt-3 text-xs"><a className="link" href={href('leitor', node.id)}>{tr`Abrir no Leitor`}</a>{!!node.was_read && <a className="link" href={href('mapas', 'livro', { obra: node.id })}>{tr`Mapa do livro`}</a>}</p>
      {data.coupled ? list(tr`Cita as mesmas obras que`, data.edges.filter((e) => e.source === node.id || e.target === node.id)) : (
        <>
          {list(tr`Cita`, data.edges.filter((e) => e.source === node.id))}
          {list(tr`É citada por`, data.edges.filter((e) => e.target === node.id))}
        </>
      )}
    </>
  );
}

/** What two works both cite and, of each, what the two say. */
function InCommon({ a, b, sources, line, open }: { a: Placed; b: Placed; sources: CouplingMap['sources']; line: string; open?: string }) {
  const { choose } = useMap();
  const sides = (s: CouplingMap['sources'][number]) => [a, b].map((w) => s.by_work.find((x) => x.work === w.id)?.ids ?? []);
  const one = sources.find((s) => s.key === open);
  if (one) return <Passages title={cut(one.title, 200)} note={`${one.author}${one.year ? ` (${one.year})` : ''}`} ids={sides(one).flat()} onBack={() => choose(line)} back={tr`Voltar`} />;
  return (
    <>
      <button className="btn float-right ml-2" onClick={() => choose(null)}>{tr`Fechar`}</button>
      <h2 className="title">{tr`${shortWork(a)} e ${shortWork(b)}`}</h2>
      <p className="text-xs text-muted mt-1">{tr`${times(sources.length, tr`obra citada`, tr`obras citadas`)} pelas duas, das ${a.references} que cita`} <button className="link" onClick={() => choose(`n${a.id}`)}>{shortWork(a)}</button> {tr`e das ${b.references} que cita`} <button className="link" onClick={() => choose(`n${b.id}`)}>{shortWork(b)}</button>{tr`. Clique em uma para ler o que cada autor diz dela.`}</p>
      <div className="mt-3">
        {sources.map((s) => {
          const [of, other] = sides(s).map((ids) => ids.length);
          return (
            <button key={s.key} className="row w-full flex gap-2 text-left text-xs px-1.5 py-1.5 border-t border-line" onClick={() => choose(`${line}\n${s.key}`)}>
              <span className="flex-1 min-w-0">{cut(s.title, 120)}{s.year ? ` (${s.year})` : ''}<span className="block truncate text-muted">{s.author}</span></span>
              <span className="text-muted tabular-nums whitespace-nowrap" title={tr`${times(of)} em ${shortWork(a)}, ${times(other)} em ${shortWork(b)}`}>{of} + {other}</span>
            </button>
          );
        })}
      </div>
    </>
  );
}
