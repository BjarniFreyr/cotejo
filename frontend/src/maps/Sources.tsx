import { useMemo, useState } from 'react';
import { api } from '../api';
import { listed, Row } from '../csv';
import { tr } from '../lang';
import { SourceNode, SourcesMap } from '../types';
import { Empty, Loading, Tabs, useData } from '../ui';
import { BLUE, Checked, ExportCsv, fullWork, scopeKey, shortWork, SideBySide, times, useMap, useScope } from './shared';

const CUTS = { '': tr`Todas`, exclusivas: tr`Exclusivas`, compartilhadas: tr`Compartilhadas` };
type Cut = keyof typeof CUTS;
const SAYS: Record<Cut, string> = {
  '': '',
  exclusivas: tr`Citadas por uma só obra, entre as que os filtros deixam. O que só uma obra usa conta uma vez, com tudo o que tem dentro.`,
  compartilhadas: tr`Citadas por duas ou mais obras. “Sem arquivo indicado” e outros nomes que juntam fontes diferentes não contam.`,
};
const ORDERS = { '': tr`Obras que citam`, citacoes: tr`Total de citações` };
type Order = keyof typeof ORDERS;

/** `way`: it is only what leads to the sources asked for, and not one of them. */
type Node = SourceNode & { way?: boolean; children: Node[] };

const plain = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const idsUnder = (n: Node): number[] => [...n.ids, ...n.children.flatMap(idsUnder)];
const pathTo = (nodes: Node[], key: string): Node[] | null => {
  for (const n of nodes) {
    if (n.key === key) return [n];
    const below = pathTo(n.children, key);
    if (below) return [n, ...below];
  }
  return null;
};
/** The branches that lead to a name, and everything under it. */
const matching = (nodes: Node[], q: string): Node[] => nodes.flatMap((n) => {
  if (plain(n.label).includes(q)) return [n];
  const children = matching(n.children, q);
  return children.length ? [{ ...n, children, way: true }] : [];
});

/** What leads to some sources counts only them. */
const leading = (n: Node, children: Node[]): Node => {
  const works = new Map<number, number>();
  for (const [work, count] of children.flatMap((c) => c.works)) works.set(work, (works.get(work) ?? 0) + count);
  return { ...n, way: true, ids: [], children, works: [...works], count: children.reduce((sum, c) => sum + c.count, 0) };
};
/** The sources only one work cites, whole. The first level is the kind of source, and not a source. */
const exclusive = (nodes: Node[], depth = 0): Node[] => nodes.flatMap((n) => {
  if (depth && n.works.length === 1) return [n];
  const children = exclusive(n.children, depth + 1);
  return children.length ? [leading(n, children)] : [];
});
/** Those that two works or more cite. What is inside one and only one work cites is not listed, but is still of it. */
const shared = (nodes: Node[], depth = 0): Node[] => nodes.flatMap((n) => {
  const children = shared(n.children, depth + 1);
  if (!depth || n.works.length < 2 || n.vague) return children.length ? [leading(n, children)] : [];
  const inside = new Set(children.flatMap(idsUnder));
  return [{ ...n, children, ids: idsUnder(n).filter((i) => !inside.has(i)) }];
});
/** One used by a single work counts once, and not again for each box in it. */
const howMany = (nodes: Node[]): number => nodes.reduce((sum, n) => sum + (n.way ? 0 : 1) + (n.way || n.works.length > 1 ? howMany(n.children) : 0), 0);

const UNPLACED = tr`Sem arquivo indicado`; // as in primary_sources.py
/** The years and the boxes stay in their sequence, after the others. */
const ordered = (nodes: Node[], by: Order): Node[] => {
  const inSequence = (n: Node) => n.level === 'ano' || n.level === 'caixa';
  const [works, count] = [(a: Node, b: Node) => b.works.length - a.works.length, (a: Node, b: Node) => b.count - a.count];
  const most = nodes.filter((n) => !inSequence(n)).sort((a, b) => Number(a.label === UNPLACED) - Number(b.label === UNPLACED) || (by ? count(a, b) || works(a, b) : works(a, b) || count(a, b)));
  return [...most, ...nodes.filter(inSequence)].map((n) => ({ ...n, children: ordered(n.children, by) }));
};

