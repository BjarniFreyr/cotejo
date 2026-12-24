import { useEffect, useState } from 'react';
import { useShared } from '../App';
import { api } from '../api';
import { tr } from '../lang';
import { times } from '../maps/shared';
import { Work } from '../types';
import { Dialog, ErrorNote, useAction } from '../ui';
import { Going, Outcome, Tablet } from './Tablet';

const LISTED = 12;
const count = (n: number) => times(n, tr`obra`, tr`obras`);

/** What is done to the works marked in the library, all at once. */
export function Chosen({ works, tablet, onClear, onChange, onDeleted }: {
  works: Work[];
  tablet: Tablet;
  onClear: () => void;
  onChange: () => Promise<void>;
  onDeleted: (ids: number[]) => Promise<void>;
}) {
  const { bundles, watchReading } = useShared();
  const { busy, error, run } = useAction();
  const [said, setSaid] = useState('');
  const [confirming, setConfirming] = useState<'delete' | 'reread' | null>(null);
  /** Whether what the tablet is doing, or did last, was asked here. */
  const [sending, setSending] = useState(false);
  const ids = works.map((w) => w.id);
  const { data: inTablet, running } = tablet;
  useEffect(() => { setSaid(''); setSending((on) => on && running); }, [ids.join()]);

  const going = sending && running && inTablet && <div className="mt-2"><Going data={inTablet} /></div>;
  if (!works.length) return going ? <div className="card p-3 mt-3 sticky -bottom-4 z-10">{going}</div> : null;

  const act = (work: () => Promise<string>) => run(async () => { setSaid(''); setSending(false); setSaid(await work()); });
  const starred = works.every((w) => w.starred);
  const files = works.filter((w) => w.has_file);
  const onlyText = files.filter((w) => w.reading_only).length;
  const sendable = inTablet?.works.filter((w) => ids.includes(w.id)).map((w) => w.id) ?? [];
  const cites = works.reduce((n, w) => n + w.cites, 0);

  return (
    <div className="card p-3 mt-3 sticky -bottom-4 z-10" role="region" aria-label={tr`Obras marcadas`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex-1 text-xs whitespace-nowrap"><span role="status">{times(works.length, tr`obra marcada`, tr`obras marcadas`)}</span> · <button className="link" onClick={onClear}>{tr`Desmarcar`}</button></span>
        <select className="input max-w-48" aria-label={tr`Pôr em um conjunto`} value="" disabled={busy || !bundles.length} title={bundles.length ? undefined : tr`Crie antes um conjunto, na coluna da esquerda`}
          onChange={(e) => {
            const b = bundles.find((x) => x.id === Number(e.target.value))!;
            const already = b.items.filter((x) => ids.includes(x.id)).length;
            act(async () => {
              await api.putManyInBundle(b.id, ids);
              await onChange();
              return already === ids.length ? tr`Já estavam em “${b.name}”.` : tr`${count(ids.length - already)} em “${b.name}”${already ? tr`; ${already} já ${already === 1 ? tr`estava` : tr`estavam`} lá` : ''}.`;
            });
          }}>
          <option value="">{tr`Pôr em um conjunto…`}</option>
          {bundles.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
        <button className="btn" disabled={busy} onClick={() => act(async () => { await api.starWorks(ids, !starred); await onChange(); return ''; })}>{starred ? tr`Tirar das favoritas` : tr`☆ Favoritar`}</button>
        {inTablet?.tool && (
          <button className="btn" disabled={busy || tablet.busy || !sendable.length} title={tr`Só vão PDFs e EPUBs já lidos; das que já foram, só o que mudou`}
            onClick={() => { setSaid(''); setSending(true); tablet.start('send', sendable); }}>{tr`Enviar ao tablet${sendable.length < works.length && ` (${sendable.length})`}`}</button>
        )}
        <button className="btn" disabled={busy || !files.length} onClick={() => setConfirming('reread')}>{tr`Reler as citações${files.length < works.length && ` (${files.length})`}`}</button>
        <button className="btn btn-danger" disabled={busy} onClick={() => setConfirming('delete')}>{tr`Excluir`}</button>
      </div>
      {said && <p role="status" className="text-xs mt-2">{said}</p>}
      {!confirming && <ErrorNote>{error}</ErrorNote>}
      {going}
      {sending && !tablet.busy && inTablet && <><Outcome data={inTablet} plain /><ErrorNote>{tablet.problem}</ErrorNote></>}

      {confirming === 'reread' && (
        <Dialog title={tr`Reler as citações de ${count(files.length)}?`} onClose={() => setConfirming(null)}>
          <p>{tr`As citações atuais são substituídas pelas de uma nova leitura dos arquivos. As que você confirmou ou corrigiu no Leitor ficam como estão, e os trechos usados em hipóteses também.`}</p>
          <p className="mt-2">{tr`As obras entram na fila e são lidas uma a uma, enquanto você usa o programa. Um livro inteiro pode levar alguns minutos.`}</p>
          {onlyText > 0 && <p className="mt-2">{tr`${onlyText === 1 ? tr`1 delas está` : tr`${onlyText} delas estão`} no acervo só para leitura, e ${onlyText === 1 ? tr`passa` : tr`passam`} a ter as citações lidas e a contar nos mapas.`}</p>}
          <ErrorNote>{error}</ErrorNote>
          <button className="btn btn-primary mt-4" disabled={busy} onClick={() => act(async () => {
            const { queued, reading } = await api.rereadWorks(files.map((w) => w.id));
            watchReading(reading);
            await onChange();
            setConfirming(null);
            const out = files.length - queued;
            return [queued ? tr`${count(queued)} na fila de leitura${reading.paused ? tr`, que está em pausa` : ''}.` : '', out ? tr`${count(out)} fora dela: o arquivo não foi encontrado, ou está sendo lido agora.` : ''].filter(Boolean).join(' ');
          })}>{tr`Reler`}</button>
        </Dialog>
      )}
      {confirming === 'delete' && (
        <Dialog title={tr`Excluir ${count(works.length)} do acervo?`} onClose={() => setConfirming(null)}>
          <ul className="list-disc pl-5">
            {works.slice(0, LISTED).map((w) => <li key={w.id}>{w.title}</li>)}
          </ul>
          {works.length > LISTED && <p className="mt-1">{tr`e mais ${works.length - LISTED}.`}</p>}
          <p className="mt-3">{tr`${cites > 0 && tr`Saem também ${times(cites, tr`citação`, tr`citações`)}. `}Dos arquivos que você importou à mão, sai a cópia em data\\pdfs. Não dá para desfazer.`}</p>
          {works.some((w) => w.zotero_key) && <p className="mt-2">{tr`No Zotero nada muda: os itens e os arquivos continuam lá. A sincronização não traz estas obras de volta, a não ser que você as importe de novo.`}</p>}
          <ErrorNote>{error}</ErrorNote>
          <button className="btn btn-danger mt-4" disabled={busy} onClick={() => act(async () => { await api.deleteWorks(ids); setConfirming(null); await onDeleted(ids); return ''; })}>{busy ? tr`Excluindo…` : tr`Excluir`}</button>
        </Dialog>
      )}
    </div>
  );
}
