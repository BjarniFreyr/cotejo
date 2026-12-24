import { useEffect, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { AreaNav, Groups } from '../components/AreaNav';
import { Currents } from '../components/Currents';
import { Ledger } from '../components/Ledger';
import { MemoBox } from '../components/MemoBox';
import { PolarUniverseChart } from '../components/PolarUniverseChart';
import { SharedUniverseChart } from '../components/SharedUniverseChart';
import { tr, trn } from '../lang';
import { Ages } from '../maps/Ages';
import { Apud } from '../maps/Apud';
import { BookMap } from '../maps/BookMap';
import { CodeMatrix } from '../maps/CodeMatrix';
import { CodesTogether } from '../maps/CodesTogether';
import { CrossReadings } from '../maps/CrossReadings';
import { CurrentsCrossed } from '../maps/CurrentsCrossed';
import { Focus } from '../maps/Focus';
import { Network } from '../maps/Network';
import { Checked, CITATION_PARAMS, CitationFilters, citationParams, CODE_PARAMS, CollectionFilter, Filters, isLimited, nothingWith, scopeKey, useCitationLimit, useCollection } from '../maps/shared';
import { Sources } from '../maps/Sources';
import { Themes } from '../maps/Themes';
import { Vocabulary } from '../maps/Vocabulary';
import { WHOLE } from '../focus';
import { go, href, useRoute } from '../route';
import { DEPTHS, Scope, UniverseNode } from '../types';
import { Empty, Loading, Stance, useData } from '../ui';

const LIBRARY = { rede: tr`Rede do acervo`, tempo: tr`Linha do tempo`, leituras: tr`Leituras cruzadas`, fontes: tr`Fontes primárias`, apud: tr`Citações apud`, vocabulario: tr`Vocabulário e lugares` };
const CODES = { temas: tr`Temas e citações`, matriz: tr`Códigos por obra`, juntos: tr`Códigos juntos` };
const BOOK = { livro: tr`Mapa do livro`, foco: tr`Citação em foco` };
const AUTHORS = { citados: tr`Quem cita quem`, comparar: tr`Comparar dois`, correntes: tr`Correntes`, cruzar: tr`Cruzar correntes` };
const GROUPS: Groups = [[tr`Acervo`, LIBRARY], [tr`Códigos`, CODES], [tr`Uma obra`, BOOK], [tr`Autores`, AUTHORS]];
/** Those over many works, which take the filters. */
const FILTERED = [...Object.keys(LIBRARY), ...Object.keys(CODES), 'cruzar'];
/** These count highlights, so they need no citations, and the codes choose their rows. */
const TABLES = ['matriz', 'juntos'];
/** This one counts words in the text, so it takes neither citations nor codes: only the works are chosen. */
const WORDS = 'vocabulario';
/** Those that can be limited to a code: it goes along from any of them to any other. What is asked of the citations does not go to the tables. */
const CODED = [...FILTERED.filter((m) => m !== WORDS), 'livro', 'citados', 'comparar'];
/** Those with a filter by collection, which also goes along. */
const COLLECTED = [...FILTERED, 'citados', 'comparar'];
type Person = { thinker_id: number | null; name: string };

/** The filters that only those over many works have. */
const LIMITS = ['corrente', 'de', 'ate'];
/** Where they wait, in this window, while a map without them is open. */
const LIMITS_KEY = 'cotejo.mapas.filtros';
/** Each address remembers its own choices: only what makes sense in the other map goes along. */
const KEPT: Record<string, string[]> = { citados: ['a'], comparar: ['a'], livro: ['obra'], foco: ['obra'] };

export function Maps() {
  const { counts } = useShared();
  const { id, params } = useRoute();
  const map = GROUPS.some(([, maps]) => id in maps) ? id : 'rede';
  // What is stored is always what the last map with these filters showed: taking one off there forgets it, and an address wins.
  const shown = FILTERED.includes(map) ? new URLSearchParams(LIMITS.flatMap((k) => (params.get(k) ? [[k, params.get(k)!]] : []))).toString() : null;
  useEffect(() => {
    if (shown) sessionStorage.setItem(LIMITS_KEY, shown);
    else if (shown === '') sessionStorage.removeItem(LIMITS_KEY);
  }, [shown]);
  // Not from the address of a map without them: in the map of currents, `corrente` is the one open.
  const limits = Object.fromEntries(new URLSearchParams(shown ?? sessionStorage.getItem(LIMITS_KEY) ?? ''));
  const kept = (to: string) => ({ ...(FILTERED.includes(to) ? limits : {}), ...Object.fromEntries([...(KEPT[to] ?? []), ...(COLLECTED.includes(to) ? ['colecao'] : []), ...(TABLES.includes(to) ? CODE_PARAMS : CODED.includes(to) ? CITATION_PARAMS : [])].map((k) => [k, params.get(k)])) });

  return (
    <div className="p-4 max-w-[1800px] mx-auto">
      <AreaNav area="mapas" label={tr`Mapas`} groups={GROUPS} current={map} params={kept} />
      {(TABLES.includes(map) || map === WORDS || (FILTERED.includes(map) && counts.citations > 0)) && <div className="mb-4"><Filters citations={!TABLES.includes(map) && map !== WORDS} /></div>}
      {map === 'correntes' ? <Currents /> : map === 'matriz' ? <CodeMatrix /> : map === 'juntos' ? <CodesTogether /> : map === WORDS ? <Vocabulary /> : !counts.citations ? (
        <Empty title={tr`Ainda não há citações para mapear`}>{tr`Importe o PDF de uma obra com notas ou referências e os mapas aparecem aqui.`}</Empty>
      ) : map === 'rede' ? <Network /> : map === 'tempo' ? <Ages /> : map === 'leituras' ? <CrossReadings /> : map === 'fontes' ? <Sources /> : map === 'apud' ? <Apud /> : map === 'temas' ? <Themes /> : map === 'cruzar' ? <CurrentsCrossed />
        : map === 'livro' ? <BookMap /> : map === 'foco' ? <Focus /> : <OfAuthors map={map} />}
    </div>
  );
}

/** The maps that start from an author, whatever the work. */
function OfAuthors({ map }: { map: string }) {
  const { authors, counts } = useShared();
  const { params } = useRoute();
  const collection = useCollection();
  const { data: citing, error } = useData(() => api.citingAuthors({ collection }), [collection, counts.citations]);
  const limit: Scope = { ...useCitationLimit(), collection };
  const [ledger, setLedger] = useState<{ source: number; target: Person } | null>(null);

  if (!citing) return <Loading error={error} />;
  const a = Number(params.get('a')) || citing[0]?.id;
  const b = Number(params.get('b')) || citing.find((x) => x.id !== a)?.id;
  const picker = (label: string, value: number, key: 'a' | 'b') => (
    <select className="input" aria-label={label} value={value} onChange={(e) => go('mapas', map, { a, b, colecao: params.get('colecao'), ...citationParams(limit), [key]: e.target.value })}>
      {!citing.some((x) => x.id === value) && <option value={value}>{authors.find((x) => x.id === value)?.name ?? tr`Autor`} (0)</option>}
      {citing.map((x) => <option key={x.id} value={x.id}>{x.name} ({x.cites})</option>)}
    </select>
  );
  if (!a) {
    return (
      <>
        <div className="mb-4 text-xs text-muted"><CollectionFilter /></div>
        <Empty title={tr`Nenhum autor com citações`}>{collection ? tr`Nenhuma obra desta coleção tem citações lidas e autor na ficha.` : tr`As obras lidas ainda não têm autor na ficha.`}</Empty>
      </>
    );
  }
  return (
    <>
      <div className="flex flex-wrap items-center gap-4 mb-4">
        {picker(tr`Autor`, a, 'a')}
        {map === 'comparar' && b && trn`com ${picker(tr`Segundo autor`, b, 'b')}`}
        <CollectionFilter />
        <CitationFilters />
      </div>
      {map === 'comparar' ? (
        b ? <Compare a={a} b={b} limit={limit} onSelect={(side, target) => setLedger({ source: side === 'a' ? a : b, target })} />
          : <Empty title={tr`É preciso um segundo autor`}>{collection ? tr`Só um autor desta coleção tem citações lidas.` : tr`Importe outra obra com citações para comparar.`}</Empty>
      ) : <One key={a} id={a} limit={limit} selected={ledger?.target ?? null} onSelect={(target) => setLedger({ source: a, target })} />}
      {ledger && <Ledger sourceId={ledger.source} target={ledger.target} limit={limit} onClose={() => setLedger(null)} />}
    </>
  );
}

function One({ id, limit, selected, onSelect }: { id: number; limit: Scope; selected: Person | null; onSelect: (p: Person) => void }) {
  const { data, error, reload } = useData(() => api.universe(id, limit), [id, scopeKey(limit)]);
  if (!data) return <Loading error={error} />;
  if (!data.summary.texts_held && limit.collection) return <Empty title={tr`Nenhuma obra nesta coleção`}>{tr`${data.thinker.name} não tem obras na coleção escolhida acima. Escolha outro autor ou outra coleção.`}</Empty>;
  if (!data.nodes.length && isLimited(limit)) return <Empty title={nothingWith(limit)}>{tr`Nas obras deste autor, nenhuma citação de outro autor passa pelos filtros escolhidos acima.`}{limit.code && <> {tr`Mude a escolha, ou veja`} <a className="link" href={href('mapas', 'temas', { ...citationParams(limit), colecao: WHOLE })}>{tr`quem é citado com ${limit.code.length > 1 ? tr`estes códigos` : tr`este código`} em todo o acervo`}</a>.</>}</Empty>;
  return (
    <div className="grid xl:grid-cols-[minmax(0,1fr)_340px] gap-4 items-start">
      <div>
        <PolarUniverseChart author={data.thinker.name} texts={data.summary.texts_held} total={data.summary.total_persons} nodes={data.nodes}
          selectedKey={data.nodes.find((n) => n.name === selected?.name)?.key} onSelect={onSelect} />
        <Checked of={{ citations: data.summary.total_events, checked: data.summary.checked_events }} />
        {/* What the model writes is about the whole map. */}
        {!isLimited(limit) && <MemoBox memo={data.essay} request={{ kind: 'universe_essay', source_thinker_id: id }} onSaved={reload} />}
      </div>
      <NodeTable nodes={data.nodes} onSelect={onSelect} />
    </div>
  );
}

function NodeTable({ nodes, onSelect }: { nodes: UniverseNode[]; onSelect: (n: UniverseNode) => void }) {
  return (
    <div className="card max-h-[80vh] overflow-y-auto">
      <table className="w-full text-xs">
        <thead className="sticky top-0 bg-card text-muted text-left">
<tr><th className="p-2 font-normal">{tr`Autor`}</th><th className="p-2 font-normal text-right">{tr`Citações`}</th></tr>
        </thead>
        <tbody>
          {nodes.map((n) => (
            <tr key={n.key} className="border-t border-line hover:bg-raised">
              <td className="p-2">
                <button className="link" onClick={() => onSelect(n)}>{n.name}</button>
                <div className="flex gap-3 text-muted mt-0.5">{DEPTHS[n.deepest_engagement]?.label}<Stance value={n.dominant_stance} /></div>
              </td>
              <td className="p-2 text-right tabular-nums">{n.events}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Compare({ a, b, limit, onSelect }: { a: number; b: number; limit: Scope; onSelect: (side: 'a' | 'b', p: Person) => void }) {
  const { data, error, reload } = useData(() => api.shared(a, b, limit), [a, b, scopeKey(limit)]);
  if (a === b) return <Empty title={tr`Escolha dois autores diferentes`} />;
  if (!data) return <Loading error={error} />;
  const absent = limit.collection ? [[data.thinker_a, data.summary_a] as const, [data.thinker_b, data.summary_b] as const].filter(([, s]) => !s.texts_held).map(([t]) => t.name) : [];
  if (absent.length) return <Empty title={tr`Não há o que comparar nesta coleção`}>{tr`${absent.join(tr` e `)} não ${absent.length > 1 ? tr`têm` : tr`tem`} obras na coleção escolhida acima. Escolha outro autor ou outra coleção.`}</Empty>;
  if (data.same_works) return <Empty title={tr`Os dois assinam as mesmas obras`}>{tr`Eles citam sempre juntos, então não há o que comparar. Escolha outro autor.`}</Empty>;
  return (
    <>
      <SharedUniverseChart data={data} onSelect={onSelect} />
      <Checked of={{ citations: data.summary_a.total_events + data.summary_b.total_events, checked: data.summary_a.checked_events + data.summary_b.checked_events }} />
      {!isLimited(limit) && <MemoBox memo={data.essay} request={{ kind: 'shared_essay', source_thinker_id: a, target_thinker_id: b }} onSaved={reload} />}
    </>
  );
}
