import { ReactNode, useState } from 'react';
import { useShared } from '../App';
import { api } from '../api';
import { times } from '../maps/shared';
import { href } from '../route';
import { announce } from '../sync';
import { Asked, AskedDone, AskedItem, SOURCE_KINDS, pageLabel } from '../types';
import { ErrorNote, useAction, useData } from '../ui';

const REVIEW = { '': 'sem conferir', confirmed: 'confirmada aqui', corrected: 'corrigida aqui', created: 'criada aqui' };
const work = (c: { author: string; title: string; year: number; kind: string }) =>
  `${c.author || 'Autor não identificado'}, ${c.title || 'título não identificado'}${c.year ? `, ${c.year}` : ''}${c.kind !== 'work' ? ` (${SOURCE_KINDS[c.kind]?.label.toLowerCase()})` : ''}`;
const at = (when: string) => new Date(when).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });

const Link = ({ of, id, children }: { of: number | null; id: number | null; children: ReactNode }) => (of && id ? <a className="link" href={href('leitor', of, { c: id })}>{children}</a> : <>{children}</>);

const AROUND = 12; // words of the passage that stay in sight on each side of what did not change

/** A passage that was changed at its ends: what left it, what came into it, and enough of the rest to know which one it is. */
function Moved({ was, text }: { was: string; text: string }) {
  const [old, now] = [was.split(' '), text.split(' ')];
  // The longest stretch of words that is in both.
  let [from, to, long] = [0, 0, 0];
  let above = new Array<number>(now.length + 1).fill(0);
  old.forEach((word, i) => {
    const row = new Array<number>(now.length + 1).fill(0);
    now.forEach((other, j) => { if (word === other) { row[j + 1] = above[j] + 1; if (row[j + 1] > long) [long, from, to] = [row[j + 1], i + 1, j + 1]; } });
    above = row;
  });
  const both = old.slice(from - long, from);
  const said = (words: string[]) => words.join(' ');
  return (
    <p className="quote break-words">
      <s className="text-muted">{said(old.slice(0, from - long))}</s> <mark className="bg-[#2ea8e5]/30 text-inherit rounded-sm">{said(now.slice(0, to - long))}</mark>{' '}
      {both.length > 2 * AROUND + 6 ? `${said(both.slice(0, AROUND))} […] ${said(both.slice(-AROUND))}` : said(both)}{' '}
      <mark className="bg-[#2ea8e5]/30 text-inherit rounded-sm">{said(now.slice(to))}</mark> <s className="text-muted">{said(old.slice(from))}</s>
    </p>
  );
}

/** What was asked, in words. */
function What({ what, count, was, cited }: { what: AskedItem['what']; count: number; was: AskedItem['was']; cited: Parameters<typeof work>[0] | null }) {
  const many = count > 1 ? `, em ${times(count)}` : '';
  if (what === 'resize') return <><b>Trecho mudado:</b> {work(was)}</>;
  if (what === 'reject') return <><b>Não é citação{many}:</b> <s>{work(was)}</s></>;
  if (what === 'confirm' || !cited) return <><b>Confirmada:</b> {work(was)}</>;
  return <><b>Corrigida{many}:</b> <s className="text-muted">{work(was)}</s> → {work(cited)}</>;
}

/** Why the user has to choose. */
function why(i: AskedItem) {
  if (i.problem) return i.problem;
  if (i.state === 'nowhere') return 'Este livro não está no acervo. O pedido fica aqui até o livro voltar, ou até você voltar atrás no tablet.';
  if (i.count === 1) return i.missing ? 'Não encontrei mais esta citação: a obra pode ter sido lida de novo, ou você a tirou aqui.' : i.passage ? 'O trecho desta citação mudou aqui depois que o pacote foi feito.' : 'Esta citação mudou aqui depois que o pacote foi feito.';
  return `${[i.changed_count && `${times(i.changed_count)} ${i.changed_count === 1 ? 'mudou' : 'mudaram'} aqui`, i.missing && `${times(i.missing)} não ${i.missing === 1 ? 'está' : 'estão'} mais aqui`].filter(Boolean).join(', e ')}. ${i.fits ? `${times(i.fits)} ${i.fits === 1 ? 'continua como estava' : 'continuam como estavam'}.` : ''}`;
}

