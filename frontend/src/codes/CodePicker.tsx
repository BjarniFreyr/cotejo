import { useEffect, useRef, useState } from 'react';
import { useShared } from '../App';
import { tr } from '../lang';
import type { Code } from '../types';
import { Dialog } from '../ui';
import { Dot, Path, fold, matches, nameOf } from './shared';

type Row = { path: string; code?: Code; group?: string };

/** Chooses a code with the keyboard: what is written filters, the arrows walk, Enter picks. */
export function CodePicker({ title, applied, create = true, several = false, without, onPick, onClose }: {
  title: string;
  /** The codes already there: picking one of them takes it off. */
  applied?: Set<string>;
  create?: boolean;
  /** Whether Shift+Enter picks one and stays open for the next. */
  several?: boolean;
  without?: (code: Code) => boolean;
  onPick: (path: string, again: boolean) => void;
  onClose: () => void;
}) {
  const { codes: tree } = useShared();
  const [q, setQ] = useState('');
  const [at, setAt] = useState(0);
  const list = useRef<HTMLUListElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const all = (tree?.codes ?? []).filter((c) => !without?.(c));
  const name = q.trim().replace(/^cod:\s*/i, '').split('/').map((p) => p.trim().replace(/\s+/g, ' ')).filter(Boolean).join('/');
  const rows: Row[] = [];
  if (name) {
    const words = fold(name).split(/[\s/]+/);
    /** The words that are not the beginning of one in the path weigh the most; then, whether the last one begins the name. */
    const rank = (c: Code) => (c.key === name.toLowerCase() ? -1
      : 2 * words.filter((w) => !fold(c.path).split(/[^\p{L}\p{N}]+/u).some((p) => p.startsWith(w))).length + (fold(nameOf(c.path)).startsWith(words[words.length - 1]) ? 0 : 1));
    rows.push(...all.filter((c) => matches(c.path, name)).map((c) => ({ c, r: rank(c) })).sort((a, b) => a.r - b.r).map(({ c }) => ({ path: c.path, code: c })));
    if (create && !all.some((c) => c.key === name.toLowerCase())) rows.push({ path: name, group: rows.length ? '' : undefined });
  } else {
    const some = (keys: string[], group: string) => keys.map((k) => all.find((c) => c.key === k)).filter((c) => !!c).map((c, i) => ({ path: c.path, code: c, group: i ? undefined : group }));
    const pinned = tree?.pinned ?? [];
    rows.push(...some(pinned, tr`Fixados`), ...some((tree?.recent ?? []).filter((k) => !pinned.includes(k)), tr`Recentes`));
    rows.push(...all.map((c, i) => ({ path: c.path, code: c, group: i || !rows.length ? undefined : tr`Todos` })));
  }
  const active = Math.min(at, rows.length - 1);
  useEffect(() => { list.current?.children[active]?.scrollIntoView({ block: 'nearest' }); }, [active]);
  const pick = (row: Row | undefined, again: boolean) => {
    if (!row) return;
    onPick(row.path, again);
    if (again) { setQ(''); setAt(0); }
  };
  return (
    <Dialog title={title} onClose={onClose}>
      <input ref={input} data-first className="field" role="combobox" aria-expanded aria-controls="codigos-achados" aria-activedescendant={rows.length ? `codigo-${active}` : undefined} aria-label={tr`Código`} value={q}
        placeholder={create ? tr`Procure ou escreva um novo: tema/subtema` : tr`Procure um código`} onChange={(e) => { setQ(e.target.value); setAt(0); }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') setAt(Math.min(rows.length - 1, active + 1));
          else if (e.key === 'ArrowUp') setAt(Math.max(0, active - 1));
          else if (e.key === 'Enter') pick(rows[active], several && e.shiftKey);
          else return;
          e.preventDefault();
        }} />
      <ul ref={list} id="codigos-achados" role="listbox" className="mt-2 h-80 overflow-y-auto">
        {rows.map((r, i) => {
          const on = !!r.code && !!applied?.has(r.code.key);
          return (
            <li key={`${i}|${r.path}`} id={`codigo-${i}`} role="option" aria-selected={i === active} onClick={(e) => pick(r, several && e.shiftKey)}
              className={`px-2 py-1.5 rounded cursor-pointer ${i === active ? 'bg-raised outline outline-1 outline-line' : 'hover:bg-raised/60'} ${r.group ? 'mt-1' : ''}`}>
              {r.group && <span className="block text-[11px] text-muted mb-0.5">{r.group}</span>}
              <span className="flex items-center gap-2">
                {r.code ? <><Dot color={r.code.color} /><span className="flex-1 min-w-0"><Path path={r.path} /></span></> : <span className="flex-1">{tr`Criar`} <strong>{r.path}</strong></span>}
                <span className="text-xs text-muted">{on ? tr`aplicado: escolher tira` : r.code?.total || ''}</span>
              </span>
            </li>
          );
        })}
        {!rows.length && <li className="text-muted p-2">{tree ? tr`Nenhum código com esse nome.` : tr`Carregando…`}</li>}
      </ul>
      <p className="text-xs text-muted mt-2">{tr`Enter ${applied ? tr`aplica` : tr`escolhe`}${several && tr` · Shift+Enter aplica e continua aqui`} · Esc fecha`}</p>
    </Dialog>
  );
}
