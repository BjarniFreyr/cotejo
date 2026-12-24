/** What the passages must have, a list of codes in each: all of `e`, at least one of `ou`, none of `nao`. */
export type Query = Record<'e' | 'ou' | 'nao', string[]>;

export const wantedIn = (q: Query) => [...q.e, ...q.ou];

/** Whether the codes wanted are crossed (true) or added up; null when there are both. One alone in `ou` is needed, as those in `e` are. */
export const isCrossed = (q: Query) => (q.e.length > 0 && q.ou.length > 1 ? null : q.e.length > 0 && wantedIn(q).length > 1);

/** The same codes, all needed or any of them enough. */
export const combine = (q: Query, every: boolean): Query => ({ ...q, e: every ? wantedIn(q) : [], ou: every ? [] : wantedIn(q) });

/** Puts a code in what is wanted, as the others are, or takes it off. */
export function toggle(q: Query, key: string): Query {
  const without = (keys: string[]) => keys.filter((k) => k !== key);
  if (wantedIn(q).includes(key)) return { ...q, e: without(q.e), ou: without(q.ou) };
  const crossed = isCrossed(q);
  const next = { ...q, ou: [...q.ou, key], nao: without(q.nao) };
  return crossed === null ? next : combine(next, crossed);
}

export function add(q: Query, group: keyof Query, key: string): Query {
  // One code alone is the same in both groups: it goes to the one of what comes.
  const base = group !== 'nao' && wantedIn(q).length === 1 ? combine(q, group === 'e') : q;
  return { ...base, [group]: [...new Set([...base[group], key])] };
}
