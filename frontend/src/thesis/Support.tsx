import { useState } from 'react';
import { api } from '../api';
import { Row } from '../csv';
import { tr } from '../lang';
import { Marks } from '../maps/Heat';
import { GREY, PALETTE } from '../maps/Network';
import { codeKey, codeParams, CodeSelect, cut, ExportCsv, fullWork, LINE, MUTED, ORANGE, surname, times, useCodeLimit, useEscape, useMap, WithPanel } from '../maps/shared';
import { href } from '../route';
import { Support as Rests, SupportWork, yearLabel } from '../types';
import { Empty, ErrorNote, Loading, Tabs, useAction, useData } from '../ui';
import { ByChapter, many, OfDissertation } from './Folder';

const VIEWS = { '': tr`Obras`, secoes: tr`Seções`, codigos: tr`Codificado e não usado` };
const PLACES: Partial<Record<SupportWork['place'], string>> = { zotero: tr`só no Zotero`, missing: tr`nem no Cotejo nem no Zotero` };
const percent = (n: number, of: number) => (!of ? '–' : n && n / of < 0.005 ? '<1%' : `${Math.round((100 * n) / of)}%`);
/** `Santos 2016`, as a section or a bar has little room. */
const brief = (w: SupportWork) => (w.place === 'source' ? w.title : `${surname(w.author.split(';')[0]) || cut(w.title, 24)} ${yearLabel(w.year)}`);
const named = (w: SupportWork, most = 1000) => cut(w.title || w.author, most) + (w.place !== 'source' && w.year ? ` (${w.year})` : '');

/** What each chapter rests on: the weight of each work and of each collection, and what was coded and not cited. */
export function Support() {
  return <OfDissertation>{(d) => <Loaded version={d.version} />}</OfDissertation>;
}

