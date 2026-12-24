import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useCodeDrop } from '../codes/drop';
import { tr } from '../lang';
import type { Citation, DocumentInfo, Note, PageContent, PageInfo } from '../types';
import { Loading } from '../ui';
import { FONTS, LEADINGS, Look, THEMES, WIDTHS } from './Appearance';
import { PdfPages, Target } from './PdfPages';
import { COLOURS, Point, Range, before, highlightToCode, leaveAt, markerOf, passageOf, piecesOf, usePage, wordIn } from './text';
import { useWheelZoom } from './zoom';

export interface ViewProps {
  doc: DocumentInfo;
  version: number;
  citations: Citation[];
  isDoubtful: (c: Citation) => boolean;
  selected: Citation | null;
  /** The note of the selected citation, or the one just clicked. */
  note: Note | null;
  /** Where to go; a new object means going there again. */
  target: Target | null;
  selection: Range | null;
  /** The passage whose ends can be dragged, of the selected citation or highlight. */
  passage: Range | null;
  /** What the search found and is being shown. */
  found: Range | null;
  showHighlights: boolean;
  /** The selected highlight. */
  marked: number | null;
  /** The theme and, in an EPUB, the letters. */
  look: Look;
  /** A second view, only to look at: nothing is marked in it, and where it was left is not remembered. */
  quiet?: boolean;
  zoom: number;
  /** The page fills the column, whatever the zoom; only a PDF does it. */
  fit: boolean;
  /** Multiplies the zoom. */
  onZoom: (factor: number) => void;
  /** The zoom at which the page fills the column. */
  onFits: (zoom: number) => void;
  onPageChange: (page: number) => void;
  onSelection: (range: Range | null) => void;
  onResize: (range: Range) => void;
  /** The offset is null where there is no text; the point, in a PDF, tells what else is there. */
  onClick: (page: PageContent, offset: number | null, point?: Point) => void;
  /** Codes dragged from the window of codes were dropped on a highlight. */
  onCode?: (highlight: number, paths: string[]) => void;
}

export function DocumentView(props: ViewProps) {
  return props.doc.format === 'epub' ? <Chapter {...props} /> : <PdfPages {...props} />;
}

const nameOf = (doc: DocumentInfo, page: PageInfo) => doc.outline.find((o) => o.page_num === page.page_num)?.title ?? tr`Parte ${page.page_num}`;

