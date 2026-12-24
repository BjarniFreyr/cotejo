import { FormEvent, useEffect, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { namesOf } from '../codes/shared';
import { tr } from '../lang';
import { codeKey, codeParams, CodeSelect, CollectionFilter, FocusNote, OutsideOption, theseCodes, times, useCodeLimit, useCollection, useMap } from '../maps/shared';
import { href } from '../route';
import { Excerpt, pageLabel, yearLabel } from '../types';
import { Empty, ErrorNote, fileName, Loading, saveFile, Tabs, useAction, useData } from '../ui';

const BY = { obra: tr`Por obra`, tema: tr`Por tema`, codigo: tr`Por código` };

/** Excerpts of a work, or on a theme, to choose and take away in a .docx. */
export function Excerpts() {
  const { params, change } = useMap();
  const by = (params.get('por') ?? 'obra') as keyof typeof BY;
  const work = Number(params.get('obra'));
  const q = params.get('q') ?? '';
  const { codes, focus } = useShared();
  const collection = useCollection();
  const limit = useCodeLimit();
  // Only highlights have codes.
  const marks = by === 'codigo' || params.get('destaques') !== 'nao';
  // Of a whole book, the passages with citations are hundreds, so they come only when asked for.
  const passages = by !== 'codigo' && (params.get('trechos') ?? (by === 'tema' ? 'sim' : 'nao')) === 'sim';
  const works = useData(() => api.works({ sort: 'title', held: true, collection: focus?.key ?? '' }), [focus?.key]);
  const ready = by === 'obra' ? !!work : by === 'tema' ? !!q : !!limit.code;
  const { data, error } = useData(
    () => (ready && (marks || passages) ? api.excerpts(by === 'obra' ? { work_id: work, highlights: marks, passages } : { ...(by === 'tema' ? { q } : limit), collection, highlights: marks, passages }) : Promise.resolve(null)),
    [by, work, q, codeKey(limit), collection, marks, passages],
  );
  const search = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); change({ q: String(new FormData(e.currentTarget).get('q')).trim() }, true); };
  const empty = {
    obra: [tr`Escolha uma obra`, tr`Aqui aparecem os trechos que você destacou nela. Escolha os que quer e baixe um documento do Word, com a referência ABNT e a página.`],
    tema: [tr`Escreva um tema`, tr`Aqui aparecem os trechos do acervo que têm todas as palavras do tema, obra por obra. Use também os termos do idioma da obra.`],
    codigo: codes?.codes.some((c) => c.total) ? [tr`Escolha um código`, tr`Aqui aparecem os trechos que você codificou, obra por obra, com seu comentário e o que cada um cita.`] : [tr`Nenhum trecho codificado`, tr`Codifique seus destaques no Leitor, com a tecla E, e aqui você monta o fichamento de cada código.`],
  }[by];
  const nothing = { obra: tr`Você não destacou nada nesta obra. Marque “Trechos com citação” para ver os que o programa leu.`, tema: tr`Nenhum trecho tem todas essas palavras. Tente menos palavras.`, codigo: tr`Nenhum destaque destas obras tem ${theseCodes(limit)}.` }[by];
  const name = { obra: works.data?.items.find((w) => w.id === work)?.title ?? '', tema: q, codigo: namesOf(codes, limit) }[by];

  return (
    <>
      <Tabs value={by} options={BY} onChange={(v) => change({ por: v === 'obra' ? null : v, trechos: null })} />
      <div className="flex flex-wrap items-center gap-3 my-3">
        {by === 'obra' ? (
          <select className="input flex-1 max-w-2xl" aria-label={tr`Obra`} value={work || ''} onChange={(e) => change({ obra: e.target.value }, true)}>
            <option value="" disabled>{tr`Escolha uma obra…`}</option>
            <OutsideOption works={works.data?.items} value={work} />
            {works.data?.items.map((w) => <option key={w.id} value={w.id}>{w.title} ({yearLabel(w.year)})</option>)}
          </select>
        ) : by === 'codigo' ? <><CodeSelect value={limit} empty={tr`Escolha um código…`} onChange={(codes) => change(codeParams(codes), true)} /><CollectionFilter /></> : (
          <form key={q} onSubmit={search} className="flex flex-1 flex-wrap gap-2">
            <input className="field flex-1 min-w-60" name="q" type="search" required defaultValue={q} placeholder={tr`jornada de trabalho`} aria-label={tr`Tema`} />
            <CollectionFilter />
            <button className="btn btn-primary">{tr`Reunir`}</button>
          </form>
        )}
        {by !== 'codigo' && (
          <>
            <label className="flex gap-1.5 text-xs"><input type="checkbox" checked={marks} onChange={(e) => change({ destaques: e.target.checked ? null : 'nao' })} />{tr`Seus destaques do Zotero`}</label>
            <label className="flex gap-1.5 text-xs"><input type="checkbox" checked={passages} onChange={(e) => change({ trechos: e.target.checked ? 'sim' : 'nao' })} />{tr`Trechos com citação`}</label>
          </>
        )}
      </div>
      {by === 'obra' && <FocusNote className="mb-3">{tr`A lista tem só as obras de`}</FocusNote>}
      {!ready ? <Empty title={empty[0]}>{empty[1]}</Empty>
        : !data ? (marks || passages ? <Loading error={error} /> : <Empty title={tr`Nada para reunir`}>{tr`Marque os destaques, os trechos com citação ou os dois.`}</Empty>)
          : !data.total ? <Empty title={tr`Nenhum trecho`}>{nothing}</Empty>
            : <Chosen key={`${by}|${work}|${q}|${codeKey(limit)}|${collection}|${marks}|${passages}`} data={data} name={`Fichamento: ${name}`} />}
    </>
  );
}

