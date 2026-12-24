import { useCallback, useEffect, useState } from 'react';
import { useShared } from '../App';
import { api } from '../api';
import { times } from '../maps/shared';
import { href } from '../route';
import { announce } from '../sync';
import type { Tablet as Found, TabletAction, TabletState, TabletWork } from '../types';
import { yearLabel } from '../types';
import { ErrorNote, Loading, useAction, useData } from '../ui';
import { TabletRequests } from './TabletRequests';

const STATES: Record<Exclude<TabletState, ''>, { label: string; title: string; style: string }> = {
  here: { label: 'No tablet', title: 'O tablet avisou que tem este livro', style: 'border-[#2f6f4f] text-[#8fdcb4]' },
  behind: { label: 'No tablet, falta atualizar', title: 'O Koofr tem dados mais novos, que o tablet ainda não baixou', style: 'border-[#7a6426] text-[#ecd283]' },
  waiting: { label: 'Falta baixar no tablet', title: 'Está no Koofr, e o tablet ainda não avisou que o baixou', style: 'border-line text-muted' },
};
const at = (when: string) => when.replace(/^(\d+)-(\d+)-(\d+) /, '$3/$2/$1, ');
const mb = (bytes: number) => `${(bytes / 2 ** 20).toLocaleString('pt-BR', { maximumFractionDigits: bytes < 10 * 2 ** 20 ? 1 : 0 })} MB`;

export const TabletTag = ({ state }: { state?: TabletState }) => (state ? <span title={STATES[state].title} className={`inline-block border rounded-full px-2 text-[11px] leading-4 whitespace-nowrap ${STATES[state].style}`}>{STATES[state].label}</span> : null);

const OFTEN = 120000;
let looked = 0; // when Koofr was last asked, in any of the screens

export type Tablet = ReturnType<typeof useTablet>;
/** What is in the tablet. It shows what was known, and asks Koofr when the screen opens, if it has not just done it: `quiet` leaves out why that did not work. */
export function useTablet(quiet = false) {
  const { data, error, reload, set } = useData(api.tablet, []);
  const asking = useAction();
  const doing = useAction();
  const { refresh } = useShared();
  /** What the last synchronising did, in words. */
  const [came, setCame] = useState('');
  const running = !!data?.progress.running;
  const tool = !!data?.tool;
  const { run } = asking;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const look = useCallback(() => run(async () => { looked = Date.now(); set(await api.lookTablet()); }), [set]);
  /**
   * Both ways: does what the tablet asked, except what the user has to choose, and then sends the works of Koofr that changed here.
   * Only on a click: `look` alone changes nothing.
   */
  const sync = () => run(async () => {
    setCame('');
    looked = Date.now();
    let now = await api.lookTablet();
    let applied = 0;
    if (now.asked) {
      applied = (await api.applyTabletRequests()).applied ?? 0;
      now = await api.tablet();
      if (applied) announce({ what: 'citations' });
    }
    set(now);
    setCame([applied ? `${times(applied, 'correção do tablet aplicada', 'correções do tablet aplicadas')} aqui.` : !now.asked && 'O tablet não tinha correções novas.', now.asked && `${times(now.asked, 'espera', 'esperam')} você decidir.`].filter(Boolean).join(' '));
    if (applied) await refresh();
    if (now.works.some((w) => w.sent_at)) set({ ...now, progress: await api.startTablet('update', []) });
  });
  useEffect(() => { if (tool && !running && Date.now() - looked > OFTEN) look(); }, [tool, running, look]);
  useEffect(() => {
    if (!data || !running) return;
    const timer = setTimeout(() => api.tabletProgress().then((progress) => (progress.running ? set({ ...data, progress }) : reload()), () => set({ ...data })), 500);
    return () => clearTimeout(timer);
  }, [data, running, reload, set]);
  const start = (action: TabletAction, works: number[] = []) => doing.run(async () => { const progress = await api.startTablet(action, works); if (data) set({ ...data, progress }); });
  return { data, error, running, reload, sync, came, looking: asking.busy, failed: asking.error, start, busy: doing.busy || running, problem: doing.error || (!running && data?.progress.error) || (quiet ? '' : asking.error) };
}