/** An EPUB has no pages, so it is shown a chapter at a time, as text. */
function Chapter(props: ViewProps) {
  const { doc, version, target, zoom, onZoom, onPageChange, look, quiet } = props;
  const [num, setNum] = useState(target?.place[0] || doc.pages[0].page_num);
  const content = usePage(doc.id, num, version);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => { if (target && doc.pages[target.place[0] - 1]) setNum(target.place[0]); }, [target]);
  useEffect(() => { onPageChange(num); }, [num]);
  const went = useRef<unknown[]>([]);
  useLayoutEffect(() => {
    if (!content || content.page_num !== num || (went.current[0] === target && went.current[1] === num)) return;
    went.current = [target, num]; // the text may come again, with other highlights, and then nothing moves
    const offset = target?.place[0] === num ? target.place[1] : null;
    const spans = [...box.current!.querySelectorAll<HTMLElement>('[data-o]')];
    const there = offset == null ? null : spans.reverse().find((s) => Number(s.dataset.o) <= offset);
    if (there) there.scrollIntoView({ block: 'center' });
    else box.current!.scrollTop = 0;
  }, [target, content, num]);

  // The lines break in other places with another zoom or width, so what stays where it is is a paragraph, and how far down in it.
  const held = useRef<{ block: Element; part: number; y: number } | null>(null);
  const hold = (y: number) => {
    const top = box.current!.getBoundingClientRect().top + y;
    const block = [...box.current!.querySelectorAll('[data-block]')].find((b) => b.getBoundingClientRect().bottom > top);
    const rect = block?.getBoundingClientRect();
    held.current = block && rect ? { block, part: Math.max(0, top - rect.top) / rect.height, y: Math.max(y, rect.top - top + y) } : null;
  };
  const putBack = () => {
    const { block, part, y } = held.current ?? {};
    if (!block?.isConnected) return;
    const rect = block.getBoundingClientRect();
    box.current!.scrollTop += rect.top + part! * rect.height - box.current!.getBoundingClientRect().top - y!;
  };
  useWheelZoom(box, (factor, _, y) => { hold(y); onZoom(factor); });
  useLayoutEffect(putBack, [zoom, look.leading, look.width, look.font]);
  useEffect(() => {
    const el = box.current!;
    let [width, height] = [el.clientWidth, el.clientHeight];
    const observer = new ResizeObserver(() => {
      if (el.clientWidth === width && el.clientHeight === height) return;
      if (held.current && height) held.current.y *= el.clientHeight / height; // what was at a third of the height goes to a third of the new one
      [width, height] = [el.clientWidth, el.clientHeight];
      if (el.scrollTop) putBack();
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  /** The first line on the screen, for the next time. */
  const timer = useRef(0);
  const leave = () => {
    clearTimeout(timer.current);
    if (quiet) return;
    timer.current = window.setTimeout(() => {
      if (!box.current) return;
      const { top, bottom } = box.current.getBoundingClientRect();
      const span = [...box.current.querySelectorAll<HTMLElement>('[data-o]')].find((s) => s.getBoundingClientRect().bottom > (top + bottom) / 2);
      if (span) leaveAt(doc.id, num, Number(span.dataset.o));
    }, 400);
  };

  const step = (by: number) => {
    const next = doc.pages[num - 1 + by];
    return <button className="btn" disabled={!next} onClick={() => setNum(next.page_num)} title={next && nameOf(doc, next)}>{by < 0 ? tr`Capítulo anterior` : tr`Próximo capítulo`}</button>;
  };
  return (
    <div ref={box} className="flex-1 min-h-0 overflow-auto [overflow-anchor:none] outline-none" tabIndex={0} aria-label={tr`Texto`} onScroll={() => { hold(box.current!.clientHeight / 3); leave(); }} style={THEMES[look.theme].text}>
      <div className="mx-auto px-6 py-6" style={{ fontSize: `${17 * zoom}px`, maxWidth: `${WIDTHS[look.width].rem * zoom}rem` }}>
        <div className="flex justify-between mb-6">{step(-1)}{step(1)}</div>
        {content?.page_num === num ? <Text {...props} content={content} box={box} /> : <Loading />}
        <div className="flex justify-between mt-8">{step(-1)}{step(1)}</div>
      </div>
    </div>
  );
}

interface Layer { start: number; end: number; className?: string; style?: React.CSSProperties; title?: string; chosen?: boolean }
const FORMATS: Record<string, React.CSSProperties> = { i: { fontStyle: 'italic' }, b: { fontWeight: 600 }, sup: { verticalAlign: 'super', fontSize: '0.7em' } };

/** The offset in the text of what is under the pointer, or null. */
function offsetAt(root: HTMLElement, x: number, y: number) {
  const caret = document.caretPositionFromPoint?.(x, y);
  const range = caret ? null : document.caretRangeFromPoint?.(x, y);
  const [node, at] = caret ? [caret.offsetNode, caret.offset] : [range?.startContainer, range?.startOffset ?? 0];
  const span = node?.nodeType === Node.TEXT_NODE && root.contains(node) && node.parentElement!.closest<HTMLElement>('[data-o]');
  return span ? Number(span.dataset.o) + at : null;
}

/** The first and the last letter of a passage in this page, with their accents: the handles hang from them, and so go wherever the lines go. */
function endsOf(passage: Range | null, content: PageContent) {
  const pieces = piecesOf(passage, content);
  if (!pieces.length) return [];
  let start = pieces[0][0];
  let end = pieces[pieces.length - 1][1];
  while (/\s/.test(content.text[start])) start++;
  while (/\s/.test(content.text[end - 1])) end--;
  const first = content.text.slice(start, end).match(/^.\p{M}*/su)![0].length;
  const last = content.text.slice(start, end).match(/.\p{M}*$/su)![0].length;
  return ([[0, start, start + first], [1, end - last, end]] as const).filter(([which]) => passage![which][0] === content.page_num);
}

function Text({ content, box, citations, isDoubtful, selected, note, selection, passage: chosen, found, showHighlights, marked, look, quiet, onSelection, onResize, onClick, onCode }: ViewProps & { content: PageContent; box: React.RefObject<HTMLDivElement | null> }) {
  const root = useRef<HTMLDivElement>(null);
  const [resizing, setResizing] = useState<Range | null>(null);
  const passage = resizing ?? chosen;
  const hue = marked ? COLOURS.marker : COLOURS.passage;
  const ends = useMemo(() => (quiet || selection ? [] : endsOf(passage, content)), [quiet, selection, passage, content]);
  const light = THEMES[look.theme].light;
  const [codeOver, codeDrop] = useCodeDrop((e) => {
    const span = showHighlights && (e.target as HTMLElement).closest<HTMLElement>('[data-o]');
    return span ? highlightToCode(content, marked, Number(span.dataset.o)) : null;
  }, onCode);
  const layers = useMemo(() => {
    const all: Layer[] = [];
    const add = (range: Range | null, style: React.CSSProperties, more: Partial<Layer> = {}) => {
      for (const [start, end] of piecesOf(range, content)) all.push({ start, end, style, ...more });
    };
    for (const [start, end, kind] of content.format!.marks) if (FORMATS[kind]) all.push({ start, end, style: FORMATS[kind] });
    if (showHighlights) for (const h of content.highlights) if (h.start != null) {
      all.push({ start: h.start, end: h.end!, title: h.comment, style: {
        ...(h.kind === 'underline' ? { boxShadow: `inset 0 -3px ${h.color}` } : { background: `${h.color}${light ? '77' : '55'}` }), cursor: 'pointer',
      } });
    }
    for (const c of citations) if (c.id !== selected?.id) add(passageOf(c), { borderBottom: `1px ${isDoubtful(c) ? 'dashed' : 'solid'} ${COLOURS.passage}99` });
    // Lines above and below, and not a box around each piece of the text it is cut in.
    const mine = showHighlights && content.highlights.find((h) => h.id === marked && h.start != null);
    if (mine) all.push({ start: mine.start!, end: mine.end!, style: { borderTop: `2px solid ${COLOURS.marker}`, borderBottom: `2px solid ${COLOURS.marker}` } });
    const coded = content.highlights.find((h) => h.id === codeOver && h.start != null);
    if (coded) all.push({ start: coded.start!, end: coded.end!, style: { borderTop: '2px solid #2370cd', borderBottom: '2px solid #2370cd' } });
    for (const n of content.notes) add(markerOf(n), { color: 'var(--color-accent)', cursor: 'pointer' });
    if (selected || resizing) add(resizing ?? passageOf(selected!), { background: `${hue}66` });
    if (note) {
      add(markerOf(note), { background: COLOURS.marker, color: '#fff' });
      for (const part of note.parts) add(part, { background: `${COLOURS.note}55` });
    }
    add(found, { background: light ? '#7fd1ff' : '#ffffff', color: '#000' });
    add(selection, { background: '#7c5cff88' }, { chosen: true });
    return all;
  }, [content, citations, isDoubtful, selected, resizing, hue, note, selection, found, showHighlights, marked, codeOver, light]);

  /** What the browser has selected, as places of the document and in whole words. */
  const read = () => {
    const s = getSelection();
    if (!s?.rangeCount || s.isCollapsed || !root.current!.contains(s.anchorNode) || !root.current!.contains(s.focusNode)) return null;
    const range = s.getRangeAt(0);
    const place = (node: Node, offset: number) => {
      if (node.nodeType === Node.TEXT_NODE) return Number(node.parentElement!.closest<HTMLElement>('[data-o]')!.dataset.o) + offset;
      const next = node.childNodes[offset] ?? node;
      const span = (next instanceof HTMLElement && (next.matches('[data-o]') ? next : next.querySelector<HTMLElement>('[data-o]'))) || null;
      return span ? Number(span.dataset.o) : content.text.length;
    };
    let a = place(range.startContainer, range.startOffset);
    let b = place(range.endContainer, range.endOffset);
    while (a < b && /\s/.test(content.text[a])) a++;
    while (b > a && /\s/.test(content.text[b - 1])) b--;
    while (a > 0 && /\S/.test(content.text[a - 1])) a--;
    while (b < content.text.length && /[\p{L}\p{N}]/u.test(content.text[b])) b++;
    return a < b ? ([[content.page_num, a], [content.page_num, b]] as Range) : null;
  };

  // Dragging one of the ends of the passage. The pointer is caught by the text, as the handle goes from one letter to another.
  const drag = useRef<{ from: Range; edge: 0 | 1; x: number; y: number; moved: boolean } | null>(null);
  const dragged = useRef(false);
  const down = (e: React.PointerEvent) => {
    const edge = (e.target as HTMLElement).dataset.edge;
    dragged.current = !!edge;
    if (e.button || !edge || !passage) return;
    drag.current = { from: passage, edge: Number(edge) as 0 | 1, x: e.clientX, y: e.clientY, moved: false };
    root.current!.setPointerCapture(e.pointerId);
    box.current!.focus({ preventScroll: true });
  };
  const move = (e: React.PointerEvent) => {
    const d = drag.current;
    if (!d || (!d.moved && Math.hypot(e.clientX - d.x, e.clientY - d.y) < 4)) return;
    d.moved = true;
    const rect = box.current!.getBoundingClientRect();
    if (e.clientY > rect.bottom - 30) box.current!.scrollTop += 12;
    if (e.clientY < rect.top + 30) box.current!.scrollTop -= 12;
    const offset = offsetAt(root.current!, e.clientX, e.clientY);
    const word = offset == null ? null : wordIn(content, offset);
    if (!word) return;
    const next: Range = d.edge ? [d.from[0], [content.page_num, word[1]]] : [[content.page_num, word[0]], d.from[1]];
    if (before(next[0], next[1])) setResizing((now) => (String(now) === String(next) ? now : next));
  };
  const drop = () => {
    if (drag.current && resizing && String(resizing) !== String(drag.current.from)) onResize(resizing);
    drag.current = null;
    setResizing(null);
  };

  const up = (e: React.MouseEvent) => {
    if (dragged.current) return void (dragged.current = false);
    if (quiet && getSelection()?.isCollapsed === false) return; // left to the browser, which copies it
    const range = read();
    onSelection(range);
    if (range) return getSelection()!.removeAllRanges();
    const span = (e.target as HTMLElement).closest<HTMLElement>('[data-o]');
    if (span) onClick(content, Number(span.dataset.o));
  };

  const kindAt = (start: number, end: number) => content.format!.marks.find(([a, b, kind]) => (kind === 'h' || kind === 'quote') && a <= start && end <= b)?.[2];
  let offset = 0;
  return (
    <div ref={root} className="wrap-anywhere" onMouseUp={up} onMouseDown={(e) => { if (dragged.current) e.preventDefault(); }}
      onPointerDown={down} onPointerMove={move} onPointerUp={drop} onPointerCancel={() => { drag.current = null; setResizing(null); }} {...codeDrop} style={{ fontFamily: FONTS[look.font].family, lineHeight: LEADINGS[look.leading].height }}>
      {content.text.split('\n').map((line) => {
        const start = offset;
        const end = start + line.length;
        offset = end + 1;
        const on = layers.filter((l) => l.start < end && l.end > start);
        const breaks = content.format!.breaks.filter(([o]) => o >= start && o < end);
        const cuts = [...new Set([start, end, ...on.flatMap((l) => [l.start, l.end]), ...breaks.map(([o]) => o), ...ends.flatMap(([, a, b]) => [a, b])].filter((c) => c >= start && c <= end))].sort((a, b) => a - b);
        const kind = kindAt(start, end);
        const Tag = kind === 'h' ? 'h2' : 'p';
        return (
          <Tag key={start} data-block className={kind === 'h' ? 'text-[1.25em] font-semibold mt-6 mb-3' : `mb-3 ${kind === 'quote' ? 'ml-6 text-[0.95em]' : ''}`}>
            {cuts.slice(0, -1).map((a, i) => {
              const over = on.filter((l) => l.start <= a && l.end >= cuts[i + 1]);
              const label = breaks.find(([o]) => o === a)?.[1];
              return (
                <span key={a}>
                  {label && <span className="text-xs text-muted select-none mx-1 border border-line rounded px-1" title={tr`Começo da página impressa`}>p. {label}</span>}
                  <span className={ends.some(([, start]) => start === a) ? 'relative' : undefined}>
                    <span data-o={a} data-chosen={over.some((l) => l.chosen) || undefined} title={over.find((l) => l.title)?.title} style={Object.assign({}, ...over.map((l) => l.style))}>{content.text.slice(a, cuts[i + 1])}</span>
                    {ends.map(([which, start]) => start === a && <Edge key={which} which={which} hue={hue} held={!!resizing} />)}
                  </span>
                </span>
              );
            })}
          </Tag>
        );
      })}
    </div>
  );
}

/** The handle at one end of the passage, as in `PdfPages`. While it is dragged it lets the pointer through, to the text under it. */
function Edge({ which, hue, held }: { which: 0 | 1; hue: string; held: boolean }) {
  return (
    <span data-edge={which} title={which ? tr`Arraste para mudar o fim do trecho` : tr`Arraste para mudar o começo do trecho`}
      className={`absolute z-10 -inset-y-1 w-4 cursor-ew-resize touch-none select-none ${which ? '-right-2' : '-left-2'} ${held ? 'pointer-events-none' : ''}`}>
      <span className="absolute left-[7px] inset-y-0 w-0.5 pointer-events-none" style={{ background: hue }} />
      <span className={`absolute left-1 w-2 h-2 rounded-full pointer-events-none ${which ? '-bottom-1' : '-top-1'}`} style={{ background: hue }} />
    </span>
  );
}
