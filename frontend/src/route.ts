import { useSyncExternalStore } from 'react';

export type Area = 'biblioteca' | 'leitor' | 'codigos' | 'mapas' | 'dissertacao';
type Params = Record<string, string | number | null | undefined>;

/** Addresses look like #/leitor/2?p=52, so the browser's back button works. */
export function href(area: Area, id?: number | string | null, params: Params = {}) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== '').map(([k, v]) => [k, String(v)])).toString();
  return `#/${area}${id ? `/${id}` : ''}${q ? `?${q}` : ''}`;
}

export const go = (...to: Parameters<typeof href>) => { location.hash = href(...to); };
/** The same, without another step for the back button. */
export const goInPlace = (...to: Parameters<typeof href>) => location.replace(href(...to));

const subscribe = (fn: () => void) => {
  addEventListener('hashchange', fn);
  return () => removeEventListener('hashchange', fn);
};

export function useRoute() {
  const hash = useSyncExternalStore(subscribe, () => location.hash);
  const [path, q] = hash.slice(2).split('?');
  const [area, id] = path.split('/');
  return { area: (area || 'biblioteca') as Area, id: id ?? '', params: new URLSearchParams(q) };
}
