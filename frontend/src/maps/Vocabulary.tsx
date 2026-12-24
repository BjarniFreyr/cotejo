import { FormEvent, useEffect, useMemo, useState } from 'react';
import { api } from '../api';
import { listed, Row } from '../csv';
import { LOCALE, tr } from '../lang';
import { href } from '../route';
import { MapWork, pageLabel, Tried, Vocabulary as Counted, VocabularyBy, VocabularyEntry, VocabularyKind, yearLabel } from '../types';
import { Dialog, Empty, ErrorNote, Loading, Tabs, useAction, useData } from '../ui';
import { Cell, Heat, useChosen } from './Heat';
import { cut, ExportCsv, fullWork, scopeKey, shortWork, times, useEscape, useMap, useScope, WithPanel } from './shared';

const KINDS: Record<VocabularyKind, string> = { term: tr`Termos`, place: tr`Lugares` };
const NEW: Record<VocabularyKind, string> = { term: tr`Novo termo`, place: tr`Novo lugar` };
const BY: Record<VocabularyBy, string> = { work: tr`Obras`, collection: tr`Coleções`, current: tr`Correntes` };
const FILTER = { collection: 'colecao', current: 'corrente' };
const MEASURES = { '': tr`Contagem`, taxa: tr`Por 10 mil palavras` };
const EACH = 10000;
const number = (n: number) => n.toLocaleString(LOCALE);
const found = (n: number) => times(n, tr`vez`, tr`vezes`).replace(/^\d+/, number(n));
const decimal = (rate: number) => (rate < 0.05 ? tr`<0,1` : rate.toLocaleString(LOCALE, { minimumFractionDigits: rate < 10 ? 1 : 0, maximumFractionDigits: rate < 10 ? 1 : 0 }));

/** How many times the user's words and places are in the text of each work, collection or current. */
export function Vocabulary() {
  const { collection, current, year_from, year_to } = useScope();
  const scope = { collection, current, year_from, year_to }; // the text has no codes and no citations
  const { params, change } = useMap();
  const kind: VocabularyKind = params.get('tipo') === 'lugar' ? 'place' : 'term';
  const by = (params.get('por') ?? 'work') as VocabularyBy;
  const relative = params.get('medida') === 'taxa';
  const notes = !!params.get('notas');
  const [editing, setEditing] = useState<VocabularyEntry | 'new' | null>(null);
  const start = useAction();
  const { data, error, reload } = useData(() => api.vocabulary(scope, kind, by, notes).then((d) => ({ ...d, kind, by, notes })), [scopeKey(scope), kind, by, notes]);
  const none = data && !data.rows.length;
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 mb-4">
        <Tabs value={kind} options={KINDS} onChange={(k) => change({ tipo: k === 'place' ? 'lugar' : null, s: null })} />
        <Tabs value={by} options={BY} onChange={(por) => change({ por: por === 'work' ? null : por, s: null })} />
        <Tabs value={relative ? 'taxa' : ''} options={MEASURES} onChange={(medida) => change({ medida: medida || null })} />
        <label className="flex items-center gap-1.5 text-xs text-muted" title={tr`As notas são cheias de lugares de edição e de títulos`}><input type="checkbox" checked={notes} onChange={(e) => change({ notas: e.target.checked ? 1 : null, s: null })} />{tr`Contar também nas notas`}</label>
        <button className="btn btn-primary" onClick={() => setEditing('new')}>{NEW[kind]}</button>
      </div>
      {!data ? <><Loading error={error} />{!error && <p className="text-muted text-xs px-4">{tr`Na primeira vez, o programa passa pelo texto de todas as obras, o que leva alguns segundos.`}</p>}</>
        : none ? (
          <Empty title={data.kind === 'place' ? tr`Nenhum lugar na lista` : tr`Nenhum termo na lista`}>
            <p>{tr`Diga o que procurar, com as formas em português e em inglês, e veja em que obras aparece. A busca é no texto inteiro, e não só nas citações.`}</p>
            <p className="mt-4"><button className="btn btn-primary" disabled={start.busy} onClick={() => start.run(async () => { await api.startVocabulary(kind); await reload(); })}>{tr`Começar com uma lista sugerida`}</button></p>
            <p className="text-xs mt-2">{tr`${data.kind === 'place' ? tr`Países, províncias e cidades.` : tr`Trabalho, operários, greve, propriedade, imprensa e outros.`} Depois você muda ou apaga o que quiser.`}</p>
            <ErrorNote>{start.error}</ErrorNote>
          </Empty>
        ) : !data.works.length ? <Empty title={tr`Nenhuma obra lida`}>{tr`Mude os filtros, ou importe obras com texto.`}</Empty>
          : data.by !== 'work' && data.columns.every((c) => !c.key) && !scope[data.by] ? (
            data.by === 'current' ? <Empty title={tr`Nenhuma corrente com obras do acervo`}>{tr`Ponha autores com obra no acervo em`} <a className="link" href={href('mapas', 'correntes')}>{tr`correntes`}</a> {tr`para comparar o vocabulário delas.`}</Empty>
              : <Empty title={tr`Nenhuma coleção com obras`}><a className="link" href={href('biblioteca', 'zotero')}>{tr`Sincronize com o Zotero`}</a> {tr`para trazer as coleções.`}</Empty>
          ) : <Table data={data} relative={relative} onEdit={setEditing} />}
      {editing && <Editor kind={kind} entry={editing === 'new' ? null : editing} notes={notes} onClose={() => setEditing(null)}
        onSaved={async (gone) => { setEditing(null); if (gone) change({ s: null }); await reload(); }} />}
    </>
  );
}

