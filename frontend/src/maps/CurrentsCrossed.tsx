import { api } from '../api';
import { Row } from '../csv';
import { tr, trn } from '../lang';
import { href } from '../route';
import { CurrentNode, CurrentsCrossed as Crossed, yearLabel } from '../types';
import { Empty, fileName, Loading, useData } from '../ui';
import { BLUE, Checked, cut, ExportCsv, isLimited, ORANGE, Passages, scopeKey, times, useEscape, useMap, useScope, WithPanel } from './shared';

type Work = Crossed['works'][number];
type Person = Work['sides'][number][number];
type View = 'duas' | 'a' | 'b';
const COLORS = [BLUE, ORANGE];

const flat = (nodes: CurrentNode[], level = 0): { node: CurrentNode; level: number }[] => nodes.flatMap((node) => [{ node, level }, ...flat(node.children, level + 1)]);
const idsOf = (people: Person[]) => people.flatMap((p) => p.sources.flatMap((s) => s.ids));
const authors = (n: number) => times(n, tr`autor`, tr`autores`);

/** Two currents, and which works cite authors of both. */
export function CurrentsCrossed() {
  const { params, change } = useMap();
  const { data, error } = useData(api.currents, []);
  if (!data) return <Loading error={error} />;
  const all = flat(data);
  const some = all.filter(({ node }) => node.authors);
  if (some.length < 2) {
    return <Empty title={tr`Faltam correntes para cruzar`}>{tr`Crie duas em`} <a className="link" href={href('mapas', 'correntes')}>{tr`Correntes`}</a> {tr`e ponha nelas os autores. Serve qualquer autor citado, mesmo sem obra no acervo.`}</Empty>;
  }
  const asked = (key: string) => all.find(({ node }) => node.id === Number(params.get(key)))?.node.id;
  const a = asked('ca') ?? some.find(({ node }) => node.id !== asked('cb'))!.node.id;
  const b = asked('cb') ?? some.find(({ node }) => node.id !== a)!.node.id;
  const picker = (key: 'ca' | 'cb', value: number, label: string) => (
    <label className="inline-flex items-center gap-2">
      <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: COLORS[key === 'ca' ? 0 : 1] }} />
      <select className="input max-w-72" aria-label={label} value={value} onChange={(e) => change({ ca: a, cb: b, [key]: e.target.value, s: null })}>
        {all.map(({ node, level }) => <option key={node.id} value={node.id}>{'\u00a0\u00a0\u00a0'.repeat(level)}{node.name} ({node.authors})</option>)}
      </select>
    </label>
  );
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 mb-4 text-muted">{trn`Quem cita ${picker('ca', a, tr`Primeira corrente`)} e ${picker('cb', b, tr`Segunda corrente`)}`} <a className="link text-xs ml-2" href={href('mapas', 'correntes', { corrente: a })}>{tr`Editar correntes`}</a></div>
      {a === b ? <Empty title={tr`Escolha duas correntes diferentes`} /> : <Between key={`${a}|${b}`} a={a} b={b} />}
    </>
  );
}

