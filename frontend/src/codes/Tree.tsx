import { DragEvent, useEffect, useState } from 'react';
import { useShared } from '../App';
import { tr } from '../lang';
import type { Code } from '../types';
import { CODE_TYPE } from './drop';
import { Dot, above, isUnder, topsOf, matches, nameOf } from './shared';

const CLOSED = 'cotejo.codigos.fechados';
const OPENS_AFTER = 700; // milliseconds over a closed branch, with a code being dragged

/** The codes being dragged. `onDrop` puts them inside another, or at the first level when there is none; with `join`, they become one with it. */
export interface Dragging {
  codes: Code[];
  disabled: boolean;
  onStart: (codes: Code[]) => void;
  onEnd: () => void;
  onDrop: (codes: Code[], to: Code | null, join: boolean) => void;
}

/** With many, the browser would show only the line that was caught. */
function showMany(e: DragEvent, n: number) {
  const label = Object.assign(document.createElement('div'), { className: 'card fixed px-3 py-1.5 text-sm', textContent: tr`${n} códigos` });
  label.style.top = '-100px';
  document.body.append(label);
  e.dataTransfer.setDragImage(label, -12, -8);
  setTimeout(() => label.remove());
}

/**
 * The codes, each under the one it is in. A branch can be closed, and stays so. A click chooses one alone; the box, or Ctrl, puts it with the
 * others or takes it off. With `aim`, each has a button that puts it on what is selected in the Reader: the name never does it.
 *
 * A code is dragged over another to go inside it, or over the `Juntar` that shows up there to become one with it. One of those chosen
 * takes the others along. The order is always that of the names, so there is nothing to drop between two of them.
 */
