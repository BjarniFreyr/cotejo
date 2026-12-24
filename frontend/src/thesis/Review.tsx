import { ReactNode, useState } from 'react';
import { api } from '../api';
import { LOCALE, tr } from '../lang';
import { cut, times } from '../maps/shared';
import { go, href, useRoute } from '../route';
import { CheckedQuote, Finding, FindingKind, Review as Reviewed, ReviewPlace } from '../types';
import { Empty, ErrorNote, Loading, useAction, useData } from '../ui';

const GROUPS: { id: string; title: string; about: string; kinds: FindingKind[] }[] = [
  { id: 'referencias', title: tr`Citação sem referência`, about: tr`O que o texto cita e a lista de referências não traz. Quando a obra está no seu acervo ou no Zotero, a referência já vem pronta.`, kinds: ['no_reference', 'other_year', 'unclear_note', 'maybe_reference'] },
  { id: 'sobras', title: tr`Referência sem citação`, about: tr`O que está na lista e não achei citado no texto nem nas notas.`, kinds: ['not_cited'] },
  { id: 'paginas', title: tr`Aspas sem página ou sem fonte`, about: tr`Toda citação direta pede a obra e a página.`, kinds: ['no_page', 'no_source'] },
  { id: 'forma', title: tr`Forma da citação`, about: tr`O que se afasta da NBR 10520:2023. Cada erro aparece uma vez, com todos os lugares.`, kinds: ['citation_format'] },
  { id: 'lista', title: tr`Forma da referência`, about: tr`O que se afasta da NBR 6023:2018 e se vê no próprio texto. Compare com a sugestão antes de trocar.`, kinds: ['reference_format'] },
  { id: 'apud', title: tr`Apud que você pode evitar`, about: tr`Obras citadas de segunda mão que já estão na sua biblioteca.`, kinds: ['apud'] },
];
const LABELS: Partial<Record<FindingKind, string>> = { other_year: tr`Ano diferente`, maybe_reference: tr`Talvez não seja citação`, unclear_note: tr`Forma abreviada` };
const STATUS: Record<CheckedQuote['status'], { label: string; color: string }> = {
  words: { label: tr`Palavras diferentes`, color: '#e76624' },
  page: { label: tr`Página diferente`, color: '#e76624' },
  missing: { label: tr`Não encontrada`, color: '#e76624' },
  slight: { label: tr`Quase igual`, color: '#519ced' },
  same: { label: tr`Igual`, color: '#00a888' },
  translated: { label: tr`Traduzida`, color: '#64748b' },
  absent: { label: tr`Sem como conferir`, color: '#64748b' },
};
const ORDER = Object.keys(STATUS) as CheckedQuote['status'][];

export function Review() {
  const { params } = useRoute();
  const id = Number(params.get('m'));
  const list = useData(api.reviews, [id]);
  const { busy, error, run } = useAction();
  const [fresh, setFresh] = useState<Reviewed | null>(null);
  const send = (file?: File) => file && run(async () => {
    const r = await api.reviewChapter(file);
    setFresh(r);
    await list.reload();
    go('dissertacao', 'revisor', { m: r.id });
  });
  return (
    <>
      <div className="card p-4 mb-4 flex flex-wrap items-center gap-3">
        <label className="btn btn-primary">
          {busy ? tr`Conferindo…` : tr`Escolher um capítulo em .docx`}
          <input className="sr-only" type="file" accept=".docx" disabled={busy} onChange={(e) => { send(e.target.files?.[0]); e.target.value = ''; }} />
        </label>
        {!!list.data?.length && (
          <select className="input max-w-md" aria-label={tr`Capítulos conferidos`} value={id || ''} onChange={(e) => go('dissertacao', 'revisor', { m: e.target.value })}>
            <option value="" disabled>{tr`Conferidos antes…`}</option>
            {list.data.map((m) => <option key={m.id} value={m.id}>{m.name} ({new Date(m.reviewed_at).toLocaleString(LOCALE, { dateStyle: 'short', timeStyle: 'short' })})</option>)}
          </select>
        )}
        <p className="text-xs text-muted flex-1 min-w-60">{tr`O arquivo é lido neste computador e não é guardado nem alterado: ficam só os avisos. Depois de corrigir no Word, salve e escolha o mesmo arquivo outra vez.`}</p>
      </div>
      <ErrorNote>{error}</ErrorNote>
      {id ? <Loaded key={`${id}|${fresh?.id === id ? fresh.reviewed_at : ''}`} id={id} onForget={async () => { await list.reload(); go('dissertacao', 'revisor'); }} />
        : <Empty title={tr`Confira um capítulo`}>{tr`O revisor aponta citação sem referência, referência sem citação, falta de página e forma fora da ABNT. Também compara as suas aspas com o texto das obras do acervo.`}</Empty>}
    </>
  );
}

