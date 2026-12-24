import { FormEvent, useEffect, useState } from 'react';
import { tr } from '../lang';

/** The current page; writing another one goes there. The number printed on the page comes first, as it is the one people cite. */
export function PageBox({ pages, page, onGo }: { pages: { page_num: number; printed_page: string }[]; page: number; onGo: (page: number) => void }) {
  const label = pages[page - 1]?.printed_page || String(page);
  const [text, setText] = useState(label);
  useEffect(() => setText(label), [label]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const wanted = text.trim().toLowerCase();
    const found = pages.find((p) => p.printed_page.toLowerCase() === wanted) ?? pages[Number(wanted) - 1];
    if (found) onGo(found.page_num);
    else setText(label);
  };
  return (
    <form onSubmit={submit} className="flex items-center gap-1 text-xs text-muted whitespace-nowrap">
      p. <input className="input w-14 text-center" value={text} onChange={(e) => setText(e.target.value)} onFocus={(e) => e.target.select()} aria-label={tr`Página`} />
      <span className="tabular-nums">{tr`(${page} de ${pages.length})`}</span>
    </form>
  );
}
