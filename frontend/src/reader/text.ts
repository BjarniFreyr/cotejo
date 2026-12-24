import { useEffect, useState } from 'react';
import { api } from '../api';
import type { Target } from './PdfPages';
import type { AiOpinions, Citation, Highlight, Note, PageContent, Place } from '../types';

/** Passage, marker and note: the three hues colour-blind readers can tell apart, over white paper. */
export const COLOURS = { passage: '#338ced', marker: '#e76624', note: '#00a888' };

// --------------------------------------------------------------------------- pages already fetched

const pages = new Map<string, PageContent | Promise<PageContent>>();
let versions = 0;

/** To be called when a work may have been read again, as the notes of its pages then have other ids. Gives the new version. */
export function forgetPages() {
  pages.clear();
  return ++versions;
}

const key = (doc: number, page: number, version: number) => `${doc}/${page}/${version}`;

export async function loadPage(doc: number, page: number, version: number): Promise<PageContent> {
  const k = key(doc, page, version);
  if (!pages.has(k)) {
    if (pages.size > 300) for (const old of [...pages.keys()].slice(0, 100)) pages.delete(old);
    const loading = api.page(doc, page);
    pages.set(k, loading);
    loading.then((p) => pages.set(k, p), () => pages.delete(k));
  }
  return pages.get(k)!;
}

export function pageNow(doc: number, page: number, version: number): PageContent | null {
  const p = pages.get(key(doc, page, version));
  return p && !(p instanceof Promise) ? p : null;
}

const showing = new Set<(k: string, content: PageContent) => void>();
const asked = new Map<string, number>();

/** Fetches a page again, as its highlights changed, and shows it wherever it is on the screen. */
export async function refreshPage(doc: number, page: number, version: number) {
  const k = key(doc, page, version);
  if (!pages.has(k)) return;
  const turn = (asked.get(k) ?? 0) + 1;
  asked.set(k, turn);
  const content = await api.page(doc, page);
  if (asked.get(k) !== turn) return;
  asked.delete(k);
  pages.set(k, content);
  showing.forEach((show) => show(k, content));
}

export function usePage(doc: number, page: number, version: number) {
  const [content, setContent] = useState(() => pageNow(doc, page, version));
  useEffect(() => {
    let mine = true;
    const show = (k: string, p: PageContent) => { if (k === key(doc, page, version)) setContent(p); };
    showing.add(show);
    loadPage(doc, page, version).then((p) => mine && setContent(p), () => {});
    return () => { mine = false; showing.delete(show); };
  }, [doc, page, version]);
  return content;
}

// --------------------------------------------------------------------------- where the reading stopped

const left = (doc: number) => `cotejo.lugar.${doc}`;

/** `at` is a height in the page of a PDF, and an offset in the text of an EPUB. */
export const leaveAt = (doc: number, page: number, at: number) => localStorage.setItem(left(doc), JSON.stringify([page, Math.round(at)]));

export function leftAt(doc: number): [page: number, at: number] | null {
  try {
    return JSON.parse(localStorage.getItem(left(doc)) ?? 'null');
  } catch {
    return null;
  }
}

/** The same, as somewhere to go. */
export function whereLeft(doc: { id: number; format: string }): Target | null {
  const left = leftAt(doc.id);
  return left && (doc.format === 'pdf' ? { place: [left[0], null], y: left[1] } : { place: left });
}

// --------------------------------------------------------------------------- places and ranges

export type Range = [start: Place, end: Place];

export const before = (a: Place, b: Place) => a[0] < b[0] || (a[0] === b[0] && a[1] < b[1]);
export const order = (a: Range, b: Range): Range => [before(a[0], b[0]) ? a[0] : b[0], before(a[1], b[1]) ? b[1] : a[1]];

