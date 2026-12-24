import { useMemo, useState } from 'react';
import { api } from '../api';
import { fold } from '../codes/shared';
import { listed, Row } from '../csv';
import { tr } from '../lang';
import { href } from '../route';
import { ApudMap, ApudSource, SOURCE_KINDS } from '../types';
import { Empty, Loading, Tabs, useData } from '../ui';
import { Checked, cut, ExportCsv, fullWork, Passages, scopeKey, times, useEscape, useMap, useScope, WithPanel } from './shared';

const BY = { original: tr`Pelo original`, via: tr`Por onde foi lido` };
type By = keyof typeof BY;
const KINDS = { '': tr`Obras e documentos`, obras: tr`Só obras`, documentos: tr`Só fontes primárias` };
const FIRST = 60;

type Pair = ApudMap['pairs'][number];
/** What is listed: an original with the works it was read in, or one of these with the originals. */
interface Group { source: ApudSource; pairs: { other: ApudSource; pair: Pair }[]; works: number; ids: number[] }

const has = (s: ApudSource) => s.where === 'library' || s.where === 'zotero' || s.where === 'record';
/** A document is known by what the citation says of it; a work, by its title. */
const named = (s: ApudSource) => `${s.title || s.author}${s.kind === 'work' && s.year && !s.title.includes(String(s.year)) ? ` (${s.year})` : ''}`;
/** Empty when the title already says it: a work known only by its author is `Mendes (2004)`. */
const whose = (s: ApudSource) => (s.title.startsWith(s.author) ? '' : s.author);

const PLACES: Record<ApudSource['where'], string> = { library: tr`No acervo`, record: tr`No acervo, sem arquivo`, zotero: tr`No Zotero`, '': tr`Fora do acervo` };

/** Whether the user has it, and the way to it. */
function Where({ of: s }: { of: ApudSource }) {
  const pill = 'inline-block rounded border px-1.5 py-px text-[11px] whitespace-nowrap';
  if (s.kind !== 'work') return <span className={`${pill} border-line text-muted`}>{SOURCE_KINDS[s.kind]?.label ?? tr`Fonte primária`}</span>;
  if (s.where === 'library') return <a className={`${pill} border-[#1d5fb8] bg-[#1d5fb8] text-white hover:bg-[#2370cd]`} href={href('leitor', s.work_id)} title={tr`Abrir no Leitor`}>{PLACES.library}</a>;
  if (s.where === 'record') return <a className={`${pill} border-accent text-accent hover:bg-raised`} href={href('biblioteca', s.work_id)} title={tr`A ficha está aqui, sem o arquivo`}>{PLACES.record}</a>;
  if (s.where === 'zotero') return <a className={`${pill} border-accent text-accent hover:bg-raised`} href={`zotero://select/library/items/${s.zotero_key}`} title={tr`Mostrar no Zotero`}>{PLACES.zotero}</a>;
  return <span className={`${pill} border-dashed border-line text-muted`}>{PLACES['']}</span>;
}

/** What is cited at second hand, through which work, and whether the original is at hand. */
export function Apud() {
  const scope = useScope();
  const { data, error } = useData(() => api.apud(scope), [scopeKey(scope)]);
  if (!data) return <Loading error={error} />;
  if (!data.total) return <Empty title={tr`Nenhuma citação de segunda mão`}>{tr`Entre as citações que os filtros deixam não há nenhuma com “apud”, “citado em” ou “quoted in”.`}</Empty>;
  return <List data={data} />;
}

