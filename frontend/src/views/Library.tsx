import { MouseEvent, useDeferredValue, useRef, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { FocusNote } from '../maps/shared';
import { go, href, useRoute } from '../route';
import { dayOf } from '../reader/Closing';
import { Closed, WORK_TYPES, WorkFile, yearLabel, zoteroLink } from '../types';
import { Dialog, ErrorNote, Loading, download, fileName, useAction, useData } from '../ui';
import { Chosen } from './Chosen';
import { Tablet, TabletOf, TabletSync, TabletTag, useTablet } from './Tablet';

const FILTERS = { author_id: '', work_type: '', sort: 'added', held: false, starred: false };

export function Library() {
  const { authors, bundles, counts, focus, reading, refresh } = useShared();
  const { id, params } = useRoute();
  const [q, setQ] = useState('');
  const [filters, setFilters] = useState(FILTERS);
  const bundleId = Number(params.get('conjunto')) || null;
  const authorId = Number(params.get('autor')) || null;
  const search = { q: useDeferredValue(q), ...filters, bundle_id: bundleId, collection: focus?.key ?? '' };
  const { data, error, reload } = useData(() => api.works(search), [JSON.stringify(search), counts.works, counts.citations, reading?.read]);
  const { data: closed } = useData(api.closed, []);
  const tablet = useTablet(true);
  const inTablet = new Map(tablet.data?.works.map((w) => [w.id, w.state]));
  const [where, setWhere] = useState<'' | 'in' | 'waiting' | 'out'>('');
  const items = data?.items.filter((w) => {
    const state = inTablet.get(w.id);
    return !where || (where === 'in' ? state === 'here' || state === 'behind' : where === 'waiting' ? state === 'waiting' || state === 'behind' : !state);
  }) ?? [];
  const action = useAction();
  const set = (patch: Partial<typeof FILTERS>) => setFilters((f) => ({ ...f, ...patch }));
  const changed = async () => { await Promise.all([refresh(), reload()]); };
  const bundle = bundles.find((b) => b.id === bundleId);

  const [picked, setPicked] = useState<Set<number>>(new Set());
  /** Only those on the screen: what a filter hides is not changed or deleted, and is marked again when it comes back. */
  const chosen = items.filter((w) => picked.has(w.id));
  /** The last work clicked, where Shift begins, and whether that click opened it: it is then the first of what Ctrl marks, as in Zotero. */
  const last = useRef({ id: 0, opened: true });
  const mark = (e: MouseEvent, i: number) => {
    const here = items[i].id;
    const many = e.shiftKey, one = e.ctrlKey || e.metaKey;
    const before = last.current;
    last.current = { id: here, opened: !many && !one };
    if (!many && !one) return;
    e.preventDefault(); // the browser would open the link in another window or tab
    const from = items.findIndex((w) => w.id === (before.id || Number(id)));
    const next = new Set(picked);
    if (many) items.slice(Math.min(from < 0 ? i : from, i), Math.max(from, i) + 1).forEach((w) => next.add(w.id));
    else {
      if (before.opened && !chosen.length && from >= 0 && from !== i) next.add(items[from].id);
      if (!next.delete(here)) next.add(here);
    }
    setPicked(next);
  };
  /** The panel of the open work reads it again when this changes. */
  const [turn, setTurn] = useState(0);

  return (
    <div className="grid lg:grid-cols-[210px_minmax(0,1fr)_minmax(0,420px)] h-full">
      <aside className="p-4 border-r border-line overflow-y-auto">
        <h2 className="font-semibold mb-2">Conjuntos de leitura</h2>
        <a className={`row block px-2 py-1 ${bundle ? '' : 'bg-raised'}`} href={href('biblioteca')}>Todas as obras</a>
        {bundles.map((b) => (
          <a key={b.id} className={`row flex px-2 py-1 ${b === bundle ? 'bg-raised' : ''}`} href={href('biblioteca', null, { conjunto: b.id })}>
            <span className="truncate flex-1">{b.name}</span><span className="text-muted">{b.items.length}</span>
          </a>
        ))}
        <form className="mt-3 flex gap-1" onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          action.run(async () => { await api.createBundle(new FormData(form).get('name') as string); form.reset(); await refresh(); });
        }}>
          <input className="input min-w-0 flex-1" name="name" required placeholder="Novo conjunto" aria-label="Nome do novo conjunto" />
          <button className="btn" disabled={action.busy}>Criar</button>
        </form>
        <ErrorNote>{action.error}</ErrorNote>
        <h2 className="font-semibold mt-6 mb-1">Obras citadas</h2>
        <a className="link" href={href('biblioteca', 'citadas')}>Conferir por obra citada</a>
        <p className="text-xs text-muted mt-1">Corrigir ou juntar uma obra em todas as que a citam.</p>
        <h2 className="font-semibold mt-6 mb-1">Tablet</h2>
        <a className="link" href={href('biblioteca', 'tablet')}>Livros no tablet</a>
        <p className="text-xs text-muted mt-1">Enviar várias obras de uma vez, e ver as que já estão lá.</p>
        {!!tablet.data?.asked && <a className="link text-xs block mt-1" href={href('biblioteca', 'tablet')}><b>{tablet.data.asked === 1 ? '1 correção feita no tablet' : `${tablet.data.asked} correções feitas no tablet`}</b> para aplicar</a>}
        <div className="mt-2"><TabletSync tablet={tablet} /></div>
        <h2 className="font-semibold mt-6 mb-1">MAXQDA</h2>
        <a className="link" href={href('biblioteca', 'maxqda')}>Levar as obras fechadas</a>
        <p className="text-xs text-muted mt-1">Com códigos, memos, comentários e o que cada trecho cita.</p>
      </aside>

      <section className="p-4 overflow-y-auto">
        <input id="busca" className="field" type="search" value={q} onChange={(e) => setQ(e.target.value)}
          placeholder="Buscar em títulos, autores e no texto das obras (Ctrl+K)" aria-label="Buscar no acervo" />
        <div className="flex flex-wrap items-center gap-3 my-3 text-xs">
          <select className="input max-w-48" aria-label="Autor" value={filters.author_id} onChange={(e) => set({ author_id: e.target.value })}>
            <option value="">Todos os autores</option>
            {authors.filter((a) => a.works && (!data || data.author_ids.includes(a.id) || String(a.id) === filters.author_id)).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
          <select className="input" aria-label="Tipo" value={filters.work_type} onChange={(e) => set({ work_type: e.target.value })}>
            <option value="">Todos os tipos</option>
            {[...new Set([...(data?.types ?? []), filters.work_type])].filter(Boolean).map((t) => <option key={t} value={t}>{WORK_TYPES[t] ?? t}</option>)}
          </select>
          <select className="input" aria-label="Ordem" value={filters.sort} onChange={(e) => set({ sort: e.target.value })}>
            <option value="added">Mais recentes no acervo</option>
            <option value="title">Título</option>
            <option value="year_desc">Ano, do mais novo</option>
            <option value="year_asc">Ano, do mais antigo</option>
            <option value="cites">Número de citações</option>
          </select>
          <label className="flex gap-1.5"><input type="checkbox" checked={filters.held} onChange={(e) => set({ held: e.target.checked })} />Com o texto</label>
          <label className="flex gap-1.5"><input type="checkbox" checked={filters.starred} onChange={(e) => set({ starred: e.target.checked })} />Favoritas</label>
          {tablet.data?.tool && (
            <select className="input" aria-label="Tablet" value={where} onChange={(e) => setWhere(e.target.value as typeof where)}>
              <option value="">No tablet ou não</option>
              <option value="in">No tablet</option>
              <option value="waiting">Falta baixar no tablet</option>
              <option value="out">Fora do tablet</option>
            </select>
          )}
        </div>
        <FocusNote className="mb-3">Só aparecem as obras de</FocusNote>
        {bundle && <BundleBar id={bundle.id} name={bundle.name} onDeleted={async () => { go('biblioteca'); await refresh(); }} />}
        {!data ? <Loading error={error} /> : !items.length ? <p className="text-muted p-4">{bundle && !bundle.items.length ? 'Este conjunto está vazio. Abra uma obra e adicione-a.' : 'Nenhuma obra com esses filtros.'}</p> : items.map((w, i) => (
          <a key={w.id} href={href('biblioteca', w.id, { conjunto: bundleId })} title={`${w.held ? 'Dois cliques abrem no Leitor. ' : ''}Ctrl ou Shift e clique marcam várias`}
            onMouseDown={(e) => { if (e.shiftKey) e.preventDefault(); /* or it selects the text in between */ }} onClick={(e) => mark(e, i)}
            onDoubleClick={(e) => { if (w.held && !e.ctrlKey && !e.metaKey && !e.shiftKey) go('leitor', w.id); }}
            className={`row block px-3 py-2.5 border-b border-line ${picked.has(w.id) ? 'bg-[#1d5fb8]/30' : String(w.id) === id ? 'bg-raised' : ''}`}>
            <div className="font-medium">{picked.has(w.id) && <span className="text-accent" role="img" aria-label="Marcada">✓ </span>}{w.starred ? '★ ' : ''}{w.title} <TabletTag state={inTablet.get(w.id)} /></div>
            <div className="text-muted text-xs mt-0.5">
              {[w.authors || 'Autor não informado', yearLabel(w.year), WORK_TYPES[w.work_type] ?? w.work_type, w.cites && `${w.cites} citações`, !w.held && 'só referência', !!w.reading_only && 'só leitura', closed?.[w.id] && (closed[w.id].reopened ? 'reaberta' : '✓ fechada')].filter(Boolean).join(' · ')}
            </div>
          </a>
        ))}
        <Chosen works={chosen} tablet={tablet} onClear={() => setPicked(new Set())}
          onChange={async () => { setTurn((n) => n + 1); await changed(); }}
          onDeleted={async (ids) => { setPicked(new Set([...picked].filter((x) => !ids.includes(x)))); if (ids.includes(Number(id))) go('biblioteca', null, { conjunto: bundleId }); await changed(); }} />
      </section>

      <aside className="p-4 border-l border-line overflow-y-auto">
        {authorId ? <AuthorPanel id={authorId} /> : id ? <WorkPanel key={id} id={Number(id)} closed={closed?.[Number(id)]} tablet={tablet} turn={turn} onChange={changed} /> : <p className="text-muted">Escolha uma obra para ver os detalhes.</p>}
      </aside>
    </div>
  );
}