function Loaded({ id, onForget }: { id: number; onForget: () => Promise<void> }) {
  const { data, error, set } = useData(() => api.review(id), [id]);
  const { params } = useRoute();
  const action = useAction();
  const [hidden, setHidden] = useState(false);
  if (!data) return <Loading error={error} />;
  const gone = new Set(data.dismissed);
  const dismiss = (key: string) => action.run(async () => set({ ...data, dismissed: await api.dismissFinding(id, key, !gone.has(key)) }));
  const sees = (x: { key: string }) => hidden || !gone.has(x.key);
  const of = (kinds: FindingKind[]) => kinds.flatMap((k) => data.findings.filter((f) => f.kind === k && sees(f)));
  const quotes = data.quotes.filter(sees).sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status));
  const wrong = quotes.filter((q) => ['words', 'page', 'missing'].includes(q.status)).length;
  const tabs: Record<string, [string, number]> = { ...Object.fromEntries(GROUPS.map((g) => [g.id, [g.title, of(g.kinds).length]])), aspas: [tr`Aspas comparadas com a obra`, wrong] };
  const tab = params.get('v') ?? Object.keys(tabs).find((t) => tabs[t][1]) ?? 'referencias';
  const group = GROUPS.find((g) => g.id === tab);
  const c = data.counts;

  return (
    <>
      <div className="flex flex-wrap items-baseline gap-x-3 mb-1">
        <h2 className="title flex-1">{data.name}</h2>
        {gone.size > 0 && <label className="flex gap-1.5 text-xs"><input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />{tr`Mostrar ${times(gone.size, tr`ignorado`, tr`ignorados`)}`}</label>}
        <button className="btn btn-danger" onClick={() => confirm(tr`Esquecer a conferência de “${data.name}”? O seu arquivo não é tocado.`) && action.run(async () => { await api.forgetReview(id); await onForget(); })}>{tr`Esquecer`}</button>
      </div>
      <p className="text-xs text-muted mb-3">
        {tr`${c.words.toLocaleString(LOCALE)} palavras, ${times(c.citations)} de ${times(c.works, tr`obra`, tr`obras`)}, ${times(c.quotations, tr`trecho`, tr`trechos`)} entre aspas ou recuados, ${times(c.notes, tr`nota`, tr`notas`)}, ${times(c.references, tr`referência`, tr`referências`)} na lista.${!c.references && tr` Não encontrei a lista de referências: ela precisa de um título, como “Referências”.`}${!data.zotero && tr` Não consegui ler o Zotero, então as sugestões vêm só do acervo.`}`}
      </p>
      <ErrorNote>{action.error}</ErrorNote>
      <div role="tablist" className="flex flex-wrap gap-1 mb-3">
        {Object.entries(tabs).map(([k, [label, n]]) => (
          <button key={k} role="tab" aria-selected={k === tab} className="tab" onClick={() => go('dissertacao', 'revisor', { m: id, v: k })}>{label} <span className={`text-xs ${n ? 'text-accent' : ''}`}>{n}</span></button>
        ))}
      </div>
      {group ? (
        <>
          <p className="text-xs text-muted mb-3">{group.about}</p>
          <Many key={tab} empty={tr`Nenhum aviso.`}>{of(group.kinds).map((f) => <FindingCard key={f.key} f={f} off={gone.has(f.key)} onDismiss={() => dismiss(f.key)} />)}</Many>
        </>
      ) : (
        <>
          <p className="text-xs text-muted mb-3">{tr`Cada citação direta, comparada com o arquivo da obra. Acentos, maiúsculas e pontuação não contam. O número ao lado da aba é o das que pedem atenção.`}</p>
          <Many key={tab} empty={tr`Nenhuma citação direta com fonte.`}>{quotes.map((q, i) => <QuoteCard key={i} q={q} off={gone.has(q.key)} onDismiss={() => dismiss(q.key)} />)}</Many>
        </>
      )}
    </>
  );
}

