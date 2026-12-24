import { useDeferredValue, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { ReadingOnly } from '../components/ImportDialog';
import { tr } from '../lang';
import { go, href, useRoute } from '../route';
import { announce } from '../sync';
import { HIGHLIGHT_KINDS, Outbox, SyncResult, WORK_TYPES, ZoteroCollection, yearLabel } from '../types';
import { ErrorNote, Loading, useAction, useData } from '../ui';
import { TabletSync, useTablet } from './Tablet';

const works = (n: number) => `${n} ${n === 1 ? tr`obra` : tr`obras`}`;

/** Choosing what comes from Zotero, and following what is being read. */
export function Zotero() {
  const { refresh, counts, watchReading, watchCodes } = useShared();
  const { params } = useRoute();
  const collection = params.get('colecao') ?? '';
  const [q, setQ] = useState('');
  const search = useDeferredValue(q);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<SyncResult | null>(null);
  const [readingOnly, setReadingOnly] = useState(false);
  const { data: zotero, error: zoteroError, reload: reloadZotero } = useData(api.zotero, []);
  const { data: found, error: foundError, reload: reloadItems } = useData(() => api.zoteroItems(search, collection), [search, collection, counts.works]);
  const { busy, error, run } = useAction();
  const tablet = useTablet(true);

  if (!zotero) return <Loading error={zoteroError} />;
  const current = zotero.collections.find((c) => c.key === collection);
  const followed = zotero.followed.some((c) => c.key === collection);
  const bring = (work: () => Promise<SyncResult>) => run(async () => {
    setResult(null);
    setResult(await work());
    setChosen(new Set());
    setReadingOnly(false); // or the next works would come without citations too
    watchReading();
    watchCodes();
    announce({ what: 'marks' });
    await Promise.all([refresh(), reloadZotero(), reloadItems()]);
  });
  const whole = current && !chosen.size && !followed && current.items > 0 ? current : null;
  const toggle = (key: string) => setChosen((old) => {
    const next = new Set(old);
    if (!next.delete(key)) next.add(key);
    return next;
  });

  return (
    <div className="grid lg:grid-cols-[260px_minmax(0,1fr)_minmax(0,360px)] h-full">
      <aside className="p-4 border-r border-line overflow-y-auto">
        <a className="link text-xs" href={href('biblioteca')}>{tr`← Voltar ao acervo`}</a>
        <h2 className="font-semibold mt-3 mb-2">{tr`Coleções do Zotero`}</h2>
        <a className={`row flex px-2 py-1 ${collection ? '' : 'bg-raised'}`} href={href('biblioteca', 'zotero')}>
          <span className="flex-1">{tr`Tudo`}</span><span className="text-muted">{zotero.items}</span>
        </a>
        <Tree all={zotero.collections} selected={collection} />
      </aside>

      <section className="p-4 overflow-y-auto">
        <input className="field" type="search" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder={tr`Buscar por título, autor, ano, etiqueta ou chave`} aria-label={tr`Buscar no Zotero`} />
        <div className="flex flex-wrap items-center gap-2 my-3">
          <h2 className="title flex-1">{current?.name ?? tr`Toda a biblioteca`}</h2>
          {(chosen.size > 0 || whole) && <ReadingOnly checked={readingOnly} onChange={(e) => setReadingOnly(e.target.checked)} />}
          {chosen.size > 0 && (
            <>
              <button className="btn" onClick={() => setChosen(new Set())}>{tr`Limpar seleção`}</button>
              <button className="btn btn-primary" disabled={busy} onClick={() => bring(() => api.zoteroImport({ items: [...chosen], reading_only: readingOnly }))}>
                {busy ? tr`Importando…` : tr`Importar ${works(chosen.size)}`}
              </button>
            </>
          )}
          {whole && (
            <button className="btn btn-primary" disabled={busy} onClick={() => bring(() => api.zoteroImport({ collections: [whole.key], reading_only: readingOnly }))}>
              {busy ? tr`Importando…` : tr`Importar a coleção inteira (${works(whole.items)})`}
            </button>
          )}
          {followed && <span className="text-xs text-muted">{tr`Coleção acompanhada`}</span>}
        </div>
        {readingOnly && <p className="text-xs text-muted mb-2">{tr`Vale para as obras que ainda não estão no acervo${whole && tr`, e para as que entrarem nesta coleção depois`}.`}</p>}
        <ErrorNote>{error}</ErrorNote>
        {!found ? <Loading error={foundError} /> : (
          <>
            <p className="text-xs text-muted mb-2">
              {works(found.total)}{found.total > found.items.length && tr`; aparecem as primeiras ${found.items.length}. Refine a busca para ver as outras`}.
            </p>
            {found.items.map((i) => (
              <label key={i.key} className="row flex gap-3 px-3 py-2 border-b border-line" style={{ contentVisibility: 'auto', containIntrinsicSize: 'auto 52px' }}>
                <input type="checkbox" checked={chosen.has(i.key)} onChange={() => toggle(i.key)} />
                <span className="min-w-0 flex-1">
                  <span className="block font-medium">{i.title}</span>
                  <span className="block text-muted text-xs mt-0.5">
                    {[i.authors || tr`Autor não informado`, yearLabel(i.year), WORK_TYPES[i.work_type], i.formats.map((f) => f.toUpperCase()).join(' + ') || tr`sem arquivo`].join(' · ')}
                  </span>
                </span>
                {i.work_id && <a className="link text-xs self-center" href={href('biblioteca', i.work_id)}>{tr`No acervo`}</a>}
              </label>
            ))}
          </>
        )}
      </section>

      <aside className="p-4 border-l border-line overflow-y-auto space-y-5">
        <Sending />
        <section>
          <h2 className="font-semibold">{tr`Sincronizar`}</h2>
          <p className="text-muted text-xs my-2">
            {tr`Atualiza os dados, arquivos e destaques das obras que vieram do Zotero e traz o que entrou nas coleções acompanhadas.`}
          </p>
          <button className="btn btn-primary" disabled={busy} onClick={() => bring(api.zoteroSync)}>{busy ? tr`Aguarde…` : tr`Sincronizar agora`}</button>
          {zotero.synced_at && <p className="text-muted text-xs mt-2">{tr`Última vez: ${zotero.synced_at.replace(/^(\d+)-(\d+)-(\d+) /, '$3/$2/$1, ')}`}</p>}
        </section>
        {result && <Result result={result} />}
        {tablet.data?.tool && (
          <section>
            <h2 className="font-semibold">{tr`Citações corrigidas no tablet`}</h2>
            <p className="text-muted text-xs my-2">{tr`Os destaques vêm pelo Zotero, com o botão acima. As citações, com os trechos que você ajustou, vêm pelo Koofr.`}</p>
            <TabletSync tablet={tablet} />
          </section>
        )}
        {zotero.followed.length > 0 && (
          <section>
            <h3 className="font-semibold mb-1">{tr`Coleções acompanhadas`}</h3>
            {zotero.followed.map((c) => (
              <p key={c.key} className="flex gap-2 py-0.5">
                <a className="link flex-1" href={href('biblioteca', 'zotero', { colecao: c.key })}>{c.name}{!!c.reading_only && <span className="text-muted"> {tr`· só leitura`}</span>}</a>
                <button className="btn" disabled={busy} title={tr`As obras já importadas continuam no acervo`} onClick={() => run(async () => { await api.zoteroUnfollow(c.key); await reloadZotero(); })}>{tr`Deixar de acompanhar`}</button>
              </p>
            ))}
          </section>
        )}
        <Queue />
      </aside>
    </div>
  );
}

function Tree({ all, selected }: { all: ZoteroCollection[]; selected: string }) {
  const { children, open } = useMemo(() => {
    const children = new Map<string | null, ZoteroCollection[]>();
    for (const c of all) children.set(c.parent_key, [...(children.get(c.parent_key) ?? []), c]);
    const byKey = new Map(all.map((c) => [c.key, c]));
    const open = new Set<string>(); // the way down to the selected one
    for (let c = byKey.get(selected); c; c = byKey.get(c.parent_key ?? '')) open.add(c.key);
    return { children, open };
  }, [all, selected]);

  const level = (parent: string | null) => children.get(parent)?.map((c) => {
    const link = (
      <a className={`row inline-flex w-[calc(100%-1.25rem)] px-1.5 py-1 align-middle ${c.key === selected ? 'bg-raised' : ''}`} href={href('biblioteca', 'zotero', { colecao: c.key })}
        onClick={(e) => { e.preventDefault(); go('biblioteca', 'zotero', { colecao: c.key }); }}>
        <span className="truncate flex-1">{c.name}</span><span className="text-muted ml-2">{c.items}</span>
      </a>
    );
    return children.has(c.key)
      ? <details key={`${c.key}-${open.has(c.key)}`} open={open.has(c.key)}><summary>{link}</summary><div className="pl-3">{level(c.key)}</div></details>
      : <div key={c.key} className="pl-[1.05rem]">{link}</div>;
  });
  return <>{level(null)}</>;
}

function Result({ result: r }: { result: SyncResult }) {
  const nothing = !r.added.length && !r.updated.length;
  return (
    <section role="status" className="card p-3 space-y-2">
      <p className="font-medium">
        {nothing ? tr`Tudo igual ao Zotero: ${works(r.unchanged)}, nada a mudar.` : [
          r.added.length > 0 && tr`${works(r.added.length)} no acervo pela primeira vez`,
          r.updated.length > 0 && tr`${works(r.updated.length)} com mudanças`,
          r.unchanged > 0 && tr`${r.unchanged} sem mudança`,
        ].filter(Boolean).join(', ') + '.'}
      </p>
      {r.updated.length > 0 && (
        <details>
          <summary className="text-xs">{tr`O que mudou`}</summary>
          {r.updated.map((w) => <p key={w.work_id} className="text-xs mt-1"><a className="link" href={href('biblioteca', w.work_id)}>{w.title}</a>: {w.changes.join(', ')}</p>)}
        </details>
      )}
      {r.gone.length > 0 && (
        <details>
          <summary className="text-xs">{tr`${works(r.gone.length)} não ${r.gone.length === 1 ? tr`está` : tr`estão`} mais no Zotero`}</summary>
          <p className="text-muted text-xs mt-1">{tr`Continuam no acervo, com as citações. Exclua aqui as que não quiser.`}</p>
          {r.gone.map((w) => <p key={w.work_id} className="text-xs mt-1"><a className="link" href={href('biblioteca', w.work_id)}>{w.title}</a></p>)}
        </details>
      )}
    </section>
  );
}

const ASK = tr`O Zotero abre uma janela que pergunta se o Cotejo pode gravar. Marque nela a opção de lembrar, para não perguntar de novo.`;
const CLASH = { passage: tr`o trecho`, kind: tr`o tipo`, color: tr`a cor`, comment: tr`o comentário` };

/** The highlights changed in the Reader on their way to Zotero, and what depends on the user. */
function Sending() {
  const { outbox, watchOutbox } = useShared();
  const { busy, error, run } = useAction();
  useEffect(() => watchOutbox(), [watchOutbox]);
  if (!outbox || !(outbox.waiting || outbox.codes || outbox.stuck.length)) return null;
  const { waiting, codes, state, message, stuck } = outbox;
  const then = (work: () => Promise<Outbox>) => run(async () => watchOutbox(await work()));
  return (
    <section>
      <h2 className="font-semibold">{tr`Destaques e códigos para o Zotero`}</h2>
      {(waiting > 0 || codes) && (
        <>
          <p className="text-xs my-2">{waiting ? `${waiting} ${waiting === 1 ? tr`mudança` : tr`mudanças`}` : tr`Mudanças nos códigos`} {state === 'ready' ? tr`a caminho.` : tr`sem enviar.`}{state !== 'ready' && ` ${message}`}</p>
          {state === 'permission' && (
            <>
              <p className="text-muted text-xs mb-2">{ASK}</p>
              <button className="btn btn-primary" disabled={busy} onClick={() => then(api.askZotero)}>{busy ? tr`Responda na janela do Zotero…` : tr`Pedir permissão no Zotero`}</button>
            </>
          )}
          {(state === 'closed' || state === 'disabled' || state === 'error') && <button className="btn" disabled={busy} onClick={() => then(api.retryHighlights)}>{tr`Tentar agora`}</button>}
        </>
      )}
      <ErrorNote>{error}</ErrorNote>
      {stuck.map((s) => (
        <article key={s.key} className="card p-3 mt-3 space-y-2 text-xs">
          <p>{s.work_id ? <a className="link" href={href('leitor', s.work_id, { h: s.highlight_id })}>{s.title}</a> : s.title}</p>
          {s.text && <p className="quote text-[13px] line-clamp-3">{s.text}</p>}
          {s.both ? (
            <>
              <p className="text-muted">
                {!s.mine ? tr`Você excluiu este destaque aqui, e ele mudou no Zotero.` : !s.theirs ? tr`Você mudou este destaque aqui, e ele foi excluído no Zotero.`
                  : tr`Mudou aqui e no Zotero: ${s.clashes.map((c) => CLASH[c]).join(tr` e `)}. As etiquetas dos dois lados ficam.`}
              </p>
              {([['mine', tr`Aqui`, s.mine], ['theirs', tr`No Zotero`, s.theirs]] as const).map(([side, name, version]) => (
                <div key={side} className="border border-line rounded p-2">
                  <p className="font-medium mb-1">{name}</p>
                  {!version ? <p>{tr`Excluído`}</p> : (
                    <div className="border-l-4 pl-2" style={{ borderColor: version.color }}>
                      {(s.clashes.includes('passage') || s.clashes.includes('kind')) && <p>{HIGHLIGHT_KINDS[version.kind]}: {version.text}</p>}
                      <p className="whitespace-pre-wrap">{version.comment || <span className="text-muted">{tr`Sem comentário`}</span>}</p>
                    </div>
                  )}
                  <button className="btn mt-2" disabled={busy} onClick={() => then(() => api.chooseHighlight(s.key, side))}>{version ? tr`Ficar com este` : tr`Deixar excluído`}</button>
                </div>
              ))}
            </>
          ) : (
            <>
              <p className="text-[#ffb4b4]">{tr`O Zotero recusou a mudança: ${s.problem}`}</p>
              <span className="flex gap-1.5">
                <button className="btn" disabled={busy} onClick={() => then(api.retryHighlights)}>{tr`Tentar de novo`}</button>
                <button className="btn btn-danger" disabled={busy} onClick={() => then(() => api.giveUpHighlight(s.key))}>{tr`Descartar a mudança`}</button>
              </span>
            </>
          )}
        </article>
      ))}
    </section>
  );
}

function Queue() {
  const { reading: r, watchReading } = useShared();
  const { busy, error, run } = useAction();
  if (!r || !(r.waiting + r.read + r.errors.length + r.missing.length)) return null;
  const total = r.waiting + r.read + r.errors.length;
  return (
    <section>
      <h3 className="font-semibold mb-1">{tr`Leitura das obras`}</h3>
      <p className="text-xs">{tr`${r.read} de ${total} arquivos lidos`}</p>
      <progress className="w-full my-1" value={r.read} max={total} aria-label={tr`Arquivos lidos`} />
      {r.waiting > 0 && (
        <>
          <p className="text-muted text-xs">{r.reading ? tr`Lendo agora: ${r.reading}` : r.paused ? tr`Em pausa.` : tr`Começando…`}</p>
          <p className="text-muted text-xs mt-1">{tr`Você pode usar o resto do programa. Se fechar, a leitura continua de onde parou quando abrir de novo.`}</p>
          <button className="btn mt-2" disabled={busy} onClick={() => run(async () => watchReading(await api.pauseReading(!r.paused)))}>{r.paused ? tr`Continuar` : tr`Pausar`}</button>
        </>
      )}
      <ErrorNote>{error}</ErrorNote>
      {r.errors.length > 0 && (
        <details open className="mt-3">
          <summary>{tr`${r.errors.length} sem leitura`}</summary>
          {r.errors.map((e) => <p key={e.id} className="text-xs mt-1"><a className="link" href={href('biblioteca', e.work_id)}>{e.title}</a><span className="block text-muted">{e.error}</span></p>)}
          <button className="btn mt-2" disabled={busy} onClick={() => run(async () => watchReading(await api.retryReading()))}>{tr`Tentar de novo`}</button>
        </details>
      )}
      {r.missing.length > 0 && (
        <details open className="mt-3">
          <summary>{r.missing.length} {r.missing.length === 1 ? tr`arquivo ausente` : tr`arquivos ausentes`}</summary>
          <p className="text-muted text-xs mt-1">{tr`Não estavam no caminho que o Zotero indica. Corrija lá e sincronize.`}</p>
          {r.missing.map((m) => <p key={m.id} className="text-xs mt-1"><a className="link" href={href('biblioteca', m.work_id)}>{m.title}</a><span className="block text-muted break-all">{m.path}</span></p>)}
        </details>
      )}
    </section>
  );
}
