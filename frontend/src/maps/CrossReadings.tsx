import { useEffect, useState } from 'react';
import { api } from '../api';
import { listed, Row } from '../csv';
import { tr } from '../lang';
import { Empty, Loading, Tabs, useData } from '../ui';
import { Checked, cut, ExportCsv, fullWork, scopeKey, SideBySide, times, useMap, useScope } from './shared';

const KINDS = { work: tr`Obras`, primary: tr`Fontes primárias` };

/** What several works cite and, side by side, what each says when it does. */
export function CrossReadings() {
  const scope = useScope();
  const { params, change, chosen } = useMap();
  const kind = params.get('tipo') === 'primary' ? 'primary' : 'work';
  const q = params.get('q') ?? '';
  const [typed, setTyped] = useState(q);
  useEffect(() => {
    if (typed === q) return;
    const timer = setTimeout(() => change({ q: typed }), 250);
    return () => clearTimeout(timer);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [typed]);
  const { data, error } = useData(() => api.crossReadings(scope, kind, q), [scopeKey(scope), kind, q]);
  // What is being read stays, even when a search leaves it out of the list.
  const [open, setOpen] = useState<{ key: string; author: string; title: string; year: number; ids: number[] } | null>(null);
  useEffect(() => { setOpen((before) => data?.sources.find((s) => s.key === chosen) ?? (before?.key === chosen ? before : null)); }, [data, chosen]);
  const sheet = async (): Promise<Row[]> => {
    const { sources, works } = await api.crossReadings(scope, kind, q, true);
    const names = new Map(works.map((w) => [w.id, fullWork(w)]));
    return [
      [...(kind === 'work' ? [tr`Autor`, tr`Título`, tr`Ano`] : [tr`Dentro de`, tr`Fonte`]), tr`Obras que citam`, tr`Citações`, tr`Quem cita`],
      ...sources.map((s) => [s.author, s.title, ...(kind === 'work' ? [s.year || null] : []), s.works, s.ids.length, listed(s.citing.map((w) => names.get(w)!))]),
    ];
  };

  return (
    <div className="grid lg:grid-cols-[340px_minmax(0,1fr)] gap-4 items-start">
      <section className="card p-3">
        <Tabs value={kind} options={KINDS} onChange={(k) => change({ tipo: k === 'work' ? null : k, s: null })} />
        <input className="field my-2" type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={tr`Autor, título ou arquivo`} aria-label={tr`Procurar`} />
        {!data ? <Loading error={error} /> : !data.total ? <p className="text-xs text-muted p-2">{tr`Nada que duas obras citem${q && tr` com esse nome`}.`}</p> : (
          <>
            <div className="flex items-start gap-2 px-1.5 mb-1">
              <p className="text-xs text-muted flex-1">{tr`${data.total} citadas por duas ou mais obras${data.total > data.sources.length && tr`; as ${data.sources.length} primeiras`}`}</p>
              <ExportCsv name={tr`leituras-cruzadas-${kind === 'work' ? tr`obras` : tr`fontes`}`} part={!!q} rows={sheet} />
            </div>
            <div className="max-h-[calc(100vh-300px)] overflow-y-auto">
              {data.sources.map((s) => (
                <button key={s.key} className={`row w-full text-left px-1.5 py-1.5 text-xs flex gap-2 ${s.key === chosen ? 'bg-raised' : ''}`} aria-pressed={s.key === chosen} onClick={() => change({ s: s.key })}>
                  <span className="flex-1 min-w-0"><span className="block truncate">{kind === 'work' ? s.author : s.title}</span><span className="block truncate text-muted">{kind === 'work' ? `${s.title}${s.year ? ` (${s.year})` : ''}` : s.author}</span></span>
                  <span className="text-right whitespace-nowrap tabular-nums">{times(s.works, tr`obra`, tr`obras`)}<span className="block text-muted">{times(s.ids.length)}</span></span>
                </button>
              ))}
            </div>
            <Checked of={data.reviewed} className="px-1.5 mt-2" />
          </>
        )}
      </section>
      <section className="min-w-0">
        {!open ? <Empty title={tr`Escolha o que comparar`}>{tr`Ao lado estão as obras e os documentos que mais de uma obra do acervo cita. Escolha um para ler, lado a lado, o que cada autor diz ao citá-lo.`}</Empty> : (
          <>
            <h2 className="title">{open.title}{open.year ? ` (${open.year})` : ''}</h2>
            <p className="text-xs text-muted mb-3">{cut(open.author, 160)}</p>
            <SideBySide key={open.key} ids={open.ids} />
          </>
        )}
      </section>
    </div>
  );
}