/** The corrections of citations made while reading in the tablet. Nothing changes until the user says so here. */
export function TabletRequests({ turn, onChange }: { /** Changes when the tablet may have been heard. */ turn: string; onChange: () => void }) {
  const { refresh } = useShared();
  const { data, error, set } = useData(api.tabletRequests, [turn]);
  const { busy, error: problem, run } = useAction();
  const [note, setNote] = useState('');
  if (!data) return <ErrorNote>{error}</ErrorNote>;

  const act = (what: () => Promise<Asked>) => run(async () => {
    setNote('');
    const now = await what();
    set(now);
    if (now.applied !== undefined) setNote(`${times(now.applied, 'pedido aplicado', 'pedidos aplicados')}. Para o tablet receber o resultado, clique em Sincronizar.`);
    announce({ what: 'citations' });
    onChange();
    await refresh();
  });
  const open = (file: File) => act(async () => {
    let said: { format?: number; at?: string; requests?: unknown };
    try { said = JSON.parse(await file.text()); } catch { throw new Error(`“${file.name}” não é um arquivo do tablet.`); }
    return api.bringTabletRequests({ format: said.format, at: said.at, requests: said.requests }); // the safety copy has the highlights too, which go by Zotero
  });
  const ready = data.items.filter((i) => i.state === 'ready' || i.state === 'undo');
  const stuck = data.items.filter((i) => i.state === 'choose' || i.state === 'nowhere');
  const line = (i: AskedItem) => (
    <>
      <p className="text-xs text-muted"><Link of={i.work_id} id={i.event_id}>{i.book}, {pageLabel(i.was)}</Link></p>
      <p className="break-words">{i.withdrawn && 'Você voltou atrás no tablet, e isto será desfeito aqui. '}<What {...i} /></p>
      {i.passage && (i.withdrawn ? <Moved was={i.passage.text} text={i.passage.was} /> : <Moved {...i.passage} />)}
    </>
  );

  return (
    <section className="card p-4 mb-3" aria-label="Correções feitas no tablet">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="title flex-1">Correções feitas no tablet {data.items.length > 0 && <span className="text-muted font-normal text-xs">{times(data.items.length, 'pedido', 'pedidos')}</span>}</h2>
        <label className={`btn cursor-pointer ${busy ? 'opacity-50 pointer-events-none' : ''}`} title="A cópia de segurança do leitor, para quem não usa o Koofr">Abrir arquivo do tablet…
          <input type="file" accept=".json" className="sr-only" disabled={busy} onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) open(file); }} />
        </label>
        {ready.length > 0 && <button className="btn btn-primary" disabled={busy} onClick={() => act(api.applyTabletRequests)}>{ready.length === 1 ? 'Aplicar' : `Aplicar os ${ready.length}`}</button>}
      </div>
      <p className="text-xs text-muted mt-1">{!data.items.length ? 'Nada para aplicar. O que você confirmar, recusar ou corrigir nas citações, no tablet, vem quando você clica em Sincronizar.' : `O tablet enviou em ${at(data.at)}. Nada muda até você aplicar ou sincronizar, e depois dá para desfazer.`}</p>
      <ErrorNote>{problem}</ErrorNote>
      {note && <p role="status" className="mt-2 text-xs">{note}</p>}

      {stuck.length > 0 && <h3 className="font-semibold mt-4">Para você decidir</h3>}
      {stuck.map((i) => (
        <div key={i.id} className="border-t border-line py-2 mt-2 space-y-1" data-asked={i.id}>
          {line(i)}
          {!i.passage && i.was.quote_passage && <p className="quote line-clamp-2">{i.was.quote_passage}</p>}
          <p className="text-xs">{why(i)}</p>
          {i.changed.map((c) => <p key={c.id} className="text-xs text-muted break-words">Aqui: <Link of={i.work_id} id={c.id}>{pageLabel(c)}</Link>, {work(c)}, {REVIEW[c.review]}{i.passage && <span className="quote block">{c.quote_passage}</span>}</p>)}
          {i.state !== 'nowhere' && (
            <div className="flex flex-wrap gap-2 pt-1">
              {(i.fits + i.changed_count > 0 || i.problem) && <button className="btn" disabled={busy} onClick={() => act(() => api.chooseTabletRequest(i.id, 'tablet'))}>{i.problem ? 'Tentar de novo' : 'Fazer como no tablet'}</button>}
              <button className="btn" disabled={busy} onClick={() => act(() => api.chooseTabletRequest(i.id, 'here'))}>{!i.problem && i.fits > 0 ? 'Só nas que não mudaram' : i.changed_count || i.problem ? 'Deixar como está aqui' : 'Descartar o pedido'}</button>
            </div>
          )}
        </div>
      ))}

      {ready.length > 0 && stuck.length > 0 && <h3 className="font-semibold mt-4">Prontos para aplicar</h3>}
      {ready.map((i) => <div key={i.id} className="border-t border-line py-2 mt-2">{line(i)}</div>)}

      {data.done.length > 0 && (
        <details className="mt-4" open={!!note}>
          <summary className="font-semibold">Já aplicados</summary>
          {data.done.map((d: AskedDone) => (
            <div key={d.id} className="flex items-start gap-3 border-t border-line py-2 mt-2">
              <div className="flex-1 min-w-0">
                <p className="text-xs text-muted"><Link of={d.work_id} id={d.event_id}>{d.book}, {pageLabel(d.was)}</Link></p>
                <p className="break-words"><What what={d.what} count={d.count} was={d.was} cited={d.now} /></p>
                {d.what === 'resize' && d.now && <Moved was={d.was.quote_passage} text={d.now.quote_passage} />}
              </div>
              <button className="btn" disabled={busy} onClick={() => act(async () => { await api.undoCorrection(d.edit_id); return api.tabletRequests(); })}>Desfazer</button>
            </div>
          ))}
        </details>
      )}
    </section>
  );
}