type Shown = Counted & { kind: VocabularyKind; by: VocabularyBy; notes: boolean };

function Table({ data, relative, onEdit }: { data: Shown; relative: boolean; onEdit: (e: VocabularyEntry) => void }) {
  const { by, notes } = data;
  const { change } = useMap();
  const at = useChosen();
  useEscape(() => (at.cell || at.row || at.column != null) && at.choose(null));

  const { works, rows, columns, all, value } = useMemo(() => {
    const works = new Map(data.works.map((w) => [w.id, w]));
    const words = (ids: number[]) => ids.reduce((n, id) => n + (works.get(id)?.words ?? 0), 0);
    const count = (e: VocabularyEntry, ids: number[]) => ids.reduce((n, id) => n + (e.counts[id] ?? 0), 0);
    const every = data.works.map((w) => w.id);
    const rate = (n: number, of: number) => (of ? (n * EACH) / of : 0);
    const rows = data.rows.map((entry) => ({ entry, total: count(entry, every) })).sort((a, b) => b.total - a.total);
    // A column with none of the words says little among eighty, and how many there are is said beside.
    const columns = data.columns.map((c) => ({ ...c, name: by === 'work' ? shortWork(works.get(c.works[0])!) : c.label, words: words(c.works), total: data.rows.reduce((n, e) => n + count(e, c.works), 0) })).filter((c) => c.total);
    const value = (e: VocabularyEntry, c: (typeof columns)[number]) => { const n = count(e, c.works); return { n, rate: rate(n, c.words) }; };
    return { works, rows, columns, all: words(every), value };
  }, [data]);

  const cells = useMemo(() => new Map(rows.map(({ entry }) => [String(entry.id), new Map(columns.flatMap((c): [string, Cell][] => {
    const { n, rate } = value(entry, c);
    return n ? [[c.key, { value: relative ? rate * 100 : n, text: relative ? decimal(rate) : n, says: tr`${entry.name} em ${c.name}: ${found(n)}, ${decimal(rate)} a cada 10 mil palavras.` }]] : [];
  }))])), [rows, columns, relative]);
  const show = (n: number, of: number) => (relative ? decimal(of ? (n * EACH) / of : 0) : number(n));
  const heads = useMemo(() => rows.map(({ entry, total }) => ({ key: String(entry.id), name: entry.name, title: tr`Procurado como: ${entry.variants.join(', ')}`, total: total ? show(total, all) : 0 })), [rows, relative]);
  const tops = useMemo(() => columns.map((c) => ({
    key: c.key, name: c.name, total: '',
    title: tr`${by === 'work' ? c.label : `${c.label}, ${times(c.works.length, tr`obra`, tr`obras`)}`}: ${number(c.words)} palavras`,
    open: by !== 'work' && c.more ? () => change({ [FILTER[by]]: c.key, s: null }, true) : undefined,
  // eslint-disable-next-line react-hooks/exhaustive-deps
  })), [columns]);

  const row = rows.find((r) => String(r.entry.id) === (at.cell?.row ?? at.row))?.entry;
  const column = columns.find((c) => c.key === (at.cell?.column ?? at.column));
  const sheet = (): Row[] => [
    [KINDS[data.kind], tr`Procurado como`, relative ? tr`A cada 10 mil palavras, em todas [${all}]` : 'Total', ...columns.map((c) => `${by === 'work' ? fullWork(works.get(c.works[0])!) : c.label}${relative ? ` [${c.words}]` : ''}`)],
    ...rows.map(({ entry, total }) => [entry.name, listed(entry.variants), relative ? round((total * EACH) / (all || 1)) : total, ...columns.map((c) => { const v = value(entry, c); return relative ? round(v.rate) : v.n; })]),
  ];

  const panel = row && (column || !at.cell) ? <OfEntry key={`${row.id}|${column?.key ?? ''}|${notes}`} entry={row} notes={notes} works={(column ? column.works.map((id) => works.get(id)!) : data.works).filter((w) => row.counts[w.id])}
    where={column && (by === 'work' ? null : column.label)} total={column ? value(row, column).n : rows.find((r) => r.entry === row)!.total} onEdit={() => onEdit(row)} />
    : column ? (
      <>
        <button className="btn float-right ml-2" onClick={() => at.choose(null)}>{tr`Fechar`}</button>
        <h2 className="title">{cut(column.label, 160)}</h2>
        <p className="text-muted text-xs mt-1 mb-3">{tr`${number(column.words)} palavras contadas`}</p>
        {rows.map(({ entry }) => ({ entry, ...value(entry, column) })).filter((x) => x.n).sort((a, b) => b.n - a.n).map(({ entry, n, rate }) => (
          <button key={entry.id} className="row flex w-full gap-3 text-left py-1.5 px-2 border-t border-line rounded-none" onClick={() => at.choose(`c\n${column.key}\n${entry.id}`)}>
            <span className="flex-1">{entry.name}</span><span className="tabular-nums">{number(n)}</span><span className="tabular-nums text-muted w-16 text-right" title={tr`A cada 10 mil palavras`}>{decimal(rate)}</span>
          </button>
        ))}
      </>
    ) : <About data={data} shown={new Set(columns.flatMap((c) => c.works)).size} words={all} />;
  return (
    <WithPanel panel={panel}>
      <Heat rows={heads} columns={tops} cells={cells} total={relative ? tr`Em todas` : 'Total'}
        action={<ExportCsv name={tr`${data.kind === 'place' ? tr`lugares` : tr`vocabulario`}-por-${{ work: tr`obra`, collection: tr`colecao`, current: tr`corrente` }[by]}${relative && tr`-10-mil`}${notes && tr`-com-notas`}`} rows={sheet} />}
        hint={tr`${relative ? tr`O número é o de vezes a cada 10 mil palavras.` : tr`O número é o de vezes que aparece no texto.`} Clique nele para ler os trechos, ou no nome para ver as formas encontradas e mudá-las.`} />
    </WithPanel>
  );
}

