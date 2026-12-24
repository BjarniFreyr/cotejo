import { CSSProperties, PointerEvent, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { api } from '../api';
import { useCodeDrop } from '../codes/drop';
import { tr } from '../lang';
import type { PageInfo } from '../types';
import { THEMES } from './Appearance';
import type { ViewProps } from './DocumentView';
import { COLOURS, Point, Range, boxesOf, highlightToCode, highlightsAt, leaveAt, loadPage, markerOf, onPage, order, pageNow, passageOf, piecesOf, usePage, whatIsAt, wordAt } from './text';
import { MAX, MIN, clampZoom, useWheelZoom } from './zoom';

const GAP = 12;
const MARGIN = 16;
const COLUMN = 860; // at 100% a page is never wider than this
const DRAWN = 3200; // the server draws no wider
/** The left edge of the pages in a column this wide. */
const leftOf = (width: number, room: number) => Math.max(MARGIN, (room - width) / 2);

/** The pages of a PDF, one under the other. Only those near the screen exist, so a long book costs no more than a short one. */
export function PdfPages(props: ViewProps) {
  const { doc, version, target, passage, selection, zoom, fit, onZoom, onFits, onPageChange, onSelection, onResize, onClick } = props;
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [resizing, setResizing] = useState<Range | null>(null);

  useLayoutEffect(() => {
    const el = box.current!;
    const observer = new ResizeObserver(() => setSize({ width: el.clientWidth, height: el.clientHeight }));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const base = Math.max(1, Math.min(size.width - 2 * MARGIN, COLUMN));
  const fits = size.width ? clampZoom((size.width - 2 * MARGIN) / base) : 1;
  useLayoutEffect(() => onFits(fits), [fits]);
  const width = Math.max(200, base * (fit ? fits : zoom));

  // Everything in a page grows with its width, and the gaps do not: so where each page starts is known at any width.
  const starts = useMemo(() => {
    let sum = 0;
    return [...doc.pages.map((p) => { const at = sum; sum += p.height / p.width; return at; }), sum];
  }, [doc]);
  const topOf = (page: number, w = width) => GAP * (page + 1) + starts[page] * w;
  const pageAt = (y: number, w = width) => Math.max(0, Math.min(doc.pages.length - 1, starts.findLastIndex((_, i) => topOf(i, w) <= y)));
  const total = topOf(doc.pages.length);

  /** What is on the screen, and the width of the page and the size of the column it was worked out for. */
  const [view, setView] = useState({ top: 0, left: 0, width: 0, room: 0, height: 0 });
  /** Where the wheel turned: what is under the pointer stays there. */
  const pointer = useRef<{ x: number; y: number; top: number; left: number } | null>(null);
  // Worked out before drawing, or for a moment the pages of another part of the book would be drawn, and asked of the server.
  if (size.width && (view.width !== width || view.room !== size.width || view.height !== size.height)) {
    const { x, y, top, left } = pointer.current ?? { ...view, x: view.room / 2, y: view.height / 3 };
    const line = pointer.current ? y : size.height / 3; // where what was at `y` will be
    const grown = width / view.width;
    const page = pageAt(top + y, view.width);
    setView({
      width, room: size.width, height: size.height,
      top: view.width && top ? Math.max(0, Math.min(total - size.height, topOf(page) + (top + y - topOf(page, view.width)) * grown - line)) : 0,
      left: view.width ? Math.max(0, Math.min(width + 2 * MARGIN - size.width, leftOf(width, size.width) + (left + x - leftOf(view.width, view.room)) * grown - (pointer.current ? x : size.width / 2))) : 0,
    });
  }
  /** The sizes of what is on the page now, which may be ahead of a `view` still to be drawn, or behind it. */
  const laid = useRef({ width: 0, room: 0, height: 0 });
  useLayoutEffect(() => {
    laid.current = { width: view.width, room: view.room, height: view.height };
    box.current!.scrollTop = view.top;
    box.current!.scrollLeft = view.left;
    pointer.current = null;
  }, [view.width, view.room, view.height]);
  const { top } = view;
  /** A height only means something with the width it was seen at, so they always go together. */
  const look = () => {
    const seen = { top: box.current!.scrollTop, left: box.current!.scrollLeft, ...laid.current };
    setView((v) => (v.top === seen.top && v.left === seen.left && v.width === seen.width && v.room === seen.room && v.height === seen.height ? v : seen));
  };
  useWheelZoom(box, (factor, x, y) => {
    if (factor > 1 ? width >= base * MAX : width <= base * MIN) return;
    pointer.current = { x, y, top: box.current!.scrollTop, left: box.current!.scrollLeft };
    onZoom(factor);
  });

  /** Brings a height in a page to the screen. The text of the page may take a while, and the width change meanwhile. */
  const goTo = useRef<(page: number, y: number) => void>(() => {});
  goTo.current = (page, y) => {
    box.current!.scrollTop = topOf(page - 1) + (y * width) / doc.pages[page - 1].width - (y ? size.height / 3 : GAP);
    look();
  };
  useEffect(() => {
    if (!target || !size.width) return;
    let mine = true;
    const [page, offset] = target.place;
    if (!doc.pages[page - 1]) return;
    if (target.y != null) goTo.current(page, target.y);
    else {
      goTo.current(page, 0);
      if (offset != null) loadPage(doc.id, page, version).then((p) => {
        const word = p.words.find((w) => w[1] > offset);
        if (mine && word) goTo.current(page, word[3]);
      }, () => {});
    }
    return () => { mine = false; };
  }, [target, !size.width]);

  // While the zoom changes the pages are stretched as they are, and drawn again only when it stops.
  const [drawn, setDrawn] = useState(0);
  useEffect(() => {
    if (!size.width) return;
    const timer = setTimeout(() => setDrawn(width), drawn ? 180 : 0);
    return () => clearTimeout(timer);
  }, [width, !size.width]);
  const pixels = Math.min(DRAWN, Math.ceil(((drawn || width) * devicePixelRatio) / 200) * 200);

  const first = pageAt(top - size.height);
  const last = pageAt(top + 2 * size.height);
  const current = pageAt(top + size.height / 3);
  useEffect(() => { onPageChange(current + 1); }, [current]);

  useEffect(() => {
    if (!size.height || props.quiet) return;
    const timer = setTimeout(() => leaveAt(doc.id, current + 1, Math.max(1, ((top + size.height / 3 - topOf(current)) * doc.pages[current].width) / width)), 400);
    return () => clearTimeout(timer);
  }, [top]);

  /** The page under the pointer, and where on it. */
  const pointAt = (e: { clientX: number; clientY: number }) => {
    const sheet = document.elementsFromPoint(e.clientX, e.clientY).find((el) => el instanceof HTMLElement && el.dataset.page) as HTMLElement | undefined;
    const content = sheet && pageNow(doc.id, Number(sheet.dataset.page), version);
    if (!content) return null;
    const rect = sheet.getBoundingClientRect();
    const scale = rect.width / doc.pages[content.page_num - 1].width;
    return { content, point: [(e.clientX - rect.left) / scale, (e.clientY - rect.top) / scale] as Point };
  };
  /** The word under the pointer, whichever page it is on. */
  const at = (e: { clientX: number; clientY: number }, reach = 60) => {
    const there = pointAt(e);
    if (!there) return null;
    const { content } = there;
    const word = wordAt(content, ...there.point, reach);
    return word && { content, range: [[content.page_num, word[0]], [content.page_num, word[1]]] as Range };
  };

  const [codeOver, codeDrop] = useCodeDrop((e) => {
    const there = props.showHighlights ? pointAt(e) : null;
    return there && highlightToCode(there.content, props.marked, at(e, 4)?.range[0][1] ?? null, there.point);
  }, props.onCode);

  const drag = useRef<{ from: Range; x: number; y: number; moved: boolean; edge?: 0 | 1 } | null>(null);
  const down = (e: PointerEvent) => {
    if (e.button) return;
    const edge = (e.target as HTMLElement).dataset.edge;
    const word = at(e);
    if (edge && passage) drag.current = { from: passage, x: e.clientX, y: e.clientY, moved: false, edge: Number(edge) as 0 | 1 };
    else if (word) drag.current = { from: word.range, x: e.clientX, y: e.clientY, moved: false };
    else {
      onSelection(null);
      const there = pointAt(e); // a page without text still has drawings and images
      return there && onClick(there.content, null, there.point);
    }
    box.current!.setPointerCapture(e.pointerId);
  };
  const move = (e: PointerEvent) => {
    const d = drag.current;
    if (!d) {
      const word = at(e, 4);
      if (props.quiet) return void (box.current!.style.cursor = word && whatIsAt(word.content, word.range[0][1], []) ? 'pointer' : '');
      const there = pointAt(e);
      const onMark = there && props.showHighlights && highlightsAt(there.content, word?.range[0][1] ?? null, there.point).length;
      box.current!.style.cursor = onMark ? 'pointer' : word ? (whatIsAt(word.content, word.range[0][1], props.citations) ? 'pointer' : 'text') : '';
      return;
    }
    if (props.quiet) return;
    if (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 4) return;
    d.moved = true;
    const rect = box.current!.getBoundingClientRect();
    if (e.clientY > rect.bottom - 30) box.current!.scrollTop += 12;
    if (e.clientY < rect.top + 30) box.current!.scrollTop -= 12;
    const word = at(e);
    if (!word) return;
    if (d.edge === undefined) onSelection(order(d.from, word.range));
    else {
      const next: Range = d.edge ? [d.from[0], word.range[1]] : [word.range[0], d.from[1]];
      if (next[0][0] < next[1][0] || (next[0][0] === next[1][0] && next[0][1] < next[1][1])) setResizing(next);
    }
  };
  const up = (e: PointerEvent) => {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    if (d.edge !== undefined) {
      if (resizing) onResize(resizing);
      setResizing(null);
    } else if (!d.moved) {
      onSelection(null);
      const word = at(e, 4);
      const there = pointAt(e);
      if (there) onClick(there.content, word?.range[0][1] ?? null, there.point);
    }
  };

  return (
    <div ref={box} className="flex-1 min-h-0 overflow-auto [scrollbar-gutter:stable] relative select-none outline-none" tabIndex={0} aria-label={tr`Páginas`} onScroll={look} style={{ background: THEMES[props.look.theme].desk }}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { drag.current = null; setResizing(null); }} {...codeDrop}>
      <div style={{ height: total, width: Math.max(width + 2 * MARGIN, size.width) }}>
        {size.width > 0 && doc.pages.slice(first, last + 1).map((p, i) => (
          <Sheet key={p.page_num} {...props} info={p} width={width} left={leftOf(width, size.width)} pixels={pixels} top={topOf(first + i)} resizing={resizing} selection={selection} codeOver={codeOver} />
        ))}
      </div>
    </div>
  );
}

function Sheet({ doc, version, info, width, top, left, pixels, citations, isDoubtful, selected, note, selection, found, resizing, showHighlights, marked, codeOver, passage: chosen, look }:
  ViewProps & { info: PageInfo; width: number; top: number; left: number; pixels: number; resizing: Range | null; codeOver: number | null }) {
  const content = usePage(doc.id, info.page_num, version);
  const [failed, setFailed] = useState(false);
  const scale = width / info.width;
  const theme = THEMES[look.theme];
  const passage = resizing ?? chosen;
  const hue = marked ? COLOURS.marker : COLOURS.passage;
  const here = useMemo(() => (content ? citations.filter((c) => onPage(passageOf(c), content)) : []), [content, citations]);

  const cover = (range: Range | null | undefined, className: string, style: object, id = '') => {
    if (!content || !range) return null;
    return piecesOf(range, content).flatMap((part) => boxesOf(content, part)).map((b, i) => <Cover key={`${id}${i}`} box={b} scale={scale} className={className} style={style} chosen={id === 's'} />);
  };
  const edge = (which: 0 | 1) => {
    const part = content && passage ? onPage(passage, content) : null;
    if (!part || passage![which][0] !== info.page_num) return null;
    const lines = piecesOf(passage, content!).flatMap((piece) => boxesOf(content!, piece));
    const b = which ? lines[lines.length - 1] : lines[0];
    if (!b) return null;
    return (
      <div data-edge={which} title={which ? tr`Arraste para mudar o fim do trecho` : tr`Arraste para mudar o começo do trecho`} className="absolute z-10 cursor-ew-resize touch-none"
        style={{ left: b[which ? 2 : 0] * scale - 8, top: b[1] * scale - 4, width: 16, height: (b[3] - b[1]) * scale + 8 }}>
        <span className="absolute left-[7px] inset-y-0 w-0.5 pointer-events-none" style={{ background: hue }} />
        <span className="absolute left-1 w-2 h-2 rounded-full pointer-events-none" style={{ background: hue, [which ? 'bottom' : 'top']: -4 }} />
      </div>
    );
  };
  return (
    <div data-page={info.page_num} className="absolute shadow-lg" style={{ top, left, width, height: info.height * scale, background: theme.paper, '--blend': theme.blend } as CSSProperties}>
      {failed ? <p className="p-6" style={{ color: theme.ink }}>{tr`Não consegui desenhar esta página.`}</p>
        : <img src={api.pageImage(doc.id, info.page_num, pixels)} alt={tr`Página ${info.printed_page || info.page_num}`} draggable={false} className="w-full h-full" style={theme.image} onError={() => setFailed(true)} />}
      {showHighlights && content?.highlights.map((h) => h.boxes?.map((b, i) => (
        <Cover key={`h${h.id}-${i}`} box={b} scale={scale} className={h.id === codeOver ? 'outline-3 outline-offset-1 outline-[#2370cd]' : h.id === marked ? 'outline-2 outline-offset-1 outline-[#e76624]' : ''}
          style={h.kind === 'underline' ? { borderBottom: `2px solid ${h.color}` } : { background: h.color, opacity: h.kind !== 'highlight' ? 0.2 : selected ? 0.25 : theme.blend === 'screen' ? 0.35 : 0.45 }} />
      )))}
      {here.map((c) => c.id !== selected?.id && cover(passageOf(c), '', { borderBottom: `1.5px ${isDoubtful(c) ? 'dashed' : 'solid'} ${COLOURS.passage}99` }, `c${c.id}-`))}
      {(!marked || resizing) && cover(passage, '', { background: hue, opacity: 0.32 }, 'p')}
      {note && cover(markerOf(note), 'outline-2', { background: COLOURS.marker, opacity: 0.55, outlineColor: COLOURS.marker }, 'm')}
      {note?.parts.map((part, i) => cover(part, '', { background: COLOURS.note, opacity: 0.28 }, `n${i}-`))}
      {cover(found, 'outline-2', { background: '#7fd1ff', opacity: 0.6, outlineColor: '#0b5fa5' }, 'f')}
      {cover(selection, '', { background: '#7c5cff', opacity: 0.35 }, 's')}
      {passage && !selection && <>{edge(0)}{edge(1)}</>}
    </div>
  );
}

function Cover({ box: [x0, y0, x1, y1], scale, className, style, chosen }: { box: number[]; scale: number; className: string; style: object; chosen?: boolean }) {
  return (
    <div data-chosen={chosen || undefined} className={`absolute pointer-events-none [mix-blend-mode:var(--blend)] ${className}`}
      style={{ left: x0 * scale - 1, top: y0 * scale, width: (x1 - x0) * scale + 2, height: (y1 - y0) * scale, ...style }} />
  );
}

/** Where to scroll to: a page and an offset in its text or, for what is not text, a height in the page. */
export type Target = { place: [page: number, offset: number | null]; y?: number };
