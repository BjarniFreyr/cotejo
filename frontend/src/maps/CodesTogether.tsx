import { useMemo } from 'react';
import { api } from '../api';
import { Row } from '../csv';
import { tr } from '../lang';
import { href } from '../route';
import { CodesTogether as Together } from '../types';
import { Empty, Loading, Tabs, useData } from '../ui';
import { Cell, Heat, Marks, RowChoice, rowsSay, useChosen, useRowCodes } from './Heat';
import { ExportCsv, scopeKey, times, useEscape, useMap, useScope, WithPanel } from './shared';

const NEAR = { highlight: tr`No mesmo destaque`, page: tr`Na mesma página` };
type Near = keyof typeof NEAR;
const counted = (n: number, near: Near) => (near === 'page' ? times(n, tr`página`, tr`páginas`) : times(n, tr`destaque`, tr`destaques`));
const part = (n: number, of: number) => `${Math.max(1, Math.round((100 * n) / of))}%`;

/** Which codes come with which: each against the others. */
export function CodesTogether() {
  const scope = useScope();
  const { params, change } = useMap();
  const { tree, each } = useRowCodes();
  const near: Near = params.get('perto') === 'pagina' ? 'page' : 'highlight';
  const { data, error } = useData(() => api.codesTogether(scope, near, each).then((d) => ({ ...d, near })), [scopeKey(scope), near, each, tree]);
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 mb-4">
        <Tabs value={near} options={NEAR} onChange={(n) => change({ perto: n === 'page' ? 'pagina' : null, s: null })} />
        <RowChoice />
      </div>
      {!data ? <Loading error={error} /> : !data.highlights ? <Empty title={tr`Nenhum destaque codificado`}>{tr`Mude os filtros, ou codifique seus destaques no Leitor, com a tecla E.`}</Empty> : <Table data={data} near={data.near} />}
    </>
  );
}

function Table({ data, near }: { data: Together; near: Near }) {
  const { params } = useMap();
  const { codes, each, heads } = useRowCodes();
  const at = useChosen();
  useEscape(() => (at.cell || at.row || at.column != null) && at.choose(null));
  const named = heads(data.rows.map((r) => r.key));
  const says = (a: number, b: number, count: number) => {
    const [one, other] = [data.rows[a], data.rows[b]];
    return tr`${named[a].title} e ${named[b].title}: juntos em ${counted(count, near)}, ${part(count, one.count)} de ${one.count} com ${named[a].name} e ${part(count, other.count)} de ${other.count} com ${named[b].name}.`;
  };

  const { rows, columns, cells } = useMemo(() => {
    const cells = new Map(data.rows.map((r, i) => [r.key, new Map<string, Cell>([[r.key, { value: null, text: r.count, says: tr`${named[i].title}: ${counted(r.count, near)} ao todo.` }]])]));
    for (const c of data.cells) for (const [a, b] of [[c.row, c.column], [c.column, c.row]]) cells.get(data.rows[a].key)!.set(data.rows[b].key, { value: c.count, text: c.count, says: says(a, b, c.count) });
    return { cells, rows: data.rows.map((r, i) => ({ ...named[i], total: r.count })), columns: data.rows.map((_, i) => ({ ...named[i], open: undefined, total: '' })) };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data]);

  const index = (key: string | null | undefined) => data.rows.findIndex((r) => r.key === key);
  const [a, b] = at.cell ? [index(at.cell.row), index(at.cell.column)] : [index(at.row ?? at.column), -1];
  const pair = a >= 0 && b >= 0 && a !== b ? data.cells.find((c) => (c.row === a && c.column === b) || (c.row === b && c.column === a)) : undefined;
  const alone = data.alone.find((r) => r.key === at.row);
  const path = (i: number) => named[i].title.split('/').join(' › ');
  const link = (keys: string[]) => href('codigos', null, { ...Object.fromEntries(['colecao', 'corrente', 'de', 'ate'].map((k) => [k, params.get(k)])), e: keys.join('\n'), dentro: each ? 'nao' : null });

  /** A square table: a code against itself has its total. Those that come with no other are at the end. */
  const sheet = (): Row[] => {
    const all = [...data.rows, ...data.alone];
    const names = heads(all.map((r) => r.key)).map((h) => h.full);
    const cells = all.map((r, i) => all.map((_, n) => (n === i ? r.count : 0)));
    for (const c of data.cells) cells[c.row][c.column] = cells[c.column][c.row] = c.count;
    return [[near === 'page' ? tr`Código (páginas)` : tr`Código (destaques)`, ...names], ...cells.map((r, i) => [names[i], ...r])];
  };

  const panel = pair ? (
    <Marks ids={pair.marks} title={tr`${path(a)} e ${path(b)}`} note={near === 'page' ? tr`de um ou de outro, em ${counted(pair.count, near)} que ${pair.count === 1 ? tr`tem` : tr`têm`} os dois` : null}
      link={near === 'highlight' ? link([data.rows[a].key, data.rows[b].key]) : undefined} />
  ) : alone ? <Marks ids={alone.marks} title={heads([alone.key])[0].title.split('/').join(' › ')} link={link([alone.key])} />
    : a >= 0 && (b < 0 || a === b) ? <Marks ids={data.rows[a].marks} title={path(a)} link={link([data.rows[a].key])} />
      : <About data={data} near={near} names={named.map((n) => n.name)} rows={rowsSay(codes, each)} />;
  return (
    <WithPanel panel={panel}>
      {data.rows.length ? <Heat rows={rows} columns={columns} cells={cells} total={near === 'page' ? tr`Páginas` : tr`Destaques`} action={<ExportCsv name={tr`codigos-juntos-${near === 'page' ? tr`paginas` : tr`destaques`}`} rows={sheet} />}
        hint={tr`O número é o de ${near === 'page' ? tr`páginas que têm` : tr`destaques com`} os dois códigos; o tracejado, o total do código. Clique nele para ler os trechos.`} />
        : <Empty title={tr`Nenhum código aparece com outro`}>{near === 'highlight' ? <>{tr`Nenhum destaque tem dois destes códigos. Veja também`} <strong>{tr`Na mesma página`}</strong>{tr`, ou`} <strong>{tr`Código por código`}</strong>.</> : tr`Nenhuma página tem dois destes códigos.`}</Empty>}
    </WithPanel>
  );
}

