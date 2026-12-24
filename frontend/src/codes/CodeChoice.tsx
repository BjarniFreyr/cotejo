import { useState } from 'react';
import { useShared } from '../App';
import { tr } from '../lang';
import { CodePicker } from './CodePicker';
import { Chip, Combine, above, find, nameOf } from './shared';

const MANY = ':many'; // as in any that is not a code, with nothing before the colon

/** Chooses codes to filter by. The list puts one in the place of what was there; the button adds others, and then each can be taken off. */
export function CodeChoice({ options, first, special = '', codes, every, combine = true, className = 'max-w-64', onChange }: {
  /** The codes there are to choose, each after the one it is under, and how many things have them. */
  options: { key: string; path: string; n: number }[];
  /** What else the list has, by value: '' is no filter. */
  first: Record<string, string>;
  /** Which of these is chosen, when no code is. */
  special?: string;
  codes: string[];
  every: boolean;
  /** Whether many can be added up or crossed. */
  combine?: boolean;
  className?: string;
  onChange: (codes: string[], every: boolean, special: string) => void;
}) {
  const { codes: tree } = useShared();
  const [adding, setAdding] = useState(false);
  const known = new Set(options.map((o) => o.key));
  const pathOf = (key: string) => find(tree, key)?.path ?? key;
  const set = (next: string[], all = every) => onChange(next, all && next.length > 1, '');
  const pick = (value: string) => (known.has(value) ? set([value]) : onChange([], false, value));
  if (!options.length && !codes.length && Object.keys(first).length === 1) return null;
  return (
    <>
      <select className={`input ${className}`} aria-label={tr`Código`} title={codes.length === 1 ? pathOf(codes[0]) : undefined} value={codes.length > 1 ? MANY : codes[0] ?? special} onChange={(e) => pick(e.target.value)}>
        {Object.entries(first).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        {codes.length > 1 && <option value={MANY}>{tr`${codes.length} códigos`}</option>}
        {codes.length === 1 && !known.has(codes[0]) && <option value={codes[0]}>{pathOf(codes[0])} (0)</option>}
        {options.map((o) => <option key={o.key} value={o.key}>{'\u00a0\u00a0\u00a0'.repeat(above(o.key).length)}{nameOf(o.path)} ({o.n})</option>)}
      </select>
      {codes.length > 1 && codes.map((k) => <Chip key={k} path={k} code={find(tree, k)} onRemove={() => set(codes.filter((x) => x !== k))} />)}
      {codes.length > 0 && options.some((o) => !codes.includes(o.key)) && <button className="btn" title={combine ? tr`Somar ou cruzar com outro código` : tr`Pôr outro código ao lado`} onClick={() => setAdding(true)}>{tr`+ código`}</button>}
      {combine && codes.length > 1 && <Combine every={every} onChange={(all) => set(codes, all)} />}
      {adding && <CodePicker title={tr`Que outro código?`} create={false} without={(c) => !known.has(c.key) || codes.includes(c.key)} onClose={() => setAdding(false)} onPick={(path) => { setAdding(false); set([...codes, path.toLowerCase()]); }} />}
    </>
  );
}
