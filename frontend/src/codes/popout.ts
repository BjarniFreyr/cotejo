import type { MouseEvent } from 'react';
import { href, useRoute } from '../route';
import { order, otherReader } from '../sync';

const NAME = 'cotejo-codigos';
const SIZE = 'cotejo.codigos.janela';
type Size = { width: number; height: number; left: number; top: number };

/** Whether this is the window that has only the codes. */
export function useWindowed() {
  const { area, params } = useRoute();
  return area === 'codigos' && params.get('janela') === '1';
}

/** How it was when it was last closed or, the first time, narrow and beside this one, or over its right side when there is no room. */
function lastSize(): Size {
  try {
    const last = JSON.parse(localStorage.getItem(SIZE) ?? 'null');
    if (last?.width && last?.height) return last;
  } catch { /* the usual one */ }
  const { availLeft = 0, availTop = 0, availWidth, availHeight } = screen as Screen & { availLeft?: number; availTop?: number };
  const width = 440;
  return { width, height: availHeight, left: Math.min(screenX + outerWidth, availLeft + availWidth - width), top: availTop };
}
export const keepSize = () => {
  if (window.name === NAME) localStorage.setItem(SIZE, JSON.stringify({ width: outerWidth, height: outerHeight, left: screenX, top: screenY }));
};

/** Opens the codes in a window of their own, or brings it forward as it is; with `params`, it shows what they say. */
export function openCodesWindow(params?: Record<string, string>) {
  // A Reader has a name so that the other window can bring it forward: see `bringForward`.
  window.name ||= `cotejo-${Math.random().toString(36).slice(2)}`;
  const size = lastSize();
  // With no address, one that is already open stays where it was.
  const w = window.open('', NAME, `popup,width=${size.width},height=${size.height},left=${size.left},top=${size.top}`);
  if (!w) return;
  const isNew = !w.location.hash.includes('janela=1');
  if (isNew || params) w.location.replace(new URL(href('codigos', null, { ...params, janela: 1 }), location.href));
  // The size asked for above is that of the page, and changes with its zoom; this one is that of the window.
  if (isNew) w.resizeTo(size.width, size.height);
  w.focus();
}

let opened: Window | null = null;
/** A browser only lets a window come forward for the one that opened it, or when it is opened again by its name. */
function bringForward(name: string) {
  if (!name) return;
  if (opened && !opened.closed && opened.name === name) opened.focus();
  else if (opener && !opener.closed && opener.name === name) window.open('', name);
}

/** In the window of codes, what is not a code opens outside it: a passage in the Reader that is open, and the rest in a tab. */
export async function openOutside(e: MouseEvent) {
  const link = (e.target as Element).closest<HTMLAnchorElement>('a[href^="#/"]');
  const to = link?.getAttribute('href') ?? '';
  if (!link || link.target || to.startsWith('#/codigos') || e.button || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault();
  const inReader = to.startsWith('#/leitor/');
  const reader = inReader ? otherReader() : null;
  if (reader && (await order(reader.id, { do: 'open', to })) !== null) return bringForward(reader.name);
  const w = window.open(to, inReader ? 'cotejo-leitor' : 'cotejo-principal');
  if (inReader) opened = w;
}