function Many({ children, empty }: { children: ReactNode[]; empty: string }) {
  const [shown, setShown] = useState(40);
  if (!children.length) return <p className="text-muted">{empty}</p>;
  return <>{children.slice(0, shown)}{children.length > shown && <button className="btn w-full" onClick={() => setShown(shown + 100)}>{tr`Mostrar mais (`}{children.length - shown})</button>}</>;
}

const Dismiss = ({ off, onDismiss }: { off: boolean; onDismiss: () => void }) => <button className="btn" onClick={onDismiss}>{off ? tr`Voltar a avisar` : tr`Ignorar`}</button>;

const escape = (s: string) => s.replaceAll('&', '&amp;').replaceAll('<', '&lt;');

/** Copies a reference with its bold and italics, which Word keeps. */
function Copy({ runs }: { runs: Finding['suggestion'] }) {
  const [label, setLabel] = useState(tr`Copiar`);
  const copy = async () => {
    const blob = (type: string, text: string) => new Blob([text], { type });
    const html = runs.map(([t, s]) => (s ? `<${s}>${escape(t)}</${s}>` : escape(t))).join('');
    try {
      await navigator.clipboard.write([new ClipboardItem({ 'text/plain': blob('text/plain', runs.map(([t]) => t).join('')), 'text/html': blob('text/html', html) })]);
      setLabel(tr`Copiado`);
    } catch {
      setLabel(tr`Não copiou`);
    }
    setTimeout(() => setLabel(tr`Copiar`), 1500);
  };
  return <button className="btn" onClick={copy}>{label}</button>;
}

function Where({ place }: { place: ReviewPlace }) {
  return (
    <div className="border-t border-line py-2 mt-2">
      <p className="quote">{place.before}<mark className="bg-[#5a3a16] text-inherit rounded-sm">{place.hit}</mark>{place.after}</p>
      {place.better && <p className="mt-1 text-xs">{tr`Sugestão:`} <span className="text-[15px] text-accent">{place.better}</span></p>}
      {(place.note > 0 || place.section) && <p className="text-xs text-muted mt-1">{[place.note > 0 && tr`Nota ${place.note}`, place.section].filter(Boolean).join(' · ')}</p>}
    </div>
  );
}