const round = (n: number) => Math.round(n * 100) / 100;

function About({ data, shown, words }: { data: Shown; shown: number; words: number }) {
  const silent = data.works.length - shown;
  return (
    <>
      <h2 className="title mb-2">{data.kind === 'place' ? tr`Onde se fala de cada lugar` : tr`Onde está cada termo`}</h2>
      <p className="text-xs text-muted">{tr`${number(words)} palavras em ${times(data.works.length, tr`obra`, tr`obras`)}.${silent > 0 && tr` ${silent === 1 ? tr`Uma obra não tem` : tr`${silent} obras não têm`} nada da lista e não ${silent === 1 ? tr`aparece` : tr`aparecem`}.`}${data.unread > 0 && tr` ${data.unread === 1 ? tr`Uma obra ainda não tem` : tr`${data.unread} obras ainda não têm`} texto lido.`}`}</p>
      <p className="text-xs text-muted mt-2">{tr`Conta o que o autor escreveu${data.notes ? tr`, com as notas` : tr`, sem as notas`}. As bibliografias e os índices do fim ficam de fora, porque ali “Londres” é quase sempre lugar de edição. O programa os reconhece pelo título e pelo aspecto, e algum pode escapar.`}</p>
      <p className="text-xs text-muted mt-2">{tr`Uma obra longa tem números maiores só por isso. Para comparar um livro com um artigo, use`} <strong>{tr`Por 10 mil palavras`}</strong>.</p>
      <p className="text-xs text-muted mt-2">{tr`Um zero pode ser só falta de uma forma: a obra usa outra palavra, outra língua ou outra grafia, ou o texto digitalizado tem erros. E uma forma pode achar o que não é: “menores” também está em “vencimentos menores”. Clique no nome de uma linha para ver o que foi encontrado.`}</p>
      {data.by !== 'work' && <p className="text-xs text-muted mt-2">{tr`Uma obra que está em duas ${data.by === 'collection' ? tr`coleções` : tr`correntes`} conta nas duas.${data.by === 'current' && tr` A corrente de uma obra é a dos seus autores.`}`}</p>}
    </>
  );
}

