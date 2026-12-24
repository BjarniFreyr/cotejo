import { useSyncExternalStore } from 'react';

/**
 * The focus of the library: the Zotero collection, by its key, that the screens show when their address does not say another. It is
 * a choice of whoever is reading and not of the library, so it stays in the browser, and all the windows have the same.
 * `useShared()` gives the collection itself and how to change it.
 */
const KEY = 'cotejo.foco';
/** In the address (`colecao`), the whole library in spite of the focus. No key of Zotero is like it. */
export const WHOLE = 'todas';

const watching = new Set<() => void>();
const subscribe = (fn: () => void) => {
  watching.add(fn);
  addEventListener('storage', fn); // changed in another window
  return () => { watching.delete(fn); removeEventListener('storage', fn); };
};
export const useFocusKey = () => useSyncExternalStore(subscribe, () => localStorage.getItem(KEY) ?? '');

export function keepFocus(key: string) {
  if (key) localStorage.setItem(KEY, key);
  else localStorage.removeItem(KEY);
  watching.forEach((fn) => fn());
}