/** What the server calls each level, as it is shown. */
const LEVELS: Record<string, string> = { tipo: tr`tipo`, arquivo: tr`arquivo`, fundo: tr`fundo`, 'série': tr`série`, caixa: tr`caixa`, 'título': tr`título`, ano: tr`ano` };
const COLUMNS = [tr`Tipo`, tr`Arquivo ou título`, tr`Fundo ou subtítulo`, tr`Série`, tr`Caixa ou volume`, tr`Ano`];
/** A row for each source, with what it is in. The citations of an archive are also those of its boxes: only the last count can be summed, as it leaves out those of the rows inside. */
function sheetOf(nodes: Node[], names: Map<number, string>): Row[] {
  const rows: Row[] = [[...COLUMNS, tr`Nível`, tr`Obras que citam`, tr`Citações`, tr`Citações sem repetir (para somar)`, tr`Quem cita`]];
  const walk = (some: Node[], above: Node[]) => some.forEach((n) => {
    const path = [...above, n];
    if (above.length && !n.way) {
      const at: string[] = Array(COLUMNS.length).fill('');
      path.forEach((step, i) => {
        const column = i < 2 ? i : step.level === 'série' ? 3 : step.level === 'caixa' ? 4 : step.level === 'ano' ? 5 : 2;
        at[column] += `${at[column] && ' › '}${step.label}`;
      });
      rows.push([...at, LEVELS[n.level] ?? n.level, n.works.length, n.count, n.ids.length, listed(n.works.map(([w]) => names.get(w)!))]);
    }
    walk(n.children, path);
  });
  walk(nodes, []);
  return rows;
}

/** The primary sources, from the archive down to the box, and which works used each. */
export function Sources() {
  const scope = useScope();
  const { data, error } = useData(() => api.sources(scope), [scopeKey(scope)]);
  if (!data) return <Loading error={error} />;
  if (!data.total) return <Empty title={tr`Nenhuma fonte primária`}>{tr`As obras com esses filtros não citam documentos de arquivo, jornais, relatórios ou leis.`}</Empty>;
  return <Tree data={data} />;
}

