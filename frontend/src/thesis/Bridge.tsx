import { ReactNode } from 'react';
import { api } from '../api';
import { listed, Row as CsvRow } from '../csv';
import { Checked, CitationFilters, citationKey, cut, ExportCsv, fullWork, isLimited, Passages, shortWork, times, useCitationLimit, useEscape, useMap, WithPanel } from '../maps/shared';
import { Bridge as Comparison, CitationLimit, CitedWork, MapFilters } from '../types';
import { Empty, fileName, Loading, useData } from '../ui';

type Collection = MapFilters['collections'][number];
const VIEWS = { comum: 'Citadas pelas duas', a: 'Só a primeira', b: 'Só a segunda', autores: 'Autores em comum', diretas: 'Uma cita a outra' };
type View = keyof typeof VIEWS;

/** The collections of the Brazilian and of the American historiography, when their names tell. */
const guess = (collections: Collection[], place: RegExp) => {
  const named = collections.filter((c) => c.works > 1 && place.test(c.name));
  return (named.find((c) => /historiografia/i.test(c.name)) ?? named.sort((x, y) => y.works - x.works)[0])?.key ?? '';
};

/** Two collections: what both cite, what only one does, and who is read on both sides. */
export function Bridge() {
  const { data: filters, error } = useData(api.mapFilters, []);
  const { params, change } = useMap();
  const limit = useCitationLimit();
  if (!filters) return <Loading error={error} />;
  if (filters.collections.length < 2) return <Empty title="Ainda não há coleções para comparar">Importe do Zotero as coleções das duas historiografias, ou sincronize, e elas aparecem aqui.</Empty>;
  const a = params.get('a') ?? guess(filters.collections, /\b(br|brasil|brasileira)\b/i);
  const b = params.get('b') ?? guess(filters.collections, /\b(eua|usa|estados unidos|americana)\b/i);
  const picker = (key: 'a' | 'b', value: string, label: string) => (
    <select className="input max-w-72" aria-label={label} value={value} onChange={(e) => change({ a, b, [key]: e.target.value, s: null })}>
      <option value="" disabled>Escolha uma coleção…</option>
      {filters.collections.map((c) => <option key={c.key} value={c.key}>{'\u00a0\u00a0\u00a0'.repeat(c.level)}{c.name} ({c.works})</option>)}
    </select>
  );
  const name = (key: string) => filters.collections.find((c) => c.key === key)?.name ?? '';
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 mb-4 text-muted">{picker('a', a, 'Primeira coleção')} e {picker('b', b, 'Segunda coleção')} <CitationFilters /></div>
      {!a || !b ? <Empty title="Escolha duas coleções">A comparação mostra o que as duas citam, o que só uma cita e que autores são lidos dos dois lados.</Empty>
        : a === b ? <Empty title="Escolha duas coleções diferentes" /> : <Between key={`${a}${b}|${citationKey(limit)}`} a={a} b={b} limit={limit} names={[name(a), name(b)]} />}
    </>
  );
}