function List({ data }: { data: ApudMap }) {
  const { params, change, chosen, choose } = useMap();
  const by: By = params.get('por') === 'via' ? 'via' : 'original';
  const kind = (params.get('tipo') ?? '') as keyof typeof KINDS;
  const mine = !!params.get('tenho');
  const [typed, setTyped] = useState('');
  const [shown, setShown] = useState(FIRST);
  useEscape(() => chosen && choose(null));
  const available = data.originals.filter(has).length;

  const groups = useMemo(() => {
    const words = fold(typed).split(/\s+/).filter(Boolean);
    const found = new Map<string, Group>();
    for (const pair of data.pairs) {
      const [original, via] = [data.originals[pair.original], data.vias[pair.via]];
      if ((mine && !has(original)) || (kind && (kind === 'obras') !== (original.kind === 'work'))) continue;
      const text = fold([original, via].flatMap((s) => [s.author, s.title, s.year || '']).join(' '));
      if (!words.every((w) => text.includes(w))) continue;
      const [source, other] = by === 'original' ? [original, via] : [via, original];
      const g = found.get(source.key) ?? { source, pairs: [], works: 0, ids: [] };
      g.pairs.push({ other, pair });
      g.ids.push(...pair.ids);
      found.set(source.key, g);
    }
    for (const g of found.values()) g.works = new Set(g.pairs.flatMap((p) => p.pair.works)).size;
    return [...found.values()].sort((a, b) => b.works - a.works || b.ids.length - a.ids.length);
  }, [data, by, kind, mine, typed]);

  /** One row for each original and work it was read in, in the order of the screen. */
  const sheet = (): Row[] => {
    const names = new Map(data.works.map((w) => [w.id, fullWork(w)]));
    const say = (s: ApudSource) => [SOURCE_KINDS[s.kind]?.label ?? tr`Fonte primária`, s.author, s.title, s.year || null, s.kind === 'work' ? PLACES[s.where] : null];
    const columns = (of: string) => [tr`Tipo`, tr`Autor`, tr`Título`, tr`Ano`, tr`Onde está`].map((c) => `${c} (${of})`);
    return [
      [...columns('original'), ...columns(tr`lido em`), tr`Obras que citam`, tr`Citações`, tr`Quem cita`],
      ...groups.flatMap((g) => g.pairs.map(({ pair }) => [...say(data.originals[pair.original]), ...say(data.vias[pair.via]), pair.works.length, pair.ids.length, listed(pair.works.map((w) => names.get(w)!))])),
    ];
  };

  const [openKey, otherKey] = chosen.split('\n');
  const open = groups.find((g) => g.source.key === openKey);
  const one = open?.pairs.find((p) => p.other.key === otherKey) ?? (open?.pairs.length === 1 ? open.pairs[0] : undefined);
  const original = by === 'original' ? open?.source : one?.other;
  const through = (s: ApudSource) => `${by === 'original' ? tr`lido em ` : ''}${[whose(s), cut(named(s), 120)].filter(Boolean).join(', ')}`;
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 mb-4 text-xs text-muted">
        <Tabs value={by} options={BY} onChange={(por) => { setShown(FIRST); change({ por: por === 'original' ? null : por, s: null }); }} />
        <select className="input" aria-label={tr`O que é citado`} value={kind} onChange={(e) => change({ tipo: e.target.value, s: null })}>{Object.entries(KINDS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select>
        <label className="flex gap-1.5"><input type="checkbox" checked={mine} onChange={(e) => change({ tenho: e.target.checked ? 1 : null, s: null })} />{tr`Só o que você já tem (${available})`}</label>
        <input className="input w-60" type="search" value={typed} onChange={(e) => { setTyped(e.target.value); setShown(FIRST); }} placeholder={tr`Autor ou título`} aria-label={tr`Procurar`} />
        {groups.length > 0 && <ExportCsv className="ml-auto" name={tr`citacoes-apud`} part={mine || !!kind || !!typed.trim()} rows={sheet} />}
      </div>
      <WithPanel panel={open ? (
        <>
          {original && has(original) && <p className="text-xs border border-line rounded p-2 mb-3">{tr`Você tem o original, e pode conferir nele e citá-lo direto.`} <Where of={original} /></p>}
          <Passages key={chosen} title={cut(named(open.source), 200)} note={one ? through(one.other) : whose(open.source)} ids={one ? one.pair.ids : open.ids} onBack={() => choose(null)} />
        </>
      ) : <About data={data} available={available} />}>
        <section className="card p-3 min-w-0">
          {!groups.length ? <p className="text-muted p-2">{tr`Nada com essa escolha.`}</p> : (
            <table className="w-full text-xs">
              <thead className="text-muted text-left"><tr><th className="p-1.5 font-normal">{by === 'original' ? tr`O que é citado, e por onde foi lido` : tr`Por onde foi lido, e o que é citado`}</th><th className="p-1.5 font-normal text-right">{tr`Obras que citam`}</th><th className="p-1.5 font-normal text-right">{tr`Citações`}</th></tr></thead>
              <tbody>
                {groups.slice(0, shown).map((g) => (
                  <tr key={g.source.key} className={`border-t border-line align-top ${g === open ? 'bg-raised' : ''}`}>
                    <td className="p-1.5">
                      <div className="flex items-start gap-2">
                        <button className="text-left hover:text-accent flex-1 min-w-0" aria-pressed={g === open && !otherKey} onClick={() => choose(g.source.key)}><span className="block text-sm">{cut(named(g.source), 170)}</span>{whose(g.source) && <span className="block text-muted">{whose(g.source)}</span>}</button>
                        {(by === 'original' || has(g.source)) && <Where of={g.source} />}
                      </div>
                      <Others group={g} by={by} chosen={g === open ? otherKey : undefined} onPick={(key) => choose(`${g.source.key}\n${key}`)} />
                    </td>
                    <td className="p-1.5 text-right tabular-nums">{g.works}</td>
                    <td className="p-1.5 text-right tabular-nums text-muted">{g.ids.length}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {groups.length > shown && <button className="btn mt-2" onClick={() => setShown(shown + 100)}>{tr`Mostrar mais (${groups.length - shown})`}</button>}
          {/* it counts everything in the scope, and not what these choices left out */}
          {!mine && !kind && !typed.trim() && <Checked of={data.reviewed} className="px-1.5 mt-2" />}
        </section>
      </WithPanel>
    </>
  );
}

const FEW = 4;

/** The other end of each pair, under what is listed. */
function Others({ group, by, chosen, onPick }: { group: Group; by: By; chosen?: string; onPick: (key: string) => void }) {
  const [all, setAll] = useState(false);
  return (
    <ul className="mt-1 pl-3 border-l border-line">
      {group.pairs.slice(0, all ? undefined : FEW).map(({ other, pair }) => (
        <li key={other.key} className="flex items-start gap-2 py-0.5">
          <button className={`text-left hover:text-accent flex-1 min-w-0 ${other.key === chosen ? 'text-white' : ''}`} aria-pressed={other.key === chosen} onClick={() => onPick(other.key)}>
            <span className="text-muted">{by === 'original' ? tr`em` : tr`cita`} </span>{whose(other) && `${whose(other)}, `}<span className="text-muted">{cut(named(other), 110)}</span>{pair.ids.length > 1 && <span className="text-muted"> · {times(pair.ids.length)}</span>}
          </button>
          {(by === 'via' || has(other)) && <Where of={other} />}
        </li>
      ))}
      {group.pairs.length > FEW && !all && <li><button className="link py-0.5" onClick={() => setAll(true)}>{tr`mais ${group.pairs.length - FEW}`}</button></li>}
    </ul>
  );
}

function About({ data, available }: { data: ApudMap; available: number }) {
  const { change } = useMap();
  const documents = data.originals.filter((o) => o.kind !== 'work').length;
  return (
    <>
      <h2 className="title mb-2">{tr`Citações de segunda mão`}</h2>
      <p className="text-xs text-muted">{tr`${times(data.total)} de ${times(data.originals.length - documents, tr`obra`, tr`obras`)} e ${times(documents, tr`documento`, tr`documentos`)}, lidos em ${times(data.vias.length, tr`outra obra`, tr`outras obras`)}.`}</p>
      <p className="text-xs mt-2">{available ? <>{tr`Você já tem ${available === 1 ? tr`1 dos originais` : tr`${available} dos originais`}.`} <button className="link" onClick={() => change({ tenho: 1, s: null })}>{tr`Ver quais`}</button></> : <span className="text-muted">{tr`Você não tem nenhum dos originais.`}</span>}</p>
      <p className="text-xs text-muted mt-2">{tr`O selo diz se o original está no acervo, só no seu Zotero, ou em nenhum dos dois. Uma tradução ou um título muito diferente pode aparecer como fora do acervo. As cartas, os processos e os jornais não têm selo: aparecem com o tipo.`}</p>
      <p className="text-xs text-muted mt-2">{tr`Vem das notas que dizem “apud”, “citado em”, “quoted in” e semelhantes. Clique em uma linha para ler o trecho e a nota.`}</p>
    </>
  );
}