function BundleBar({ id, name, onDeleted }: { id: number; name: string; onDeleted: () => Promise<void> }) {
  const { error, run } = useAction();
  const save = (format: 'markdown' | 'bibtex') => run(async () => {
    const e = await api.exportBundle(id);
    download(`${fileName(name)}.${format === 'bibtex' ? 'bib' : 'md'}`, e[format], 'text/plain');
  });
  return (
    <div className="mb-3">
      <div className="flex items-center gap-2">
        <h2 className="title flex-1">{name}</h2>
        <button className="btn" onClick={() => save('bibtex')}>Baixar BibTeX</button>
        <button className="btn" onClick={() => save('markdown')}>Baixar lista</button>
        <button className="btn btn-danger" onClick={() => confirm(`Apagar o conjunto “${name}”? As obras continuam no acervo.`) && run(async () => { await api.deleteBundle(id); await onDeleted(); })}>Apagar</button>
      </div>
      <ErrorNote>{error}</ErrorNote>
    </div>
  );
}

function WorkPanel({ id, closed, tablet, turn, onChange }: { id: number; closed?: Closed; tablet: Tablet; turn: number; onChange: () => Promise<void> }) {
  const { bundles, counts, reading, watchReading, watchReview } = useShared();
  const { data: w, error: loadError, reload } = useData(() => api.work(id), [id, counts.citations, reading?.read, turn]);
  const [confirming, setConfirming] = useState<'delete' | 'reread' | null>(null);
  const { busy, error, run } = useAction();
  if (!w) return <Loading error={loadError} />;
  const after = async () => { await Promise.all([onChange(), reload()]); };
  const uploaded = w.documents.some((d) => d.source === 'upload' && d.found);
  const mainPdf = w.documents.find((d) => d.is_main);

  return (
    <div className="space-y-4">
      <div>
        <h2 className="title">{w.title}</h2>
        <p className="mt-1">
          {w.people.length ? w.people.map((a, i) => (
            <span key={i}>{i > 0 && '; '}{a.id ? <a className="link" href={href('biblioteca', null, { autor: a.id })}>{a.name}</a> : a.name}{a.role === 'editor' && ' (org.)'}</span>
          )) : <span className="text-muted">Autor não informado</span>}
        </p>
        <p className="text-muted text-xs mt-1">{[w.venue, yearLabel(w.year), WORK_TYPES[w.work_type] ?? w.work_type, w.language, w.doi && `DOI ${w.doi}`].filter(Boolean).join(' · ')}</p>
        <p className="text-muted text-xs mt-1">Chave: <code>{w.bib_key}</code></p>
      </div>
      <div className="flex flex-wrap gap-2">
        {w.documents.length > 0 && <a className="btn btn-primary" href={href('leitor', w.id)}>Abrir no Leitor</a>}
        {w.zotero_key && <a className="btn" href={`zotero://select/library/items/${w.zotero_key}`}>Mostrar no Zotero</a>}
        {w.cites > 0 && w.people[0]?.id && <a className="btn" href={href('mapas', 'citados', { a: w.people[0].id })}>Ver no mapa</a>}
        <button className="btn" disabled={busy} onClick={() => run(async () => { await api.star(w.id); await after(); })}>{w.starred ? '★ Favorita' : '☆ Favoritar'}</button>
      </div>
      <ErrorNote>{error}</ErrorNote>
      {closed && <p className="text-xs text-muted">{closed.reopened ? `Fechada em ${dayOf(closed.closed_at)} e reaberta: ${closed.reopened}.` : `Fechada em ${dayOf(closed.closed_at)}: os trechos codificados estão conferidos.`}</p>}
      {w.cites > 0 && (
        <p className="text-xs text-muted">
          {w.cites} citações extraídas{w.declared_ref_count > 0 && `; ${w.extracted_ref_count} de ${w.declared_ref_count} notas ou referências lidas`}.
        </p>
      )}

      {!!w.reading_only && <p className="text-xs text-muted">Só leitura: as citações desta obra não são extraídas. Se quiser, leia-as depois, com o botão abaixo.</p>}

      {w.documents.length > 0 && (
        <section>
          <h3 className="font-semibold mb-1">Arquivos</h3>
          {w.documents.map((d) => <FileRow key={d.id} file={d} onlyText={!!w.reading_only && !!d.is_main} />)}
        </section>
      )}
      <TabletOf id={id} tablet={tablet} />

      {bundles.length > 0 && (
        <section>
          <h3 className="font-semibold mb-1">Conjuntos</h3>
          {bundles.map((b) => {
            const inside = b.items.some((x) => x.id === w.id);
            return (
              <label key={b.id} className="flex gap-2 py-0.5">
                <input type="checkbox" checked={inside} disabled={busy} onChange={() => run(async () => { await (inside ? api.removeFromBundle(b.id, w.id) : api.putInBundle(b.id, w.id)); await after(); })} />{b.name}
              </label>
            );
          })}
        </section>
      )}

      {w.cited_in.length > 0 && (
        <section>
          <h3 className="font-semibold mb-1">Citada no acervo por</h3>
          {[...new Map(w.cited_in.map((c) => [c.work_id, c])).values()].map((c) => (
            <p key={c.work_id}><a className="link" href={href('leitor', c.work_id, { c: c.id })}>{c.title} ({yearLabel(c.year)})</a></p>
          ))}
        </section>
      )}

      <div className="flex gap-2 pt-4 border-t border-line">
        {mainPdf?.found && <button className="btn" onClick={() => setConfirming('reread')}>{w.reading_only ? 'Ler as citações' : 'Reler as citações'}</button>}
        <button className="btn btn-danger" onClick={() => setConfirming('delete')}>Excluir do acervo</button>
      </div>
      {confirming === 'reread' && (
        <Dialog title={w.reading_only ? 'Ler as citações?' : 'Reler as citações?'} onClose={() => setConfirming(null)}>
          <p>{w.reading_only ? 'O programa procura as notas e as citações no arquivo, e a obra passa a contar nos mapas. Um livro inteiro pode levar alguns minutos.' : `As ${w.cites} citações atuais são substituídas pelas de uma nova leitura do arquivo. As que você confirmou ou corrigiu no Leitor ficam como estão, e os trechos usados em hipóteses também.`}</p>
          <ErrorNote>{error}</ErrorNote>
          <button className="btn btn-primary mt-4" disabled={busy} onClick={() => run(async () => { await api.reextract(w.id); watchReading(); watchReview(); await after(); setConfirming(null); })}>{busy ? 'Lendo…' : w.reading_only ? 'Ler' : 'Reler'}</button>
        </Dialog>
      )}
      {confirming === 'delete' && (
        <Dialog title="Excluir do acervo?" onClose={() => setConfirming(null)}>
          <p>Sai a obra “{w.title}”{w.cites > 0 && `, com ${w.cites} citações`}{uploaded && ' e a cópia do PDF em data\\pdfs'}. Não dá para desfazer.</p>
          {w.zotero_key && <p className="mt-2">No Zotero nada muda: o item e o arquivo continuam lá. A sincronização não traz esta obra de volta, a não ser que você a importe de novo.</p>}
          <ErrorNote>{error}</ErrorNote>
          <button className="btn btn-danger mt-4" disabled={busy} onClick={() => run(async () => { await api.deleteWork(w.id); go('biblioteca'); await onChange(); })}>Excluir</button>
        </Dialog>
      )}
    </div>
  );
}

