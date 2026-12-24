import { useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { href } from '../route';
import type { Hypothesis, Side } from '../types';
import { Dialog, Empty, ErrorNote, Loading, useAction, useData } from '../ui';

/** Files a cited passage for or against one of the hypotheses. */
export function EvidenceButton({ eventId }: { eventId: number }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="btn" onClick={() => setOpen(true)}>{tr`Usar em hipótese`}</button>
      {open && <EvidenceDialog eventId={eventId} onClose={() => setOpen(false)} />}
    </>
  );
}

function EvidenceDialog({ eventId, onClose }: { eventId: number; onClose: () => void }) {
  const { data, error, reload } = useData(api.hypotheses, []);
  return (
    <Dialog title={tr`Usar em hipótese`} onClose={onClose}>
      {!data ? <Loading error={error} /> : !data.length ? (
        <Empty title={tr`Nenhuma hipótese ainda`}><a className="link" href={href('dissertacao', 'hipoteses')} onClick={onClose}>{tr`Escrever a primeira`}</a></Empty>
      ) : data.map((h) => (
        <div key={h.id} className="py-2 border-t border-line first:border-0">
          <div className="mb-1.5">{h.title}</div>
          <SideButtons hypothesis={h} eventId={eventId} onChange={reload} />
        </div>
      ))}
    </Dialog>
  );
}

export function SideButtons({ hypothesis, eventId, onChange }: { hypothesis: Hypothesis; eventId: number; onChange: () => unknown }) {
  const { busy, error, run } = useAction();
  const current = (['supports', 'contradicts'] as Side[]).find((s) => hypothesis[s].some((e) => e.event_id === eventId));
  const button = (side: Side, label: string) => (
    <button className={`btn ${current === side ? 'btn-primary' : ''}`} aria-pressed={current === side} disabled={busy}
      onClick={() => run(async () => { await api.setEvidence(hypothesis.id, eventId, current === side ? null : side); await onChange(); })}>
      {label}
    </button>
  );
  return <><span className="inline-flex gap-1">{button('supports', tr`A favor`)}{button('contradicts', tr`Contra`)}</span><ErrorNote>{error}</ErrorNote></>;
}

/** Files many highlights at once, such as those with a code, for or against a hypothesis. */
export function HighlightsButton({ ids, origin }: { ids: number[]; origin: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="btn" disabled={!ids.length} title={tr`Pôr todos estes trechos a favor ou contra uma hipótese`} onClick={() => setOpen(true)}>{tr`Usar em hipótese`}</button>
      {open && <HighlightsDialog ids={ids} origin={origin} onClose={() => setOpen(false)} />}
    </>
  );
}

const count = (n: number) => `${n} ${n === 1 ? tr`trecho` : tr`trechos`}`;

function HighlightsDialog({ ids, origin, onClose }: { ids: number[]; origin: string; onClose: () => void }) {
  const { data, error, reload } = useData(api.hypotheses, []);
  const action = useAction();
  const [done, setDone] = useState<{ id: number; side: Side; added: string[]; already: number } | null>(null);
  const add = (id: number, side: Side) => action.run(async () => { const { added, already } = await api.addHighlights(id, ids, side, origin); setDone({ id, side, added, already }); await reload(); });
  const undo = () => action.run(async () => { await api.removeHighlights(done!.id, done!.added); setDone(null); await reload(); });
  return (
    <Dialog title={tr`Usar ${count(ids.length)} em hipótese`} onClose={onClose}>
      <ErrorNote>{action.error}</ErrorNote>
      {!data ? <Loading error={error} /> : !data.length ? (
        <Empty title={tr`Nenhuma hipótese ainda`}><a className="link" href={href('dissertacao', 'hipoteses')} onClick={onClose}>{tr`Escrever a primeira`}</a></Empty>
      ) : data.map((h) => (
        <div key={h.id} className="py-2 border-t border-line first:border-0">
          <div className="mb-1.5">{h.title}</div>
          <span className="inline-flex gap-1">
            <button className="btn" disabled={action.busy} onClick={() => add(h.id, 'supports')}>{tr`A favor`}</button>
            <button className="btn" disabled={action.busy} onClick={() => add(h.id, 'contradicts')}>{tr`Contra`}</button>
          </span>
          {done?.id === h.id && (
            <p className="text-xs text-muted mt-1.5" role="status">
              {done.added.length > 0 ? `${count(done.added.length)} ${done.added.length === 1 ? tr`entrou` : tr`entraram`} ${done.side === 'supports' ? tr`a favor` : tr`contra`}.` : tr`Nada entrou.`}
              {done.already > 0 && tr` ${count(done.already)} já ${done.already === 1 ? tr`estava` : tr`estavam`} nesta hipótese e ${done.already === 1 ? tr`ficou` : tr`ficaram`} onde ${done.already === 1 ? tr`estava` : tr`estavam`}.`}
              {done.added.length > 0 && <> <button className="link" disabled={action.busy} onClick={undo}>{tr`Desfazer`}</button></>}
            </p>
          )}
        </div>
      ))}
    </Dialog>
  );
}
