import { FormEvent, ReactNode, useEffect, useState } from 'react';
import { api } from '../api';
import { EvidenceButton } from '../components/Evidence';
import { tr } from '../lang';
import { href } from '../route';
import { AiSuggestion, BareNote, Citation, Cited, DEPTHS, Note, SOURCE_KINDS, STANCES, Suggestion, WorkDetail, pageLabel, yearLabel, zoteroLink } from '../types';
import { ErrorNote, Stance, useAction } from '../ui';
import { COLOURS, citedKey, isAway } from './text';

const CONFIDENCE = { high: tr`confiança alta`, medium: tr`confiança média`, low: tr`confiança baixa` };
const REVIEW = { '': '', confirmed: tr`Confirmada por você`, corrected: tr`Corrigida por você`, created: tr`Criada por você` };

const Dot = ({ color }: { color: string }) => <span className="inline-block w-2 h-2 rounded-sm mr-1.5" style={{ background: color }} />;

/** One citation: what it says, where else the same work is cited, and the buttons that correct it. */
export function CitationPanel({ work, citation: c, note, citations, position, mode, busy, error, suggestion, agreed, alike, onAccept, onMode, onSelect, onStep, onShow, onConfirm, onReject, onSplit, onMerge, onSave, onNoteBeside, onWorkBeside }: {
  work: WorkDetail;
  citation: Citation;
  note: Note | null;
  /** The ones in the list, for the neighbours to join with. */
  citations: Citation[];
  position: string;
  mode: 'edit' | 'merge' | null;
  busy: boolean;
  error: string;
  /** What the language model read here, when it is something else; or whether it read the same. */
  suggestion?: AiSuggestion;
  agreed: boolean;
  /** How many other citations have the same mistake and the same suggestion. */
  alike: number;
  onAccept: (everywhere: boolean) => void;
  onMode: (mode: 'edit' | 'merge' | null) => void;
  onSelect: (c: Citation | null) => void;
  onStep: (by: number) => void;
  onShow: (what: 'passage' | 'marker' | 'note') => void;
  onConfirm: () => void;
  onReject: () => void;
  onSplit: () => void;
  onMerge: (other: Citation) => void;
  onSave: (body: Partial<Cited> & { everywhere: boolean }) => Promise<unknown>;
  /** Shows the note in the second view, and the page being read stays. */
  onNoteBeside: (n: Note) => void;
  /** The same with the cited work, when there is a file of it to read. */
  onWorkBeside?: () => void;
}) {
  const same = work.citations.filter((o) => citedKey(o) === citedKey(c));
  const others = same.filter((o) => o.id !== c.id);
  const [all, setAll] = useState(false);
  useEffect(() => setAll(false), [c.id]);
  const file = work.documents.find((d) => d.id === c.document_id) ?? work.documents.find((d) => d.is_main);
  const at = work.citations.findIndex((o) => o.id === c.id);
  const near = work.citations.slice(Math.max(0, at - 3), at + 4).filter((o) => o.id !== c.id);

  return (
    <div className="flex flex-col min-h-0 flex-1">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-line">
        <button className="btn" onClick={() => onSelect(null)} title={tr`Voltar à lista (Esc)`}>{tr`Lista`}</button>
        <span className="text-xs text-muted flex-1 text-center tabular-nums">{position}</span>
        <button className="btn" onClick={() => onStep(-1)} title={tr`Citação anterior (K)`} aria-label={tr`Citação anterior`}>↑</button>
        <button className="btn" onClick={() => onStep(1)} title={tr`Próxima citação (J)`} aria-label={tr`Próxima citação`}>↓</button>
      </div>
      <div className="overflow-y-auto flex-1 p-3 space-y-4">
        <header>
          <p className="text-xs text-muted">{[c.cited_kind !== 'work' && SOURCE_KINDS[c.cited_kind]?.label, note && note.number !== '?' && tr`Nota ${note.number}`, pageLabel(c), REVIEW[c.review] || CONFIDENCE[c.confidence], agreed && !c.review && tr`a IA leu o mesmo`].filter(Boolean).join(' · ')}</p>
          <h2 className="title mt-1">{c.cited_author_name || tr`Autor não identificado`}</h2>
          <p className="text-muted">{c.cited_title || tr`Título não identificado`}{c.cited_year ? `, ${c.cited_year}` : ''}</p>
        </header>
        <ErrorNote>{error}</ErrorNote>
        {mode === 'edit' ? (
          <CitedForm key={c.id} work={work.id} citation={c} same={others.length} onCancel={() => onMode(null)} onSave={onSave} />
        ) : mode === 'merge' ? (
          <div className="space-y-1">
            <p className="text-xs text-muted">{tr`Com qual citação vizinha? A obra citada continua a ser a desta.`}</p>
            {near.map((o) => (
              <button key={o.id} className="btn block w-full text-left truncate" disabled={busy} onClick={() => onMerge(o)}>{pageLabel(o)} · {o.cited_author_name}, {o.cited_title}</button>
            ))}
            <button className="btn" onClick={() => onMode(null)}>{tr`Cancelar`}</button>
          </div>
        ) : (
          <>
          {suggestion && !c.review && (
            <div className="card p-3 space-y-2">
              {suggestion.kind === 'fix' ? <SuggestedWork cited={suggestion.cited} /> : <p className="text-xs text-muted">{tr`A IA não viu uma citação aqui.`}</p>}
              <div className="flex flex-wrap gap-1.5">
                <button className="btn btn-primary" disabled={busy} onClick={() => onAccept(false)} title={tr`Tecla A`}>{suggestion.kind === 'fix' ? tr`Aceitar` : tr`Aceitar: não é citação`}</button>
                {alike > 0 && <button className="btn" disabled={busy} onClick={() => onAccept(true)}>{alike === 1 ? tr`Aceitar nesta e na outra igual` : tr`Aceitar nesta e nas outras ${alike} iguais`}</button>}
              </div>
            </div>
          )}
          <div className="flex flex-wrap gap-1.5">
            <button className={`btn ${suggestion ? '' : 'btn-primary'}`} disabled={busy || c.review === 'confirmed'} onClick={onConfirm} title={suggestion ? tr`Fica como o programa leu (tecla C)` : tr`Tecla C`}>{tr`Confirmar`}</button>
            <button className="btn" disabled={busy} onClick={() => onMode('edit')} title={tr`Tecla E`}>{tr`Corrigir`}</button>
            <button className="btn" disabled={busy} onClick={onSplit} title={tr`Duas citações no lugar desta: duas obras citadas no mesmo trecho`}>{tr`Dividir`}</button>
            <button className="btn" disabled={busy || !near.length} onClick={() => onMode('merge')}>{tr`Juntar`}</button>
            <button className="btn btn-danger" disabled={busy} onClick={onReject} title={tr`Tecla X`}>{tr`Não é citação`}</button>
          </div>
          </>
        )}

        <Part title={tr`Trecho`} color={COLOURS.passage} onGo={c.start_page ? () => onShow('passage') : undefined}>
          {!c.start_page && <p className="text-xs text-muted mb-1">{tr`Sem posição: não encontrei ${c.note_text ? tr`a chamada desta nota no texto` : tr`este trecho na página`}. Marque o trecho na página para dar uma posição a ela.`}</p>}
          {c.quote_passage && <p className="quote">{c.quote_passage}</p>}
        </Part>
        {c.note_text && (
          <Part title={tr`Nota`} color={COLOURS.note} onGo={note ? () => onShow('note') : undefined}>
            <p className="text-xs leading-relaxed whitespace-pre-line">{c.note_text}</p>
            <NoteLinks note={note} away={!!note && isAway(note, file?.format, note.marker_page || c.end_page)} onMarker={() => onShow('marker')} onBeside={onNoteBeside} />
          </Part>
        )}
        {others.length > 0 && (
          <p className="text-xs text-muted leading-relaxed">
            {tr`Também citada em: `}
            {(all ? others : others.slice(0, 30)).map((o, i) => <span key={o.id}>{i > 0 && ', '}<button className="link" onClick={() => onSelect(o)}>{pageLabel(o)}</button></span>)}
            {!all && others.length > 30 && <> {tr`e`} <button className="link" onClick={() => setAll(true)}>{tr`mais ${others.length - 30}`}</button></>}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-3">
          <Stance value={c.stance} />
          <EvidenceButton eventId={c.id} />
          <a className="link text-xs" href={href('mapas', 'foco', { c: c.id })}>{tr`Ver no mapa`}</a>
          {c.cited_work_id && <a className="link text-xs" href={href('biblioteca', c.cited_work_id)}>{tr`Ver a obra citada`}</a>}
          {onWorkBeside && <button className="link text-xs" disabled={busy} onClick={onWorkBeside} title={tr`Abre a obra citada em uma segunda vista, sem sair desta página`}>{tr`Abrir obra na divisão`}</button>}
          {file?.zotero_key && <a className="link text-xs" href={zoteroLink(file, file.format === 'pdf' ? { page: c.page_num } : {})}>{tr`Abrir no Zotero`}</a>}
        </div>
        {(c.section_name || c.explanation) && <p className="text-xs text-muted">{(c.explanation.includes(c.section_name) ? [c.explanation] : [c.section_name, c.explanation]).filter(Boolean).join(' · ')}</p>}
      </div>
    </div>
  );
}

export const BesideButton = ({ onClick }: { onClick: () => void }) => <button className="link text-xs" onClick={onClick} title={tr`Abre a nota em uma segunda vista, sem sair desta página`}>{tr`Ver nota na divisão`}</button>;

/** From the text of a note to its places in the document. */
const NoteLinks = ({ note, away, onMarker, onBeside }: { note: Note | null; away: boolean; onMarker: () => void; onBeside: (n: Note) => void }) => note && (
  <p className="flex flex-wrap gap-x-3 mt-1">
    {!!note.marker_page && <button className="link text-xs" onClick={onMarker}><Dot color={COLOURS.marker} />{tr`Ver a chamada no texto`}</button>}
    {away && <BesideButton onClick={() => onBeside(note)} />}
  </p>
);

/** The work the language model read. */
export function SuggestedWork({ cited }: { cited: AiSuggestion['cited'] }) {
  const where = cited.cited_work_id ? tr`no acervo` : cited.cited_zotero_key ? tr`no seu Zotero` : cited.cited_kind !== 'work' && SOURCE_KINDS[cited.cited_kind!]?.label;
  return (
    <div>
      <p className="text-xs text-muted">{tr`A IA leu${where ? ` (${where})` : ''}:`}</p>
      <p className="font-medium">{cited.cited_author_name || tr`Autor não identificado`}</p>
      <p className="text-muted">{cited.cited_title || tr`Título não identificado`}{cited.cited_year ? `, ${cited.cited_year}` : ''}</p>
    </div>
  );
}

/** A citation only the language model saw. */
export function MissingPanel({ suggestion, note, position, busy, error, onStep, onClose, onShow, onAccept, onDismiss, format, onNoteBeside }: {
  suggestion: AiSuggestion;
  note: Note | null;
  position: string;
  busy: boolean;
  error: string;
  onStep: (by: number) => void;
  onClose: () => void;
  onShow: (what: 'marker' | 'note') => void;
  onAccept: () => void;
  onDismiss: () => void;
  /** Of the file the note is in. */
  format?: string;
  onNoteBeside: (n: Note) => void;
}) {
  return (
    <div className="flex flex-col min-h-0 flex-1">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-line">
        <button className="btn" onClick={onClose} title={tr`Voltar à lista (Esc)`}>{tr`Lista`}</button>
        <span className="text-xs text-muted flex-1 text-center tabular-nums">{position}</span>
        <button className="btn" onClick={() => onStep(-1)} title={tr`Anterior (K)`} aria-label={tr`Anterior`}>↑</button>
        <button className="btn" onClick={() => onStep(1)} title={tr`Próxima (J)`} aria-label={tr`Próxima`}>↓</button>
      </div>
      <div className="overflow-y-auto flex-1 p-3 space-y-4">
        <p className="text-xs text-muted">{tr`Só a IA viu esta citação${note && note.number !== '?' ? tr`, na nota ${note.number}` : ''}.`}</p>
        <SuggestedWork cited={suggestion.cited} />
        <ErrorNote>{error}</ErrorNote>
        <div className="flex flex-wrap gap-1.5">
          <button className="btn btn-primary" disabled={busy} onClick={onAccept} title={tr`Tecla A`}>{tr`Criar citação`}</button>
          <button className="btn" disabled={busy} onClick={onDismiss} title={tr`Tecla X`}>{tr`Descartar`}</button>
        </div>
        {note && (
          <Part title={tr`Nota`} color={COLOURS.note} onGo={() => onShow('note')}>
            <p className="text-xs leading-relaxed whitespace-pre-line">{note.text}</p>
            <NoteLinks note={note} away={isAway(note, format)} onMarker={() => onShow('marker')} onBeside={onNoteBeside} />
          </Part>
        )}
      </div>
    </div>
  );
}

/** A note called in one of the highlights, where the program saw no citation: there is one, or it is only a comment. */
export function BareNotePanel({ work, bare, note, position, creating, busy, error, onCreating, onStep, onClose, onShow, onCreate, onComment, format, onNoteBeside }: {
  work: number;
  bare: BareNote;
  note: Note | null;
  position: string;
  creating: boolean;
  busy: boolean;
  error: string;
  onCreating: (on: boolean) => void;
  onStep: (by: number) => void;
  onClose: () => void;
  onShow: (what: 'marker' | 'note') => void;
  onCreate: (body: Cited) => Promise<unknown>;
  onComment: (is: boolean) => void;
  /** Of the file the note is in. */
  format?: string;
  onNoteBeside: (n: Note) => void;
}) {
  return (
    <div className="flex flex-col min-h-0 flex-1">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-line">
        <button className="btn" onClick={onClose} title={tr`Voltar à lista (Esc)`}>{tr`Lista`}</button>
        <span className="text-xs text-muted flex-1 text-center tabular-nums">{position}</span>
        <button className="btn" onClick={() => onStep(-1)} title={tr`Anterior (K)`} aria-label={tr`Anterior`}>↑</button>
        <button className="btn" onClick={() => onStep(1)} title={tr`Próxima (J)`} aria-label={tr`Próxima`}>↓</button>
      </div>
      <div className="overflow-y-auto flex-1 p-3 space-y-4">
        <p className="text-xs text-muted">{tr`A nota ${bare.number} é chamada num destaque seu, e nenhuma citação está registrada nela.${bare.is_comment && tr` Você já disse que não há.`}`}</p>
        <Part title={tr`Nota`} color={COLOURS.note} onGo={note ? () => onShow('note') : undefined}>
          <p className="text-xs leading-relaxed whitespace-pre-line">{bare.text}</p>
          <button className="link text-xs mt-1 mr-3" onClick={() => onShow('marker')}><Dot color={COLOURS.marker} />{tr`Ver a chamada no texto`}</button>
          {note && isAway(note, format) && <BesideButton onClick={() => onNoteBeside(note)} />}
        </Part>
        <ErrorNote>{error}</ErrorNote>
        {creating ? <CitedForm key={bare.id} work={work} about={bare.text.slice(0, 120)} onCancel={() => onCreating(false)} onSave={onCreate} /> : (
          <div className="flex flex-wrap gap-1.5">
            <button className="btn btn-primary" disabled={busy} onClick={() => onCreating(true)} title={tr`Tecla E`}>{tr`Criar citação…`}</button>
            <button className="btn" disabled={busy} onClick={() => onComment(!bare.is_comment)} title={bare.is_comment ? undefined : tr`Tecla X`}>{bare.is_comment ? tr`Voltar para a lista de pendentes` : tr`É só comentário`}</button>
          </div>
        )}
      </div>
    </div>
  );
}

function Part({ title, color, onGo, children }: { title: string; color: string; onGo?: () => void; children: ReactNode }) {
  return (
    <section className="border-l-2 pl-3" style={{ borderColor: color }}>
      <h3 className="text-xs text-muted mb-1">{onGo ? <button className="link" onClick={onGo} title={tr`Mostrar na página`}>{title}</button> : title}</h3>
      {children}
    </section>
  );
}

const SOURCES = { acervo: tr`no acervo`, obra: tr`já citada nesta obra`, zotero: tr`no seu Zotero` };
const CITED = ['cited_work_id', 'cited_author_name', 'cited_title', 'cited_year', 'cited_zotero_key', 'cited_kind'] as const;

/** Which work is cited, and how. Without `citation`, it is a new one. */
export function CitedForm({ work, citation, start = citation, about, same = 0, onlyWork, label, onCancel, onSave }: {
  /** The work that cites, whose other citations are suggested too; 0 when they are many. */
  work: number;
  /** What the fields begin with. */
  start?: Partial<Cited>;
  /** What to look for at first, when there is nothing in the fields. */
  about?: string;
  /** Without the stance and the depth, which are of each citation. */
  onlyWork?: boolean;
  label?: string;
  citation?: Citation;
  /** How many other citations of the same work there are. */
  same?: number;
  onCancel?: () => void;
  onSave: (body: Cited & { everywhere: boolean }) => Promise<unknown>;
}) {
  const initial: Cited = {
    cited_work_id: start?.cited_work_id ?? null, cited_author_name: start?.cited_author_name ?? '', cited_title: start?.cited_title ?? '', cited_year: start?.cited_year ?? 0,
    cited_zotero_key: start?.cited_zotero_key ?? '', cited_kind: start?.cited_kind ?? 'work', stance: start?.stance ?? 'cites', engagement_depth: start?.engagement_depth ?? 'undetermined',
  };
  const [cited, setCited] = useState(initial);
  const [everywhere, setEverywhere] = useState(false);
  const [q, setQ] = useState(start ? `${start.cited_author_name ?? ''} ${start.cited_title ?? ''}`.trim() : about ?? '');
  const [found, setFound] = useState<Suggestion[]>([]);
  const { busy, error, run } = useAction();
  useEffect(() => {
    let mine = true;
    const timer = setTimeout(() => api.suggestions(work, q).then((s) => mine && setFound(s), () => {}), 200);
    return () => { mine = false; clearTimeout(timer); };
  }, [work, q]);

  // Typing over the data of a work means it is not that work any more.
  const type = (change: Partial<Cited>) => setCited({ ...cited, cited_work_id: null, cited_zotero_key: '', ...change });
  const changed = CITED.some((k) => cited[k] !== initial[k]);
  const save = (e: FormEvent) => {
    e.preventDefault();
    const how = { stance: cited.stance, engagement_depth: cited.engagement_depth };
    run(() => onSave((citation && !changed ? { ...how, everywhere: false } : { ...cited, everywhere: everywhere && changed }) as Cited & { everywhere: boolean }));
  };
  return (
    <form className="space-y-3" onSubmit={save}>
      <div>
        <label className="label" htmlFor="procura">{tr`Procurar a obra citada`}</label>
        <input id="procura" className="field" autoFocus={!onlyWork} type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={tr`Autor, título ou ano`} autoComplete="off" />
        <ul className="mt-1 max-h-52 overflow-y-auto">
          {found.map((s, i) => {
            const chosen = s.title === cited.cited_title && s.work_id === cited.cited_work_id && s.zotero_key === cited.cited_zotero_key;
            return (
              <li key={i}>
                <button type="button" className={`row w-full text-left px-2 py-1 text-xs ${chosen ? 'bg-raised' : ''}`} aria-pressed={chosen}
                  onClick={() => setCited({ ...cited, cited_kind: 'work', cited_work_id: s.work_id, cited_zotero_key: s.zotero_key, cited_title: s.title, cited_year: s.year, cited_author_name: s.author.split('; ')[0] })}>
                  <span className="block truncate">{s.author || tr`Sem autor`}</span>
                  <span className="block truncate text-muted">{s.title} ({yearLabel(s.year)}) · {SOURCES[s.source]}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
      <div><label className="label" htmlFor="autor">{tr`Autor`}</label><input id="autor" className="field" required maxLength={300} value={cited.cited_author_name} onChange={(e) => type({ cited_author_name: e.target.value })} /></div>
      <div className="flex gap-2">
        <div className="flex-1"><label className="label" htmlFor="titulo">{tr`Título`}</label><input id="titulo" className="field" required maxLength={600} value={cited.cited_title} onChange={(e) => type({ cited_title: e.target.value })} /></div>
        <div className="w-20"><label className="label" htmlFor="ano">{tr`Ano`}</label><input id="ano" className="field" inputMode="numeric" value={cited.cited_year || ''} onChange={(e) => type({ cited_year: Math.min(2100, Number(e.target.value.replace(/\D/g, ''))) })} /></div>
      </div>
      <div className="flex"><Choice label={tr`O que é citado`} value={cited.cited_kind!} options={SOURCE_KINDS} onChange={(cited_kind) => type({ cited_kind })} /></div>
      {!onlyWork && <div className="flex gap-2">
        <Choice label={tr`Atitude`} value={cited.stance!} options={STANCES} onChange={(stance) => setCited({ ...cited, stance })} />
        <Choice label={tr`Importância`} value={cited.engagement_depth!} options={DEPTHS} onChange={(engagement_depth) => setCited({ ...cited, engagement_depth })} />
      </div>}
      {same > 0 && changed && (
        <label className="flex gap-2 text-xs"><input type="checkbox" checked={everywhere} onChange={(e) => setEverywhere(e.target.checked)} />
          {tr`Trocar também ${same === 1 ? tr`na outra citação` : tr`nas outras ${same} citações`} desta mesma obra`}</label>
      )}
      <ErrorNote>{error}</ErrorNote>
      <div className="flex gap-2">
        <button className="btn btn-primary" disabled={busy}>{label ?? (citation ? tr`Salvar` : tr`Criar citação`)}</button>
        {onCancel && <button type="button" className="btn" onClick={onCancel}>{tr`Cancelar`}</button>}
      </div>
    </form>
  );
}

const Choice = ({ label, value, options, onChange }: { label: string; value: string; options: Record<string, { label: string }>; onChange: (v: string) => void }) => (
  <label className="flex-1"><span className="label">{label}</span>
    <select className="field" value={value} onChange={(e) => onChange(e.target.value)}>
      {Object.entries(options).map(([k, o]) => <option key={k} value={k}>{o.label}</option>)}
    </select>
  </label>
);
