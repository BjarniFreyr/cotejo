import { KeyboardEvent, PointerEvent, useRef, useState } from 'react';
import { tr } from '../lang';

/**
 * What a line in the Reader divides. The panels beside the document have a width in pixels, and the document never gets less than
 * `DOCUMENT`, whatever they ask for. The second view of the document takes a share of the first, in percentage, as both change with the window.
 */
const PANELS = {
  left: { usual: 240, min: 180, max: 420, key: 'cotejo.painel.esquerdo', label: tr`Largura do sumário` },
  right: { usual: 368, min: 280, max: 640, key: 'cotejo.painel.direito', label: tr`Largura do painel` },
  beside: { usual: 50, min: 240, max: Infinity, key: 'cotejo.divisao.lado', label: tr`Largura da segunda vista` },
  below: { usual: 50, min: 140, max: Infinity, key: 'cotejo.divisao.embaixo', label: tr`Altura da segunda vista` },
};
type Side = keyof typeof PANELS;
/** Where the second view of the document is. */
export type Direction = 'beside' | 'below';
const DOCUMENT = 320;
const SPLITTER = 7;

const isShare = (side: Side): side is Direction => side === 'beside' || side === 'below';
const within = (side: Side, width: number, room = Infinity) => Math.round(Math.max(PANELS[side].min, Math.min(PANELS[side].max, room, width)));
const sizeOf = (side: Side, size: number) => `${size}${isShare(side) ? '%' : 'px'}`;
/** The least the document needs: with two views side by side, room for both. */
const documentRoom = (second: Direction | null) => (second === 'beside' ? 2 * PANELS.beside.min + SPLITTER : DOCUMENT);

export function usePanels() {
  const saved = (side: Side) => {
    const size = Number(localStorage.getItem(PANELS[side].key)) || PANELS[side].usual;
    return isShare(side) ? Math.max(10, Math.min(90, size)) : within(side, size);
  };
  const [widths, setWidths] = useState(() => ({ left: saved('left'), right: saved('right'), beside: saved('beside'), below: saved('below') }));
  const setWidth = (side: Side, width: number) => {
    localStorage.setItem(PANELS[side].key, String(width));
    setWidths((w) => ({ ...w, [side]: width }));
  };
  /** The panels are as wide as asked where they fit, and in a small window they give way to the document. */
  const columns = (left: boolean, right: boolean, second: Direction | null) => [
    left && `minmax(${PANELS.left.min}px, var(--left)) ${SPLITTER}px`, `minmax(${documentRoom(second)}px, 1fr)`, right && `${SPLITTER}px minmax(${PANELS.right.min}px, var(--right))`,
  ].filter(Boolean).join(' ');
  /** The document and its second view. */
  const halves = (second: Direction | null) => {
    const tracks = second && `minmax(${PANELS[second].min}px, 1fr) ${SPLITTER}px minmax(${PANELS[second].min}px, var(--${second}))`;
    return {
      gridTemplateColumns: second === 'beside' ? tracks! : 'minmax(0, 1fr)', gridTemplateRows: second === 'below' ? tracks! : 'minmax(0, 1fr)',
      ...(second && { [`--${second}`]: sizeOf(second, widths[second]) }),
    };
  };
  return { widths, setWidth, columns, halves };
}

/** The line between two parts of the Reader. While it is dragged only the variable of the grid changes, and nothing is drawn by React but the page. */
export function Splitter({ side, width, second = null, onChange }: { side: Side; width: number; second?: Direction | null; onChange: (side: Side, width: number) => void }) {
  const drag = useRef<{ at: number; from: number; room: number; to: number | null } | null>(null);
  const flat = side === 'below';
  const grow = side === 'left' ? 1 : -1;
  const placeOf = (e: PointerEvent) => (flat ? e.clientY : e.clientX);
  const lengthOf = (el: Element) => el.getBoundingClientRect()[flat ? 'height' : 'width'];
  const measure = (line: HTMLElement) => {
    const [panel, other] = (side === 'left' ? [line.previousElementSibling!, line.nextElementSibling!] : [line.nextElementSibling!, line.previousElementSibling!]).map(lengthOf);
    return { from: panel, room: panel + other - (isShare(side) ? PANELS[side].min : documentRoom(second)) };
  };
  const show = (line: HTMLElement, size: string) => line.parentElement!.style.setProperty(`--${side}`, size);
  const keep = (line: HTMLElement, pixels: number) => onChange(side, isShare(side) ? Number(((100 * pixels) / lengthOf(line.parentElement!)).toFixed(2)) : pixels);

  const down = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button) return;
    drag.current = { at: placeOf(e), to: null, ...measure(e.currentTarget) };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    if (!d || (d.to === null && Math.abs(placeOf(e) - d.at) < 3)) return;
    d.to = within(side, d.from + (placeOf(e) - d.at) * grow, d.room);
    show(e.currentTarget, `${d.to}px`);
  };
  const up = (e: PointerEvent<HTMLDivElement>) => {
    const d = drag.current;
    drag.current = null;
    if (d && d.to !== null) keep(e.currentTarget, d.to);
  };
  const key = (e: KeyboardEvent<HTMLDivElement>) => {
    const by = e.key === (flat ? 'ArrowDown' : 'ArrowRight') ? 16 : e.key === (flat ? 'ArrowUp' : 'ArrowLeft') ? -16 : 0;
    if (!by) return;
    e.preventDefault();
    const { from, room } = measure(e.currentTarget);
    keep(e.currentTarget, within(side, from + by * grow, room));
  };
  const range = isShare(side) ? { min: 0, max: 100 } : PANELS[side];
  return (
    <div role="separator" aria-orientation={flat ? 'horizontal' : 'vertical'} aria-label={PANELS[side].label} aria-valuenow={Math.round(width)} aria-valuemin={range.min} aria-valuemax={range.max} tabIndex={0}
      className={`group touch-none select-none flex justify-center ${flat ? 'cursor-row-resize flex-col' : 'cursor-col-resize'} ${isShare(side) ? '' : 'max-lg:hidden'}`} title={tr`Arraste para mudar o tamanho. Dois cliques voltam ao padrão.`}
      onMouseDown={(e) => e.preventDefault()} onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={(e) => { drag.current = null; show(e.currentTarget, sizeOf(side, width)); }}
      onDoubleClick={() => onChange(side, PANELS[side].usual)} onKeyDown={key}>
      <span className={`bg-line group-hover:bg-accent group-active:bg-accent ${flat ? 'h-px group-hover:h-[3px] group-active:h-[3px]' : 'w-px group-hover:w-[3px] group-active:w-[3px]'}`} />
    </div>
  );
}
