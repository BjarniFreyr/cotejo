import { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { api } from './api';
import { keepSize, openOutside, useWindowed } from './codes/popout';
import { HelpDialog } from './components/HelpDialog';
import { ImportDialog } from './components/ImportDialog';
import { SettingsDialog } from './components/SettingsDialog';
import { keepFocus, useFocusKey } from './focus';
import { LOCALE, keepLanguage, tr } from './lang';
import { CollectionOptions } from './maps/shared';
import { Area, go, goInPlace, href, useRoute } from './route';
import { announce, useChanges } from './sync';
import type { AiProgress, Bootstrap, CodeTree, Collection, Outbox, Reading } from './types';
import { Empty, Loading, useData } from './ui';
import { CitedWorks } from './views/CitedWorks';
import { Codes } from './views/Codes';
import { Library } from './views/Library';
import { Maps } from './views/Maps';
import { Maxqda } from './views/Maxqda';
import { TabletBooks } from './views/Tablet';
import { Reader } from './views/Reader';
import { Thesis } from './views/Thesis';
import { Zotero } from './views/Zotero';

const AREAS: Record<Area, string> = { biblioteca: tr`Biblioteca`, leitor: tr`Leitor`, codigos: tr`Códigos`, mapas: tr`Mapas`, dissertacao: tr`Dissertação` };

/** The areas whose screens take the collection from the address (`colecao`) before taking the focus. */
const FILTERED: Area[] = ['codigos', 'mapas', 'dissertacao'];

interface Shared extends Bootstrap {
  refresh: () => Promise<void>;
  /** The collection the library is limited to, or null for all of it. A screen that shows works must follow it, or say why not: see `useCollection`. */
  focus: Collection | null;
  setFocus: (key: string) => void;
  reading: Reading | null;
  /** Call after anything that may put files in the reading queue; it is followed until it empties. */
  watchReading: (state?: Reading) => void;
  /** The language model reading the notes; followed while it works. */
  review: AiProgress | null;
  /** To be called after a work is read at once: one that was already read does not change the count of `reading`. */
  watchReview: (state?: AiProgress) => void;
  /** The highlights that Zotero has not received; followed until there are none. Call `watchOutbox` after changing one: the other windows are told too. */
  outbox: Outbox | null;
  watchOutbox: (state?: Outbox) => void;
  /** The tree of codes. Call `watchCodes` after changing the codes of a highlight: the other windows are told too. */
  codes: CodeTree | null;
  watchCodes: (state?: CodeTree) => void;
  openSettings: () => void;
}
const SharedContext = createContext<Shared>(null!);
/** Totals, authors and reading sets, shared by every screen. Call `refresh` after changing any of them. */
export const useShared = () => useContext(SharedContext);

function outboxLabel({ waiting, codes, stuck, state }: Outbox) {
  if (stuck.length) return stuck.length === 1 ? tr`1 destaque para você resolver` : tr`${stuck.length} destaques para você resolver`;
  const n = !waiting && codes ? tr`Mudanças nos códigos` : waiting === 1 ? tr`1 destaque` : tr`${waiting} destaques`;
  if (state === 'ready') return tr`Enviando ${n.toLowerCase()} ao Zotero`;
  if (state === 'closed') return tr`${n} para enviar quando o Zotero abrir`;
  return tr`${n} sem enviar: o Zotero precisa de você`;
}

/** What is on its way to Zotero, where the user solves what stopped. */
const OutboxNote = ({ outbox, className = '' }: { outbox: Outbox | null; className?: string }) => (outbox?.waiting || outbox?.codes || outbox?.stuck.length ? (
  <a className={`text-xs mr-3 ${className} ${outbox.stuck.length || !['ready', 'closed'].includes(outbox.state) ? 'text-[#ffb4b4]' : 'text-muted'}`} href={href('biblioteca', 'zotero')} title={[outboxLabel(outbox), outbox.message].filter(Boolean).join('. ')}>{outboxLabel(outbox)}</a>
) : null);

const HelpButton = ({ onClick, className = '' }: { onClick: () => void; className?: string }) => (
  <button className={`btn ${className}`} title={tr`Atalhos do programa (tecla ?)`} aria-label={tr`Atalhos do programa`} onClick={onClick}>?</button>
);

/** The codes alone, in a window beside the Reader. */
function CodesWindow({ outbox, onHelp }: { outbox: Outbox | null; onHelp: () => void }) {
  const { params } = useRoute();
  useEffect(() => {
    document.title = tr`Códigos · Cotejo`;
    addEventListener('pagehide', keepSize);
    return () => { document.title = 'Cotejo'; removeEventListener('pagehide', keepSize); };
  }, []);
  return (
    <div className="h-screen flex flex-col" onClick={openOutside}>
      <header className="flex items-center px-3 py-1.5 border-b border-line">
        <span className="font-semibold mr-auto">{tr`Códigos`}</span>
        <OutboxNote outbox={outbox} className="ml-3 min-w-0 truncate" />
        <a className="link text-xs shrink-0" target="cotejo-principal" href={href('codigos', null, { ...Object.fromEntries(params), janela: null, ver: null })} title={tr`Os códigos em uma aba, com o resto do programa`}>{tr`Abrir no Cotejo ↗`}</a>
        <HelpButton onClick={onHelp} className="ml-3" />
      </header>
      <main className="flex-1 min-h-0"><Codes windowed /></main>
    </div>
  );
}

export default function App() {
  const { area, id, params } = useRoute();
  const windowed = useWindowed();
  const focusKey = useFocusKey();
  const { data, error, reload } = useData(() => api.bootstrap(focusKey), [focusKey]);
  useEffect(() => { if (data) keepLanguage(data.language ?? 'pt'); }, [data]);
  const [dialog, setDialog] = useState<'import' | 'settings' | 'help' | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
        e.preventDefault();
        if (windowed) return document.getElementById('procurar-codigo')?.focus();
        const field = () => document.getElementById('busca') as HTMLInputElement | null;
        if (!field()) go('biblioteca');
        setTimeout(() => { field()?.focus(); field()?.select(); }, 50);
      }
      // Whatever is held with it: in some keyboards the question mark takes Shift, in others AltGr.
      if (e.key === '?' && !document.querySelector('dialog[open]') && !(e.target as HTMLElement).closest('input:not([type=checkbox]), textarea, select')) {
        e.preventDefault();
        setDialog('help');
      }
    };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [windowed]);

  const [reading, setReading] = useState<Reading | null>(null);
  const watchReading = useCallback((state?: Reading) => { (state ? Promise.resolve(state) : api.reading()).then(setReading, () => {}); }, []);
  useEffect(watchReading, [watchReading]);
  useEffect(() => {
    if (!reading?.waiting || (reading.paused && !reading.reading)) return;
    const timer = setTimeout(() => api.reading().then(setReading, () => setReading({ ...reading })), 1500);
    return () => clearTimeout(timer);
  }, [reading]);
  // Each file read changes the totals, the authors and the lists.
  useEffect(() => { if (reading) reload(); }, [reading?.read]);

  const [review, setReview] = useState<AiProgress | null>(null);
  const watchReview = useCallback((state?: AiProgress) => { (state ? Promise.resolve(state) : api.ai()).then(setReview, () => {}); }, []);
  useEffect(() => watchReview(), [watchReview, reading?.read]);
  useEffect(() => {
    if (!review?.waiting || review.problem) return; // the notes may be there a moment before the model starts
    const timer = setTimeout(() => api.ai().then(setReview, () => setReview({ ...review })), 4000);
    return () => clearTimeout(timer);
  }, [review]);

  const [outbox, setOutbox] = useState<Outbox | null>(null);
  const loadOutbox = useCallback((state?: Outbox) => { (state ? Promise.resolve(state) : api.outbox()).then(setOutbox, () => {}); }, []);
  const watchOutbox = useCallback((state?: Outbox) => { loadOutbox(state); announce({ what: 'outbox' }); }, [loadOutbox]);
  useEffect(() => loadOutbox(), [loadOutbox]);
  useEffect(() => {
    if (!outbox?.waiting && !outbox?.codes) return;
    const timer = setTimeout(() => api.outbox().then(setOutbox, () => setOutbox({ ...outbox })), outbox.state === 'ready' ? 1500 : 8000);
    return () => clearTimeout(timer);
  }, [outbox]);

  const [codes, setCodes] = useState<CodeTree | null>(null);
  const loadCodes = useCallback((state?: CodeTree) => { (state ? Promise.resolve(state) : api.codes()).then(setCodes, () => {}); }, []);
  const watchCodes = useCallback((state?: CodeTree) => { loadCodes(state); announce({ what: 'codes' }); }, [loadCodes]);
  useEffect(() => loadCodes(), [loadCodes]);
  useChanges(({ what }) => { if (what === 'codes') loadCodes(); else if (what === 'outbox') loadOutbox(); });

  const inZotero = area === 'biblioteca' && id === 'zotero';
  if (!data) return <Loading error={error} />;
  // A collection that is no longer here limits nothing.
  const focus = data.collections.find((c) => c.key === focusKey) ?? null;
  const setFocus = (key: string) => {
    keepFocus(key);
    // The screen in front must follow, even if it was showing another collection.
    if (FILTERED.includes(area) && params.has('colecao')) goInPlace(area, id, { ...Object.fromEntries(params), colecao: null, s: null });
  };
  const inFocus = focus && data.in_focus?.key === focus.key ? data.in_focus : null;
  const { works, citations } = inFocus ?? data.counts;
  return (
    <SharedContext.Provider value={{ ...data, focus, setFocus, refresh: reload, reading, watchReading, review, watchReview, outbox, watchOutbox, codes, watchCodes, openSettings: () => setDialog('settings') }}>
      {windowed ? <CodesWindow outbox={outbox} onHelp={() => setDialog('help')} /> : <div className="h-screen flex flex-col">
        <header className="flex items-center gap-1 px-4 py-2 border-b border-line">
          <span className="title mr-4 flex items-center gap-2"><img src="/icon-192.png" alt="" className="w-6 h-6 shrink-0" />Cotejo</span>
          <nav className="flex gap-1">
            {(Object.keys(AREAS) as Area[]).map((a) => (
              <a key={a} href={href(a)} className="tab" aria-selected={a === area} aria-current={a === area ? 'page' : undefined}>{AREAS[a]}</a>
            ))}
          </nav>
          {data.collections.length > 0 && (
            <select className={`input ml-auto mr-2 w-44 min-w-24 truncate ${focus ? 'border-accent text-accent' : ''}`} aria-label={tr`Foco do acervo`} value={focus?.key ?? ''} onChange={(e) => setFocus(e.target.value)}
              title={tr`${focus ? tr`Foco em “${focus.name}”. ` : ''}A coleção do Zotero que aparece na Biblioteca, nos Códigos, nos Mapas e nas buscas da Dissertação. O Leitor abre qualquer obra.`}>
              <option value="">{tr`Todo o acervo`}</option>
              <CollectionOptions />
            </select>
          )}
          <span className={`text-xs text-muted mr-3 whitespace-nowrap ${data.collections.length ? '' : 'ml-auto'}`} title={tr`${works} obras e ${citations} citações${inFocus ? tr`. Em todo o acervo: ${data.counts.works} obras e ${data.counts.citations} citações` : ''}`}>
            {works}{inFocus && tr` de ${data.counts.works}`} {data.counts.works === 1 ? tr`obra` : tr`obras`}<span className="max-[1150px]:hidden"> {tr`· ${citations} citações`}</span>
          </span>
          {!!reading?.waiting && (
            <a className="text-xs text-accent mr-3" href={href('biblioteca', 'zotero')}>
              {tr`${reading.paused ? tr`Leitura em pausa` : tr`Lendo obras`}: faltam ${reading.waiting}`}
            </a>
          )}
          {!!review?.waiting && (review.problem ? (
            <span className="text-xs mr-3 text-[#ffb4b4]">{tr`A revisão pela IA parou. ${review.problem}`} <button className="link" onClick={() => api.startAi().then(watchReview, () => {})}>{tr`Tentar de novo`}</button></span>
          ) : <span className="text-xs text-accent mr-3">{tr`IA revisando: faltam ${review.waiting.toLocaleString(LOCALE)} notas`}</span>)}
          <OutboxNote outbox={outbox} />
          <a className="btn btn-primary" href={href('biblioteca', 'zotero')}>Zotero</a>
          <button className="btn" onClick={() => setDialog('import')}>{tr`Importar`}</button>
          <button className="btn" onClick={() => setDialog('settings')}>{tr`Configurações`}</button>
          <HelpButton onClick={() => setDialog('help')} />
        </header>
        {data.outdated !== false && <p className="px-4 py-1.5 text-xs border-b border-line text-[#ffb4b4]" role="status">{tr`O Cotejo foi atualizado, mas o que está aberto ainda é o de antes. Feche a janela em que ele roda, ou aperte Ctrl+C nela, e abra-o de novo.`}</p>}
        <main className="flex-1 min-h-0 overflow-y-auto">
          {inZotero ? <Zotero /> : !data.counts.works && area !== 'dissertacao' ? (
            <Empty title={tr`Seu acervo está vazio`}>
              <p className="mb-4">{tr`Traga obras do seu Zotero, com os dados e os PDFs de lá, ou importe um PDF ou um arquivo BibTeX.`}</p>
              <a className="btn btn-primary mr-2" href={href('biblioteca', 'zotero')}>{tr`Escolher no Zotero`}</a>
              <button className="btn" onClick={() => setDialog('import')}>{tr`Importar arquivo`}</button>
            </Empty>
          ) : area === 'leitor' ? <Reader /> : area === 'codigos' ? <Codes /> : area === 'mapas' ? <Maps /> : area === 'dissertacao' ? <Thesis /> : id === 'citadas' ? <CitedWorks /> : id === 'maxqda' ? <Maxqda /> : id === 'tablet' ? <TabletBooks /> : <Library />}
        </main>
      </div>}
      {dialog === 'import' && <ImportDialog onClose={() => setDialog(null)} />}
      {dialog === 'settings' && <SettingsDialog onClose={() => setDialog(null)} />}
      {dialog === 'help' && <HelpDialog area={area} onClose={() => setDialog(null)} />}
    </SharedContext.Provider>
  );
}