// --------------------------------------------------------------------------- one word, and its passages

const FORMS = 12;

function OfEntry({ entry, works, where, total, notes, onEdit }: { entry: VocabularyEntry; works: MapWork[]; where?: string | null; total: number; notes: boolean; onEdit: () => void }) {
  const { choose } = useMap();
  const [open, setOpen] = useState<number | null>(works.length === 1 ? works[0].id : null);
  const [all, setAll] = useState(false);
  const sorted = [...works].sort((a, b) => entry.counts[b.id] - entry.counts[a.id]);
  return (
    <>
      <div className="float-right ml-2 flex gap-2"><button className="btn" onClick={onEdit}>{tr`Editar`}</button><button className="btn" onClick={() => choose(null)}>{tr`Fechar`}</button></div>
      <h2 className="title">{entry.name}</h2>
      <p className="text-muted text-xs mt-1">{found(total)}{works.length === 1 ? '' : tr` em ${times(works.length, tr`obra`, tr`obras`)}`}{where && <> · {where}</>}</p>
      {works.length !== 1 && (
        <div className="mt-3 text-xs">
          <h3 className="text-muted mb-1">{tr`Formas encontradas${where && tr`, em todas as obras`}`}</h3>
          {!entry.forms.length && <p>{tr`Nenhuma. Foi procurado como: ${entry.variants.join(', ')}.`}</p>}
          <p className="flex flex-wrap gap-1.5">{entry.forms.slice(0, all ? undefined : FORMS).map((f) => <span key={f.form} className="px-1.5 rounded bg-raised">{f.form} <span className="text-muted tabular-nums">{number(f.count)}</span></span>)}
            {entry.forms.length > FORMS && !all && <button className="link" onClick={() => setAll(true)}>{tr`mais ${entry.forms.length - FORMS}`}</button>}</p>
        </div>
      )}
      {works.length === 1 ? <><h3 className="font-semibold mt-3">{works[0].title} <span className="text-muted font-normal">({yearLabel(works[0].year)})</span></h3><Places entry={entry} work={works[0].id} notes={notes} /></>
        : <div className="mt-4">{sorted.map((w) => (
          <section key={w.id} className="border-t border-line">
            <button className="row flex w-full gap-3 text-left py-1.5 px-2 rounded-none" aria-expanded={open === w.id} onClick={() => setOpen(open === w.id ? null : w.id)}>
              <span className="flex-1 min-w-0">{cut(w.title, 90)} <span className="text-muted">({[w.author, yearLabel(w.year)].filter(Boolean).join(', ')})</span></span><span className="tabular-nums">{number(entry.counts[w.id])}</span>
            </button>
            {open === w.id && <div className="px-2"><Places entry={entry} work={w.id} notes={notes} /></div>}
          </section>
        ))}</div>}
    </>
  );
}

function Places({ entry, work, notes }: { entry: VocabularyEntry; work: number; notes: boolean }) {
  const [shown, setShown] = useState(15);
  const { data, error } = useData(() => api.vocabularyPassages(entry.id, work, notes), [entry, work, notes]);
  if (!data) return <Loading error={error} />;
  return (
    <>
      {data.hits.slice(0, shown).map((h) => (
        <article key={h.start.join()} className="border-t border-line py-2.5">
          <p className="text-xs mb-1"><a className="link" href={href('leitor', work, { t: [...h.start, ...h.end].join('.') })}>{pageLabel(h)}</a>{h.in_note && <span className="text-muted"> {tr`· em nota`}</span>}</p>
          <p className="quote">{h.before}<mark className="bg-[#ffd400] text-black rounded-sm">{h.match}</mark>{h.after}</p>
        </article>
      ))}
      {data.hits.length > shown && <button className="btn w-full" onClick={() => setShown(shown + 40)}>{tr`Mostrar mais (${number(data.hits.length - shown)})`}</button>}
      {data.total > data.hits.length && shown >= data.hits.length && <p className="text-xs text-muted mt-2">{tr`Aparecem os primeiros ${data.hits.length} de ${number(data.total)}. Para ver os outros, use a busca no texto, no Leitor.`}</p>}
    </>
  );
}

