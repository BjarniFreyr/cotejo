import { FormEvent, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { AreaNav, Groups } from '../components/AreaNav';
import { AnswerView, AskStatus, AskWhere, useAsk } from '../components/Ask';
import { SideButtons } from '../components/Evidence';
import { href, useRoute } from '../route';
import { Bridge } from '../thesis/Bridge';
import { Excerpts } from '../thesis/Excerpts';
import { Gaps } from '../thesis/Gaps';
import { Review } from '../thesis/Review';
import { Support } from '../thesis/Support';
import { WholeDissertation } from '../thesis/Whole';
import { Evidence, HYPOTHESIS_STATUS, Hypothesis, Side, pageLabel, yearLabel } from '../types';
import { Empty, ErrorNote, Loading, useAction, useData } from '../ui';

const LIBRARY = { perguntas: 'Perguntas', ponte: 'Ponte entre coleções', lacunas: 'Lacunas', fichamento: 'Fichamento' };
const WRITING = { hipoteses: 'Hipóteses', afirmacao: 'Conferir afirmação', revisor: 'Revisor do capítulo', inteira: 'Dissertação inteira', apoio: 'Em que se apoia' };
const WIDE = ['ponte', 'lacunas', 'inteira', 'apoio'];
const GROUPS: Groups = [['Acervo', LIBRARY], ['Escrita', WRITING]];

export function Thesis() {
  const { id } = useRoute();
  const part = id in LIBRARY || id in WRITING ? id : 'perguntas';
  return (
    <div className={`p-4 mx-auto ${WIDE.includes(part) ? 'max-w-[1500px]' : 'max-w-5xl'}`}>
      <AreaNav area="dissertacao" label="Dissertação" groups={GROUPS} current={part} />
      {part === 'perguntas' ? <Questions /> : part === 'ponte' ? <Bridge /> : part === 'lacunas' ? <Gaps /> : part === 'fichamento' ? <Excerpts />
        : part === 'hipoteses' ? <Hypotheses /> : part === 'afirmacao' ? <Claim /> : part === 'inteira' ? <WholeDissertation /> : part === 'apoio' ? <Support /> : <Review />}
    </div>
  );
}

function Questions() {
  const { data: history, error, reload } = useData(api.askHistory, []);
  const run = useAsk();
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    await run.ask('question', String(new FormData(form).get('text')));
    form.reset();
    await reload();
  };
  // Oldest first in the database: pair each question with its answer, newest on top.
  const pairs = (history ?? []).flatMap((m, i, all) => (m.role === 'user' ? [{ question: m, answer: all[i + 1] }] : [])).reverse();

  return (
    <>
      <form onSubmit={submit} className="flex gap-2">
        <input className="field" name="text" required minLength={3} placeholder="O que o acervo diz sobre o trabalho nas fábricas?" aria-label="Pergunta" />
        <button className="btn btn-primary" disabled={!!run.status}>Perguntar</button>
      </form>
      <p className="text-muted text-xs mt-2">A busca compara palavras, então use também os termos do idioma da obra. A resposta traz só trechos do acervo, e cada um abre no Leitor.</p>
      <AskWhere />
      <AskStatus {...run} />
      <ErrorNote>{error}</ErrorNote>
      {pairs.map(({ question, answer }, i) => (
        <details key={question.id} open={i === 0} className="card p-4 mt-4">
          <summary className="font-semibold">{question.text}</summary>
          <div className="mt-3">{answer && <AnswerView answer={answer} />}</div>
        </details>
      ))}
      {pairs.length > 0 && <button className="btn btn-danger mt-4" onClick={() => confirm('Apagar todas as perguntas e respostas?') && api.clearAskHistory().then(reload)}>Apagar histórico</button>}
    </>
  );
}

function Claim() {
  const { focus } = useShared();
  const run = useAsk();
  return (
    <>
      <form onSubmit={(e) => { e.preventDefault(); run.ask('claim', String(new FormData(e.currentTarget).get('text'))); }}>
        <textarea className="field" name="text" rows={4} required minLength={3} maxLength={4000} aria-label="Afirmação" placeholder="Cole uma frase da dissertação para ver que trechos do acervo tratam dela." />
        <button className="btn btn-primary mt-2" disabled={!!run.status}>Procurar {focus ? 'na coleção' : 'no acervo'}</button>
      </form>
      <AskWhere />
      <AskStatus {...run} />
      {run.answer && <div className="mt-4"><AnswerView answer={run.answer} /></div>}
    </>
  );
}

function Hypotheses() {
  const { data, error, reload } = useData(api.hypotheses, []);
  const action = useAction();
  if (!data) return <Loading error={error} />;
  const create = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    action.run(async () => { await api.createHypothesis({ title: String(f.get('title')), claim: '' }); form.reset(); await reload(); });
  };
  return (
    <>
      <form onSubmit={create} className="flex gap-2">
        <input className="field" name="title" required placeholder="Nova hipótese, em uma frase" aria-label="Nova hipótese" />
        <button className="btn btn-primary" disabled={action.busy}>Criar</button>
      </form>
      <ErrorNote>{action.error}</ErrorNote>
      {!data.length && <Empty title="Nenhuma hipótese ainda">Escreva uma e reúna, do Leitor, dos Mapas ou dos Códigos, os trechos a favor e contra.</Empty>}
      {data.map((h) => <Card key={h.id} hypothesis={h} reload={reload} />)}
    </>
  );
}