const FILE_STATUS = { pending: 'na fila para ler as citações', reading: 'lendo as citações agora', read: 'citações lidas', stored: 'citações não lidas' };

/** Of a work that is only to be read. */
const TEXT_STATUS: typeof FILE_STATUS = { ...FILE_STATUS, pending: 'na fila para ler o texto', reading: 'lendo o texto agora', read: 'texto lido, sem as citações' };

function FileRow({ file: d, onlyText }: { file: WorkFile; onlyText: boolean }) {
  const status = d.status === 'error' ? d.error : (onlyText ? TEXT_STATUS : FILE_STATUS)[d.status];
  return (
    <p className="py-0.5">
      <span className="break-words">{d.name}</span>
      <span className={`block text-xs ${d.found && d.status !== 'error' ? 'text-muted' : 'text-[#ffb4b4]'}`}>
        {d.found ? status : 'O arquivo não está no caminho indicado.'}
        {d.zotero_key && d.found && <> · <a className="link" href={zoteroLink(d)}>Abrir no Zotero</a></>}
      </span>
    </p>
  );
}

function AuthorPanel({ id }: { id: number }) {
  const { data: a, error } = useData(() => api.author(id), [id]);
  if (!a) return <Loading error={error} />;
  return (
    <div className="space-y-4">
      <div>
        <h2 className="title">{a.name}</h2>
        {a.affiliation && <p className="text-muted text-xs">{a.affiliation}</p>}
        {a.currents.map((c) => <a key={c.id} className="link text-xs mr-2" href={href('mapas', 'correntes', { corrente: c.id })}>{c.name}</a>)}
      </div>
      {a.most_cited.length > 0 && <a className="btn inline-block" href={href('mapas', 'citados', { a: a.id })}>Ver no mapa</a>}
      <section>
        <h3 className="font-semibold mb-1">Obras no acervo</h3>
        {a.works.map((w) => <p key={w.id}><a className="link" href={href('biblioteca', w.id)}>{w.title} ({yearLabel(w.year)})</a></p>)}
        {!a.works.length && <p className="text-muted">Nenhuma.</p>}
      </section>
      {a.coauthors.length > 0 && (
        <section>
          <h3 className="font-semibold mb-1">Escreveu com</h3>
          {a.coauthors.map((c) => <p key={c.name}>{c.id ? <a className="link" href={href('biblioteca', null, { autor: c.id })}>{c.name}</a> : c.name}</p>)}
        </section>
      )}
      {a.cited_in.length > 0 && (
        <section>
          <h3 className="font-semibold mb-1">Citado em</h3>
          {a.cited_in.map((c) => <p key={c.work_id}><a className="link" href={href('leitor', c.work_id, { q: a.name })}>{c.title} ({yearLabel(c.year)})</a> <span className="text-muted">{c.citations}×</span></p>)}
        </section>
      )}
    </div>
  );
}