function About({ data, near, names, rows }: { data: Together; near: Near; names: string[]; rows: string }) {
  const { heads } = useRowCodes();
  const { choose } = useMap();
  const pairs = [...data.cells].sort((x, y) => y.count - x.count).slice(0, 12);
  const alone = heads(data.alone.map((r) => r.key));
  return (
    <>
      <h2 className="title mb-2">{tr`Que códigos andam juntos`}</h2>
      {pairs.length > 0 && (
        <ul className="text-xs mb-3">
          {pairs.map((c) => (
            <li key={`${c.row}-${c.column}`}>
              <button className="row w-full flex gap-2 text-left px-1.5 py-1" onClick={() => choose(`c\n${data.rows[c.column].key}\n${data.rows[c.row].key}`)}>
                <span className="flex-1 min-w-0">{names[c.row]} <span className="text-muted">{tr`e`}</span> {names[c.column]}</span><span className="text-muted tabular-nums">{counted(c.count, near)}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <p className="text-xs text-muted">{rows}</p>
      <p className="text-xs text-muted mt-2">{near === 'highlight' ? tr`Dois códigos andam juntos quando estão no mesmo destaque.` : tr`Dois códigos andam juntos quando estão na mesma página, no mesmo destaque ou em dois. Um EPUB não tem páginas: conta como uma cada trecho de 2 mil caracteres do texto.`}</p>
      {data.lost > 0 && <p className="text-xs text-muted mt-2">{data.lost === 1 ? tr`1 destaque ficou de fora: não foi achada a página dele.` : tr`${data.lost} destaques ficaram de fora: não foi achada a página deles.`}</p>}
      {data.alone.length > 0 && (
        <>
          <h3 className="font-semibold mt-4 mb-1">{tr`Não aparecem com outro`}</h3>
          <ul className="text-xs">
            {data.alone.map((r, i) => (
              <li key={r.key} className="flex gap-2 py-0.5 px-1.5">
                {r.count ? <button className="link flex-1 min-w-0" title={alone[i].title} onClick={() => choose(`l\n\n${r.key}`)}>{alone[i].name}</button> : <span className="flex-1 min-w-0">{alone[i].name}</span>}
                {alone[i].open && <button className="text-muted hover:text-white px-1" aria-label={tr`Abrir ${alone[i].name}`} title={tr`Ver os códigos que estão dentro dele`} onClick={alone[i].open}>▾</button>}
                <span className="text-muted">{counted(r.count, near)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}
