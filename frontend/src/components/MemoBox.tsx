import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { tr } from '../lang';
import type { Memo } from '../types';
import { ErrorNote, Markdown, useAction } from '../ui';

interface Props {
  memo: Memo | null;
  request: { kind: string; source_thinker_id: number; target_thinker_id?: number | null };
  onSaved: () => unknown;
}

/** The AI summary of a map. Hidden when there is none and AI is off. */
export function MemoBox({ memo, request, onSaved }: Props) {
  const { ai } = useShared();
  const [draft, setDraft] = useState('');
  const { busy, error, run } = useAction();
  const abort = useRef<AbortController>(null);
  useEffect(() => () => abort.current?.abort(), []);
  if (!memo && !ai) return null;

  const write = () => run(async () => {
    setDraft('');
    abort.current = new AbortController();
    let failure = '';
    await api.streamMemo(request, (ev) => {
      if (ev.type === 'text_delta') setDraft((d) => d + ev.delta);
      if (ev.type === 'error' || ev.status === 'error') failure ||= ev.detail!;
    }, abort.current.signal);
    if (failure) throw new Error(failure);
    await onSaved();
    setDraft('');
  });

  return (
    <section className="card p-4 my-4">
      <div className="flex items-center gap-3">
        <h3 className="font-semibold flex-1">{tr`Resumo por IA`}</h3>
        {ai && <button className="btn" disabled={busy} onClick={write}>{busy ? tr`Escrevendo…` : memo ? tr`Refazer` : tr`Escrever`}</button>}
      </div>
      <ErrorNote>{error}</ErrorNote>
      {(draft || memo) && <div className="mt-3"><Markdown>{draft || memo!.content_markdown}</Markdown></div>}
      {!draft && memo && <p className="text-muted text-xs mt-2">{tr`${memo.model_used}, ${memo.updated_at}. Confira nos trechos antes de usar.`}</p>}
    </section>
  );
}