function Loaded({ version }: { version: string }) {
  const { params, chosen, choose, change } = useMap();
  const { data, error, reload } = useData(api.dissertationSupport, [version]);
  const { busy, error: refused, run } = useAction();
  useEscape(() => chosen && choose(null));
  if (!data) return <Loading error={error} />;
  if (!data.works.length) return <Empty title={tr`Nenhuma citação nos capítulos`}>{tr`Assim que o texto citar obras, por autor e data ou em nota, elas aparecem aqui.`}</Empty>;

  const chapter = data.chapters.find((c) => c.key === params.get('cap'))?.key ?? '';
  const view = (params.get('ver') ?? '') in VIEWS ? ((params.get('ver') ?? '') as keyof typeof VIEWS) : '';
  const [kind, key] = chosen.split('\n');
  // The colours go to the collections, and what has none is grey.
  const own = data.groups.filter((g) => g.key && g.key !== 'fontes' && g.key !== 'fora');
  const colorOf = (g: string) => (g === 'fontes' ? '#dfe5ee' : g === 'fora' ? LINE : PALETTE[own.findIndex((x) => x.key === g)] ?? GREY);
  const count = (w: SupportWork, c = chapter) => (c ? w.counts[c] ?? 0 : w.citations);
  const work = kind === 'o' ? data.works.find((w) => w.key === key) : undefined;
  const group = kind === 'g' ? data.groups.find((g) => g.key === key) : undefined;
  const marked = kind === 'm' ? key : '';

  return (
    <>
      <div className="flex flex-wrap items-center gap-3 mb-3 text-xs text-muted">
        <select className="input max-w-md" aria-label={tr`Capítulo`} value={chapter} onChange={(e) => change({ cap: e.target.value, s: null })}><option value="">{tr`Toda a dissertação`}</option>{data.chapters.map((c) => <option key={c.key} value={c.key}>{cut(c.name, 70)}</option>)}</select>
        {data.options.length > 1 && <label className="inline-flex items-center gap-2">{tr`Dividir as obras pelo que está em`} <select className="input max-w-64" disabled={busy} value={data.divide} onChange={(e) => { const divide = e.target.value; run(async () => { await api.chooseDissertation({ divide }); await reload(); }); }}>{data.options.map((o) => <option key={o.key} value={o.key}>{o.name}</option>)}</select></label>}
      </div>
      <ErrorNote>{refused}</ErrorNote>
      <WithPanel panel={work ? <OneWork work={work} data={data} chapter={chapter} /> : group ? <OneGroup id={group.key} label={group.label} data={data} count={count} chapter={chapter} color={colorOf(group.key)} />
        : marked ? <Coded key={marked} chosen={marked} /> : <About data={data} />}>
        <div className="min-w-0">
          <section className="card p-4 mb-4">
            <h2 className="font-semibold mb-3">{tr`De onde vêm as citações`}</h2>
            {[...(data.chapters.length > 1 ? [{ key: '', name: tr`Toda a dissertação` }] : []), ...data.chapters].map((c) => {
              const parts = data.groups.map((g) => ({ ...g, n: data.works.filter((w) => w.group === g.key).reduce((n, w) => n + count(w, c.key), 0) }));
              const all = parts.reduce((n, p) => n + p.n, 0);
              return (
                <div key={c.key} className={`grid grid-cols-[minmax(90px,190px)_minmax(0,1fr)_34px] items-center gap-3 py-1 text-xs ${chapter && c.key !== chapter ? 'opacity-50' : ''}`}>
                  <button className="text-left hover:text-accent truncate" title={c.name} aria-pressed={c.key === chapter} onClick={() => change({ cap: c.key, s: null })}>{c.name}</button>
                  <span className="flex gap-0.5 h-5">
                    {!all && <span className="text-muted">{tr`nenhuma citação`}</span>}
                    {parts.map((p) => p.n > 0 && <button key={p.key} className="rounded-sm min-w-1" style={{ background: colorOf(p.key), flexGrow: p.n, flexBasis: 0, outline: group?.key === p.key ? '2px solid #fff' : undefined, border: p.key === 'fora' ? `1px solid ${MUTED}` : undefined }}
                      title={`${p.label}: ${times(p.n)}, ${percent(p.n, all)}`} aria-label={`${c.name}, ${p.label}: ${times(p.n)}, ${percent(p.n, all)}`} onClick={() => choose(`g\n${p.key}`)} />)}
                  </span>
                  <span className="text-right tabular-nums text-muted">{all}</span>
                </div>
              );
            })}
            <Legend data={data} count={count} colorOf={colorOf} chosen={group?.key} onPick={(g) => choose(`g\n${g}`)} />
          </section>
          <section className="card p-3">
            <div className="mb-2"><Tabs value={view} options={VIEWS} onChange={(v) => change({ ver: v || null, s: null })} /></div>
            {view === '' ? <Works data={data} count={count} colorOf={colorOf} open={work} part={!!chapter} onPick={(k) => choose(`o\n${k}`)} />
              : view === 'secoes' ? <Sections data={data} chapter={chapter} onPick={(k) => choose(`o\n${k}`)} /> : <Codes chapter={chapter} version={version} open={marked} onPick={(k) => choose(`m\n${k}`)} />}
          </section>
        </div>
      </WithPanel>
    </>
  );
}

type Count = (w: SupportWork) => number;

function Legend({ data, count, colorOf, chosen, onPick }: { data: Rests; count: Count; colorOf: (g: string) => string; chosen?: string; onPick: (g: string) => void }) {
  const all = data.works.reduce((n, w) => n + count(w), 0);
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 mt-3 text-xs">
      {data.groups.map((g) => (
        <button key={g.key} className={`inline-flex items-center gap-1.5 hover:text-white ${chosen === g.key ? 'text-white' : 'text-muted'}`} aria-pressed={chosen === g.key} onClick={() => onPick(g.key)}>
          <span className="w-2.5 h-2.5 rounded-sm" style={{ background: colorOf(g.key), border: g.key === 'fora' ? `1px solid ${MUTED}` : undefined }} />{g.label} <span className="tabular-nums">{percent(data.works.filter((w) => w.group === g.key).reduce((n, w) => n + count(w), 0), all)}</span>
        </button>
      ))}
    </div>
  );
}