/** The button that brings what was corrected in the tablet, for the screens that are not of the tablet. */
export function TabletSync({ tablet }: { tablet: Tablet }) {
  /** Whether it was asked here: the search made when a screen opens fails in silence. */
  const [asked, setAsked] = useState(false);
  const { data, sync, came, looking, running, busy, failed } = tablet;
  if (!data?.tool) return null;
  return (
    <div>
      <button className="btn" disabled={looking || busy} onClick={() => { setAsked(true); sync(); }}>{looking || (asked && running) ? 'Sincronizando…' : 'Sincronizar com o tablet'}</button>
      {came && <p role="status" className="text-xs mt-1">{came} <a className="link" href={href('biblioteca', 'tablet')}>Ver</a></p>}
      {asked && running && <Going data={data} />}
      {came && <Outcome data={data} plain />}
      {asked && !looking && !running && <ErrorNote>{failed || data.progress.error}</ErrorNote>}
    </div>
  );
}

export function Going({ data }: { data: Found }) {
  const { title, done, total, part, action } = data.progress;
  if (action === 'remove') return <p className="text-xs" role="status">Tirando do Koofr…</p>;
  return (
    <div role="status" className="text-xs">
      <p>{title ? `Enviando ${total > 1 ? `${done + 1} de ${total}: ` : ''}${title}` : 'Preparando…'}</p>
      <progress className="w-full my-1" value={total ? done + part : undefined} max={total || undefined} aria-label="O que já foi" />
      <p className="text-muted">Você pode usar o resto do programa, mas não o feche.</p>
    </div>
  );
}

/** What came of the last time. `only` is one work, or all. */
export function Outcome({ data, only, plain }: { data: Found; only?: number; /** Without the frame, in a narrow place. */ plain?: boolean }) {
  const { action, sent, failed } = data.progress;
  if (data.progress.running || !action || data.progress.error) return null;
  const mine = failed.filter((f) => !only || f.work === only);
  const went = sent.filter((w) => !only || w === only).length;
  return (
    <>
      {mine.map((f) => <ErrorNote key={f.work}>{only ? f.what : `“${f.title}” não foi: ${f.what}`}</ErrorNote>)}
      {!only && !mine.length && action !== 'remove' && <p role="status" className={plain ? 'text-xs mt-1' : 'card p-3 mb-3'}>{went ? `${times(went, 'obra enviada', 'obras enviadas')} ao Koofr. Na biblioteca do tablet, toque em Procurar de novo e em Atualizar.` : 'Aqui, nada mudou desde o último envio.'}</p>}
    </>
  );
}

const takeAway = (w: { id: number; title: string }, start: Tablet['start']) => confirm(`Tirar “${w.title}” do Koofr? Se o livro já estiver no tablet, ele continua lá.`) && start('remove', [w.id]);

/** One work, in its panel in the library. */
export function TabletOf({ id, tablet }: { id: number; tablet: Tablet }) {
  const { data, start, busy, problem } = tablet;
  /** What the user asked of this very work, as the last answer may be of another. */
  const [asked, setAsked] = useState(false);
  const w = data?.works.find((x) => x.id === id);
  if (!data?.tool || !w) return null;
  const go = (action: TabletAction) => { setAsked(true); start(action, [id]); };
  const mine = data.progress.running && (data.progress.work === id || asked);
  return (
    <section aria-label="Tablet">
      <h3 className="font-semibold mb-1">Tablet</h3>
      <p className="text-xs text-muted mb-2"><TabletTag state={w.state} /> {w.sent_at ? `Enviada em ${at(w.sent_at)}.` : w.state ? 'Não está no Koofr: foi pelo cabo, ou você a tirou de lá.' : 'Não está no tablet.'}</p>
      {mine ? <Going data={data} /> : (
        <div className="flex flex-wrap gap-2">
          <button className="btn" disabled={busy} onClick={() => go('send')}>{w.sent_at ? 'Enviar o que mudou' : 'Enviar ao tablet'}</button>
          {w.sent_at && <button className="btn" disabled={busy} onClick={() => { setAsked(true); takeAway(w, start); }}>Tirar do Koofr</button>}
        </div>
      )}
      {asked && !busy && !problem && data.progress.action === 'send' && !data.progress.failed.length && !data.progress.sent.length && <p role="status" className="text-xs text-muted mt-1">Nada mudou desde o último envio.</p>}
      {asked && <Outcome data={data} only={id} />}
      {asked && <ErrorNote>{problem}</ErrorNote>}
    </section>
  );
}

