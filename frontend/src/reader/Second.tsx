import { useEffect, useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { href } from '../route';
import type { Note, PageContent } from '../types';
import { Loading, useData } from '../ui';
import type { Look } from './Appearance';
import { DocumentView } from './DocumentView';
import { PageBox } from './PageBox';
import type { Target } from './PdfPages';
import type { Direction } from './Splitter';
import { whatIsAt } from './text';
import { useZoom } from './zoom';

/** What the second view shows. A new object goes there again. */
export interface Opened {
  document: number;
  /** When it is another work. */
  work: { id: number; title: string } | null;
  target: Target | null;
  /** The note it was opened for, marked in the text. */
  note: Note | null;
}

const nothing = () => {};
const never = () => false;

/**
 * A second view of the document, or of a cited work, only to look things up. Where it is, its zoom and the note it marks are kept here: it
 * has no shortcuts, does not change the address and says nothing to the other windows, so what is selected is always of the first view.
 */
export function Second({ opened, version, look, showHighlights, onClose }: { opened: Opened; version: number; look: Look; showHighlights: boolean; onClose: () => void }) {
  const { data, error } = useData(() => api.document(opened.document), [opened.document, version]);
  const doc = data?.id === opened.document ? data : null;
  const [target, setTarget] = useState(opened.target);
  const [note, setNote] = useState(opened.note);
  const [page, setPage] = useState(1);
  useEffect(() => { setTarget(opened.target); setNote(opened.note); }, [opened]);
  const zoom = useZoom(doc?.format === 'pdf', '.divisao');

  /** The number of a note goes to the note, and the note goes back to its number. */
  const onClick = (content: PageContent, offset: number | null) => {
    const at = offset == null ? null : whatIsAt(content, offset, []);
    if (!at?.note) return;
    setNote(at.note);
    if (at.to) setTarget({ place: at.to });
  };
  const outline = doc?.outline.filter((o) => o.level <= 2) ?? [];
  return (
    <section aria-label={tr`Segunda vista`} className="flex flex-col min-h-0 min-w-0">
      <div className="flex flex-wrap items-center gap-1.5 px-2 py-1 border-b border-line text-xs">
        {opened.work && <a className="link truncate max-w-48" href={href('leitor', opened.work.id, { d: opened.document, p: page })} title={tr`Abrir no Leitor, nesta página: ${opened.work.title}`}>{opened.work.title}</a>}
        {outline.length > 0 && (
          <select className="input flex-1 min-w-24 w-0" aria-label={tr`Capítulo na segunda vista`} value={outline.findLastIndex((o) => o.page_num <= page)} onChange={(e) => { const o = outline[Number(e.target.value)]; if (o) setTarget({ place: [o.page_num, o.offset] }); }}>
            <option value={-1}>{tr`Início`}</option>
            {outline.map((o, i) => <option key={i} value={i}>{'\u2003'.repeat(o.level - 1)}{o.title}</option>)}
          </select>
        )}
        {doc?.format === 'pdf' && <PageBox pages={doc.pages} page={page} onGo={(p) => setTarget({ place: [p, null] })} />}
        <span className="inline-flex ml-auto">
          <button className="btn rounded-r-none" onClick={() => zoom.step(-1)} disabled={!zoom.canStep(-1)} aria-label={tr`Diminuir a segunda vista`}>−</button>
          <button className="btn rounded-l-none border-l-0" onClick={() => zoom.step(1)} disabled={!zoom.canStep(1)} aria-label={tr`Aumentar a segunda vista`}>+</button>
        </span>
        <button className="btn" onClick={onClose} aria-label={tr`Fechar a divisão`} title={tr`Fechar a divisão`}>✕</button>
      </div>
      {doc ? (
        <DocumentView key={doc.id} quiet doc={doc} version={version} look={look} citations={[]} isDoubtful={never} selected={null} note={note?.document_id === doc.id ? note : null} target={target} selection={null} passage={null} found={null}
          showHighlights={showHighlights} marked={null} zoom={zoom.zoom} fit={zoom.fit} onZoom={zoom.by} onFits={zoom.setFits} onPageChange={setPage} onSelection={nothing} onResize={nothing} onClick={onClick} />
      ) : <Loading error={error} />}
    </section>
  );
}

const ICONS: Record<'none' | Direction, { label: string; line?: string }> = {
  none: { label: tr`Sem divisão` }, beside: { label: tr`Dividir lado a lado`, line: 'M8 2.5v11' }, below: { label: tr`Dividir em cima e embaixo`, line: 'M1.5 8h13' },
};

/** The three ways of dividing the document. */
export const DivisionButtons = ({ value, onChange }: { value: Direction | null; onChange: (to: Direction | null) => void }) => (
  <span className="inline-flex" role="group" aria-label={tr`Divisão do documento`}>
    {(Object.keys(ICONS) as (keyof typeof ICONS)[]).map((k, i) => (
      <button key={k} className={`btn px-1.5 ${i ? 'border-l-0' : 'rounded-r-none'} ${i === 2 ? 'rounded-l-none' : i ? 'rounded-none' : ''}`} aria-pressed={(value ?? 'none') === k} aria-label={ICONS[k].label} title={ICONS[k].label} onClick={() => onChange(k === 'none' ? null : k)}>
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.2" aria-hidden><rect x="1.5" y="2.5" width="13" height="11" rx="1.5" /><path d={ICONS[k].line} /></svg>
      </button>
    ))}
  </span>
);