function Between({ a, b }: { a: number; b: number }) {
  const scope = useScope();
  const { params, chosen, choose, change } = useMap();
  const { data, error } = useData(() => api.crossCurrents(a, b, scope), [a, b, scopeKey(scope)]);
  useEscape(() => chosen && choose(null));
  if (!data) return <Loading error={error} />;
  const [first, second] = data.currents;
  const empty = data.currents.find((c) => !c.authors);
  if (empty) return <Empty title={tr`“${empty.name}” não tem autores só dela`}>{data.in_both.length ? tr`Todos os autores estão nas duas correntes, e por isso não distinguem uma da outra. Escolha uma que não esteja dentro da outra.` : <>{tr`Ponha autores nela em`} <a className="link" href={href('mapas', 'correntes', { corrente: empty.id })}>{tr`Correntes`}</a>.</>}</Empty>;
  if (!data.works.length) return <Empty title={tr`Nenhuma obra cita estas correntes`}>{isLimited(scope) || scope.current || scope.year_from || scope.year_to ? tr`Nenhuma citação delas passa pelos filtros escolhidos acima.` : tr`Nenhuma obra lida cita autores de uma ou da outra.`}</Empty>;

  const lists: Record<View, Work[]> = {
    duas: data.works.filter((w) => w.sides[0].length && w.sides[1].length), a: data.works.filter((w) => !w.sides[1].length), b: data.works.filter((w) => !w.sides[0].length),
  };
  const labels: Record<View, string> = { duas: tr`Citam as duas`, a: tr`Só ${first.name}`, b: tr`Só ${second.name}` };
  const view = (params.get('v') ?? 'duas') in lists ? ((params.get('v') ?? 'duas') as View) : 'duas';
  const shown = lists[view];
  const [workId, side, name] = chosen.split('\n');
  const open = data.works.find((w) => String(w.id) === workId);
  const person = side === 'perto' ? undefined : open?.sides[Number(side)]?.find((p) => p.name === name);

  /** A line for each work cited, so that it can be counted in any way. */
  const sheet = (): Row[] => [
    [tr`Autor que cita`, tr`Obra que cita`, tr`Ano de quem cita`, tr`Corrente`, tr`Autor citado`, tr`Obra citada`, tr`Ano da citada`, tr`Citações`],
    ...shown.flatMap((w) => w.sides.flatMap((people, i) => people.flatMap((p) => p.sources.map((s) => [w.author, w.title, w.year || null, data.currents[i].name, p.name, s.title, s.year || null, s.ids.length])))),
  ];

  return (
    <WithPanel panel={!open ? <About data={data} /> : person ? <Passages title={person.name} note={tr`em ${cut(open.title, 80)}`} ids={idsOf([person])} onBack={() => choose(workId)} back={tr`Voltar`} />
      : side === 'perto' && open.near.places ? <Passages title={tr`Onde a obra junta as duas`} note={cut(open.title, 80)} ids={open.near.ids} onBack={() => choose(workId)} back={tr`Voltar`} />
        : <OneWork work={open} data={data} onPick={(rest) => choose(`${open.id}\n${rest}`)} onClose={() => choose(null)} />}>
      <section className="card p-3 min-w-0">
        <div role="tablist" className="flex flex-wrap gap-1 mb-2">
          {(Object.keys(lists) as View[]).map((v) => <button key={v} role="tab" aria-selected={v === view} className="tab" onClick={() => change({ v: v === 'duas' ? null : v, s: null })}>{labels[v]} <span className="text-xs">{lists[v].length}</span></button>)}
        </div>
        <div className="flex items-start gap-3 px-1.5 mb-2">
          <p className="text-xs text-muted flex-1">{tr`${view === 'duas' ? tr`Primeiro, as que citam mais autores dos dois lados.` : tr`Não citam nenhum autor da outra corrente.`} Quem cita a si mesmo não conta.`}</p>
          {shown.length > 0 && <ExportCsv name={tr`cruzar-${fileName(first.name)}-${fileName(second.name)}`} part={view !== 'duas'} rows={sheet} />}
        </div>
        {!shown.length ? <p className="text-muted p-2">{view === 'duas' ? tr`Nenhuma das ${data.read} obras lidas cita autores das duas correntes.` : tr`Nenhuma.`}</p> : (
          <table className="w-full text-xs">
            <thead className="text-muted text-left">
              <tr>
                <th className="p-1.5 font-normal">{tr`Obra que cita`}</th>
                {data.currents.map((c, i) => (view === 'duas' || (view === 'a' ? 0 : 1) === i) && <th key={c.id} className="p-1.5 font-normal text-right max-w-32">{tr`Autores de ${c.name}`}</th>)}
                {view === 'duas' && <><th className="p-1.5 font-normal w-28">{tr`Equilíbrio`}</th><th className="p-1.5 font-normal text-right" title={tr`Páginas em que a obra cita as duas correntes. No EPUB, notas`}>{tr`Lugares em comum`}</th></>}
                <th className="p-1.5 font-normal text-right">{tr`Citações`}</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((w) => {
                const [x, y] = w.sides.map((s) => s.length);
                return (
                  <tr key={w.id} className={`border-t border-line hover:bg-raised ${w === open ? 'bg-raised' : ''}`}>
                    <td className="p-1.5"><button className="text-left hover:text-accent" aria-pressed={w === open} onClick={() => choose(String(w.id))}>
                      <span className="block">{cut(w.title, 130)} ({yearLabel(w.year)})</span>
                      <span className="block text-muted">{w.author || tr`Sem autor`}{w.wrote.some(Boolean) && tr`, de ${data.currents.filter((_, i) => w.wrote[i]).map((c) => c.name).join(tr` e `)}`}</span>
                    </button></td>
                    {[x, y].map((n, i) => (view === 'duas' || (view === 'a' ? 0 : 1) === i) && <td key={i} className="p-1.5 text-right tabular-nums">{n} <span className="text-muted">{tr`de ${data.currents[i].authors}`}</span></td>)}
                    {view === 'duas' && (
                      <>
                        <td className="p-1.5"><span className="flex gap-0.5 h-2" role="img" aria-label={tr`${authors(x)} de uma e ${authors(y)} da outra`}>{[x, y].map((n, i) => <span key={i} className="rounded-sm" style={{ background: COLORS[i], flexGrow: n, flexBasis: 0 }} />)}</span></td>
                        <td className="p-1.5 text-right tabular-nums">{w.near.places || <span className="text-muted">0</span>}</td>
                      </>
                    )}
                    <td className="p-1.5 text-right tabular-nums text-muted">{idsOf(w.sides.flat()).length}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <Checked of={data.reviewed} className="px-1.5 mt-2" />
      </section>
    </WithPanel>
  );
}

/** Whom a work cites of each current, and which works of theirs. */
function OneWork({ work, data, onPick, onClose }: { work: Work; data: Crossed; onPick: (rest: string) => void; onClose: () => void }) {
  return (
    <>
      <button className="btn float-right ml-2" onClick={onClose}>{tr`Fechar`}</button>
      <h2 className="title">{cut(work.title, 200)}</h2>
      <p className="text-muted text-xs mt-1">{[work.author, yearLabel(work.year)].filter(Boolean).join(', ')} · <a className="link" href={href('biblioteca', work.id)}>{tr`ficha`}</a></p>
      {work.near.places > 0 && <button className="btn w-full mt-3" onClick={() => onPick('perto')}>{tr`Ler onde cita as duas juntas (${times(work.near.places, tr`lugar`, tr`lugares`)})`}</button>}
      {data.currents.map((c, i) => (
        <section key={c.id} className="mt-4">
          <h3 className="font-semibold flex items-center gap-2"><span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: COLORS[i] }} />{c.name}</h3>
          {!work.sides[i].length && <p className="text-xs text-muted mt-1">{tr`Não cita ninguém desta corrente.`}</p>}
          {work.sides[i].map((p) => (
            <div key={p.name} className="mt-2">
              <button className="link text-left" onClick={() => onPick(`${i}\n${p.name}`)}>{p.name}</button> <span className="text-xs text-muted">{times(idsOf([p]).length)}</span>
              <ul className="text-xs text-muted">{p.sources.map((s) => <li key={s.key} className="pl-3">{cut(s.title, 110)}{s.year && !s.title.includes(String(s.year)) ? ` (${s.year})` : ''}{s.ids.length > 1 && ` · ${s.ids.length}`}</li>)}</ul>
            </div>
          ))}
        </section>
      ))}
    </>
  );
}

function About({ data }: { data: Crossed }) {
  const none = data.read - data.works.length;
  return (
    <>
      <h2 className="title mb-2">{tr`Quem lê as duas`}</h2>
      <p className="text-xs text-muted">{tr`Escolha uma obra para ver quem ela cita de cada corrente e ler os trechos.`}</p>
      <p className="text-xs text-muted mt-2">{none ? tr`Das ${data.read} obras com citações lidas, ${none} não ${none === 1 ? tr`cita` : tr`citam`} nenhuma das duas.` : tr`Todas as ${data.read} obras com citações lidas citam ao menos uma.`}</p>
      {data.currents.map((c) => c.uncited.length > 0 && <p key={c.id} className="text-xs text-muted mt-2">{tr`De ${c.name}, ninguém aqui cita ${c.uncited.join(', ')}.`}</p>)}
      {data.in_both.length > 0 && <p className="text-xs text-muted mt-2">{data.in_both.length === 1 ? tr`Está nas duas correntes, e por isso não conta` : tr`Estão nas duas correntes, e por isso não contam`}: {data.in_both.join(', ')}.</p>}
      <p className="text-xs text-muted mt-2">{tr`O autor é reconhecido pelo nome, nas várias formas em que aparece. Uma citação que só traz o sobrenome fica de fora, porque pode ser de outra pessoa. O resultado depende de quem você pôs em cada corrente.`}</p>
    </>
  );
}
