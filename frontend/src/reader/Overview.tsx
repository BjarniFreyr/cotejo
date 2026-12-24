import { useMemo } from 'react';
import { tr } from '../lang';
import type { Citation, DocumentInfo, Place } from '../types';
import { COLOURS, before, citedKey } from './text';

type Go = (page: number, offset: number) => void;

/** Where each citation is; those whose passage was not found count on the page their note or passage should be on. */
const placeOf = (c: Citation): Place => (c.start_page ? [c.end_page, c.end_pos] : [c.page_num, 0]);

/** The table of contents, with how the citations are spread along each chapter. */
export function Outline({ doc, citations, page, onGo }: { doc: DocumentInfo; citations: Citation[]; page: number; onGo: Go }) {
  const entries = useMemo(() => {
    const deepest = doc.outline.length > 80 ? 2 : 3;
    const shown = doc.outline.filter((o) => o.level <= deepest);
    const places = citations.map(placeOf);
    const line = lineOf(doc);
    return shown.map((o, i) => {
      const start: Place = [o.page_num, o.offset];
      const next = shown.slice(i + 1).find((n) => n.level <= o.level);
      const end: Place = next ? [next.page_num, next.offset] : [Infinity, 0];
      const inside = places.filter((p) => !before(p, start) && before(p, end));
      const [from, to] = [line.at(...start), next ? line.at(...end) : line.total];
      const bars = Array<number>(12).fill(0);
      for (const p of inside) bars[Math.min(11, Math.max(0, Math.floor(((line.at(...p) - from) / (to - from || 1)) * 12)))]++;
      return { ...o, end, bars, count: inside.length };
    });
  }, [doc, citations]);
  const current = entries.reduce((found, o, i) => (o.page_num <= page ? i : found), -1);

  if (!entries.length) return <p className="text-muted text-xs p-3">{tr`Este arquivo não traz sumário.`}</p>;
  return (
    <nav aria-label={tr`Sumário`} className="py-1">
      {entries.map((o, i) => {
        const most = Math.max(1, ...o.bars);
        return (
          <button key={i} className={`row flex w-full items-center gap-2 text-left text-xs py-1 pr-2 ${i === current ? 'bg-raised text-white' : 'text-muted'}`} style={{ paddingLeft: `${o.level * 0.6}rem` }}
            aria-current={i === current || undefined} onClick={() => onGo(o.page_num, o.offset)} title={`${o.title}: ${o.count} ${o.count === 1 ? tr`citação` : tr`citações`}`}>
            <span className="flex-1 truncate">{o.title}</span>
            {o.count > 0 && (
              <svg width="36" height="12" aria-hidden className="shrink-0">
                {o.bars.map((n, x) => n > 0 && <rect key={x} x={x * 3} y={12 - Math.max(2, (n / most) * 12)} width="2" height={Math.max(2, (n / most) * 12)} fill={COLOURS.passage} />)}
              </svg>
            )}
            <span className="w-7 text-right tabular-nums">{o.count || ''}</span>
          </button>
        );
      })}
    </nav>
  );
}

/** The document as a line: every page of a PDF is worth the same, and every file of an EPUB, the text it has. */
function lineOf(doc: DocumentInfo) {
  const weights = doc.pages.map((p) => (doc.format === 'epub' ? p.length || 1 : 1));
  const starts: number[] = [];
  let total = 0;
  for (const w of weights) { starts.push(total); total += w; }
  return {
    total,
    at: (page: number, offset: number) => (starts[page - 1] ?? total) + Math.min(1, offset / (doc.pages[page - 1]?.length || 1)) * (weights[page - 1] ?? 0),
    placeAt: (x: number): Place => {
      const next = starts.findIndex((s) => s > x);
      const i = (next < 0 ? starts.length : Math.max(1, next)) - 1;
      return [i + 1, Math.floor(((x - starts[i]) / weights[i]) * doc.pages[i].length)];
    },
  };
}

/** The whole book in a strip: where the citations are, where the one selected appears again and where we are now. */
export function Strip({ doc, citations, selected, page, onGo }: { doc: DocumentInfo; citations: Citation[]; selected: Citation | null; page: number; onGo: Go }) {
  const line = useMemo(() => lineOf(doc), [doc]);
  const bins = Math.min(240, doc.format === 'epub' ? 240 : doc.pages.length);
  const bars = useMemo(() => {
    const all = Array.from({ length: bins }, () => 0);
    for (const c of citations) all[Math.min(bins - 1, Math.floor((line.at(...placeOf(c)) / line.total) * bins))]++;
    return all;
  }, [line, citations, bins]);
  const most = Math.max(1, ...bars);
  const same = selected ? citations.filter((c) => citedKey(c) === citedKey(selected)) : [];
  const x = (place: Place) => (line.at(...place) / line.total) * 1000;
  const chapters = doc.outline.filter((o) => o.level === 1);
  const width = 1000 / bins;
  const place = (e: React.MouseEvent) => {
    const r = e.currentTarget.getBoundingClientRect();
    return line.placeAt(Math.min(0.9999, Math.max(0, (e.clientX - r.left) / r.width)) * line.total);
  };
  const name = (at: number) => { const p = doc.pages[at - 1]; return doc.format === 'epub' ? chapters.filter((c) => c.page_num <= at).pop()?.title ?? tr`Parte ${at}` : p.printed_page ? `p. ${p.printed_page}` : tr`p. ${at} do PDF`; };
  return (
    <div className="border-t border-line px-3 py-1.5" title={tr`Clique para ir a esse ponto do livro`}>
      <svg viewBox="0 0 1000 40" preserveAspectRatio="none" className="w-full h-10 cursor-pointer block" role="img" aria-label={tr`Distribuição das citações pelo livro`}
        onClick={(e) => onGo(...place(e))} onMouseMove={(e) => { e.currentTarget.parentElement!.title = name(place(e)[0]); }}>
        <rect x={x([page, 0])} width={Math.max(3, x([page + 1, 0]) - x([page, 0]))} y="0" height="40" fill="#fff" opacity="0.25" />
        {chapters.map((c, i) => <rect key={i} x={x([c.page_num, c.offset])} width="0.8" y="0" height="40" fill="var(--color-line)" />)}
        {bars.map((n, i) => n > 0 && <rect key={i} x={i * width} width={width * 0.8} y={36 - Math.max(3, (n / most) * 34)} height={Math.max(3, (n / most) * 34)} fill={COLOURS.passage} opacity={selected ? 0.55 : 1} />)}
        {same.map((c) => <rect key={c.id} x={x(placeOf(c)) - 1} width={c.id === selected!.id ? 3.5 : 2} y={c.id === selected!.id ? 0 : 8} height="36" fill="#fff" />)}
        <rect x="0" width="1000" y="36" height="0.8" fill="var(--color-line)" />
      </svg>
    </div>
  );
}
