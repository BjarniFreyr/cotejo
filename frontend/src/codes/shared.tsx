import { tr } from '../lang';
import { CODE_COLORS, Code, CodeLimit, CodeTree } from '../types';

// What a tag says, as `codebook.py` reads it.
export const isCode = (tag: string) => tag.length > 4 && tag.toLowerCase().startsWith('cod:');
export function pathOf(tag: string) {
  const label = tag.slice(4).trim();
  const parts = label.split('/').map((p) => p.trim());
  return parts.every(Boolean) ? parts.join('/') : label;
}
export const keyOf = (tag: string) => pathOf(tag).toLowerCase();
export const keysOf = (h: { tags: string[] }) => h.tags.filter(isCode).map(keyOf);

/** The codes above one, from the top. */
export function above(key: string) {
  const parts = key.split('/');
  return parts.every(Boolean) ? parts.slice(1).map((_, i) => parts.slice(0, i + 1).join('/')) : [];
}
/** These codes without the ones that go along with another of them. */
export const topsOf = (codes: Code[]) => codes.filter((c) => !above(c.key).some((k) => codes.some((o) => o.key === k)));
export const isUnder = (key: string, parent: string) => key === parent || key.startsWith(`${parent}/`);
/** Whether something with these keys has one of the codes or, with `every`, all. A code stands also for those under it, as in `codebook.has_codes`. */
export const hasCodes = (keys: string[], codes: string[], every: boolean) => codes[every ? 'every' : 'some']((c) => keys.some((k) => isUnder(k, c)));
/** What was chosen, as a title: `Jornada ou Salário`. */
export const namesOf = (tree: CodeTree | null, { code = [], match }: CodeLimit) => code.map((k) => find(tree, k)?.path ?? k).join(match ? tr` e ` : tr` ou `);
/** Many codes in one parameter of the address, one in each line. */
export const listOf = (value: string | null) => [...new Set((value ?? '').split('\n').filter(Boolean))];
export const nameOf = (path: string) => { const up = above(path).pop(); return up ? path.slice(up.length + 1) : path; };
export const find = (tree: CodeTree | null, key: string) => tree?.codes.find((c) => c.key === key);

export const fold = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
export const matches = (path: string, q: string) => { const text = fold(path); return fold(q).split(/[\s/]+/).filter(Boolean).every((w) => text.includes(w)); };

export const Dot = ({ color }: { color?: string }) => (
  <span className="inline-block w-2.5 h-2.5 rounded-full shrink-0 border" style={{ background: color || 'transparent', borderColor: color || 'var(--color-muted)' }} />
);

/** A code by its name, with what it is under in a lighter tone. */
export const Path = ({ path }: { path: string }) => {
  const name = nameOf(path);
  const up = path.slice(0, path.length - name.length);
  return <>{up && <span className="text-muted">{up.split('/').join(' › ')}</span>}{name}</>;
};

export function Chip({ path, code, onRemove }: { path: string; code?: Code; onRemove?: () => void }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs bg-raised border border-line rounded px-2 py-0.5 max-w-full" title={code?.memo || undefined}>
      <Dot color={code?.color} /><span className="break-words min-w-0"><Path path={code?.path ?? path} /></span>
      {onRemove && <button className="text-muted hover:text-white" onClick={onRemove} aria-label={tr`Tirar ${path}`} title={tr`Tirar`}>×</button>}
    </span>
  );
}

/** Whether one of the codes chosen is enough, or all are needed; null when neither says it. */
export const Combine = ({ every, onChange }: { every: boolean | null; onChange: (every: boolean) => void }) => (
  <span className="inline-flex" role="group" aria-label={tr`Como combinar os códigos`}>
    <button className="btn rounded-r-none" aria-pressed={every === false} title={tr`O que tem qualquer um deles`} onClick={() => onChange(false)}>{tr`Somar (ou)`}</button>
    <button className="btn rounded-l-none -ml-px" aria-pressed={every === true} title={tr`Só o que tem todos eles`} onClick={() => onChange(true)}>{tr`Cruzar (e)`}</button>
  </span>
);

export function CodeColors({ value, disabled, onPick }: { value: string; disabled?: boolean; onPick: (color: string) => void }) {
  return (
    <span className="inline-flex flex-wrap gap-1.5" role="group" aria-label={tr`Cor do código`}>
      {[...Object.entries(CODE_COLORS), ['', tr`Sem cor`]].map(([c, name]) => (
        <button key={c} disabled={disabled} className={`w-6 h-6 rounded-full border border-line ${c === value ? 'ring-2 ring-white' : 'hover:ring-2 hover:ring-muted'} disabled:opacity-50`} style={{ background: c || 'transparent' }}
          title={name} aria-label={name} aria-pressed={c === value} onClick={() => onPick(c)}>{c ? '' : '×'}</button>
      ))}
    </span>
  );
}