export function Tree({ chosen, excluded, onChoose, onToggle, aim, dragging }: {
  chosen: string[]; excluded: string[]; onChoose: (key: string) => void; onToggle: (key: string) => void;
  /** `codes` are those it already has; null when there is nothing to put a code on. */
  aim?: { codes: string[] | null; onApply: (path: string, on: boolean, stay: boolean) => void };
  dragging: Dragging;
}) {
  const { codes: tree } = useShared();
  const [q, setQ] = useState('');
  const [closed, setClosed] = useState<Set<string>>(() => new Set(JSON.parse(localStorage.getItem(CLOSED) ?? '[]')));
  const all = tree?.codes ?? [];
  const branches = new Set(all.flatMap((c) => above(c.key).slice(-1)));
  const found = q.trim() ? new Set(all.filter((c) => matches(c.path, q)).flatMap((c) => [c.key, ...above(c.key)])) : null;
  const shown = all.filter((c) => (found ? found.has(c.key) : !above(c.key).some((k) => closed.has(k))));
  const toggle = (key: string) => {
    const next = new Set(closed);
    if (!next.delete(key)) next.add(key);
    setClosed(next);
    localStorage.setItem(CLOSED, JSON.stringify([...next]));
  };

  // Where the code being dragged would go: '' is the first level.
  const [over, setOver] = useState<{ key: string; join: boolean } | null>(null);
  const moved = topsOf(dragging.codes);
  const parents = moved.map((c) => above(c.key).pop() ?? '');
  /** One can't go inside itself, and it is already inside the one above it, which it may join. Many may join one of them. */
  const fits = (key: string, join: boolean) => moved.length > 0 && (join || parents.some((p) => p !== key))
    && !(key && moved.some((c) => isUnder(key, c.key) && !(join && moved.length > 1 && key === c.key)));
  const target = (c: Code | null) => ({
    onDragOver: (e: DragEvent) => {
      if (!moved.length) return;
      const join = !!c && !!(e.target as Element).closest('[data-join]');
      const key = c?.key ?? '';
      if (over?.key !== key || over.join !== join) setOver({ key, join });
      if (!fits(key, join)) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
    },
    onDrop: (e: DragEvent) => {
      const join = !!c && !!(e.target as Element).closest('[data-join]');
      if (!fits(c?.key ?? '', join)) return;
      e.preventDefault();
      setOver(null);
      dragging.onDrop(moved, c, join);
    },
  });
  const waiting = over && !over.join && !found && closed.has(over.key) && fits(over.key, true) ? over.key : '';
  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => toggle(waiting), OPENS_AFTER);
    return () => clearTimeout(timer);
  }, [waiting]);

  const row = (c: Code) => {
    const level = above(c.key).length;
    const open = !closed.has(c.key) || !!found;
    const on = chosen.includes(c.key);
    const out = excluded.includes(c.key);
    const hidden = !open && chosen.some((k) => k !== c.key && isUnder(k, c.key));
    const here = moved.length && over?.key === c.key ? over : null;
    const inside = here && !here.join && fits(c.key, false);
    return (
      <li key={c.key} className={`group relative flex items-center rounded border-l-2 ${on ? 'bg-raised border-accent' : 'border-transparent hover:bg-raised/60'} ${inside ? 'bg-accent/20 outline outline-1 -outline-offset-1 outline-accent' : ''} ${moved.some((m) => isUnder(c.key, m.key)) && !here?.join ? 'opacity-40' : ''}`} style={{ paddingLeft: level * 16 }}
        draggable={!dragging.disabled}
        onDragStart={(e) => {
          const codes = on ? all.filter((x) => chosen.includes(x.key)) : [c];
          e.dataTransfer.setData(CODE_TYPE, codes.map((x) => x.path).join('\n')); // for the Reader, in another window
          if (codes.length > 1) showMany(e, codes.length);
          e.dataTransfer.effectAllowed = 'copyMove';
          (document.activeElement as HTMLElement | null)?.blur(); // a memo is saved when it loses the focus, and must be before its code changes name
          setTimeout(() => dragging.onStart(codes)); // a page that changes at once makes the browser give up dragging
        }}
        onDragEnd={() => { setOver(null); dragging.onEnd(); }} {...target(c)}>
        {branches.has(c.key) ? <button className={`w-5 shrink-0 ${hidden ? 'text-accent' : 'text-muted'}`} title={hidden ? tr`Há um código escolhido aqui dentro` : undefined} disabled={!!found} aria-expanded={open} aria-label={open ? tr`Fechar ${c.path}` : tr`Abrir ${c.path}`} onClick={() => toggle(c.key)}>{open ? '▾' : '▸'}</button> : <span className="w-5 shrink-0" />}
        <input type="checkbox" className={`shrink-0 mr-2 ${chosen.length ? '' : 'opacity-40 group-hover:opacity-100 focus-visible:opacity-100'}`} checked={on} aria-label={tr`Somar ${c.path} à seleção`} title={tr`Somar à seleção, ou tirar dela (também com Ctrl + clique no nome)`} onChange={() => onToggle(c.key)} />
        <button className="flex-1 min-w-0 flex items-center gap-2 py-1 pr-2 text-left" aria-current={on || undefined} title={c.memo || undefined} onClick={(e) => (e.ctrlKey || e.metaKey ? onToggle : onChoose)(c.key)}>
          <Dot color={c.color} />
          <span className={`flex-1 min-w-0 truncate ${out ? 'line-through text-muted' : ''}`} title={out ? tr`Os trechos com este código ficam de fora` : undefined}>{nameOf(c.path)}</span>
          {tree!.pinned.includes(c.key) && <span className="text-xs text-muted" title={tr`Fixado: Ctrl+Shift+${tree!.pinned.indexOf(c.key) + 1}`}>{tree!.pinned.indexOf(c.key) + 1}</span>}
          <span className="text-xs text-muted tabular-nums" title={c.total !== c.own ? tr`${c.own} com este código, ${c.total} contando os que estão dentro dele` : undefined}>{c.total || ''}</span>
        </button>
        {aim && <Apply path={c.path} on={aim.codes?.includes(c.key) ?? null} onApply={aim.onApply} />}
        {here && fits(c.key, true) && <span data-join className={`absolute right-1 inset-y-0.5 flex items-center rounded border px-3 text-xs ${here.join ? 'bg-[#1d5fb8] border-[#1d5fb8] text-white' : 'bg-raised border-line text-muted'}`}>{tr`Juntar`}</span>}
      </li>
    );
  };
  return (
    <>
      <input id="procurar-codigo" className="input w-full mb-2" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Procurar código`} aria-label={tr`Procurar código`} />
      <div className="flex-1 min-h-0 flex flex-col" onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(null); }}>
        <ul className="overflow-y-auto flex-1 min-h-0">{shown.map(row)}</ul>
        {parents.some(Boolean) && <p className={`shrink-0 mt-2 rounded border border-dashed p-3 text-center text-xs ${over?.key === '' ? 'border-accent bg-accent/20' : 'border-muted text-muted'}`} {...target(null)}>{tr`Solte aqui para deixar no primeiro nível`}</p>}
      </div>
    </>
  );
}

/** Its place is kept when there is nothing to put a code on, so that nothing moves under the mouse. The second click of two is not another one. */
const Apply = ({ path, on, onApply }: { path: string; on: boolean | null; onApply: (path: string, on: boolean, stay: boolean) => void }) => (
  <button className={`shrink-0 w-8 h-6 mr-1 rounded border ${on === null ? 'invisible' : ''} ${on ? 'bg-[#1d5fb8] border-[#1d5fb8] text-white' : 'border-line text-muted hover:border-accent hover:text-white'}`}
    aria-pressed={!!on} aria-label={on ? tr`Tirar ${path} do que está no Leitor` : tr`Aplicar ${path} ao que está no Leitor`} title={on ? tr`Tirar do que está selecionado no Leitor` : tr`Aplicar ao que está selecionado no Leitor`}
    onClick={(e) => { if (e.detail < 2) onApply(path, !on, e.shiftKey); }}>{on ? '✓' : '+'}</button>
);
