import { DragEvent, useState } from 'react';

/** What a drag from the tree carries: the names of the codes, one in each line, also to another window of the program. */
export const CODE_TYPE = 'application/x-cotejo-code';

/**
 * Takes the codes dragged from the window of codes. Gives what it is over, as `under` finds it, and what to put in the element that receives it.
 * The browser says which codes they are only when they are dropped, so what it is over cannot depend on that. Without `onDrop` nothing is taken.
 */
export function useCodeDrop(under: (e: DragEvent<HTMLElement>) => number | null, onDrop?: (over: number, paths: string[]) => void) {
  const [over, setOver] = useState<number | null>(null);
  if (!onDrop) return [null, {}] as const;
  return [over, {
    onDragOver: (e: DragEvent<HTMLElement>) => {
      if (!e.dataTransfer.types.includes(CODE_TYPE)) return;
      const it = under(e);
      setOver(it);
      if (it == null) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'copy';
    },
    onDragLeave: (e: DragEvent<HTMLElement>) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(null); },
    onDrop: (e: DragEvent<HTMLElement>) => {
      setOver(null);
      const paths = e.dataTransfer.getData(CODE_TYPE).split('\n').filter(Boolean);
      const it = paths.length ? under(e) : null;
      if (it == null) return;
      e.preventDefault();
      onDrop(it, paths);
    },
  }] as const;
}
