import { useDeferredValue, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { Row } from '../csv';
import { tr } from '../lang';
import { BLUE, Checked, cut, ExportCsv, Filters, LINE, Passages, scopeKey, times, useEscape, useMap, useScope, WithPanel } from '../maps/shared';
import { href } from '../route';
import { Coverage as Covered, CoveredAuthor, Holding } from '../types';
import { Empty, Loading, useData } from '../ui';

const PLACES: Record<Holding, { label: string; color: string }> = {
  here: { label: tr`No Cotejo`, color: BLUE }, zotero: { label: tr`Só no Zotero`, color: '#9dc8f7' }, missing: { label: tr`Faltam`, color: LINE },
};
const WHERE = Object.keys(PLACES) as Holding[];
const PART = { '': tr`Todos os autores`, nada: tr`De quem não tenho nada`, parte: tr`De quem tenho parte`, tudo: tr`De quem tenho tudo` };
type Part = keyof typeof PART;
const ORDERS = { '': tr`Mais lidos primeiro`, faltam: tr`Onde faltam mais citações`, menos: tr`Menor cobertura primeiro` };
type Order = keyof typeof ORDERS;
const AT_ONCE = 100;

const known = (a: CoveredAuthor) => a.here + a.zotero + a.missing;
const share = (a: CoveredAuthor) => (known(a) ? (a.here + a.zotero) / known(a) : null);
const percent = (n: number | null) => (n == null ? '–' : n > 0 && n < 0.01 ? '<1%' : n > 0.99 && n < 1 ? '99%' : `${Math.round(n * 100)}%`);
const plain = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const partOf = (a: CoveredAuthor): Part => { const n = share(a); return n === 1 ? 'tudo' : n ? 'parte' : 'nada'; };

/** How much the user has of what is cited of each author. */
export function Coverage() {
  const scope = useScope();
  const { params, chosen, choose, change } = useMap();
  const { data, error } = useData(() => api.coverage(scope), [scopeKey(scope)]);
  const [q, setQ] = useState('');
  const wanted = useDeferredValue(plain(q).split(/\s+/).filter(Boolean));
  const [most, setMost] = useState(AT_ONCE);
  const part = ((params.get('tenho') ?? '') in PART ? params.get('tenho') ?? '' : '') as Part;
  const order = ((params.get('ordem') ?? '') in ORDERS ? params.get('ordem') ?? '' : '') as Order;
  const [who, what] = chosen.split('\n');
  useEscape(() => chosen && choose(null));
  useEffect(() => setMost(AT_ONCE), [q, part, order]);

  const shown = useMemo(() => {
    const some = (data?.authors ?? []).filter((a) => (!part || partOf(a) === part) && wanted.every((w) => plain(a.name).includes(w)));
    // The server gives those that most works cite first, and that is the order among equals.
    return order === 'faltam' ? [...some].sort((a, b) => b.missing - a.missing) : order === 'menos' ? [...some].sort((a, b) => (share(a) ?? 2) - (share(b) ?? 2)) : some;
  }, [data, part, order, wanted.join(' ')]);
  const open = data?.authors.find((a) => a.key === who);
  const source = open?.sources.find((s) => s.key === what);
  /** A line for each work cited, so that it can be counted in any way. */
  const sheet = (): Row[] => [
    [tr`Autor`, tr`Obras que citam o autor`, tr`Citações do autor`, tr`% de obras que tenho`, tr`Obra citada`, tr`Ano`, tr`Onde está`, tr`Obras que a citam`, tr`Citações da obra`],
    ...shown.flatMap((a) => {
      const n = share(a);
      const first = [a.name, a.works, a.citations, n == null ? null : Math.round(n * 1000) / 10];
      return [
        ...a.sources.map((s) => [...first, s.title, s.year || null, s.place === 'missing' ? tr`Falta` : PLACES[s.place].label, s.works, s.ids.length]),
        ...(a.vague.ids.length ? [[...first, null, null, tr`Sem título`, null, a.vague.ids.length]] : []),
      ];
    }),
  ];

  return (
    <>
      <div className="mb-3"><Filters /></div>
      {!data ? <Loading error={error} /> : !data.authors.length ? <Empty title={tr`Nenhum autor`}>{tr`Com estes filtros, ninguém é citado por duas obras do acervo.`}</Empty> : (
        <WithPanel panel={!open ? <About data={data} /> : source ? <Passages title={source.title} note={open.name} ids={source.ids} onBack={() => choose(open.key)} back={tr`Voltar`} />
          : what === '?' && open.vague.ids.length ? <Passages title={tr`Sem dizer qual obra`} note={open.name} ids={open.vague.ids} onBack={() => choose(open.key)} back={tr`Voltar`} />
            : <OneAuthor author={open} onPick={(key) => choose(`${open.key}\n${key}`)} onClose={() => choose(null)} />}>
          <section className="card p-3 min-w-0">
            <div className="flex flex-wrap items-center gap-2 px-1.5 mb-2">
              <input className="input w-52" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Procurar autor`} aria-label={tr`Procurar autor`} />
              <select className="input" aria-label={tr`Quanto você tem`} value={part} onChange={(e) => change({ tenho: e.target.value, s: null })}>{Object.entries(PART).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              <select className="input" aria-label={tr`Ordem`} value={order} onChange={(e) => change({ ordem: e.target.value })}>{Object.entries(ORDERS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              <span className="ml-auto"><ExportCsv name={tr`cobertura-por-autor`} part={!!part || !!q.trim()} rows={sheet} /></span>
            </div>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 px-1.5 mb-2 text-xs text-muted">
              <span className="flex-1 min-w-52">{shown.length === data.authors.length ? tr`${times(shown.length, tr`autor citado`, tr`autores citados`)} por duas ou mais obras do acervo.` : tr`${shown.length} de ${times(data.authors.length, tr`autor`, tr`autores`)}.`}</span>
              {WHERE.map((p) => <span key={p} className="inline-flex items-center gap-1.5"><Swatch place={p} />{PLACES[p].label}</span>)}
            </div>
            {!shown.length ? <p className="text-muted p-2">{tr`Nenhum autor assim.`}</p> : (
              <table className="w-full text-xs">
                <thead className="text-muted text-left">
                  <tr><th className="p-1.5 font-normal">{tr`Autor`}</th><th className="p-1.5 font-normal text-right">{tr`Obras que o citam`}</th><th className="p-1.5 font-normal text-right">{tr`Citações`}</th><th className="p-1.5 pl-4 font-normal w-[38%]">{tr`Citações de obras que você tem`}</th></tr>
                </thead>
                <tbody>
                  {shown.slice(0, most).map((a) => (
                    <tr key={a.key} className={`border-t border-line hover:bg-raised ${a === open ? 'bg-raised' : ''}`}>
                      <td className="p-1.5"><button className="text-left hover:text-accent" aria-pressed={a === open} onClick={() => choose(a.key)}>{a.name}</button></td>
                      <td className="p-1.5 text-right tabular-nums">{a.works}</td>
                      <td className="p-1.5 text-right tabular-nums text-muted">{a.citations}</td>
                      <td className="p-1.5 pl-4"><span className="flex items-center gap-2"><Bar author={a} /><span className="w-9 text-right tabular-nums">{percent(share(a))}</span></span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {shown.length > most && <button className="btn w-full mt-2" onClick={() => setMost(most + AT_ONCE)}>{tr`Mostrar mais (${shown.length - most})`}</button>}
            <Checked of={data.reviewed} className="px-1.5 mt-2" />
          </section>
        </WithPanel>
      )}
    </>
  );
}

const Swatch = ({ place }: { place: Holding }) => <span className="w-2.5 h-2.5 rounded-sm shrink-0" style={{ background: PLACES[place].color, boxShadow: place === 'missing' ? 'inset 0 0 0 1px var(--color-muted)' : undefined }} />;

function Bar({ author }: { author: CoveredAuthor }) {
  const says = WHERE.filter((p) => author[p]).map((p) => `${PLACES[p].label}: ${times(author[p])}`).join('; ') || tr`Nenhuma citação diz qual obra é`;
  return (
    <span className="flex gap-0.5 h-2 w-full" role="img" aria-label={says} title={says}>
      {WHERE.map((p) => author[p] > 0 && <span key={p} className="rounded-sm" style={{ background: PLACES[p].color, flexGrow: author[p], flexBasis: 0, minWidth: 2 }} />)}
    </span>
  );
}

function OneAuthor({ author, onPick, onClose }: { author: CoveredAuthor; onPick: (key: string) => void; onClose: () => void }) {
  return (
    <>
      <button className="btn float-right ml-2" onClick={onClose}>{tr`Fechar`}</button>
      <h2 className="title">{author.name}</h2>
      <p className="text-muted text-xs mt-1">{tr`${times(author.citations)} em ${times(author.works, tr`obra`, tr`obras`)}`}{share(author) != null && <> {tr`· você tem ${percent(share(author))}`}</>}</p>
      {WHERE.map((p) => {
        const some = author.sources.filter((s) => s.place === p);
        return some.length > 0 && (
          <section key={p} className="mt-4">
            <h3 className="font-semibold flex items-center gap-2"><Swatch place={p} />{PLACES[p].label} <span className="text-xs text-muted font-normal">{times(author[p])}</span></h3>
            <ul>
              {some.map((s) => (
                <li key={s.key} className="border-t border-line py-1.5 text-xs">
                  <button className="text-left hover:text-accent block" onClick={() => onPick(s.key)}>{cut(s.title, 150)}{s.year && !s.title.includes(String(s.year)) ? ` (${s.year})` : ''}</button>
                  <span className="text-muted">{tr`${times(s.ids.length)} em ${times(s.works, tr`obra`, tr`obras`)}`}
                    {p === 'here' && s.key.startsWith('w') && <> · <a className="link" href={href('leitor', s.key.slice(1))}>{tr`abrir`}</a></>}
                    {p === 'missing' && <> · <a className="link" href={href('biblioteca', 'citadas', { c: s.ids[0] })} title={tr`Abre a tela em que se diz qual é a obra, para todas as citações de uma vez`}>{tr`tenho com outro título`}</a></>}</span>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
      {author.vague.ids.length > 0 && <p className="mt-4 text-xs text-muted"><button className="link" onClick={() => onPick('?')}>{times(author.vague.ids.length)}</button> {tr`sem dizer qual obra, que não ${author.vague.ids.length === 1 ? tr`entra` : tr`entram`} na porcentagem.`}</p>}
    </>
  );
}

function About({ data }: { data: Covered }) {
  const none = data.authors.filter((a) => partOf(a) === 'nada').length;
  return (
    <>
      <h2 className="title mb-2">{tr`Quanto você tem de cada autor`}</h2>
      <p className="text-xs text-muted">{tr`Escolha um autor para ver que obras dele são citadas, quais você tem e quais faltam.`}</p>
      <p className="text-xs text-muted mt-2">{tr`De ${none} dos ${data.authors.length} autores, você não tem nenhuma das obras citadas.`}</p>
      {!data.zotero && <p className="text-xs mt-2">{tr`Não consegui ler o Zotero, então algumas das que faltam podem estar nele.`}</p>}
      <p className="text-xs text-muted mt-2">{tr`A porcentagem é das citações, e não das obras: um livro citado cinquenta vezes pesa mais do que um artigo citado uma.`}</p>
      <p className="text-xs text-muted mt-2">{tr`Uma tradução conta como outra obra: quem tem “Vigiar e punir” vê “Discipline and Punish” em falta. Em`} <strong>{tr`tenho com outro título`}</strong>{tr`, você diz qual é, e o programa passa a saber.`}</p>
      <p className="text-xs text-muted mt-2">{tr`Não contam as citações que um autor faz de si mesmo${data.nameless > 0 && tr`, nem ${times(data.nameless)} com um nome só, como “Carvalho”, que pode ser de mais de uma pessoa`}. Uma obra de dois autores aparece só no primeiro.`}</p>
    </>
  );
}