function Card({ hypothesis: h, reload }: { hypothesis: Hypothesis; reload: () => Promise<void> }) {
  const { error, run } = useAction();
  const { focus } = useShared();
  const search = useAsk();
  const save = (patch: Partial<Hypothesis>) => run(async () => { await api.updateHypothesis(h.id, patch); await reload(); });
  const text = (key: 'claim' | 'falsification_criterion' | 'competing_explanations' | 'kill_reason', label: string) => (
    <label className="block">
      <span className="label">{label}</span>
      <textarea className="field" rows={2} defaultValue={h[key]} onBlur={(e) => e.target.value !== h[key] && save({ [key]: e.target.value })} />
    </label>
  );
  return (
    <details className="card p-4 mt-4">
      <summary className="font-semibold">
        {h.title} <span className="text-muted font-normal text-xs ml-2">{HYPOTHESIS_STATUS[h.status]} · {h.supports.length} a favor · {h.contradicts.length} contra</span>
      </summary>
      <div className="space-y-4 mt-4">
        <div className="flex gap-2">
          <input className="field" aria-label="Título" defaultValue={h.title} onBlur={(e) => e.target.value.trim() && e.target.value !== h.title && save({ title: e.target.value })} />
          <select className="input" aria-label="Situação" value={h.status} onChange={(e) => save({ status: e.target.value })}>
            {Object.entries(HYPOTHESIS_STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </div>
        {h.status === 'killed' && text('kill_reason', 'Por que foi descartada')}
        {text('claim', 'Desenvolvimento')}
        {text('falsification_criterion', 'Que fonte ou dado a derrubaria')}
        {text('competing_explanations', 'Explicações concorrentes')}
        <ErrorNote>{error}</ErrorNote>
        <div className="grid md:grid-cols-2 gap-4">
          {(['supports', 'contradicts'] as Side[]).map((side) => (
            <section key={side}>
              <h3 className="font-semibold mb-2">{side === 'supports' ? 'A favor' : 'Contra'}</h3>
              {!h[side].length && <p className="text-muted text-xs">Nenhum trecho.</p>}
              {h[side].filter((e) => !e.highlight).map((e) => <Item key={e.event_id} e={e} onRemove={() => run(async () => { await api.setEvidence(h.id, e.event_id!, null); await reload(); })} />)}
              {[...new Set(h[side].filter((e) => e.highlight).map((e) => e.origin ?? ''))].map((origin) => (
                <Together key={origin} origin={origin} items={h[side].filter((e) => e.highlight && (e.origin ?? '') === origin)} onRemove={(keys) => run(async () => { await api.removeHighlights(h.id, keys); await reload(); })} />
              ))}
            </section>
          ))}
        </div>
        <div className="flex gap-2">
          <button className="btn btn-primary" disabled={!!search.status} onClick={() => search.ask('hypothesis', `${h.title} ${h.claim}`.trim().slice(0, 4000))}>Procurar trechos {focus ? `em ${focus.name}` : 'no acervo'}</button>
          <button className="btn btn-danger ml-auto" onClick={() => confirm(`Excluir a hipótese “${h.title}”?`) && run(async () => { await api.deleteHypothesis(h.id); await reload(); })}>Excluir</button>
        </div>
        <AskStatus {...search} />
        {search.answer && <AnswerView answer={search.answer} actions={(event) => <SideButtons hypothesis={h} eventId={event} onChange={reload} />} />}
      </div>
    </details>
  );
}

function Item({ e, onRemove }: { e: Evidence; onRemove: () => void }) {
  // The copy stays when the highlight is no longer in Zotero, and then only the page can be opened.
  const place = e.highlight_id ? { h: e.highlight_id } : { p: e.page_num };
  return (
    <article className="border-t border-line py-2">
      {e.quote && <p className="quote">{e.quote}</p>}
      {e.comment && <p className="mt-1 whitespace-pre-wrap">{e.comment}</p>}
      <p className="text-xs mt-1 flex gap-2">
        <a className="link flex-1" href={href('leitor', e.work_id, place)}>{e.title} ({yearLabel(e.year)}){e.page_num || e.printed_page ? `, ${pageLabel(e)}` : ''}</a>
        <button className="btn" onClick={onRemove}>Tirar</button>
      </p>
    </article>
  );
}

/** The highlights that came at once, by a code. */
function Together({ origin, items, onRemove }: { origin: string; items: Evidence[]; onRemove: (keys: string[]) => void }) {
  const [shown, setShown] = useState(20);
  const keys = items.map((e) => e.highlight!);
  return (
    <details className="border-t border-line py-2" open={items.length <= 5}>
      <summary>{origin || 'Destaques'} <span className="text-xs text-muted">· {items.length} {items.length === 1 ? 'trecho' : 'trechos'}</span></summary>
      <button className="btn my-2" onClick={() => (items.length === 1 || confirm(`Tirar da hipótese os ${items.length} trechos de “${origin}”? Os destaques ficam.`)) && onRemove(keys)}>Tirar todos</button>
      {items.slice(0, shown).map((e) => <Item key={e.highlight} e={e} onRemove={() => onRemove([e.highlight!])} />)}
      {items.length > shown && <button className="btn w-full mt-2" onClick={() => setShown(shown + 100)}>Mostrar mais ({items.length - shown})</button>}
    </details>
  );
}
