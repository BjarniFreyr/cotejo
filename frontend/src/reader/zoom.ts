import { RefObject, useEffect, useLayoutEffect, useRef, useState } from 'react';

const ZOOMS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 3];
export const MIN = ZOOMS[0];
export const MAX = ZOOMS[ZOOMS.length - 1];
const NEAR = 0.005; // less than this is the same percentage on the screen
const ZOOM = 'cotejo.zoom';
const FIT = 'cotejo.largura';

export const clampZoom = (zoom: number) => Math.min(MAX, Math.max(MIN, zoom));

/**
 * The zoom of the Reader. Fitting the width is a mode of the PDF: the page follows the column, and any other zoom leaves it.
 * An EPUB has no page to fit, so there only the number counts, and the mode waits for the next PDF.
 * The second view has a zoom of its own, kept under another `name`.
 */
export function useZoom(pdf: boolean, name = '') {
  const [chosen, setChosen] = useState(() => clampZoom(Number(localStorage.getItem(ZOOM + name)) || 1));
  const [fitting, setFitting] = useState(() => !!localStorage.getItem(FIT + name));
  /** The zoom at which the page fills the column, as the pages say. */
  const [fits, setFits] = useState(1);
  const fit = pdf && fitting;
  const zoom = fit ? fits : chosen;
  // The wheel may turn more than once before the screen is drawn again, and each turn starts from the one before.
  const now = useRef(zoom);
  useLayoutEffect(() => { now.current = zoom; }, [zoom]);
  useEffect(() => { localStorage.setItem(ZOOM + name, String(Number(chosen.toFixed(3)))); }, [chosen]);
  useEffect(() => { if (fitting) localStorage.setItem(FIT + name, '1'); else localStorage.removeItem(FIT + name); }, [fitting]);

  const to = (z: number) => {
    now.current = clampZoom(z);
    setChosen(now.current);
    if (pdf) setFitting(false);
  };
  return {
    zoom, fit, to, setFits,
    by: (factor: number) => to(now.current * factor),
    /** To the next of the usual zooms, wherever the wheel left it. */
    step: (by: number) => to((by > 0 ? ZOOMS.find((z) => z > now.current + NEAR) : ZOOMS.findLast((z) => z < now.current - NEAR)) ?? now.current),
    canStep: (by: number) => (by > 0 ? zoom < MAX - NEAR : zoom > MIN + NEAR),
    toggleFit: () => setFitting(!fitting),
  };
}

/** Ctrl and the wheel, which is also what the browser makes of a pinch on the touchpad, change the zoom of `box` and not of the program. */
export function useWheelZoom(box: RefObject<HTMLElement | null>, onZoom: (factor: number, x: number, y: number) => void) {
  const latest = useRef(onZoom);
  latest.current = onZoom;
  useEffect(() => {
    const el = box.current!;
    const turn = (e: WheelEvent) => {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault();
      if (!e.deltaY) return;
      // A notch of the wheel is worth about 100 pixels and a pinch comes in pieces of a few, so the notch is held back.
      const turned = Math.max(-12, Math.min(12, e.deltaY * (e.deltaMode ? 33 : 1)));
      const { left, top } = el.getBoundingClientRect();
      latest.current(Math.exp(-turned / 100), e.clientX - left, e.clientY - top);
    };
    el.addEventListener('wheel', turn, { passive: false }); // React listens to the wheel as passive, and could not stop the browser
    return () => el.removeEventListener('wheel', turn);
  }, []);
}