function FindingCard({ f, off, onDismiss }: { f: Finding; off: boolean; onDismiss: () => void }) {
  const [shown, setShown] = useState(f.kind === 'citation_format' ? 5 : 3);
  return (
    <article className={`card p-3 mb-2 ${off ? 'opacity-50' : ''}`}>
      <div className="flex gap-3 items-start">
        <div className="flex-1 min-w-0">
          <h3 className="font-semibold">{f.title}{f.places.length > 1 && <span className="text-muted font-normal text-xs ml-2">{times(f.places.length, tr`lugar`, tr`lugares`)}</span>}</h3>
          {(LABELS[f.kind] || f.detail) && <p className="text-xs text-muted mt-0.5">{[LABELS[f.kind], f.detail].filter(Boolean).join('. ').replace('..', '.')}</p>}
        </div>
        <Dismiss off={off} onDismiss={onDismiss} />
      </div>
      {f.suggestion.length > 0 && (
        <div className="mt-2 flex gap-3 items-start">
          <p className="flex-1 text-xs"><span className="text-muted">{f.kind === 'apud' ? tr`O original: ` : tr`Pelos dados do Zotero: `}</span>{f.suggestion.map(([t, s], i) => (s === 'b' ? <strong key={i}>{t}</strong> : s === 'i' ? <em key={i}>{t}</em> : t))}</p>
          <Copy runs={f.suggestion} />
        </div>
      )}
      {(f.work_id || f.zotero_key) && (
        <p className="text-xs mt-1 flex gap-3">
          {f.work_id && <a className="link" href={href('leitor', f.work_id, { p: f.page_num || null })}>{f.page_num ? tr`Ver o trecho no Leitor` : tr`Abrir a obra no Leitor`}</a>}
          {f.zotero_key && <a className="link" href={`zotero://select/library/items/${f.zotero_key}`}>{tr`Mostrar no Zotero`}</a>}
        </p>
      )}
      {f.places.slice(0, shown).map((p, i) => <Where key={i} place={p} />)}
      {f.places.length > shown && <button className="btn w-full mt-1" onClick={() => setShown(shown + 50)}>{tr`Mostrar mais (${f.places.length - shown})`}</button>}
    </article>
  );
}

function QuoteCard({ q, off, onDismiss }: { q: CheckedQuote; off: boolean; onDismiss: () => void }) {
  const s = STATUS[q.status];
  const page = q.page.includes('§') ? q.page : `p. ${q.page}`;
  return (
    <article className={`card p-3 mb-2 ${off ? 'opacity-50' : ''}`}>
      <div className="flex gap-3 items-start">
        <p className="flex-1 text-xs">
          <span className="inline-flex items-center gap-1.5 font-semibold"><span className="w-2 h-2 rounded-full" style={{ background: s.color }} />{s.label}</span>
          <span className="text-muted"> · {q.citation}{q.note > 0 && tr` · nota ${q.note}`}{q.title && ` · ${cut(q.title, 80)}`}</span>
        </p>
        <Dismiss off={off} onDismiss={onDismiss} />
      </div>
      <p className="quote mt-2">{cut(q.text, 700)}</p>
      {q.wrong_page && <p className="text-xs mt-2">{tr`Você indicou`} <strong>{q.cited_page}</strong>{tr`, e no arquivo o trecho está na`} <strong>{page}</strong>.</p>}
      {!q.wrong_page && !q.cited_page && q.page && <p className="text-xs mt-2">{tr`O trecho está na`} <strong>{page}</strong>.</p>}
      {q.differences.length > 0 && (
        <table className="text-xs mt-2">
          <thead className="text-muted text-left"><tr><th className="pr-6 font-normal">{tr`No seu texto`}</th><th className="pr-6 font-normal">{tr`Na obra`}</th><th /></tr></thead>
          <tbody>
            {q.differences.slice(0, 12).map((d, i) => (
              <tr key={i}><td className="pr-6 py-0.5">{d.yours || <em className="text-muted">{tr`falta`}</em>}</td><td className="pr-6">{d.original || <em className="text-muted">{tr`não tem`}</em>}</td><td className="text-muted">{d.slight && tr`pode ser erro da digitalização`}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {q.differences.length > 0 && q.original && <details className="mt-2 text-xs"><summary className="text-muted">{tr`Como está na obra`}</summary><p className="quote mt-1">{q.original}</p></details>}
      {q.remark && <p className="text-xs text-muted mt-2">{q.remark}</p>}
      {q.work_id && q.page_num > 0 && <p className="text-xs mt-2"><a className="link" href={href('leitor', q.work_id, { p: q.page_num })}>{tr`Ver no Leitor`}</a></p>}
    </article>
  );
}