function Tree({ data }: { data: SourcesMap }) {
  const { params, change, chosen, choose } = useMap();
  const [q, setQ] = useState('');
  const cut = (params.get('corte') ?? '') as Cut;
  const order: Order = params.get('ordem') === 'citacoes' ? 'citacoes' : '';
  const cuts = useMemo(() => ({ '': data.tree as Node[], exclusivas: exclusive(data.tree), compartilhadas: shared(data.tree) }), [data]);
  const tree = useMemo(() => ordered(cuts[cut] ?? cuts[''], order), [cuts, cut, order]);
  const total = tree.reduce((sum, n) => sum + n.count, 0);
  const citing = new Set(tree.flatMap((n) => n.works.map(([w]) => w))).size;
  const path = useMemo(() => pathTo(tree, chosen), [tree, chosen]);
  const [open, setOpen] = useState(() => new Set(path ? path.slice(0, -1).map((n) => n.key) : tree.slice(0, 1).map((n) => n.key)));
  const wanted = plain(q.trim());
  const shown = useMemo(() => (wanted.length > 1 ? matching(tree, wanted) : tree), [tree, wanted]);
  const works = useMemo(() => new Map(data.works.map((w) => [w.id, w])), [data]);
  const node = path?.[path.length - 1];
  const ids = useMemo(() => (node ? idsUnder(node) : []), [node]);
  // While searching, the way down to what was found is open.
  const isOpen = (n: Node) => open.has(n.key) !== (wanted.length > 1 && !plain(n.label).includes(wanted));
  const toggle = (key: string) => setOpen((before) => { const next = new Set(before); if (!next.delete(key)) next.add(key); return next; });

  return (
    <div className="grid lg:grid-cols-[minmax(340px,440px)_minmax(0,1fr)] gap-4 items-start">
      <section className="card p-3">
        <Tabs value={cut} options={{ ...CUTS, exclusivas: `${CUTS.exclusivas} ${howMany(cuts.exclusivas)}`, compartilhadas: `${CUTS.compartilhadas} ${howMany(cuts.compartilhadas)}` }} onChange={(corte) => change({ corte: corte || null, s: null })} />
        {SAYS[cut] && <p className="text-xs text-muted px-1.5 mt-1">{SAYS[cut]}</p>}
        <input className="field my-2" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Arquivo, fundo, jornal…`} aria-label={tr`Procurar na árvore`} />
        <div className="flex flex-wrap items-center gap-2 px-1.5 mb-2 text-xs text-muted">
          <label title={tr`Os anos e as caixas ficam sempre em sequência`}>{tr`Primeiro, por`} <select className="input ml-1" value={order} onChange={(e) => change({ ordem: e.target.value })}>{Object.entries(ORDERS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select></label>
          {shown.length > 0 && <ExportCsv className="ml-auto" part={wanted.length > 1} name={tr`fontes-primarias${cut && `-${cut}`}`} rows={() => sheetOf(shown, new Map(data.works.map((w) => [w.id, fullWork(w)])))} />}
        </div>
        <p className="text-xs text-muted px-1.5 mb-1">{tr`${times(total)} de fontes primárias, em ${times(citing, tr`obra`, tr`obras`)}`}</p>
        <div className="max-h-[calc(100vh-340px)] overflow-y-auto text-xs" role="tree" aria-label={tr`Fontes primárias`}>
          {shown.length ? <Branch nodes={shown} depth={0} chosen={chosen} isOpen={isOpen} onToggle={toggle} onChoose={choose} /> : <p className="text-muted p-2">{tree.length ? tr`Nada com esse nome.` : tr`Nenhuma, com esses filtros.`}</p>}
        </div>
        {/* it counts everything in the scope, and not what these choices left out */}
        {!cut && wanted.length < 2 && <Checked of={data.reviewed} className="px-1.5 mt-2" />}
      </section>
      <section className="min-w-0">
        {!node ? <Empty title={tr`Escolha uma fonte`}>{tr`A árvore desce do arquivo ao fundo, à série e à caixa, até onde a nota diz. Clique num nome para ver quem usou aquele documento e o que diz dele.`}</Empty> : (
          <>
            <p className="text-xs text-muted">{path!.slice(0, -1).map((n, i) => <span key={n.key}>{i ? <button className="hover:text-white" onClick={() => choose(n.key)}>{n.label}</button> : n.label} › </span>)}</p>
            <h2 className="title mt-1">{node.label}</h2>
            <div className="my-3 grid xl:grid-cols-2 gap-x-8 max-w-5xl">
              {node.works.slice().sort((a, b) => b[1] - a[1]).map(([id, count]) => (
                <div key={id} className="grid grid-cols-[180px_1fr_36px] gap-3 items-center text-xs py-0.5">
                  <span className="truncate" title={works.get(id)?.title}>{shortWork(works.get(id)!)}</span>
                  <span className="h-2 rounded-r" style={{ background: BLUE, width: `${(count / Math.max(...node.works.map((w) => w[1]))) * 100}%` }} /><span className="text-right tabular-nums">{count}</span>
                </div>
              ))}
            </div>
            <SideBySide key={node.key} ids={ids} />
          </>
        )}
      </section>
    </div>
  );
}

const FIRST = 40;

/** The first level is only the kind of source, with too much in it to be read together: it opens, but cannot be chosen. */
function Branch({ nodes, depth, chosen, isOpen, onToggle, onChoose }: {
  nodes: Node[]; depth: number; chosen: string; isOpen: (n: Node) => boolean; onToggle: (key: string) => void; onChoose: (key: string) => void;
}) {
  const [all, setAll] = useState(false);
  return (
    <>
      {(all ? nodes : nodes.slice(0, FIRST)).map((n) => {
        const opened = n.children.length > 0 && isOpen(n);
        return (
          <div key={n.key} role="treeitem" aria-expanded={n.children.length ? opened : undefined} aria-selected={n.key === chosen}>
            <div className={`row flex items-start gap-1 pr-1.5 ${n.key === chosen ? 'bg-raised' : ''}`} style={{ paddingLeft: depth * 14 }}>
              {n.children.length ? <button className="w-5 text-base leading-6 text-muted shrink-0" aria-label={opened ? tr`Fechar` : tr`Abrir`} onClick={() => onToggle(n.key)}>{opened ? '▾' : '▸'}</button> : <span className="w-5 shrink-0" />}
              <button className="flex-1 min-w-0 text-left py-1" onClick={() => { if (!depth) return onToggle(n.key); onChoose(n.key); if (!isOpen(n)) onToggle(n.key); }}>
                <span className={`line-clamp-2 ${depth && n.way ? 'text-muted' : ''}`}>{n.label}</span>
                {depth > 0 && !['arquivo', 'título'].includes(n.level) && <span className="text-muted"> {LEVELS[n.level] ?? n.level}</span>}
              </button>
              <span className="text-muted tabular-nums py-1 whitespace-nowrap" title={tr`${times(n.count)} em ${times(n.works.length, tr`obra`, tr`obras`)}`}>{n.works.length > 1 && tr`${n.works.length} obras · `}{n.count}</span>
            </div>
            {opened && <Branch nodes={n.children} depth={depth + 1} chosen={chosen} isOpen={isOpen} onToggle={onToggle} onChoose={onChoose} />}
          </div>
        );
      })}
      {!all && nodes.length > FIRST && <button className="link py-1" style={{ paddingLeft: depth * 14 + 24 }} onClick={() => setAll(true)}>{tr`mais ${nodes.length - FIRST}`}</button>}
    </>
  );
}