// --------------------------------------------------------------------------- writing one

const waysIn = (text: string) => text.split(/[\n,;]/).map((w) => w.trim()).filter(Boolean);

function Editor({ kind, entry, notes, onClose, onSaved }: { kind: VocabularyKind; entry: VocabularyEntry | null; notes: boolean; onClose: () => void; onSaved: (gone: boolean) => Promise<void> }) {
  const [name, setName] = useState(entry?.name ?? '');
  const [text, setText] = useState(entry?.variants.join('\n') ?? '');
  const [tried, setTried] = useState<Tried | null>(null);
  const [refused, setRefused] = useState('');
  const { busy, error, run } = useAction();
  const written = waysIn(text);
  const ways = written.length ? written : waysIn(name);
  const key = ways.join('\n');

  useEffect(() => {
    let mine = true;
    setRefused('');
    if (key.length < 2) { setTried(null); return; }
    const timer = setTimeout(() => api.tryVocabulary(ways, notes).then((t) => mine && setTried(t), (e) => { if (mine) { setTried(null); setRefused(e.message); } }), 350);
    return () => { mine = false; clearTimeout(timer); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, notes]);

  const save = (e: FormEvent) => {
    e.preventDefault();
    run(async () => {
      const body = { kind, name, variants: ways };
      await (entry ? api.updateVocabulary(entry.id, body) : api.addVocabulary(body));
      await onSaved(false);
    });
  };
  return (
    <Dialog title={entry ? entry.name : NEW[kind]} onClose={onClose}>
      <form onSubmit={save} className="space-y-3">
        <label className="block"><span className="text-xs text-muted">{tr`Nome da linha`}</span><input className="field" data-first required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder={kind === 'place' ? tr`Nova York` : tr`Jornada de trabalho`} /></label>
        <label className="block"><span className="text-xs text-muted">{tr`Formas a procurar, uma em cada linha, em qualquer língua. Vazio, vale o nome.`}</span>
          <textarea className="field" rows={6} value={text} onChange={(e) => setText(e.target.value)} placeholder={kind === 'place' ? tr`Nova York\nNova Iorque\nNew York` : tr`jornada de trabalho\nworking day\nworking hours`} /></label>
        <ul className="text-xs text-muted list-disc pl-4 space-y-0.5">
          <li>{tr`O plural entra sozinho, menos o de nomes com maiúscula. Hífen e espaço dão no mesmo.`}</li>
          <li>{tr`Um * no fim vale por qualquer final:`} <em>public*</em> {tr`acha publica, publicado e publicação.`}</li>
          <li>{tr`Maiúsculas e acentos que você escrever são exigidos:`} <em>Pará</em> {tr`não acha “para”, e`} <em>orgao</em> {tr`acha “órgão”.`}</li>
        </ul>
        <div className="text-xs min-h-16" aria-live="polite">
          {refused ? <ErrorNote>{refused}</ErrorNote> : tried && (
            <>
              <p className="text-muted mb-1">{tried.total ? tr`Em todo o acervo: ${found(tried.total)}, em ${times(tried.works, tr`obra`, tr`obras`)}` : tr`Nada encontrado no acervo.`}</p>
              <p className="flex flex-wrap gap-1.5">{tried.forms.map((f) => <span key={f.form} className="px-1.5 rounded bg-raised">{f.form} <span className="text-muted tabular-nums">{number(f.count)}</span></span>)}{tried.all_forms > tried.forms.length && <span className="text-muted">{tr`e mais ${tried.all_forms - tried.forms.length}`}</span>}</p>
            </>
          )}
        </div>
        <ErrorNote>{error}</ErrorNote>
        <div className="flex gap-2">
          <button className="btn btn-primary" disabled={busy || !!refused}>{tr`Salvar`}</button>
          {entry && <button type="button" className="btn btn-danger ml-auto" disabled={busy} onClick={() => confirm(tr`Tirar “${entry.name}” da lista?`) && run(async () => { await api.deleteVocabulary(entry.id); await onSaved(true); })}>{tr`Apagar`}</button>}
        </div>
      </form>
    </Dialog>
  );
}
