import { FormEvent, useDeferredValue, useMemo, useState } from 'react';
import { api } from '../api';
import { listed, Row } from '../csv';
import { LOCALE, tr } from '../lang';
import { Cell, Heat, useChosen } from '../maps/Heat';
import { BLUE, cut, ExportCsv, inkOn, ORANGE, shade, times, useEscape, useMap, WithPanel } from '../maps/shared';
import { href } from '../route';
import { Dissertation, NamedPerson, People as Named, Told, VocabularyKind } from '../types';
import { Empty, ErrorNote, Loading, Tabs, useAction, useData } from '../ui';
import { ByChapter, many, OfDissertation, shortChapter } from './Folder';

const VIEWS = { '': tr`Pessoas`, termos: tr`Termos`, lugares: tr`Lugares` };

/** All the chapters at once: who is named in each, and the user's words and places. */
export function WholeDissertation() {
  const { params, change } = useMap();
  const view = (params.get('ver') ?? '') in VIEWS ? ((params.get('ver') ?? '') as keyof typeof VIEWS) : '';
  return (
    <OfDissertation>
      {(d) => (
        <>
          <div className="mb-3"><Tabs value={view} options={VIEWS} onChange={(v) => change({ ver: v || null, s: null })} /></div>
          {view ? <Words key={view} version={d.version} kind={view === 'lugares' ? 'place' : 'term'} /> : <People version={d.version} />}
        </>
      )}
    </OfDissertation>
  );
}

// --------------------------------------------------------------------------- people

const WHO = { '': tr`Todas as pessoas`, outros: tr`Quem não é autor citado`, autores: tr`Só autores citados` };
const STATE = { '': tr`Qualquer apresentação`, sem: tr`Sem apresentação`, tarde: tr`Apresentadas só depois`, volta: tr`Voltam sem lembrete` };
const HOW: Record<Told, string> = { role: tr`pelo cargo ou ofício`, after: tr`logo depois do nome`, dates: tr`pelas datas`, '': '' };
type State = 'known' | 'told' | 'late' | 'never';
const stateOf = (p: NamedPerson): State => (p.known ? 'known' : p.told_at === 0 ? 'told' : p.told_at > 0 ? 'late' : 'never');
const plain = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const people = (n: number) => times(n, tr`pessoa`, tr`pessoas`);

