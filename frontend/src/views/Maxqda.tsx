import { ReactNode, useEffect, useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { times, useMap } from '../maps/shared';
import { href } from '../route';
import type { Maxqda as Found, MaxqdaApplied, MaxqdaExport, MaxqdaWork } from '../types';
import { yearLabel } from '../types';
import { Empty, ErrorNote, Loading, useAction, useData } from '../ui';

const IN_PLACE = 'cotejo.maxqda.no-lugar';
const at = (when: string) => when.replace(/^(\d+)-(\d+)-(\d+) /, '$3/$2/$1, ');

/** Taking the closed works to MAXQDA: what there is to take, and what to do there with each folder made. */
export function Maxqda() {
  const { params, change } = useMap();
  const collection = params.get('colecao') ?? '';
  const filters = useData(api.mapFilters, []);
  const { data, error, reload, set } = useData(() => api.maxqda(collection), [collection]);
  /** What the user ticked or unticked; the others are as they come: only the new ones are ticked. */
  const [ticks, setTicks] = useState<Record<number, boolean>>({});
  const [unused, setUnused] = useState(true);
  const action = useAction();
  const running = !!data?.progress.running;

  useEffect(() => {
    if (!data || !running) return;
    const timer = setTimeout(() => api.maxqdaProgress().then((progress) => { if (progress.running) set({ ...data, progress }); else { setTicks({}); reload(); } }, () => set({ ...data })), 700);
    return () => clearTimeout(timer);
  }, [data, running, reload, set]);

  if (!data) return <Loading error={error} />;
  const isNew = new Set(data.new.map((w) => w.id));
  const isOn = (w: MaxqdaWork) => ticks[w.id] ?? isNew.has(w.id);
  const chosen = [...data.new, ...data.changed, ...data.same].filter(isOn);
  const replacing = chosen.filter((w) => w.taken_at);
  const toggle = (works: MaxqdaWork[], on: boolean) => setTicks((before) => ({ ...before, ...Object.fromEntries(works.map((w) => [w.id, on])) }));
  const start = () => action.run(async () => { const progress = await api.exportMaxqda(chosen.map((w) => w.id), unused, collection); set({ ...data, progress }); });
  const nothing = !data.new.length && !data.changed.length;
  const group = { isOn, toggle, disabled: running };

  return (
    <div className="p-4 mx-auto max-w-5xl">
      <a className="link text-xs" href={href('biblioteca')}>{tr`← Biblioteca`}</a>
      <div className="flex flex-wrap items-center gap-3 mt-1 mb-3">
        <h1 className="title flex-1">{tr`Levar ao MAXQDA`}</h1>
        <select className="input max-w-72" aria-label={tr`Coleção do Zotero`} value={collection} disabled={running} onChange={(e) => { setTicks({}); change({ colecao: e.target.value }); }}>
          <option value="">{tr`Todo o acervo`}</option>
          {filters.data?.collections.map((c) => <option key={c.key} value={c.key}>{'\u00a0\u00a0\u00a0'.repeat(c.level)}{c.name} ({c.works})</option>)}
        </select>
      </div>
      <p className="text-xs text-muted mb-4">
        {tr`Vão as obras fechadas, com os trechos codificados. No MAXQDA, os documentos ficam em grupos com o nome da coleção escolhida acima ou das que você acompanha. O que mudou no Zotero só conta depois de sincronizar${data.synced_at ? tr` (última vez: ${at(data.synced_at)})` : ''}.`} <a className="link" href={href('biblioteca', 'zotero')}>{tr`Sincronizar`}</a>
      </p>
      {!data.tool && <ErrorNote>{tr`Não encontrei a pasta plugin_maxqda, ao lado da pasta do Cotejo. É o programa que prepara os documentos.`}</ErrorNote>}

      {nothing && !data.same.length ? (
        <Empty title={tr`Nenhuma obra fechada para levar`}>
          {tr`Codifique os trechos de uma obra no Leitor, confira as citações deles e use`} <b>{tr`Fechar a obra`}</b>. Ela aparece aqui.
        </Empty>
      ) : (
        <>
          {nothing && <p role="status" className="card p-3 mb-3 font-medium">{tr`Nada a fazer: ${times(data.same.length, tr`obra continua`, tr`obras continuam`)} como na última exportação.`}</p>}
          <Works {...group} title={tr`Novas`} works={data.new} />
          <Works {...group} title={tr`Mudaram desde a última exportação`} works={data.changed}>
            {tr`O MAXQDA não atualiza um documento. Para levar a versão nova, você apaga lá o documento e importa outro, e`} <b>{tr`o que tiver feito nele no MAXQDA se perde`}</b>{tr`. Por isso elas vêm desmarcadas.`}
          </Works>
          {data.same.length > 0 && (
            <details className="mb-3">
              <summary className="text-muted mb-2">{times(data.same.length, tr`obra sem mudança`, tr`obras sem mudança`)}</summary>
              <Works {...group} title={tr`Sem mudança`} works={data.same} />
            </details>
          )}
          <div className="card p-3 mb-4 flex flex-wrap items-center gap-3 sticky bottom-3 z-10">
            {running ? (
              <div className="flex-1" role="status">
                <p className="text-xs">{tr`Preparando ${Math.min(data.progress.done + 1, data.progress.total)} de ${data.progress.total}: ${data.progress.doing || '…'}`}</p>
                <progress className="w-full my-1" value={data.progress.done} max={data.progress.total} aria-label={tr`Documentos prontos`} />
                <p className="text-xs text-muted">{tr`Um EPUB pode levar alguns minutos na primeira vez. Você pode usar o resto do programa, mas não o feche.`}</p>
              </div>
            ) : (
              <>
                <span className="flex-1 text-xs">
                  {chosen.length ? `${times(chosen.length, tr`obra`, tr`obras`)}, ${times(chosen.reduce((n, w) => n + w.marks, 0), tr`trecho`, tr`trechos`)}` : tr`Nenhuma obra marcada`}
                  {replacing.length > 0 && <span className="block text-[#ffb4b4]">{tr`${times(replacing.length, tr`documento será substituído`, tr`documentos serão substituídos`)} no MAXQDA`}</span>}
                </span>
                <label className="flex gap-1.5 text-xs" title={tr`Os códigos do catálogo que nenhum destes trechos usa, com cor e memo`}><input type="checkbox" checked={unused} onChange={(e) => setUnused(e.target.checked)} />{tr`Levar também os códigos sem uso`}</label>
                <button className="btn btn-primary" disabled={action.busy || !chosen.length || !data.tool} onClick={start}>{tr`Preparar os documentos`}</button>
              </>
            )}
          </div>
        </>
      )}
      <ErrorNote>{action.error || (!running && data.progress.error)}</ErrorNote>

      {data.open.length > 0 && (
        <details className="mb-4">
          <summary className="text-muted">{times(data.open.length, tr`obra com trechos codificados ainda aberta`, tr`obras com trechos codificados ainda abertas`)}</summary>
          {data.open.map((w) => <p key={w.id} className="text-xs mt-1.5"><a className="link" href={href('leitor', w.id)}>{w.title}</a> <span className="text-muted">{w.why}{w.taken_at && tr` · levada em ${at(w.taken_at)}`}</span></p>)}
        </details>
      )}

      {data.exports.map((x, n) => <Export key={x.id} export={x} open={n === 0} running={running} onApplied={(applied) => set(withApplied(data, x.id, applied))} />)}
    </div>
  );
}

const withApplied = (data: Found, id: number, applied: MaxqdaApplied): Found => ({ ...data, exports: data.exports.map((x) => (x.id === id ? { ...x, applied } : x)) });

function Works({ title, works, isOn, toggle, disabled, children }: {
  title: string; works: MaxqdaWork[]; isOn: (w: MaxqdaWork) => boolean; toggle: (works: MaxqdaWork[], on: boolean) => void; disabled: boolean; children?: ReactNode;
}) {
  if (!works.length) return null;
  const on = works.filter(isOn).length;
  return (
    <section className="card p-4 mb-3">
      <h2 className="title flex gap-2 items-baseline">
        <input type="checkbox" aria-label={tr`Todas: ${title}`} disabled={disabled} checked={on === works.length} ref={(el) => { if (el) el.indeterminate = on > 0 && on < works.length; }} onChange={(e) => toggle(works, e.target.checked)} />
        <span>{title} <span className="text-muted font-normal text-xs">{times(works.length, tr`obra`, tr`obras`)}</span></span>
      </h2>
      {children && <p className="text-xs text-muted mt-1">{children}</p>}
      {works.map((w) => (
        <label key={w.id} className="flex items-start gap-3 border-t border-line py-2 mt-2">
          <input type="checkbox" className="mt-1" disabled={disabled} checked={isOn(w)} onChange={(e) => toggle([w], e.target.checked)} />
          <span className="min-w-0 flex-1">
            <span className="block font-medium">{w.title}</span>
            <span className="block text-xs text-muted">{[w.author || tr`Autor não informado`, yearLabel(w.year), times(w.marks, tr`trecho`, tr`trechos`), w.taken_at && tr`levada em ${at(w.taken_at)}`].filter(Boolean).join(' · ')}</span>
            {w.why && <span className="block text-xs">{w.why}</span>}
          </span>
          <a className="link text-xs" href={href('leitor', w.id)}>{tr`Abrir no Leitor`}</a>
        </label>
      ))}
    </section>
  );
}

function Export({ export: x, open, running, onApplied }: { export: MaxqdaExport; open: boolean; running: boolean; onApplied: (applied: MaxqdaApplied) => void }) {
  const folder = useAction();
  const marks = x.documents.reduce((n, d) => n + d.marks, 0);
  return (
    <details open={open} className="card p-4 mb-3">
      <summary><span className="font-semibold">{tr`Exportação de ${at(x.made_at)}`}</span> <span className="text-xs text-muted">{times(x.documents.length, tr`documento`, tr`documentos`)}, {times(marks, tr`trecho`, tr`trechos`)}{x.applied ? tr` · códigos aplicados` : tr` · falta aplicar os códigos`}</span></summary>
      {x.problems.length > 0 && (
        <details className="mt-3">
          <summary className="text-xs">{times(x.problems.length, tr`aviso`, tr`avisos`)}</summary>
          {x.problems.map((p, n) => (
            <p key={n} className="text-xs mt-2"><a className="link" href={href('leitor', p.work_id, { h: p.highlight_id || null })}>{p.title}</a>: {p.what}{p.text && <span className="block text-muted">“{p.text}”</span>}</p>
          ))}
        </details>
      )}
      {!x.there ? <p className="text-xs text-muted mt-3">{tr`A pasta desta exportação não está mais no lugar.`}</p> : (
        <ol className="list-decimal pl-5 mt-3 space-y-3">
          {x.replaced.length > 0 && (
            <li>{tr`No MAXQDA, apague ${x.replaced.length === 1 ? tr`o documento que vai ser substituído` : tr`os documentos que vão ser substituídos`}:`}
              <ul className="text-xs text-muted mt-1">{x.replaced.map((name) => <li key={name}>{name}</li>)}</ul>
            </li>
          )}
          <li>
            {tr`Arraste os PDFs da pasta para o`} <b>{tr`Sistema de documentos`}</b> {tr`do MAXQDA. A subpasta`} <code>_trabalho</code> {tr`não se importa.`}
            <span className="flex flex-wrap items-center gap-2 mt-1">
              <button className="btn" disabled={folder.busy} onClick={() => folder.run(() => api.openMaxqda(x.id))}>{tr`Abrir a pasta`}</button>
              <span className="text-xs text-muted break-all">{x.folder}</span>
            </span>
            <ErrorNote>{folder.error}</ErrorNote>
          </li>
          <li>{tr`Salve o projeto e`} <b>{tr`feche o MAXQDA`}</b>.</li>
          <li>{tr`Aplique os códigos, que trocam as cores do MAXQDA pelos seus códigos, com memos e comentários.`}<Apply export={x} marks={marks} running={running} onApplied={onApplied} /></li>
        </ol>
      )}
    </details>
  );
}

function Apply({ export: x, marks, running, onApplied }: { export: MaxqdaExport; marks: number; running: boolean; onApplied: (applied: MaxqdaApplied) => void }) {
  const projects = useData(api.maxqdaProjects, []);
  const [picked, setPicked] = useState<string | null>(null);
  const [inPlace, setInPlace] = useState(localStorage.getItem(IN_PLACE) === '1');
  const { busy, error, run } = useAction();
  const project = picked ?? projects.data?.[0]?.path ?? '';
  const list = tr`projetos-${x.id}`;
  const apply = () => run(async () => {
    localStorage.setItem(IN_PLACE, inPlace ? '1' : '');
    const applied = await api.applyMaxqda(x.id, project, inPlace);
    setPicked(applied.project);
    onApplied(applied);
    await projects.reload();
  });
  const a = x.applied;
  return (
    <div className="mt-2 space-y-2">
      <input className="field" list={list} aria-label={tr`Projeto do MAXQDA`} placeholder={tr`C:\\\\…\\\\projeto.mqda`} value={project} onFocus={(e) => e.currentTarget.select()} onChange={(e) => setPicked(e.target.value)} />
      <datalist id={list}>{projects.data?.map((p) => <option key={p.path} value={p.path}>{tr`salvo em ${at(p.saved_at)}`}</option>)}</datalist>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs">
        <label className="flex gap-1.5"><input type="radio" name={`modo-${x.id}`} checked={!inPlace} onChange={() => setInPlace(false)} />{tr`Gravar em uma cópia e deixar o projeto como está`}</label>
        <label className="flex gap-1.5"><input type="radio" name={`modo-${x.id}`} checked={inPlace} onChange={() => setInPlace(true)} />{tr`Atualizar o projeto, com cópia de segurança antes`}</label>
        <button className="btn btn-primary ml-auto" disabled={busy || running || !project.trim()} onClick={apply}>{busy ? tr`Aplicando…` : tr`Aplicar os códigos`}</button>
      </div>
      <ErrorNote>{error}</ErrorNote>
      {a && !busy && (
        <div role="status" className="border border-line rounded p-3 text-xs space-y-1">
          {a.up_to_date ? <p>{tr`Nenhum trecho para codificar em`} <b className="break-all">{a.project}</b>{tr`. Se você ainda não importou os PDFs desta exportação, importe-os, salve, feche o MAXQDA e aplique de novo.`}</p> : (
            <>
              <p className="font-medium">{tr`${a.matched} de ${times(marks, tr`trecho`, tr`trechos`)} com os códigos certos.`}</p>
              <p>{[a.created && times(a.created, tr`código criado`, tr`códigos criados`), a.memos_created && times(a.memos_created, tr`memo criado`, tr`memos criados`), a.memos_preserved && tr`${times(a.memos_preserved, tr`memo que já estava`, tr`memos que já estavam`)} no projeto ficou como lá`, a.docs_grouped && times(a.docs_grouped, tr`documento posto no grupo da coleção`, tr`documentos postos nos grupos das coleções`)].filter(Boolean).join(' · ')}</p>
              <p>{tr`Abra no MAXQDA:`} <b className="break-all">{a.project}</b></p>
              {a.backup && <p className="text-muted break-all">{tr`Como estava antes: ${a.backup}`}</p>}
            </>
          )}
          {a.left.length > 0 && (
            <details>
              <summary>{[a.orphans_count && times(a.orphans_count, tr`trecho não chegou ao MAXQDA`, tr`trechos não chegaram ao MAXQDA`), a.unmatched_count && times(a.unmatched_count, tr`segmento de lá não é destes trechos`, tr`segmentos de lá não são destes trechos`)].filter(Boolean).join(' · ') || tr`Para conferir`}</summary>
              {a.left.map((l, n) => <p key={n} className="mt-1.5">{l.documento}, p. {l.pagina}: {l.codigos}<span className="block text-muted">{l.trecho}</span></p>)}
            </details>
          )}
          <p className="text-muted">{at(a.at)}</p>
        </div>
      )}
    </div>
  );
}
