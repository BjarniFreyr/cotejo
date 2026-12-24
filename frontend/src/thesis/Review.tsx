import { ReactNode, useState } from 'react';
import { api } from '../api';
import { cut, times } from '../maps/shared';
import { go, href, useRoute } from '../route';
import { CheckedQuote, Finding, FindingKind, Review as Reviewed, ReviewPlace } from '../types';
import { Empty, ErrorNote, Loading, useAction, useData } from '../ui';

const GROUPS: { id: string; title: string; about: string; kinds: FindingKind[] }[] = [
  { id: 'referencias', title: 'Citação sem referência', about: 'O que o texto cita e a lista de referências não traz. Quando a obra está no seu acervo ou no Zotero, a referência já vem pronta.', kinds: ['no_reference', 'other_year', 'unclear_note', 'maybe_reference'] },
  { id: 'sobras', title: 'Referência sem citação', about: 'O que está na lista e não achei citado no texto nem nas notas.', kinds: ['not_cited'] },
  { id: 'paginas', title: 'Aspas sem página ou sem fonte', about: 'Toda citação direta pede a obra e a página.', kinds: ['no_page', 'no_source'] },
  { id: 'forma', title: 'Forma da citação', about: 'O que se afasta da NBR 10520:2023. Cada erro aparece uma vez, com todos os lugares.', kinds: ['citation_format'] },
  { id: 'lista', title: 'Forma da referência', about: 'O que se afasta da NBR 6023:2018 e se vê no próprio texto. Compare com a sugestão antes de trocar.', kinds: ['reference_format'] },
  { id: 'apud', title: 'Apud que você pode evitar', about: 'Obras citadas de segunda mão que já estão na sua biblioteca.', kinds: ['apud'] },
];
const LABELS: Partial<Record<FindingKind, string>> = { other_year: 'Ano diferente', maybe_reference: 'Talvez não seja citação', unclear_note: 'Forma abreviada' };
const STATUS: Record<CheckedQuote['status'], { label: string; color: string }> = {
  words: { label: 'Palavras diferentes', color: '#e76624' },
  page: { label: 'Página diferente', color: '#e76624' },
  missing: { label: 'Não encontrada', color: '#e76624' },
  slight: { label: 'Quase igual', color: '#519ced' },
  same: { label: 'Igual', color: '#00a888' },
  translated: { label: 'Traduzida', color: '#64748b' },
  absent: { label: 'Sem como conferir', color: '#64748b' },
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
          {busy ? 'Conferindo…' : 'Escolher um capítulo em .docx'}
          <input className="sr-only" type="file" accept=".docx" disabled={busy} onChange={(e) => { send(e.target.files?.[0]); e.target.value = ''; }} />
        </label>
        {!!list.data?.length && (
          <select className="input max-w-md" aria-label="Capítulos conferidos" value={id || ''} onChange={(e) => go('dissertacao', 'revisor', { m: e.target.value })}>
            <option value="" disabled>Conferidos antes…</option>
            {list.data.map((m) => <option key={m.id} value={m.id}>{m.name} ({new Date(m.reviewed_at).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' })})</option>)}
          </select>
        )}
        <p className="text-xs text-muted flex-1 min-w-60">O arquivo é lido neste computador e não é guardado nem alterado: ficam só os avisos. Depois de corrigir no Word, salve e escolha o mesmo arquivo outra vez.</p>
      </div>
      <ErrorNote>{error}</ErrorNote>
      {id ? <Loaded key={`${id}|${fresh?.id === id ? fresh.reviewed_at : ''}`} id={id} onForget={async () => { await list.reload(); go('dissertacao', 'revisor'); }} />
        : <Empty title="Confira um capítulo">O revisor aponta citação sem referência, referência sem citação, falta de página e forma fora da ABNT. Também compara as suas aspas com o texto das obras do acervo.</Empty>}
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
  const tabs: Record<string, [string, number]> = { ...Object.fromEntries(GROUPS.map((g) => [g.id, [g.title, of(g.kinds).length]])), aspas: ['Aspas comparadas com a obra', wrong] };
  const tab = params.get('v') ?? Object.keys(tabs).find((t) => tabs[t][1]) ?? 'referencias';
  const group = GROUPS.find((g) => g.id === tab);
  const c = data.counts;

  return (
    <>
      <div className="flex flex-wrap items-baseline gap-x-3 mb-1">
        <h2 className="title flex-1">{data.name}</h2>
        {gone.size > 0 && <label className="flex gap-1.5 text-xs"><input type="checkbox" checked={hidden} onChange={(e) => setHidden(e.target.checked)} />Mostrar {times(gone.size, 'ignorado', 'ignorados')}</label>}
        <button className="btn btn-danger" onClick={() => confirm(`Esquecer a conferência de “${data.name}”? O seu arquivo não é tocado.`) && action.run(async () => { await api.forgetReview(id); await onForget(); })}>Esquecer</button>
      </div>
      <p className="text-xs text-muted mb-3">
        {c.words.toLocaleString('pt-BR')} palavras, {times(c.citations)} de {times(c.works, 'obra', 'obras')}, {times(c.quotations, 'trecho', 'trechos')} entre aspas ou recuados, {times(c.notes, 'nota', 'notas')}, {times(c.references, 'referência', 'referências')} na lista.
        {!c.references && ' Não encontrei a lista de referências: ela precisa de um título, como “Referências”.'}
        {!data.zotero && ' Não consegui ler o Zotero, então as sugestões vêm só do acervo.'}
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
          <Many key={tab} empty="Nenhum aviso.">{of(group.kinds).map((f) => <FindingCard key={f.key} f={f} off={gone.has(f.key)} onDismiss={() => dismiss(f.key)} />)}</Many>
        </>
      ) : (
        <>
          <p className="text-xs text-muted mb-3">Cada citação direta, comparada com o arquivo da obra. Acentos, maiúsculas e pontuação não contam. O número ao lado da aba é o das que pedem atenção.</p>
          <Many key={tab} empty="Nenhuma citação direta com fonte.">{quotes.map((q, i) => <QuoteCard key={i} q={q} off={gone.has(q.key)} onDismiss={() => dismiss(q.key)} />)}</Many>
        </>
      )}
    </>
  );
}

function Many({ children, empty }: { children: ReactNode[]; empty: string }) {
  const [shown, setShown] = useState(40);
  if (!children.length) return <p className="text-muted">{empty}</p>;
  return <>{children.slice(0, shown)}{children.length > shown && <button className="btn w-full" onClick={() => setShown(shown + 100)}>Mostrar mais ({children.length - shown})</button>}</>;
}

const Dismiss = ({ off, onDismiss }: { off: boolean; onDismiss: () => void }) => <button className="btn" onClick={onDismiss}>{off ? 'Voltar a avisar' : 'Ignorar'}</button>;

const escape = (s: string) => s.replaceAll('&', '&amp;').replaceAll('<', '&lt;');

/** Copies a reference with its bold and italics, which Word keeps. */
function Copy({ runs }: { runs: Finding['suggestion'] }) {
  const [label, setLabel] = useState('Copiar');
  const copy = async () => {
    const blob = (type: string, text: string) => new Blob([text], { type });
    const html = runs.map(([t, s]) => (s ? `<${s}>${escape(t)}</${s}>` : escape(t))).join('');
    try {
      await navigator.clipboard.write([new ClipboardItem({ 'text/plain': blob('text/plain', runs.map(([t]) => t).join('')), 'text/html': blob('text/html', html) })]);
      setLabel('Copiado');
    } catch {
      setLabel('Não copiou');
    }
    setTimeout(() => setLabel('Copiar'), 1500);
  };
  return <button className="btn" onClick={copy}>{label}</button>;
}

function Where({ place }: { place: ReviewPlace }) {
  return (
    <div className="border-t border-line py-2 mt-2">
      <p className="quote">{place.before}<mark className="bg-[#5a3a16] text-inherit rounded-sm">{place.hit}</mark>{place.after}</p>
      {place.better && <p className="mt-1 text-xs">Sugestão: <span className="text-[15px] text-accent">{place.better}</span></p>}
      {(place.note > 0 || place.section) && <p className="text-xs text-muted mt-1">{[place.note > 0 && `Nota ${place.note}`, place.section].filter(Boolean).join(' · ')}</p>}
    </div>
  );
}

function FindingCard({ f, off, onDismiss }: { f: Finding; off: boolean; onDismiss: () => void }) {
  const [shown, setShown] = useState(f.kind === 'citation_format' ? 5 : 3);
  return (
    <article className={`card p-3 mb-2 ${off ? 'opacity-50' : ''}`}>
      <div className="flex gap-3 items-start">
        <div className="flex-1 min-w-0">
          <h3 className="font-semibold">{f.title}{f.places.length > 1 && <span className="text-muted font-normal text-xs ml-2">{times(f.places.length, 'lugar', 'lugares')}</span>}</h3>
          {(LABELS[f.kind] || f.detail) && <p className="text-xs text-muted mt-0.5">{[LABELS[f.kind], f.detail].filter(Boolean).join('. ').replace('..', '.')}</p>}
        </div>
        <Dismiss off={off} onDismiss={onDismiss} />
      </div>
      {f.suggestion.length > 0 && (
        <div className="mt-2 flex gap-3 items-start">
          <p className="flex-1 text-xs"><span className="text-muted">{f.kind === 'apud' ? 'O original: ' : 'Pelos dados do Zotero: '}</span>{f.suggestion.map(([t, s], i) => (s === 'b' ? <strong key={i}>{t}</strong> : s === 'i' ? <em key={i}>{t}</em> : t))}</p>
          <Copy runs={f.suggestion} />
        </div>
      )}
      {(f.work_id || f.zotero_key) && (
        <p className="text-xs mt-1 flex gap-3">
          {f.work_id && <a className="link" href={href('leitor', f.work_id, { p: f.page_num || null })}>{f.page_num ? 'Ver o trecho no Leitor' : 'Abrir a obra no Leitor'}</a>}
          {f.zotero_key && <a className="link" href={`zotero://select/library/items/${f.zotero_key}`}>Mostrar no Zotero</a>}
        </p>
      )}
      {f.places.slice(0, shown).map((p, i) => <Where key={i} place={p} />)}
      {f.places.length > shown && <button className="btn w-full mt-1" onClick={() => setShown(shown + 50)}>Mostrar mais ({f.places.length - shown})</button>}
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
          <span className="text-muted"> · {q.citation}{q.note > 0 && ` · nota ${q.note}`}{q.title && ` · ${cut(q.title, 80)}`}</span>
        </p>
        <Dismiss off={off} onDismiss={onDismiss} />
      </div>
      <p className="quote mt-2">{cut(q.text, 700)}</p>
      {q.wrong_page && <p className="text-xs mt-2">Você indicou <strong>{q.cited_page}</strong>, e no arquivo o trecho está na <strong>{page}</strong>.</p>}
      {!q.wrong_page && !q.cited_page && q.page && <p className="text-xs mt-2">O trecho está na <strong>{page}</strong>.</p>}
      {q.differences.length > 0 && (
        <table className="text-xs mt-2">
          <thead className="text-muted text-left"><tr><th className="pr-6 font-normal">No seu texto</th><th className="pr-6 font-normal">Na obra</th><th /></tr></thead>
          <tbody>
            {q.differences.slice(0, 12).map((d, i) => (
              <tr key={i}><td className="pr-6 py-0.5">{d.yours || <em className="text-muted">falta</em>}</td><td className="pr-6">{d.original || <em className="text-muted">não tem</em>}</td><td className="text-muted">{d.slight && 'pode ser erro da digitalização'}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      {q.differences.length > 0 && q.original && <details className="mt-2 text-xs"><summary className="text-muted">Como está na obra</summary><p className="quote mt-1">{q.original}</p></details>}
      {q.remark && <p className="text-xs text-muted mt-2">{q.remark}</p>}
      {q.work_id && q.page_num > 0 && <p className="text-xs mt-2"><a className="link" href={href('leitor', q.work_id, { p: q.page_num })}>Ver no Leitor</a></p>}
    </article>
  );
}
