import { ReactNode, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { CodedItem } from '../codes/CodedItem';
import { CodeChoice } from '../codes/CodeChoice';
import { Dot, above, find, nameOf } from '../codes/shared';
import { tr } from '../lang';
import { CodedPassages, CodeTree, yearLabel } from '../types';
import { Loading, Tabs, useData } from '../ui';
import { codeParams, Hint, inkOn, shade, times, useCodeLimit, useMap } from './shared';

// What the tables of codes share: the table, the choice of the rows, and the highlights of a cell.

export interface Head {
  key: string;
  name: string;
  /** Said when the mouse stops on it. */
  title: string;
  total: ReactNode;
  /** The colour of a code; without it there is no dot. */
  color?: string;
  /** Goes down one level, when there is one. */
  open?: () => void;
}
export interface Cell {
  /** What the colour says; null for one that is only written, as the total of a code against itself. */
  value: number | null;
  text: ReactNode;
  says: string;
}

/** What was chosen in a table, from the address: a cell, a whole row or a whole column. */
export function useChosen() {
  const { chosen, choose } = useMap();
  const [kind, column, row] = chosen.split('\n');
  return { cell: kind === 'c' ? { column, row } : null, row: kind === 'l' ? row : null, column: kind === 'o' ? column : null, choose };
}

export function Heat({ rows, columns, cells, hint, total, action }: { rows: Head[]; columns: Head[]; cells: Map<string, Map<string, Cell>>; hint: ReactNode; total: string; action?: ReactNode }) {
  const { chosen, choose } = useMap();
  const [over, setOver] = useState<{ row: string; column: string } | null>(null);
  const pick = useRef(choose);
  pick.current = choose;
  const color = useMemo(() => shade(Math.max(1, ...[...cells.values()].flatMap((r) => [...r.values()].map((c) => c.value ?? 0)))), [cells]);
  const said = over && cells.get(over.row)?.get(over.column)?.says;
  // The mouse is on a cell of thousands: only the hint and the headings are drawn again.
  const at = (e: React.SyntheticEvent) => {
    const { row, column } = (e.target as HTMLElement).closest<HTMLElement>('[data-column]')?.dataset ?? {};
    setOver((before) => (row === before?.row && column === before?.column ? before : row != null && column != null ? { row, column } : null));
  };
  const body = useMemo(() => rows.map((r) => (
    <tr key={r.key} className={chosen === `l\n\n${r.key}` ? 'bg-raised' : ''}>
      <th scope="row" className="sticky left-0 z-10 bg-card font-normal text-left min-w-44 max-w-72 px-2 py-1">
        <span className="flex items-center gap-2">
          {r.color != null && <Dot color={r.color} />}
          <button className="text-left hover:text-white break-words min-w-0" title={r.title} aria-pressed={chosen === `l\n\n${r.key}`} onClick={() => pick.current(`l\n\n${r.key}`)}>{r.name}</button>
          {r.open && <button className="text-muted hover:text-white px-1" aria-label={tr`Abrir ${r.name}`} title={tr`Ver os códigos que estão dentro dele`} onClick={r.open}>▾</button>}
        </span>
      </th>
      <td className="text-right tabular-nums px-1.5 text-muted">{r.total}</td>
      {columns.map((c) => {
        const cell = cells.get(r.key)?.get(c.key);
        if (!cell) return <td key={c.key} className="w-10 min-w-10 h-7 bg-page rounded-sm" />;
        const fill = cell.value == null ? 'transparent' : color(cell.value);
        const id = `c\n${c.key}\n${r.key}`;
        return (
          <td key={c.key} className="p-0 h-7">
            <button className="w-10 h-full min-h-7 rounded-sm tabular-nums" data-row={r.key} data-column={c.key} aria-label={cell.says} aria-pressed={chosen === id}
              style={{ background: fill, color: cell.value == null ? 'var(--color-muted)' : inkOn(fill), border: cell.value == null ? '1px dashed var(--color-line)' : undefined, outline: chosen === id ? '2px solid #fff' : undefined }}
              onClick={() => pick.current(id)}>{cell.text}</button>
          </td>
        );
      })}
    </tr>
  )), [rows, columns, cells, chosen, color]);
  return (
    <div className="card overflow-hidden min-w-0">
      <Hint action={action}>{said ? <span className="text-[#e8ecf3]">{said}</span> : hint}</Hint>
      <div className="overflow-auto max-h-[calc(100vh-280px)]">
        <table className="border-separate border-spacing-0.5 text-xs" onMouseOver={at} onMouseLeave={() => setOver(null)} onFocus={at} onBlur={() => setOver(null)}>
          <thead>
            <tr>
              <th className="sticky left-0 top-0 z-20 bg-card" />
              <th scope="col" className="sticky top-0 z-10 bg-card align-bottom font-normal text-muted text-right px-1.5">{total}</th>
              {columns.map((c) => (
                <th key={c.key} scope="col" className={`sticky top-0 z-10 bg-card align-bottom p-0 font-normal ${over?.column === c.key || chosen === `o\n${c.key}` ? 'text-white' : 'text-muted'}`}>
                  <div className="flex flex-col items-center gap-1 pb-0.5">
                    <button className="[writing-mode:vertical-rl] rotate-180 max-h-44 overflow-hidden text-ellipsis whitespace-nowrap py-1 w-10 leading-10 hover:text-white" aria-pressed={chosen === `o\n${c.key}`} title={c.title} onClick={() => choose(`o\n${c.key}`)}>{c.name}</button>
                    {c.color != null && <Dot color={c.color} />}
                    <span className="tabular-nums">{c.total}</span>
                    {columns.some((x) => x.open) && (c.open ? <button className="hover:text-white text-base leading-4 px-1.5" aria-label={tr`Abrir ${c.name}`} title={tr`Ver o que está dentro`} onClick={c.open}>▾</button> : <span className="h-4" />)}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>{body}</tbody>
        </table>
      </div>
    </div>
  );
}

const LEVELS = { '': tr`Por tema`, cada: tr`Código por código` };

/** Which codes are in the rows. They are chosen side by side, and never crossed: to cross them is what the tables do. */
export function useRowCodes() {
  const { codes: tree } = useShared();
  const { params, change } = useMap();
  const codes = useCodeLimit().code ?? [];
  const each = params.get('nivel') === 'cada';
  const inside = new Set((tree?.codes ?? []).flatMap((c) => above(c.key)));
  const only = codes.length === 1 ? codes[0] : '';
  /** What the rows of a table are called: by the last name, unless two have the same or only the whole path tells them. */
  const heads = (keys: string[]) => {
    const names = keys.map((k) => nameOf(find(tree, k)?.path ?? k));
    return keys.map((key, i) => {
      const path = find(tree, key)?.path ?? key;
      const alone = !each && key === only && inside.has(key); // what is in none of those under it
      return {
        key, title: path, color: find(tree, key)?.color ?? '', full: alone ? tr`só ${path}` : path,
        name: alone ? tr`só ${names[i]}` : each || names.filter((n) => n === names[i]).length > 1 ? path.split('/').join(' › ') : names[i],
        open: !each && key !== only && inside.has(key) ? () => change({ ...codeParams({ code: [key] }), s: null }, true) : undefined,
      };
    });
  };
  return { tree, codes, each, heads };
}

export function RowChoice() {
  const { tree, codes, each } = useRowCodes();
  const { change } = useMap();
  const used = (tree?.codes ?? []).filter((c) => c.total).map((c) => ({ key: c.key, path: c.path, n: c.total }));
  const up = codes.length === 1 ? above(find(tree, codes[0])?.path ?? codes[0]).pop() : undefined;
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
      <span>{tr`Códigos`}</span>
      <CodeChoice options={used} first={{ '': tr`Todos` }} codes={codes} every={false} combine={false} onChange={(code) => change({ ...codeParams({ code }), s: null })} />
      {codes.length > 0 && <button className="btn" onClick={() => change({ ...codeParams({ code: up ? [up.toLowerCase()] : [] }), s: null }, true)}>{up ? tr`Subir para ${nameOf(up)}` : tr`Todos os códigos`}</button>}
      <Tabs value={each ? 'cada' : ''} options={LEVELS} onChange={(nivel) => change({ nivel: nivel || null, s: null })} />
    </div>
  );
}

/** What the rows stand for, for the panel of each table. */
export const rowsSay = (codes: string[], each: boolean) => (each ? tr`Cada linha é um código, sem contar os que estão dentro dele.`
  : tr`${codes.length > 1 ? tr`As linhas são os códigos escolhidos` : codes.length ? tr`As linhas são os códigos que estão logo dentro do escolhido` : tr`As linhas são os códigos do primeiro nível`}, e cada um conta também os que estão dentro dele.`);

// --------------------------------------------------------------------------- the highlights of a cell

const AT_ONCE = 500;

async function load(ids: number[]): Promise<CodedPassages['groups']> {
  const parts = await Promise.all(Array.from({ length: Math.ceil(ids.length / AT_ONCE) }, (_, i) => api.marks(ids.slice(i * AT_ONCE, (i + 1) * AT_ONCE))));
  const groups = new Map<number, CodedPassages['groups'][number]>();
  for (const g of parts.flatMap((p) => p.groups)) {
    const same = groups.get(g.work.id);
    groups.set(g.work.id, same ? { ...same, total: same.total + g.total, items: [...same.items, ...g.items].sort((a, b) => a.page_num - b.page_num) } : g);
  }
  return [...groups.values()];
}

function Of({ group: { work, items }, tree, first }: { group: CodedPassages['groups'][number]; tree: CodeTree | null; first: number }) {
  const [shown, setShown] = useState(first);
  return (
    <section className="mt-4">
      <h3 className="font-semibold">{work.title} <span className="text-muted font-normal">({yearLabel(work.year)})</span></h3>
      {items.slice(0, shown).map((i) => <CodedItem key={i.id} item={i} tree={tree} />)}
      {items.length > shown && <button className="btn w-full" onClick={() => setShown(shown + 20)}>{tr`Mostrar mais (${items.length - shown})`}</button>}
    </section>
  );
}

/** The highlights behind a cell. `link` is where the area of codes shows the same, to export them or use them as evidence. */
export function Marks({ title, note, ids, link }: { title: ReactNode; note?: ReactNode; ids: number[]; link?: string }) {
  const { codes: tree } = useShared();
  const { choose } = useMap();
  const { data, error } = useData(() => load(ids), [ids.join(), tree]);
  return (
    <>
      <button className="btn float-right ml-2" onClick={() => choose(null)}>{tr`Fechar`}</button>
      <h2 className="title">{title}</h2>
      <p className="text-muted text-xs mt-1">{times(ids.length, tr`destaque`, tr`destaques`)}{note && <> · {note}</>}{link && <> · <a className="link" href={link}>{tr`Abrir em Códigos`}</a></>}</p>
      {!data ? <Loading error={error} /> : data.map((g) => <Of key={`${g.work.id}|${ids.join()}`} group={g} tree={tree} first={data.length > 3 ? 3 : 15} />)}
    </>
  );
}
