import { ReactNode, useDeferredValue, useEffect, useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { cut, SideBySide, times } from '../maps/shared';
import { CitedForm } from '../reader/CitationPanel';
import { goInPlace, href, useRoute } from '../route';
import { Cited, CitedDetail, CitedSummary } from '../types';
import { Empty, ErrorNote, Loading, useAction, useData } from '../ui';

type Written = { author: string; title: string; year: number };
const nameOf = (s: Written) => `${s.title || tr`Sem título`}${s.year ? ` (${s.year})` : ''}`;

/** The works that the library cites most, each with the ways it was written, to be corrected or joined everywhere at once. */
export function CitedWorks() {
  const { params } = useRoute();
  const chosen = Number(params.get('c')) || 0;
  const [q, setQ] = useState(params.get('q') ?? '');
  const wanted = useDeferredValue(q.trim());
  const list = useData(() => api.mostCited(wanted), [wanted]);
  const open = useData(() => (chosen ? api.citedWork(chosen) : Promise.resolve(null)), [chosen]);
  /** Others to be joined to the one that is open. */
  const [others, setOthers] = useState<CitedSummary[]>([]);
  useEffect(() => setOthers([]), [chosen]);
  const [done, setDone] = useState<{ edit: number; text: string } | null>(null);
  const { busy, error, run } = useAction();
  const choose = (event: number) => goInPlace('biblioteca', 'citadas', { c: event || null, q });
  const toggle = (s: CitedSummary) => setOthers((before) => (before.some((o) => o.key === s.key) ? before.filter((o) => o.key !== s.key) : [...before, s]));
  const again = () => Promise.all([list.reload(), open.reload()]);

  const save = async (ids: number[], { stance: _, engagement_depth: __, everywhere: ___, ...cited }: Cited & { everywhere: boolean }) => {
    const r = await api.correctEverywhere(ids, cited);
    setDone({ edit: r.edit_id, text: tr`${times(r.citations, tr`citação corrigida`, tr`citações corrigidas`)} em ${times(r.works, tr`obra`, tr`obras`)}.` });
    setOthers([]);
    if (r.example === chosen) await again();
    else { choose(r.example); await list.reload(); }
  };

  return (
    <div className="grid lg:grid-cols-[minmax(320px,420px)_minmax(0,1fr)] h-full">
      <section className="p-4 border-r border-line flex flex-col min-h-0">
        <a className="link text-xs" href={href('biblioteca')}>{tr`← Biblioteca`}</a>
        <h1 className="title mt-1">{tr`Obras citadas`}</h1>
        <p className="text-xs text-muted mb-3">{tr`As mais citadas do acervo primeiro. O que você corrigir aqui vale para todas as citações, em todas as obras.`}</p>
        <input className="field" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Autor, título ou ano`} aria-label={tr`Procurar obra citada`} />
        {!list.data ? <Loading error={list.error} /> : !list.data.total ? <p className="text-muted p-3">{wanted ? tr`Nenhuma obra citada com esse nome.` : tr`Nenhuma citação lida ainda.`}</p> : (
          <>
            <p className="text-xs text-muted my-2">{times(list.data.total, tr`obra citada`, tr`obras citadas`)}{list.data.total > list.data.sources.length && tr`; as ${list.data.sources.length} primeiras`}. {open.data && tr`Marque outra para juntar à que está aberta.`}</p>
            <ul className="overflow-y-auto flex-1 -mx-1">
              {list.data.sources.map((s) => {
                const here = !!open.data && s.key === open.data.key;
                return (
                  <li key={s.key} className={`row flex items-start gap-2 px-1.5 py-1.5 text-xs ${here ? 'bg-raised' : ''}`}>
                    {open.data && <input type="checkbox" className="mt-0.5" disabled={here} checked={here || others.some((o) => o.key === s.key)} onChange={() => toggle(s)} aria-label={tr`Juntar ${nameOf(s)}`} />}
                    <button className="flex-1 min-w-0 text-left" aria-pressed={here} onClick={() => choose(s.ids[0])}>
                      <span className="block truncate">{s.author || tr`Autor não identificado`}</span>
                      <span className="block truncate text-muted">{nameOf(s)}</span>
                      {s.spellings > 1 && <span className="block text-muted">{tr`escrita de ${s.spellings} modos`}</span>}
                    </button>
                    <span className="text-right whitespace-nowrap tabular-nums">{times(s.works, tr`obra`, tr`obras`)}<span className="block text-muted">{s.checked ? tr`${s.checked} de ${s.ids.length} conferidas` : times(s.ids.length)}</span></span>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </section>
      <section className="p-4 overflow-y-auto min-w-0">
        {done && (
          <p role="status" className="card px-3 py-2 mb-4 flex items-center gap-3 text-xs">
            <span className="flex-1">{done.text}</span>
            <button className="btn" disabled={busy} onClick={() => run(async () => { await api.undoCorrection(done.edit); setDone(null); await again(); })}>{tr`Desfazer tudo`}</button>
            <button className="btn" onClick={() => setDone(null)}>{tr`Fechar aviso`}</button>
          </p>
        )}
        <ErrorNote>{error}</ErrorNote>
        {!chosen ? <Empty title={tr`Escolha uma obra citada`}>{tr`Ela abre com todas as grafias encontradas no acervo, para você corrigir ou juntar de uma vez.`}</Empty>
          : !open.data ? <Loading error={open.error} />
            : <Detail key={`${open.data.key} ${open.data.checked}`} source={open.data} others={others} onToggle={toggle} onSave={save} />}
      </section>
    </div>
  );
}

/** What the form begins with: the work itself, when the citations already point to one of the library or of Zotero. */
const startOf = (key: string, w: Written): Partial<Cited> => ({
  cited_author_name: w.author, cited_title: w.title, cited_year: w.year,
  cited_work_id: key.startsWith('w') ? Number(key.slice(1)) : null, cited_zotero_key: key.startsWith('z') ? key.slice(1) : '',
});

function Detail({ source, others, onToggle, onSave }: { source: CitedDetail; others: CitedSummary[]; onToggle: (s: CitedSummary) => void; onSave: (ids: number[], cited: Cited & { everywhere: boolean }) => Promise<unknown> }) {
  const [off, setOff] = useState<Set<number>>(new Set());
  /** The one whose data the form begins with. */
  const [right, setRight] = useState(() => Math.max(0, source.spellings.findIndex((s) => s.title === source.title && s.author === source.author && s.year === source.year)));
  const joined = [...source.near.filter((n) => others.some((o) => o.key === n.key)), ...others.filter((o) => !source.near.some((n) => n.key === o.key))];
  const ids = [...source.spellings.flatMap((s, i) => (off.has(i) ? [] : s.ids)), ...joined.flatMap((o) => o.ids)];
  const best = source.spellings[right];
  const flip = (i: number) => setOff((before) => { const next = new Set(before); if (!next.delete(i)) next.add(i); return next; });

  return (
    <div className="space-y-5 max-w-3xl">
      <div>
        <h2 className="title">{nameOf(source)}</h2>
        <p className="text-muted">{source.author || tr`Autor não identificado`}</p>
        <p className="text-xs text-muted mt-1">{tr`${times(source.ids.length)} em ${times(source.works, tr`obra`, tr`obras`)}; ${source.checked ? tr`${source.checked} conferidas por você` : tr`nenhuma conferida por você`}.`}</p>
      </div>

      <section>
        <h3 className="font-semibold mb-1">{source.spellings.length === 1 ? tr`Escrita sempre assim` : tr`Grafias encontradas (${source.spellings.length})`}</h3>
        {source.spellings.length > 1 && <p className="text-xs text-muted mb-1">{tr`Desmarque a que for outra obra. “Usar esta” leva os dados dela para o formulário.`}</p>}
        <ul className="divide-y divide-line text-xs">
          {source.spellings.map((s, i) => (
            <Row key={i} written={s} works={s.works} ids={s.ids}
              box={source.spellings.length > 1 && <input type="checkbox" className="mt-0.5" checked={!off.has(i)} onChange={() => flip(i)} aria-label={tr`Corrigir ${nameOf(s)}`} />}
              action={i !== right && <button className="btn" onClick={() => setRight(i)}>{tr`Usar esta`}</button>} />
          ))}
        </ul>
      </section>

      {(source.near.length > 0 || joined.length > 0) && (
        <section>
          <h3 className="font-semibold mb-1">{tr`Podem ser a mesma obra`}</h3>
          <p className="text-xs text-muted mb-1">{tr`Marque as que forem, para juntar.`}</p>
          <ul className="divide-y divide-line text-xs">
            {[...source.near, ...joined.filter((o) => !source.near.some((n) => n.key === o.key))].map((s) => (
              <Row key={s.key} written={s} works={s.works} ids={s.ids}
                box={<input type="checkbox" className="mt-0.5" checked={joined.some((o) => o.key === s.key)} onChange={() => onToggle(s)} aria-label={tr`Juntar ${nameOf(s)}`} />} />
            ))}
          </ul>
        </section>
      )}

      <section className="card p-4">
        <h3 className="font-semibold mb-1">{joined.length ? tr`Juntar ${joined.length + 1} obras em uma` : tr`Corrigir em todas`}</h3>
        <p className="text-xs text-muted mb-3">{ids.length ? tr`Vale para ${times(ids.length)}, e se desfaz de uma vez. As que já dizem isso ficam como estão.` : tr`Nenhuma grafia está marcada.`}</p>
        {ids.length > 0 && <CitedForm key={right} work={0} start={startOf(best.key, best)} onlyWork label={joined.length ? tr`Juntar` : tr`Corrigir em todas`} onSave={(body) => onSave(ids, body)} />}
      </section>
    </div>
  );
}

function Row({ written: s, works, ids, box, action }: { written: Written; works: number; ids: number[]; box?: ReactNode; action?: ReactNode }) {
  const [reading, setReading] = useState(false);
  return (
    <li className="py-1.5">
      <div className="flex items-start gap-2">
        {box}
        <span className="flex-1 min-w-0"><span className="block">{cut(nameOf(s), 200)}</span><span className="block text-muted">{s.author || tr`Autor não identificado`}</span></span>
        <span className="text-muted whitespace-nowrap">{tr`${times(ids.length)} em ${times(works, tr`obra`, tr`obras`)}`}</span>
        {action}
        <button className="btn" aria-expanded={reading} onClick={() => setReading(!reading)}>{reading ? tr`Esconder` : tr`Ler`}</button>
      </div>
      {reading && <div className="mt-2"><SideBySide ids={ids} /></div>}
    </li>
  );
}