export const passageOf = (c: Citation): Range | null => (c.start_page ? [[c.start_page, c.start_pos], [c.end_page, c.end_pos]] : null);
export const markerOf = (n: Note): Range | null => (n.marker_page ? [[n.marker_page, n.marker_start], [n.marker_page, n.marker_end]] : null);
export const beginningOf = (n: Note): Place => [n.start_page, n.start_pos];
/** Whether going to a note leaves behind the place it is called from. A page of an EPUB is a whole chapter, so there it always does. */
export const isAway = (n: Note, format: string | undefined, from = n.marker_page) => !!from && (format === 'epub' || from !== n.start_page);

/** The passage of a highlight, which its pages tell; null for one that is not over text. */
export function usePassage(h: Highlight | null, version: number) {
  const [range, setRange] = useState<Range | null>(null);
  useEffect(() => {
    if (!h?.page_num) return setRange(null);
    let mine = true;
    const read = () => Promise.all([h.page_num, h.page_num + 1].map((n) => loadPage(h.document_id, n, version).catch(() => null))).then((contents) => {
      const parts = contents.flatMap((p) => (p?.highlights ?? []).filter((x) => x.id === h.id && x.start != null).map((x) => [[p!.page_num, x.start], [p!.page_num, x.end]] as Range));
      if (mine) setRange(parts.length ? [parts[0][0], parts[parts.length - 1][1]] : null);
    });
    const again = (k: string) => { if (k.startsWith(`${h.document_id}/`)) read(); };
    showing.add(again);
    read();
    return () => { mine = false; showing.delete(again); };
  }, [h?.id, version]);
  return range;
}

/** The part of a range that is on one page, or null. */
export function onPage(range: Range | null, page: PageContent): [number, number] | null {
  if (!range || range[0][0] > page.page_num || range[1][0] < page.page_num) return null;
  const a = range[0][0] === page.page_num ? range[0][1] : 0;
  const b = range[1][0] === page.page_num ? range[1][1] : page.text.length;
  return a < b ? [a, b] : null;
}

/**
 * What a range takes of a page: it goes around the notes, unless it begins or ends in them, and one that goes on to the next page
 * leaves out the running heads. The rules are those of `flow`, in `pages.py`.
 */
export function piecesOf(range: Range | null, page: PageContent): [number, number][] {
  if (!range || !onPage(range, page)) return [];
  const [start, end] = range;
  let [low, high] = page.body ?? [0, page.text.length];
  if (page.page_num === start[0]) low = start[1];
  if (page.page_num === end[0] && (end[1] < high || start[0] === end[0])) high = end[1];
  const ends = [start, [end[0], end[1] - 1]].filter(([p]) => p === page.page_num).map(([, offset]) => offset);
  const pieces: [number, number][] = [];
  for (const [a, b] of page.holes ?? []) {
    if (a >= high || b <= low || ends.some((at) => a <= at && at < b)) continue;
    if (a > low) pieces.push([low, a]);
    low = b;
  }
  if (low < high) pieces.push([low, high]);
  return pieces.filter((p) => page.text.slice(...p).trim());
}

/** The boxes that cover a stretch of the text of a PDF page, one per line. */
export function boxesOf(page: PageContent, [start, end]: [number, number]) {
  const lines: [number, number, number, number][] = [];
  for (const [a, b, x0, y0, x1, y1] of page.words) {
    if (b <= start || a >= end) continue;
    const last = lines[lines.length - 1];
    if (last && Math.min(y1, last[3]) - Math.max(y0, last[1]) > 0.4 * Math.min(y1 - y0, last[3] - last[1]) && x0 >= last[0] && x0 - last[2] < 40) {
      last[1] = Math.min(last[1], y0);
      last[2] = Math.max(last[2], x1);
      last[3] = Math.max(last[3], y1);
    } else lines.push([x0, y0, x1, y1]);
  }
  return lines;
}

/** The word at a point of the page or, between words, the nearest one, as long as it is close. */
export function wordAt(page: PageContent, x: number, y: number, reach: number) {
  const away = (v: number, a: number, b: number) => (v < a ? a - v : v > b ? v - b : 0);
  let best = null as PageContent['words'][number] | null;
  let distance = reach;
  for (const w of page.words) {
    const d = 3 * away(y, w[3], w[5]) + away(x, w[2], w[4]);
    if (d < distance) [best, distance] = [w, d];
  }
  return best;
}

