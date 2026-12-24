import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { BookSearch, DocumentInfo, pageLabel } from '../types';
import { ErrorNote } from '../ui';
import type { Range } from './text';

/** Finding words in the text of the book. While there is something in the field, the answers take the place of the outline. */
export function Search({ doc, page, onFound, children }: { doc: DocumentInfo; page: number; onFound: (range: Range | null) => void; children: React.ReactNode }) {
  const [q, setQ] = useState('');
  const [result, setResult] = useState<BookSearch | null>(null);
  const [error, setError] = useState('');
  const [at, setAt] = useState(-1);
  const list = useRef<HTMLDivElement>(null);
  const words = q.trim();

  useEffect(() => {
    setResult(null);
    setError('');
    setAt(-1);
    onFound(null);
    if (words.length < 2) return;
    let mine = true;
    const timer = setTimeout(() => api.search(doc.id, words).then((r) => mine && setResult(r), (e) => mine && setError(e.message)), 250);
    return () => { mine = false; clearTimeout(timer); };
  }, [words, doc.id]);

  const show = (i: number) => {
    const hit = result?.hits[i];
    if (!hit) return;
    setAt(i);
    onFound([hit.start, hit.end]);
    list.current?.children[i]?.scrollIntoView({ block: 'nearest' });
  };
  /** From the first hit after what is on the screen, and then one by one, around the book. */
  const next = (by: number) => {
    if (!result?.hits.length) return;
    const ahead = result.hits.findIndex((h) => h.page_num >= page);
    show(at < 0 ? Math.max(0, ahead) : (at + by + result.hits.length) % result.hits.length);
  };

  return (
    <>
      <div className="p-2 border-b border-line">
        <input id="busca-no-texto" className="input w-full" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Buscar no texto (Ctrl+F)`} aria-label={tr`Buscar no texto`}
          onKeyDown={(e) => {
            if (e.key === 'Enter') next(e.shiftKey ? -1 : 1);
            else if (e.key === 'Escape') { setQ(''); e.currentTarget.blur(); }
            else return;
            e.preventDefault();
            e.stopPropagation();
          }} />
        {result && (
          <p className="text-xs text-muted mt-1.5" role="status">
            {!result.total ? tr`Nada encontrado.` : `${at < 0 ? '' : tr`${at + 1} de `}${result.total} ${result.total === 1 ? tr`lugar` : tr`lugares`}${result.total > result.hits.length ? tr`; aparecem os primeiros ${result.hits.length}` : ''}`}
          </p>
        )}
        <ErrorNote>{error}</ErrorNote>
      </div>
      <div className="flex-1 min-h-0 overflow-y-auto">
        {words.length < 2 ? children : (
          <div ref={list}>
            {result?.hits.map((h, i) => (
              <button key={`${h.start}`} className={`row block w-full text-left text-xs px-3 py-2 border-b border-line rounded-none ${i === at ? 'bg-raised' : ''}`} aria-current={i === at || undefined}
                style={{ contentVisibility: 'auto', containIntrinsicSize: 'auto 60px' }} onClick={() => show(i)}>
                <span className="block text-muted">{pageLabel(h)}</span>
                {h.before.replace(/^\S*\s/, '…')}<mark className="bg-[#ffd400] text-black rounded-sm">{h.match}</mark>{h.after.replace(/\s\S*$/, '…')}
              </button>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