function Works({ data, count, colorOf, open, part, onPick }: { data: Rests; count: Count; colorOf: (g: string) => string; open?: SupportWork; part: boolean; onPick: (key: string) => void }) {
  const [most, setMost] = useState(60);
  const rows = data.works.filter((w) => count(w) > 0).sort((a, b) => count(b) - count(a));
  const all = rows.reduce((n, w) => n + count(w), 0);
  const label = new Map(data.groups.map((g) => [g.key, g.label]));
  const sheet = (): Row[] => [
    [tr`Autor`, tr`Obra`, tr`Ano`, tr`Grupo`, tr`Onde está`, tr`Citações`, tr`% das citações`, tr`Aspas em toda a dissertação`, ...data.chapters.map((c) => c.name)],
    ...rows.map((w) => [w.author, w.title, w.year || null, label.get(w.group)!, w.place === 'here' ? tr`no Cotejo` : w.place === 'source' ? tr`fonte` : PLACES[w.place]!, count(w), Math.round((1000 * count(w)) / all) / 10, w.quotes, ...data.chapters.map((c) => w.counts[c.key] ?? 0)]),
  ];
  return (
    <>
      <div className="flex items-start gap-3 px-1.5 mb-2"><p className="text-xs text-muted flex-1">{tr`${times(rows.length, tr`obra ou fonte citada`, tr`obras e fontes citadas`)}, ${times(all)}. De um apud, conta a obra que você leu.`}</p><ExportCsv name={tr`em-que-se-apoia`} part={part} rows={sheet} /></div>
      <table className="w-full text-xs">
        <thead className="text-muted text-left"><tr><th className="p-1.5 font-normal">{tr`Obra`}</th><th className="p-1.5 font-normal text-right">{tr`Citações`}</th><th className="p-1.5 font-normal w-[26%]">{tr`Peso`}</th></tr></thead>
        <tbody>
          {rows.slice(0, most).map((w) => (
            <tr key={w.key} className={`border-t border-line hover:bg-raised ${w === open ? 'bg-raised' : ''}`}>
              <td className="p-1.5"><button className="text-left hover:text-accent flex gap-2" aria-pressed={w === open} onClick={() => onPick(w.key)}>
                <span className="w-2.5 h-2.5 rounded-sm shrink-0 mt-1" title={label.get(w.group)} style={{ background: colorOf(w.group), border: w.group === 'fora' ? `1px solid ${MUTED}` : undefined }} />
                <span><span className="block">{named(w, 120)}</span><span className="block text-muted">{[w.place !== 'source' && w.author, PLACES[w.place]].filter(Boolean).join(' · ')}</span></span></button></td>
              <td className="p-1.5 text-right tabular-nums">{count(w)}</td>
              <td className="p-1.5"><span className="flex items-center gap-2"><span className="flex-1 h-2 rounded-sm bg-raised"><span className="block h-2 rounded-sm" style={{ width: `${(100 * count(w)) / count(rows[0])}%`, background: colorOf(w.group), border: w.group === 'fora' ? `1px solid ${MUTED}` : undefined }} /></span><span className="w-8 text-right tabular-nums text-muted">{percent(count(w), all)}</span></span></td>
            </tr>
          ))}
        </tbody>
      </table>
      {rows.length > most && <button className="btn w-full mt-2" onClick={() => setMost(most + 100)}>{tr`Mostrar mais (${rows.length - most})`}</button>}
    </>
  );
}

const BARE = 300; // words without a citation from which it is worth a word