function People({ version }: { version: string }) {
  const { params, chosen, choose, change } = useMap();
  const { data, error, reload } = useData(api.dissertationPeople, [version]);
  const [q, setQ] = useState('');
  const wanted = useDeferredValue(plain(q).trim());
  const who = params.get('quem') ?? '';
  const state = params.get('falta') ?? '';
  const gone = !!params.get('tirados');
  useEscape(() => chosen && choose(null));
  if (!data) return <Loading error={error} />;

  const real = data.people.filter((p) => !p.hidden);
  const shown = (gone ? data.people.filter((p) => p.hidden) : real).filter((p) => (!who || p.is_author === (who === 'autores')) && plain(p.name).includes(wanted)
    && (!state || (state === 'sem' ? stateOf(p) === 'never' : state === 'tarde' ? stateOf(p) === 'late' : p.returns.length > 0)));
  const open = data.people.find((p) => p.key === chosen);
  const color = shade(Math.max(2, ...real.flatMap((p) => Object.values(p.counts))));
  const says = (p: NamedPerson) => ({ known: tr`dispensa`, told: tr`na primeira vez`, late: tr`só depois`, never: tr`não achei` })[stateOf(p)];
  const sheet = (): Row[] => [
    [tr`Pessoa`, tr`Formas`, tr`Autor citado`, tr`Primeira vez em`, tr`Apresentação`, tr`Voltas sem lembrete`, 'Total', ...data.chapters.map((c) => c.name)],
    ...shown.map((p) => [p.name, listed(p.forms.map((f) => f.form)), p.is_author ? tr`sim` : tr`não`, data.chapters.find((c) => c.key === p.first)!.name, says(p), p.returns.length, p.total, ...data.chapters.map((c) => p.counts[c.key] ?? 0)]),
  ];

  return (
    <WithPanel panel={open ? <One key={open.key} person={open} data={data} onChange={reload} /> : <About data={data} real={real} onChange={reload} />}>
      <section className="card p-3 min-w-0">
        <div className="flex flex-wrap items-center gap-2 px-1.5 mb-2">
          <input className="input w-44" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Procurar nome`} aria-label={tr`Procurar nome`} />
          <select className="input" aria-label={tr`Quem aparece`} value={who} onChange={(e) => change({ quem: e.target.value, s: null })}>{Object.entries(WHO).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <select className="input" aria-label={tr`Apresentação`} value={state} onChange={(e) => change({ falta: e.target.value, s: null })}>{Object.entries(STATE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          {(gone || data.people.length > real.length) && <label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={gone} onChange={(e) => change({ tirados: e.target.checked ? 1 : null, s: null })} />{tr`Ver os ${data.people.length - real.length} que você tirou`}</label>}
          <span className="ml-auto"><ExportCsv name={tr`pessoas-por-capitulo`} part={!!(who || state || wanted || gone)} rows={sheet} /></span>
        </div>
        <p className="text-xs text-muted px-1.5 mb-2">{tr`${people(shown.length)}${shown.length < real.length && !gone && tr` de ${real.length}`}. O contorno marca o capítulo em que o nome aparece pela primeira vez.`}</p>
        {!shown.length ? <p className="text-muted p-2">{tr`Ninguém assim.`}</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-muted text-left align-bottom">
                <tr><th className="p-1.5 font-normal">{tr`Pessoa`}</th>{data.chapters.map((c) => <th key={c.key} className="p-1.5 font-normal text-center max-w-24" title={c.name}>{shortChapter(c)}</th>)}<th className="p-1.5 font-normal text-right">Total</th><th className="p-1.5 font-normal">{tr`Apresentação`}</th></tr>
              </thead>
              <tbody>
                {shown.map((p) => {
                  const s = stateOf(p);
                  return (
                    <tr key={p.key} className={`border-t border-line hover:bg-raised ${p === open ? 'bg-raised' : ''}`}>
                      <td className="p-1.5"><button className="text-left hover:text-accent" aria-pressed={p === open} onClick={() => choose(p.key)}>{p.name}</button>{p.is_author && <span className="text-muted"> {tr`· autor citado`}</span>}</td>
                      {data.chapters.map((c) => {
                        const n = p.counts[c.key];
                        return <td key={c.key} className="p-1 text-center">{n ? <span className="inline-block min-w-8 px-1 py-0.5 rounded-sm tabular-nums" style={{ background: color(n), color: inkOn(color(n)), outline: p.first === c.key ? '2px solid #e8ecf3' : undefined }}>{n}</span> : <span className="text-muted">·</span>}</td>;
                      })}
                      <td className="p-1.5 text-right tabular-nums">{p.total}</td>
                      <td className="p-1.5 whitespace-nowrap"><span className="inline-flex items-center gap-1.5"><span className="w-2 h-2 rounded-full" style={{ background: s === 'never' ? ORANGE : s === 'late' ? '#f0cf4e' : s === 'told' ? BLUE : '#64748b' }} />{says(p)}</span>{p.returns.length > 0 && <span className="text-muted"> {tr`· volta sem lembrete`}</span>}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </WithPanel>
  );
}

function One({ person: p, data, onChange }: { person: NamedPerson; data: Named; onChange: () => Promise<unknown> }) {
  const { choose } = useMap();
  const { busy, error, run } = useAction();
  const places = useData(() => api.personPlaces(p.key), [p]);
  const say = (what: 'hidden' | 'known') => run(async () => { await api.sayOfPerson(p[what] || p.key, what, !p[what]); await onChange(); if (what === 'hidden') choose(null); });
  const s = stateOf(p);
  const back = new Map(p.returns.map((r) => [r.at, r.words]));
  return (
    <>
      <button className="btn float-right ml-2" onClick={() => choose(null)}>{tr`Fechar`}</button>
      <h2 className="title">{p.name}</h2>
      <p className="text-muted text-xs mt-1">{tr`${times(p.total, tr`vez`, tr`vezes`)} em ${times(Object.keys(p.counts).length, tr`capítulo`, tr`capítulos`)}`}{p.forms.length > 1 && <> {tr`· escrito`} {p.forms.map((f) => `${f.form} (${f.count})`).join(', ')}</>}</p>
      <p className="mt-3">{s === 'known' ? tr`Você disse que não precisa de apresentação.` : s === 'told' ? tr`Apresentado na primeira vez, ${HOW[p.told]}.` : s === 'late' ? tr`Aparece antes de ser apresentado: o texto só diz quem é na ${p.told_at + 1}ª vez.` : tr`Não achei no texto quem é esta pessoa.`}</p>
      <div className="flex flex-wrap gap-2 mt-3">
        {!p.hidden && (s !== 'told') && <button className="btn" disabled={busy} onClick={() => say('known')}>{p.known ? tr`Voltar a avisar` : tr`Dispensa apresentação`}</button>}
        <button className="btn" disabled={busy} onClick={() => say('hidden')}>{p.hidden ? tr`É uma pessoa` : tr`Não é uma pessoa`}</button>
      </div>
      <ErrorNote>{error}</ErrorNote>
      {!places.data ? <Loading error={places.error} /> : (
        <ByChapter places={places.data} chapters={data.chapters} note={(place, i) => {
          const marks = [!i && tr`primeira vez`, place.told && i === p.told_at && tr`aqui é apresentado`, back.has(i) && tr`volta depois de ${many(back.get(i)!)} palavras`].filter(Boolean);
          return marks.length > 0 && <strong className="text-accent font-medium">{place.section && ' · '}{marks.join(', ')}</strong>;
        }} />
      )}
    </>
  );
}

function About({ data, real, onChange }: { data: Named; real: NamedPerson[]; onChange: () => Promise<unknown> }) {
  const { busy, error, run } = useAction();
  const add = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    run(async () => { await api.sayOfPerson(String(new FormData(form).get('name')), 'added', true); form.reset(); await onChange(); });
  };
  return (
    <>
      <h2 className="title mb-2">{tr`Quem o leitor encontra`}</h2>
      <table className="w-full text-xs mb-3">
        <thead className="text-muted text-left align-bottom"><tr><th className="py-1 font-normal">{tr`Capítulo`}</th><th className="py-1 pl-2 font-normal text-right">{tr`Nomes novos`}</th><th className="py-1 pl-2 font-normal text-right">{tr`Por mil palavras`}</th></tr></thead>
        <tbody>{data.chapters.map((c) => { const n = real.filter((p) => p.first === c.key).length; return <tr key={c.key} className="border-t border-line"><td className="py-1">{cut(c.name, 44)}</td><td className="py-1 text-right tabular-nums">{n}</td><td className="py-1 text-right tabular-nums">{(c.words ? (n * 1000) / c.words : 0).toLocaleString(LOCALE, { maximumFractionDigits: 1, minimumFractionDigits: 1 })}</td></tr>; })}</tbody>
      </table>
      <p className="text-xs text-muted">{tr`Clique em um nome para ler onde aparece.`}</p>
      <p className="text-xs text-muted mt-2"><strong>{tr`Apresentação`}</strong> {tr`é o texto dizer quem é: “o historiador Robert Darnton”, “Rui Barbosa, ministro da Fazenda”, “(1849-1910)”. O programa segue sinais como estes e pode errar: confira pelo trecho.`}</p>
      <p className="text-xs text-muted mt-2"><strong>{tr`Volta sem lembrete`}</strong> {tr`é reaparecer só pelo sobrenome depois de ${many(data.far)} palavras, ou de um capítulo inteiro, sem ser citado.`}</p>
      <p className="text-xs text-muted mt-2">{tr`As notas e as citações entre parênteses não contam. Um sobrenome sozinho vale para a última pessoa citada com ele.`}</p>
      <form onSubmit={add} className="mt-4 pt-3 border-t border-line">
        <label className="label" htmlFor="falta-nome">{tr`Faltou alguém?`}</label>
        <div className="flex gap-2"><input id="falta-nome" className="field" name="name" required minLength={3} maxLength={200} placeholder={tr`O nome, como está no texto`} /><button className="btn" disabled={busy}>{tr`Incluir`}</button></div>
        <ErrorNote>{error}</ErrorNote>
      </form>
      {data.added.length > 0 && <p className="text-xs mt-2 flex flex-wrap gap-1.5">{data.added.map((name) => <button key={name} className="px-1.5 rounded bg-raised hover:text-white" title={tr`Tirar da lista`} disabled={busy} onClick={() => run(async () => { await api.sayOfPerson(name, 'added', false); await onChange(); })}>{name} ×</button>)}</p>}
    </>
  );
}

// --------------------------------------------------------------------------- words and places

const MEASURES = { '': tr`Contagem`, taxa: tr`Por 10 mil palavras` };
const rateOf = (n: number, words: number) => (words ? (n * 10000) / words : 0);
const decimal = (n: number) => n.toLocaleString(LOCALE, { maximumFractionDigits: 1 });

function Words({ version, kind }: { version: Dissertation['version']; kind: VocabularyKind }) {
  const { params, change } = useMap();
  const at = useChosen();
  const notes = !!params.get('notas');
  const relative = params.get('medida') === 'taxa';
  const { data, error, reload } = useData(() => api.dissertationWords(kind, notes), [version, kind, notes]);
  const start = useAction();
  useEscape(() => (at.cell || at.row || at.column != null) && at.choose(null));

  const table = useMemo(() => {
    if (!data) return null;
    const total = (r: (typeof data.rows)[number]) => Object.values(r.counts).reduce((a, b) => a + b, 0);
    const words = data.chapters.reduce((n, c) => n + c.words, 0);
    const rows = [...data.rows].sort((a, b) => total(b) - total(a));
    return {
      rows, total, words,
      heads: rows.map((r) => ({ key: String(r.id), name: r.name, title: tr`Procurado como: ${r.variants.join(', ')}`, total: relative ? decimal(rateOf(total(r), words)) : total(r) })),
      tops: data.chapters.map((c) => ({ key: c.key, name: shortChapter(c), title: tr`${c.name}: ${many(c.words)} palavras`, total: '' })),
      cells: new Map(rows.map((r) => [String(r.id), new Map(data.chapters.flatMap((c): [string, Cell][] => {
        const n = r.counts[c.key];
        const rate = rateOf(n, c.words);
        return n ? [[c.key, { value: relative ? rate * 100 : n, text: relative ? decimal(rate) : n, says: tr`${r.name} em ${c.name}: ${times(n, tr`vez`, tr`vezes`)}, ${decimal(rate)} a cada 10 mil palavras.` }]] : [];
      }))])),
    };
  }, [data, relative]);
  if (!data || !table) return <Loading error={error} />;
  const list = href('mapas', 'vocabulario', { tipo: kind === 'place' ? 'lugar' : null });
  if (!data.rows.length) {
    return <Empty title={kind === 'place' ? tr`Nenhum lugar na lista` : tr`Nenhum termo na lista`}>
      <p>{tr`A lista é a mesma de Mapas, em`} <a className="link" href={list}>{tr`Vocabulário e lugares`}</a>.</p>
      <p className="mt-4"><button className="btn btn-primary" disabled={start.busy} onClick={() => start.run(async () => { await api.startVocabulary(kind); await reload(); })}>{tr`Começar com uma lista sugerida`}</button></p>
      <ErrorNote>{start.error}</ErrorNote>
    </Empty>;
  }
  const row = data.rows.find((r) => String(r.id) === (at.cell?.row ?? at.row));
  const column = data.chapters.find((c) => c.key === (at.cell?.column ?? at.column));
  const sheet = (): Row[] => [
    [kind === 'place' ? tr`Lugar` : tr`Termo`, tr`Procurado como`, 'Total', ...data.chapters.map((c) => `${c.name} [${c.words}]`)],
    ...table.rows.map((r) => [r.name, listed(r.variants), table.total(r), ...data.chapters.map((c) => r.counts[c.key] ?? 0)]),
  ];
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 mb-3">
        <Tabs value={relative ? 'taxa' : ''} options={MEASURES} onChange={(medida) => change({ medida: medida || null })} />
        <label className="flex items-center gap-1.5 text-xs text-muted"><input type="checkbox" checked={notes} onChange={(e) => change({ notas: e.target.checked ? 1 : null, s: null })} />{tr`Contar também nas notas`}</label>
        <a className="link text-xs" href={list}>{tr`Mudar a lista`}</a>
      </div>
      <WithPanel panel={row ? <WordPlaces key={`${row.id}|${column?.key ?? ''}`} id={row.id} name={row.name} chapter={column?.key ?? ''} notes={notes} data={data} version={version} /> : column ? (
        <>
          <button className="btn float-right ml-2" onClick={() => at.choose(null)}>{tr`Fechar`}</button>
          <h2 className="title">{column.name}</h2>
          <p className="text-muted text-xs mt-1 mb-3">{tr`${many(column.words)} palavras`}</p>
          {table.rows.filter((r) => r.counts[column.key]).sort((a, b) => b.counts[column.key] - a.counts[column.key]).map((r) => (
            <button key={r.id} className="row flex w-full gap-3 text-left py-1.5 px-2 border-t border-line rounded-none" onClick={() => at.choose(`c\n${column.key}\n${r.id}`)}><span className="flex-1">{r.name}</span><span className="tabular-nums">{r.counts[column.key]}</span></button>
          ))}
        </>
      ) : (
        <>
          <h2 className="title mb-2">{kind === 'place' ? tr`Onde se passa cada capítulo` : tr`Do que fala cada capítulo`}</h2>
          <p className="text-xs text-muted">{tr`Uma linha vazia em um capítulo mostra onde a comparação some: um capítulo sem nenhum lugar de um dos países, por exemplo.`}</p>
          <p className="text-xs text-muted mt-2">{tr`As listas são as de Vocabulário e lugares, em Mapas, e o que você mudar lá vale aqui. Capítulos de tamanhos diferentes se comparam melhor por 10 mil palavras.`}</p>
          {table.rows.some((r) => !table.total(r)) && <p className="text-xs text-muted mt-2">{tr`Não aparecem em nenhum capítulo:`} {table.rows.filter((r) => !table.total(r)).map((r) => r.name).join(', ')}.</p>}
        </>
      )}>
        <Heat rows={table.heads.filter((h) => table.cells.get(h.key)!.size)} columns={table.tops} cells={table.cells} total={relative ? tr`Em todos` : 'Total'} action={<ExportCsv name={tr`${kind === 'place' ? tr`lugares` : tr`termos`}-por-capitulo`} rows={sheet} />}
          hint={tr`Clique em um número para ler os trechos, ou em um capítulo para ver tudo o que há nele.`} />
      </WithPanel>
    </>
  );
}

function WordPlaces({ id, name, chapter, notes, data, version }: { id: number; name: string; chapter: string; notes: boolean; data: { chapters: Dissertation['chapters'] }; version: string }) {
  const { choose } = useMap();
  const places = useData(() => api.dissertationWordPlaces(id, chapter, notes), [id, chapter, notes, version]);
  const found = places.data?.flatMap((g) => g.places.map((p) => ({ ...p, chapter: g.chapter })));
  return (
    <>
      <button className="btn float-right ml-2" onClick={() => choose(null)}>{tr`Fechar`}</button>
      <h2 className="title">{name}</h2>
      {!found ? <Loading error={places.error} /> : <><p className="text-muted text-xs mt-1">{times(found.length, tr`vez`, tr`vezes`)}</p><ByChapter places={found} chapters={data.chapters} /></>}
    </>
  );
}