/** Many works at once, and all that is in the tablet. */
export function TabletBooks() {
  const tablet = useTablet();
  const { data, error, reload, sync, came, looking, start, busy, running, problem } = tablet;
  const [ticks, setTicks] = useState<Set<number>>(new Set());
  if (!data) return <Loading error={error} />;
  const chosen = data.works.filter((w) => ticks.has(w.id));
  const out = data.works.filter((w) => !w.state);
  const list = (states: TabletState[]) => data.works.filter((w) => states.includes(w.state));
  const toggle = (id: number) => setTicks((before) => { const next = new Set(before); if (!next.delete(id)) next.add(id); return next; });
  const row = (w: TabletWork) => <span className="block text-xs text-muted">{[w.author || 'Autor não informado', yearLabel(w.year), mb(w.size), w.sent_at ? `enviada em ${at(w.sent_at)}` : w.state && 'fora do Koofr: não recebe o que muda aqui até você a enviar, no painel da obra'].filter(Boolean).join(' · ')}</span>;

  return (
    <div className="p-4 mx-auto max-w-5xl">
      <a className="link text-xs" href={href('biblioteca')}>← Biblioteca</a>
      <div className="flex flex-wrap items-center gap-3 mt-1 mb-3">
        <h1 className="title flex-1">Livros no tablet</h1>
        <button className="btn" disabled={looking || busy || !data.tool} title="Traz e aplica o que você corrigiu no tablet, e envia o que mudou aqui" onClick={sync}>{looking ? 'Sincronizando…' : 'Sincronizar'}</button>
      </div>
      {came && <p role="status" className="card p-3 mb-3">{came}</p>}
      <p className="text-xs text-muted mb-4">
        Os livros vão pelo seu Koofr, com as citações, as notas e os destaques, e você os baixa na biblioteca do tablet. {data.told_at ? `O tablet avisou o que tem em ${at(data.told_at)}.` : 'O tablet ainda não avisou o que tem: abra a biblioteca dele, com internet.'} {data.used > 0 && `Ocupam ${mb(data.used)} no Koofr.`}
      </p>
      {!data.tool && <ErrorNote>Não encontrei a pasta cotejo-android, ao lado da pasta do Cotejo. É o programa que prepara os livros.</ErrorNote>}
      <ErrorNote>{problem}</ErrorNote>
      <Outcome data={data} />
      <TabletRequests turn={data.looked_at + data.asked + came} onChange={reload} />

      {([['No tablet', ['here', 'behind']], ['Esperando no Koofr', ['waiting']]] as [string, TabletState[]][]).map(([title, states]) => list(states).length > 0 && (
        <section key={title} className="card p-4 mb-3">
          <h2 className="title">{title} <span className="text-muted font-normal text-xs">{times(list(states).length, 'obra', 'obras')}</span></h2>
          {list(states).map((w) => (
            <div key={w.id} className="flex items-start gap-3 border-t border-line py-2 mt-2">
              <span className="min-w-0 flex-1"><a className="font-medium hover:underline" href={href('biblioteca', w.id)}>{w.title}</a> {w.state === 'behind' && <TabletTag state={w.state} />}{row(w)}</span>
              {w.sent_at && <button className="btn" disabled={busy} onClick={() => takeAway(w, start)}>Tirar do Koofr</button>}
            </div>
          ))}
        </section>
      ))}

      {out.length > 0 && (
        <section className="card p-4 mb-3">
          <h2 className="title">Fora do tablet <span className="text-muted font-normal text-xs">{times(out.length, 'obra', 'obras')}</span></h2>
          <p className="text-xs text-muted mt-1">Só PDFs e EPUBs com as citações já lidas.</p>
          {out.map((w) => (
            <label key={w.id} className="flex items-start gap-3 border-t border-line py-2 mt-2">
              <input type="checkbox" className="mt-1" disabled={busy} checked={ticks.has(w.id)} onChange={() => toggle(w.id)} />
              <span className="min-w-0 flex-1"><span className="font-medium">{w.title}</span>{row(w)}</span>
            </label>
          ))}
        </section>
      )}
      <div className="card p-3 mb-4 flex flex-wrap items-center gap-3 sticky bottom-3 z-10">
        {running ? <div className="flex-1"><Going data={data} /></div> : (
          <>
            <span className="flex-1 text-xs">{chosen.length ? `${times(chosen.length, 'obra', 'obras')}, ${mb(chosen.reduce((n, w) => n + w.size, 0))}` : 'Nenhuma obra marcada'}</span>
            {data.works.some((w) => w.sent_at) && <button className="btn" disabled={busy || !data.tool} title="Das obras que estão no Koofr, só as que mudaram no Cotejo" onClick={() => start('update')}>Enviar o que mudou nas que já foram</button>}
            <button className="btn btn-primary" disabled={busy || !chosen.length || !data.tool} onClick={() => { start('send', chosen.map((w) => w.id)); setTicks(new Set()); }}>Enviar ao tablet</button>
          </>
        )}
      </div>
    </div>
  );
}