function Sections({ data, chapter, onPick }: { data: Rests; chapter: string; onPick: (key: string) => void }) {
  const rows = data.sections.filter((s) => !chapter || s.chapter === chapter);
  const names = new Map(data.chapters.map((c) => [c.key, c.name]));
  const of = new Map(data.works.map((w) => [w.key, w]));
  const sheet = (): Row[] => [
    [tr`Capítulo`, tr`Seção`, tr`Palavras`, tr`Citações`, tr`Obras`, tr`Mais citada`, tr`Citações da mais citada`],
    ...rows.map((s) => [names.get(s.chapter)!, s.name, s.words, s.citations, s.works, s.top ? `${of.get(s.top)!.author} ${named(of.get(s.top)!)}`.trim() : null, s.most]),
  ];
  return (
    <>
      <div className="flex items-start gap-3 px-1.5 mb-2"><p className="text-xs text-muted flex-1">{tr`Em laranja, a seção que tira metade ou mais das citações de uma obra só, com ao menos ${data.lean}, e a que passa de ${BARE} palavras sem citar ninguém.`}</p><ExportCsv name={tr`apoio-por-secao`} part={!!chapter} rows={sheet} /></div>
      <table className="w-full text-xs">
        <thead className="text-muted text-left"><tr><th className="p-1.5 font-normal">{tr`Seção`}</th><th className="p-1.5 font-normal text-right">{tr`Palavras`}</th><th className="p-1.5 font-normal text-right">{tr`Citações`}</th><th className="p-1.5 font-normal text-right">{tr`Obras`}</th><th className="p-1.5 font-normal">{tr`Mais citada`}</th></tr></thead>
        <tbody>
          {rows.map((s, i) => {
            const leans = s.citations >= data.lean && s.most * 2 >= s.citations;
            const bare = !s.citations && s.words >= BARE;
            const top = of.get(s.top);
            return (
              <tr key={i} className="border-t border-line">
                <td className="p-1.5">{s.name}{!chapter && names.get(s.chapter) !== s.name && <span className="block text-muted">{cut(names.get(s.chapter)!, 70)}</span>}</td>
                <td className="p-1.5 text-right tabular-nums text-muted">{many(s.words)}</td>
                <td className="p-1.5 text-right tabular-nums" style={bare ? { color: ORANGE } : undefined}>{s.citations}</td>
                <td className="p-1.5 text-right tabular-nums">{s.works}</td>
                <td className="p-1.5" style={leans ? { color: ORANGE } : undefined}>{top && s.most > 1 ? <button className="text-left hover:text-accent" onClick={() => onPick(top.key)}>{tr`${brief(top)}, ${s.most} de ${s.citations} (${percent(s.most, s.citations)})`}</button> : <span className="text-muted">{s.citations ? tr`nenhuma se repete` : '–'}</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </>
  );
}

// --------------------------------------------------------------------------- coded and not used

function Codes({ chapter, version, open, onPick }: { chapter: string; version: string; open: string; onPick: (key: string) => void }) {
  const { change } = useMap();
  const limit = useCodeLimit();
  const { data, error } = useData(() => (limit.code ? api.dissertationCodes(limit, chapter) : Promise.resolve(null)), [codeKey(limit), chapter, version]);
  const sheet = (): Row[] => [[tr`Obra`, tr`Destaques ainda não usados`, tr`Destaques usados`, tr`Citações da obra`], ...(data?.works ?? []).map((w) => [fullWork(w), w.left.length, w.used.length, w.cited])];
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-1.5 mb-2">
        <CodeSelect value={limit} empty={tr`Escolha o tema do capítulo…`} onChange={(codes) => change({ ...codeParams(codes), s: null })} />
        {data && data.works.length > 0 && <span className="ml-auto"><ExportCsv name={tr`codificado-e-nao-usado`} part={!!chapter} rows={sheet} /></span>}
      </div>
      {!limit.code ? <p className="text-muted p-2">{tr`Escolha um ou mais códigos para ver o que você já destacou sobre o tema e ${chapter ? tr`este capítulo` : tr`a dissertação`} ainda não usou.`}</p>
        : !data ? <Loading error={error} /> : !data.total ? <p className="text-muted p-2">{tr`Nenhum destaque com estes códigos.`}</p> : (
          <>
            <p className="text-xs text-muted px-1.5 mb-2">{tr`${data.used} de ${times(data.total, tr`destaque`, tr`destaques`)} já ${data.used === 1 ? tr`usado` : tr`usados`}. Um destaque conta como usado quando o texto cita a página dele ou traz as suas palavras entre aspas.`}</p>
            <table className="w-full text-xs">
              <thead className="text-muted text-left"><tr><th className="p-1.5 font-normal">{tr`Obra`}</th><th className="p-1.5 font-normal text-right">{tr`Não usados`}</th><th className="p-1.5 font-normal text-right">{tr`Usados`}</th><th className="p-1.5 font-normal text-right">{tr`Citações`}</th></tr></thead>
              <tbody>
                {data.works.map((w) => {
                  const cell = (what: 'left' | 'used') => (w[what].length ? <button className="link tabular-nums" aria-pressed={open === `${what}|${w.id}|${w[what].join(',')}`} onClick={() => onPick(`${what}|${w.id}|${w[what].join(',')}`)}>{w[what].length}</button> : <span className="text-muted">0</span>);
                  return <tr key={w.id} className="border-t border-line"><td className="p-1.5"><span className="block">{cut(w.title, 110)} ({yearLabel(w.year)})</span><span className="block text-muted">{w.author || tr`Sem autor`}</span></td><td className="p-1.5 text-right">{cell('left')}</td><td className="p-1.5 text-right">{cell('used')}</td><td className="p-1.5 text-right tabular-nums">{w.cited || <span className="text-muted">{tr`nenhuma`}</span>}</td></tr>;
                })}
              </tbody>
            </table>
          </>
        )}
    </>
  );
}

function Coded({ chosen }: { chosen: string }) {
  const [what, , ids] = chosen.split('|');
  return <Marks title={what === 'left' ? tr`Codificado e ainda não usado` : tr`Já usado no texto`} ids={ids.split(',').map(Number)} />;
}

// --------------------------------------------------------------------------- what was chosen

function OneWork({ work: w, data, chapter }: { work: SupportWork; data: Rests; chapter: string }) {
  const { choose } = useMap();
  const places = w.places.filter((p) => !chapter || p.chapter === chapter);
  return (
    <>
      <button className="btn float-right ml-2" onClick={() => choose(null)}>{tr`Fechar`}</button>
      <h2 className="title">{named(w, 200)}</h2>
      <p className="text-muted text-xs mt-1">{[w.place !== 'source' && w.author, times(places.length), !chapter && w.quotes > 0 && tr`${w.quotes} entre aspas`, PLACES[w.place]].filter(Boolean).join(' · ')}{w.work_id && <> · <a className="link" href={href('leitor', w.work_id)}>{tr`abrir`}</a></>}</p>
      <ByChapter places={places} chapters={data.chapters} />
    </>
  );
}

function OneGroup({ id, label, data, count, chapter, color }: { id: string; label: string; data: Rests; count: Count; chapter: string; color: string }) {
  const { choose } = useMap();
  const used = data.works.filter((w) => w.group === id && count(w)).sort((a, b) => count(b) - count(a));
  const left = data.unused.find((g) => g.key === id);
  return (
    <>
      <button className="btn float-right ml-2" onClick={() => choose(null)}>{tr`Fechar`}</button>
      <h2 className="title flex items-center gap-2"><span className="w-3 h-3 rounded-sm shrink-0" style={{ background: color }} />{label}</h2>
      <p className="text-muted text-xs mt-1">{tr`${times(used.reduce((n, w) => n + count(w), 0))} de ${times(used.length, id === 'fontes' ? tr`fonte` : tr`obra`, id === 'fontes' ? tr`fontes` : tr`obras`)}${chapter ? tr`, neste capítulo` : ''}`}</p>
      <ul className="mt-3 text-xs">{used.map((w) => <li key={w.key} className="border-t border-line"><button className="row flex w-full gap-3 text-left py-1.5 px-1 rounded-none" onClick={() => choose(`o\n${w.key}`)}><span className="flex-1">{w.place !== 'source' && w.author && <span className="text-muted">{surname(w.author.split(';')[0])}, </span>}{named(w, 100)}</span><span className="tabular-nums">{count(w)}</span></button></li>)}</ul>
      {left && left.works.length > 0 && (
        <details className="mt-5 text-xs">
          <summary className="font-semibold">{tr`Desta coleção, ${left.works.length} de ${left.total} obras ainda não são citadas na dissertação`}</summary>
          <ul className="mt-2">{left.works.map((w) => <li key={w.id} className="border-t border-line py-1.5"><a className="hover:text-accent" href={href('leitor', w.id)}><span className="text-muted">{surname(w.author)}, </span>{cut(w.title, 110)} ({yearLabel(w.year)})</a></li>)}</ul>
        </details>
      )}
    </>
  );
}

function About({ data }: { data: Rests }) {
  return (
    <>
      <h2 className="title mb-2">{tr`Em que o texto se apoia`}</h2>
      <p className="text-xs text-muted">{tr`Clique em uma cor para ver as obras dela e as que a coleção tem e você ainda não citou. Clique em uma obra para ler onde é citada.`}</p>
      <p className="text-xs text-muted mt-2">{tr`Os grupos são as suas coleções do Zotero. Uma obra que está em duas aparece em um grupo com o nome das duas, para que a soma dê o total.`}</p>
      <p className="text-xs text-muted mt-2">{tr`Contam as citações por autor e data e as das notas, com os Ibidem. Uma obra muito citada não é um defeito: a pergunta é se você quis que ela sustentasse a seção.`}</p>
      {data.groups.some((g) => g.key === 'fora') && <p className="text-xs text-muted mt-2"><strong>{tr`Fora do Cotejo`}</strong> {tr`são as obras que estão só no Zotero ou só na sua lista de referências, e por isso não têm coleção aqui.`}</p>}
      {!data.zotero && <p className="text-xs mt-2">{tr`Não consegui ler o Zotero, então algumas obras podem aparecer como ausentes.`}</p>}
    </>
  );
}
