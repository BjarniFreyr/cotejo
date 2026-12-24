import { useState } from 'react';
import { useShared } from '../App';
import { tr } from '../lang';
import type { Code } from '../types';
import { Dot, above, isUnder, matches, nameOf } from './shared';

const CLOSED = 'cotejo.codigos.fechados';

/**
 * The codes, each under the one it is in. A branch can be closed, and stays so. A click chooses one alone; the box, or Ctrl, puts it with the
 * others or takes it off. With `aim`, each has a button that puts it on what is selected in the Reader: the name never does it.
 */
export function Tree({ chosen, excluded, onChoose, onToggle, aim }: {
  chosen: string[]; excluded: string[]; onChoose: (key: string) => void; onToggle: (key: string) => void;
  /** `codes` are those it already has; null when there is nothing to put a code on. */
  aim?: { codes: string[] | null; onApply: (path: string, on: boolean, stay: boolean) => void };
}) {
  const { codes: tree } = useShared();
  const [q, setQ] = useState('');
  const [closed, setClosed] = useState<Set<string>>(() => new Set(JSON.parse(localStorage.getItem(CLOSED) ?? '[]')));
  const all = tree?.codes ?? [];
  const parents = new Set(all.flatMap((c) => above(c.key).slice(-1)));
  const found = q.trim() ? new Set(all.filter((c) => matches(c.path, q)).flatMap((c) => [c.key, ...above(c.key)])) : null;
  const shown = all.filter((c) => (found ? found.has(c.key) : !above(c.key).some((k) => closed.has(k))));
  const toggle = (key: string) => {
    const next = new Set(closed);
    if (!next.delete(key)) next.add(key);
    setClosed(next);
    localStorage.setItem(CLOSED, JSON.stringify([...next]));
  };
  const row = (c: Code) => {
    const level = above(c.key).length;
    const open = !closed.has(c.key) || !!found;
    const on = chosen.includes(c.key);
    const out = excluded.includes(c.key);
    const hidden = !open && chosen.some((k) => k !== c.key && isUnder(k, c.key));
    return (
      <li key={c.key} className={`group flex items-center rounded border-l-2 ${on ? 'bg-raised border-accent' : 'border-transparent hover:bg-raised/60'}`} style={{ paddingLeft: level * 16 }}>
        {parents.has(c.key) ? <button className={`w-5 shrink-0 ${hidden ? 'text-accent' : 'text-muted'}`} title={hidden ? tr`Há um código escolhido aqui dentro` : undefined} disabled={!!found} aria-expanded={open} aria-label={open ? tr`Fechar ${c.path}` : tr`Abrir ${c.path}`} onClick={() => toggle(c.key)}>{open ? '▾' : '▸'}</button> : <span className="w-5 shrink-0" />}
        <input type="checkbox" className={`shrink-0 mr-2 ${chosen.length ? '' : 'opacity-40 group-hover:opacity-100 focus-visible:opacity-100'}`} checked={on} aria-label={tr`Somar ${c.path} à seleção`} title={tr`Somar à seleção, ou tirar dela (também com Ctrl + clique no nome)`} onChange={() => onToggle(c.key)} />
        <button className="flex-1 min-w-0 flex items-center gap-2 py-1 pr-2 text-left" aria-current={on || undefined} title={c.memo || undefined} onClick={(e) => (e.ctrlKey || e.metaKey ? onToggle : onChoose)(c.key)}>
          <Dot color={c.color} />
          <span className={`flex-1 min-w-0 truncate ${out ? 'line-through text-muted' : ''}`} title={out ? tr`Os trechos com este código ficam de fora` : undefined}>{nameOf(c.path)}</span>
          {tree!.pinned.includes(c.key) && <span className="text-xs text-muted" title={tr`Fixado: Ctrl+Shift+${tree!.pinned.indexOf(c.key) + 1}`}>{tree!.pinned.indexOf(c.key) + 1}</span>}
          <span className="text-xs text-muted tabular-nums" title={c.total !== c.own ? tr`${c.own} com este código, ${c.total} contando os que estão dentro dele` : undefined}>{c.total || ''}</span>
        </button>
        {aim && <Apply path={c.path} on={aim.codes?.includes(c.key) ?? null} onApply={aim.onApply} />}
      </li>
    );
  };
  return (
    <>
      <input id="procurar-codigo" className="input w-full mb-2" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Procurar código`} aria-label={tr`Procurar código`} />
      <ul className="overflow-y-auto flex-1 min-h-0">{shown.map(row)}</ul>
    </>
  );
}

/** Its place is kept when there is nothing to put a code on, so that nothing moves under the mouse. The second click of two is not another one. */
const Apply = ({ path, on, onApply }: { path: string; on: boolean | null; onApply: (path: string, on: boolean, stay: boolean) => void }) => (
  <button className={`shrink-0 w-8 h-6 mr-1 rounded border ${on === null ? 'invisible' : ''} ${on ? 'bg-[#1d5fb8] border-[#1d5fb8] text-white' : 'border-line text-muted hover:border-accent hover:text-white'}`}
    aria-pressed={!!on} aria-label={on ? tr`Tirar ${path} do que está no Leitor` : tr`Aplicar ${path} ao que está no Leitor`} title={on ? tr`Tirar do que está selecionado no Leitor` : tr`Aplicar ao que está selecionado no Leitor`}
    onClick={(e) => { if (e.detail < 2) onApply(path, !on, e.shiftKey); }}>{on ? '✓' : '+'}</button>
);
