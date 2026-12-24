import { useEffect, useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { go, useRoute } from '../route';
import type { FoundHit } from '../types';
import { useData } from '../ui';
import { Trailed, forgetTrail, hitPlace, kindOf } from '../views/Found';

/** Goes from one passage to another of those the search of the library found in this work, in the order of the book. */
export function Trail({ trail, page, onClose }: { trail: Trailed; page: number; onClose: () => void }) {
  const { params } = useRoute();
  const { data } = useData(() => api.foundIn(trail.work, trail.asked), [JSON.stringify(trail)]);
  const [last, setLast] = useState(-1);
  // Those of the main file first. A highlight comes before the text of its page.
  const rank = (h: FoundHit) => (h.kind === 'page' && h.document_id !== trail.main ? 1 : 0);
  const hits = [...(data?.marks ?? []), ...(data?.pages ?? [])].filter((h) => !trail.kind || kindOf(h) === trail.kind).sort((a, b) => rank(a) - rank(b) || a.page_num - b.page_num);
  const here = hits.findIndex((h) => (h.kind === 'mark' ? String(h.id) === params.get('h') : [...h.start, ...h.end].join('.') === params.get('t')));
  useEffect(() => { if (here >= 0) setLast(here); }, [here]);
  const step = (by: number) => {
    if (!hits.length) return;
    const ahead = hits.findIndex((h) => h.page_num >= page);
    const from = here >= 0 ? here : last;
    const next = from < 0 ? Math.max(0, ahead) : (from + by + hits.length) % hits.length;
    go('leitor', trail.work, hitPlace(hits[next], trail.main));
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'F3' || e.ctrlKey || e.altKey || e.metaKey || document.querySelector('dialog[open]')) return;
      e.preventDefault();
      step(e.shiftKey ? -1 : 1);
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  });
  if (data && !hits.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 px-3 py-1.5 border-b border-line text-xs" role="group" aria-label={tr`Trechos da busca`}>
      <a className="link" href={trail.back}>{tr`← Voltar à busca`}</a>
      <span className="text-muted truncate max-w-72">“{trail.asked.q}”</span>
      <button className="btn py-0.5" disabled={!hits.length} onClick={() => step(-1)} title="Shift+F3">{tr`Anterior`}</button>
      <span className="tabular-nums" role="status">{!data ? tr`Buscando…` : here >= 0 ? tr`Trecho ${here + 1} de ${hits.length}` : hits.length === 1 ? tr`1 trecho` : tr`${hits.length} trechos`}</span>
      <button className="btn py-0.5" disabled={!hits.length} onClick={() => step(1)} title="F3">{tr`Próximo`}</button>
      <button className="btn py-0.5 ml-auto" onClick={() => { forgetTrail(); onClose(); }} aria-label={tr`Fechar os trechos da busca`} title={tr`Fechar`}>✕</button>
    </div>
  );
}