/** The word at an offset of the text of a page or, in a space, the one before it. The number of a note is not part of the word it is written against. */
export function wordIn(page: PageContent, offset: number): [number, number] | null {
  const markers = page.notes.flatMap((n) => { const m = markerOf(n); return m && m[0][0] === page.page_num ? [[m[0][1], m[1][1]]] : []; });
  const out = (at: number) => /\s/.test(page.text[at]) || markers.some(([a, b]) => a <= at && at < b);
  let start = Math.min(offset, page.text.length - 1);
  while (start >= 0 && out(start)) start--;
  if (start < 0) return null;
  let end = start + 1;
  while (start > 0 && !out(start - 1)) start--;
  while (end < page.text.length && !out(end)) end++;
  return [start, end];
}

/** What makes two citations be of the same work. */
export const citedKey = (c: Citation) => (c.cited_work_id ? `#${c.cited_work_id}` : `${c.cited_author_name}|${c.cited_title}|${c.cited_year}`.toLowerCase());

/**
 * The citations to be checked, for those the user has not looked at yet: the ones the language model read in another
 * way, and the ones the program is unsure of, unless the model read the same.
 */
export function doubtsOf(ai: AiOpinions) {
  const agrees = new Set(ai.agrees);
  const disputed = new Set(ai.suggestions.map((s) => s.event_id));
  return (c: Citation) => !c.review && (disputed.has(c.id) || (c.confidence === 'low' && !(agrees.has(c.id) && c.start_page)));
}

/** A point of the page of a PDF, in its own units. */
export type Point = [x: number, y: number];

/** The highlights at a place, the shortest first; drawings, images and notes on the page only have boxes. */
export function highlightsAt(page: PageContent, offset: number | null, point?: Point) {
  // A click is on a whole word, and the highlight may begin inside it, as after a quotation mark.
  const word = offset == null ? null : page.words.find((w) => w[0] <= offset && offset < w[1]) ?? [offset, offset + 1];
  const long = (h: PageContent['highlights'][number]) => (h.start != null ? h.end! - h.start : 0);
  return page.highlights
    .filter((h) => (h.start != null ? !!word && h.start < word[1] && word[0] < h.end!
      : !!point && !!h.boxes?.some(([x0, y0, x1, y1]) => x0 - 3 <= point[0] && point[0] <= x1 + 3 && y0 - 3 <= point[1] && point[1] <= y1 + 3)))
    .sort((a, b) => long(a) - long(b));
}

/** Which highlight takes a code dropped at a place. Under many, the one that is selected, so that a click may choose. */
export function highlightToCode(page: PageContent, marked: number | null, offset: number | null, point?: Point) {
  const over = highlightsAt(page, offset, point);
  return (over.find((h) => h.id === marked) ?? over[0])?.id ?? null;
}

/** What is at a place: the note called from it, the note written on it, or the citations it supports. */
export function whatIsAt(page: PageContent, offset: number, citations: Citation[]) {
  const inside = (range: Range | null) => {
    const part = onPage(range, page);
    return !!part && part[0] <= offset && offset < part[1];
  };
  const called = page.notes.find((n) => inside(markerOf(n)));
  if (called) return { note: called, to: beginningOf(called) };
  const written = page.notes.find((n) => n.parts.some(inside));
  if (written) return { note: written, to: markerOf(written)?.[0] ?? null };
  const here = citations.filter((c) => piecesOf(passageOf(c), page).some(([a, b]) => a <= offset && offset < b));
  return here.length ? { citations: here } : null;
}

/** A stretch of the document as running text: words split at the end of a line are made whole again. */
export function plainText(contents: PageContent[], range: Range) {
  return contents
    .flatMap((p) => piecesOf(range, p).map((part) => p.text.slice(...part)))
    .join('\n')
    .replace(/\u00ad\n+/g, '').replace(/\u2010\n+/g, '-').replace(/\s+/g, ' ').trim();
}