function Chosen({ data, name }: { data: NonNullable<Awaited<ReturnType<typeof api.excerpts>>>; name: string }) {
  const all = data.groups.flatMap((g) => g.items);
  const [out, setOut] = useState<Set<string>>(new Set());
  const [title, setTitle] = useState(name);
  const [cites, setCites] = useState(true);
  useEffect(() => setTitle(name), [name]);
  const { busy, error, run } = useAction();
  const ids = all.filter((i) => !out.has(i.id)).map((i) => i.id);
  const toggle = (items: Excerpt[], on: boolean) => setOut((before) => { const next = new Set(before); items.forEach((i) => (on ? next.delete(i.id) : next.add(i.id))); return next; });
  return (
    <>
      <div className="card p-3 mb-3 flex flex-wrap items-center gap-2 sticky top-0 z-10">
        <input className="field flex-1 min-w-60" aria-label={tr`Título do documento`} value={title} maxLength={300} onChange={(e) => setTitle(e.target.value)} />
        <span className="text-xs text-muted">{tr`${ids.length} de ${times(all.length, tr`trecho`, tr`trechos`)}`}</span>
        <button className="btn" onClick={() => toggle(all, ids.length < all.length)}>{ids.length < all.length ? tr`Marcar todos` : tr`Desmarcar todos`}</button>
        <label className="flex gap-1.5 text-xs" title={tr`Embaixo de cada trecho, no documento, as obras e fontes que ele cita`}><input type="checkbox" checked={cites} onChange={(e) => setCites(e.target.checked)} />{tr`Dizer o que cada um cita`}</label>
        <button className="btn btn-primary" disabled={busy || !ids.length || !title.trim()} onClick={() => run(async () => saveFile(`${fileName(title)}.docx`, await api.exportExcerpts(title, ids, cites)))}>{busy ? tr`Montando…` : tr`Baixar .docx`}</button>
      </div>
      <ErrorNote>{error}</ErrorNote>
      {data.total > all.length && <p className="text-xs text-muted mb-2">{tr`São ${data.total} trechos; aparecem os ${all.length} primeiros. Escolha uma coleção ou acrescente uma palavra.`}</p>}
      {data.groups.map(({ work, items }) => (
        <section key={work.id} className="card p-4 mb-3">
          <h2 className="title flex gap-2 items-baseline">
            <input type="checkbox" aria-label={tr`Todos os trechos de ${work.title}`} checked={items.some((i) => !out.has(i.id))} onChange={(e) => toggle(items, e.target.checked)} />
            <span>{work.title} <span className="text-muted font-normal text-xs">{work.author} · {yearLabel(work.year)} · {times(items.length, tr`trecho`, tr`trechos`)}</span></span>
          </h2>
          <Items items={items} out={out} toggle={toggle} />
        </section>
      ))}
    </>
  );
}

function Items({ items, out, toggle }: { items: Excerpt[]; out: Set<string>; toggle: (items: Excerpt[], on: boolean) => void }) {
  const [shown, setShown] = useState(30);
  return (
    <>
      {items.slice(0, shown).map((i) => (
        <label key={i.id} className={`flex items-start gap-3 border-t border-line py-2.5 mt-2 ${out.has(i.id) ? 'opacity-50' : ''}`}>
          <input type="checkbox" className="mt-1" checked={!out.has(i.id)} onChange={(e) => toggle([i], e.target.checked)} />
          <span className="min-w-0 flex-1">
            <span className="quote block" style={i.color ? { borderLeft: `3px solid ${i.color}`, paddingLeft: 10 } : undefined}>{i.text}</span>
            {i.comment && <span className="block mt-1">{i.comment}</span>}
            <span className="block text-xs text-muted mt-1">
              <a className="link" href={href('leitor', i.work_id, { [i.id[0]]: i.id.slice(1) })}>{i.page_num || i.printed_page ? pageLabel(i) : tr`Abrir no Leitor`}</a>
              {i.cites && tr` · cita ${i.cites}`}{i.tags.length > 0 && ` · ${i.tags.join(', ')}`}
            </span>
          </span>
        </label>
      ))}
      {items.length > shown && <button className="btn w-full mt-2" onClick={() => setShown(shown + 100)}>{tr`Mostrar mais (${items.length - shown})`}</button>}
    </>
  );
}