function Between({ a, b, limit, names }: { a: string; b: string; limit: CitationLimit; names: [string, string] }) {
  const { data, error } = useData(() => api.bridge(a, b, limit), [a, b, citationKey(limit)]);
  const { params, chosen, choose, change } = useMap();
  useEscape(() => chosen && choose(null));
  const view = (params.get('v') ?? 'comum') as View;
  if (!data) return <Loading error={error} />;
  if (!data.a.read || !data.b.read) return <Empty title="Uma das coleções não tem citações lidas">A comparação parte das citações. Importe as obras dela com o PDF, ou espere a leitura terminar.</Empty>;
  if (isLimited(limit) && (!data.a.counted || !data.b.counted)) return <Empty title="Estes filtros não chegam às duas coleções">{!data.a.counted && !data.b.counted ? 'Nas duas' : `Em ${names[data.a.counted ? 1 : 0]}`}, nenhuma citação passa pelos filtros escolhidos acima. Confira ou codifique trechos dos dois lados, ou mude a escolha.</Empty>;
  const totals: Record<View, number> = { comum: data.all_shared, a: data.only[0].total, b: data.only[1].total, autores: data.all_authors, diretas: data.links.length };
  const labels: Record<View, string> = { ...VIEWS, a: `Só ${names[0]}`, b: `Só ${names[1]}` };
  const rows = rowsOf(data, view);
  const open = rows.find((r) => r.key === chosen);
  const sheet = async () => sheetOf(totals[view] > rows.length ? await api.bridge(a, b, limit, true) : data, view, names);

  return (
    <>
      <p className="text-xs text-muted mb-3">
        {times(data.a.read, 'obra lida', 'obras lidas')} em {names[0]} e {data.b.read} em {names[1]}.
        {data.in_both.length > 0 && <> {data.in_both.length === 1 ? 'Ficou fora a que está nas duas' : `Ficaram fora ${data.in_both.length} que estão nas duas`}: {data.in_both.map((w) => cut(w.title, 60)).join('; ')}.</>}
      </p>
      <WithPanel panel={open ? <Passages title={open.title} note={open.note} ids={open.ids} onBack={() => choose(null)} /> : <p className="text-muted">Escolha uma linha para ler o que cada obra diz ali.</p>}>
        <section className="card p-3 min-w-0">
          <div role="tablist" className="flex flex-wrap gap-1 mb-2">
            {(Object.keys(VIEWS) as View[]).map((v) => (
              <button key={v} role="tab" aria-selected={v === view} className="tab" onClick={() => change({ v, s: null })}>{labels[v]} <span className="text-xs">{totals[v]}</span></button>
            ))}
          </div>
          <div className="flex items-start gap-3 px-1.5 mb-2">
            <p className="text-xs text-muted flex-1">{EXPLAINED[view]}{totals[view] > rows.length && ` Aparecem as ${rows.length} primeiras.`}</p>
            {rows.length > 0 && <ExportCsv name={`ponte-${view === 'a' || view === 'b' ? `so-${fileName(names[view === 'a' ? 0 : 1])}` : fileName(VIEWS[view])}`} rows={sheet} />}
          </div>
          {!rows.length ? <p className="text-muted p-2">Nenhuma.</p> : (
            <table className="w-full text-xs">
              <thead className="text-muted text-left">
                <tr>
                  <th className="p-1.5 font-normal">{view === 'autores' ? 'Autor' : view === 'diretas' ? 'Quem cita e quem é citado' : 'Obra citada'}</th>
                  {view === 'comum' || view === 'autores' ? names.map((n) => <th key={n} className="p-1.5 font-normal text-right max-w-32">Obras de {n}</th>) : view !== 'diretas' && <th className="p-1.5 font-normal text-right">Obras que citam</th>}
                  <th className="p-1.5 font-normal text-right">Citações</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key} className={`border-t border-line hover:bg-raised ${r.key === chosen ? 'bg-raised' : ''}`}>
                    <td className="p-1.5"><button className="text-left hover:text-accent" aria-pressed={r.key === chosen} onClick={() => choose(r.key)}>{r.label}</button></td>
                    {r.counts.map((n, i) => <td key={i} className="p-1.5 text-right tabular-nums">{n}</td>)}
                    <td className="p-1.5 text-right tabular-nums text-muted">{r.ids.length}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <Checked of={data.reviewed} className="px-1.5 mt-2" />
        </section>
      </WithPanel>
    </>
  );
}

const EXPLAINED: Record<View, string> = {
  comum: 'Primeiro, as citadas por mais obras dos dois lados.',
  a: 'Citadas por duas ou mais obras da primeira coleção e por nenhuma da segunda.',
  b: 'Citadas por duas ou mais obras da segunda coleção e por nenhuma da primeira.',
  autores: 'Lidos dos dois lados, mesmo que por livros diferentes.',
  diretas: 'Quando uma obra de uma coleção cita uma obra da outra.',
};

/** What a tab shows, with the names of the works that cite. */
function sheetOf(data: Comparison, view: View, names: [string, string]): CsvRow[] {
  const works = new Map(data.works.map((w) => [w.id, w]));
  const say = (ids: number[]) => listed(ids.map((id) => fullWork(works.get(id)!)));
  if (view === 'diretas') {
    return [
      ['Coleção de quem cita', 'Autor que cita', 'Obra que cita', 'Ano de quem cita', 'Autor citado', 'Obra citada', 'Ano da citada', 'Citações'],
      ...data.links.map((l) => [names[l.from_a ? 0 : 1], ...[l.source, l.target].map((id) => works.get(id)!).flatMap((w) => [w.author, w.title, w.year || null]), l.ids.length]),
    ];
  }
  if (view === 'a' || view === 'b') {
    return [['Autor', 'Título', 'Ano', 'Obras que citam', 'Citações', 'Quem cita'], ...data.only[view === 'a' ? 0 : 1].sources.map((s) => [s.author, s.title, s.year || null, s.works, s.ids.length, say(s.citing)])];
  }
  const sides = (citing: number[]) => [true, false].map((first) => say(citing.filter((id) => works.get(id)!.in_a === first)));
  const counts = [...names.map((n) => `Obras de ${n}`), 'Citações', ...names.map((n) => `Quem cita em ${n}`)];
  return view === 'autores' ? [['Autor', 'Títulos citados', ...counts], ...data.authors.map((p) => [p.name, p.titles, p.a, p.b, p.ids.length, ...sides(p.citing)])]
    : [['Autor', 'Título', 'Ano', ...counts], ...data.shared.map((s) => [s.author, s.title, s.year || null, s.a, s.b, s.ids.length, ...sides(s.citing)])];
}

interface Row { key: string; title: string; note?: string; label: ReactNode; counts: number[]; ids: number[] }

function rowsOf(data: Comparison, view: View): Row[] {
  if (view === 'autores') return data.authors.map((p) => ({ key: p.key, title: p.name, note: times(p.titles, 'título', 'títulos'), label: <>{p.name} <span className="text-muted">· {times(p.titles, 'título', 'títulos')}</span></>, counts: [p.a, p.b], ids: p.ids }));
  if (view === 'diretas') {
    const works = new Map(data.works.map((w) => [w.id, w]));
    return data.links.map((l) => {
      const [from, to] = [works.get(l.source)!, works.get(l.target)!];
      return { key: `l${l.source}-${l.target}`, title: `${shortWork(from)} cita ${shortWork(to)}`, label: <>{shortWork(from)} <span className="text-muted">cita</span> {to.title} ({shortWork(to)})</>, counts: [], ids: l.ids };
    });
  }
  const sources: (CitedWork & { counts: number[] })[] = view === 'comum' ? data.shared.map((s) => ({ ...s, counts: [s.a, s.b] }))
    : data.only[view === 'a' ? 0 : 1].sources.map((s) => ({ ...s, counts: [s.works] }));
  return sources.map((s) => ({
    key: s.key, title: s.title, note: s.author, ids: s.ids, counts: s.counts,
    label: <><span className="block">{cut(s.title, 130)}{s.year ? ` (${s.year})` : ''}</span><span className="block text-muted">{s.author}</span></>,
  }));
}
