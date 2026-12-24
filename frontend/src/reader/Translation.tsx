import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { LANG, tr } from '../lang';
import { LANGUAGES, Translation as Translated } from '../types';
import { ErrorNote, useData } from '../ui';
import type { Range } from './text';

const WIDTH = 380;
const GAP = 8;

/** The names of who translates, which are the same in every language. */
const ENGINES: Record<string, string> = { ollama: 'Ollama', deepl: 'DeepL' };

/** Where the selection is on the screen, from what the views mark with `data-chosen`; null while none of it is drawn. */
function whereChosen(root: HTMLElement) {
  const boxes = [...root.querySelectorAll('[data-chosen]')].flatMap((e) => [...e.getClientRects()]);
  if (!boxes.length) return null;
  const last = boxes[boxes.length - 1];
  return { left: boxes.length > 1 && boxes[0].top < last.top - 4 ? Math.min(...boxes.map((b) => b.left)) : boxes[0].left, top: Math.min(...boxes.map((b) => b.top)), bottom: Math.max(...boxes.map((b) => b.bottom)) };
}

/**
 * The translation of what is selected, beside it. It keeps next to the selection as the text scrolls, and never takes the focus, so that the
 * other shortcuts of the selection go on working. `view` is what holds the document.
 */
export function Translation({ doc, range, view, onClose }: { doc: number; range: Range; view: React.RefObject<HTMLElement | null>; onClose: () => void }) {
  const { openSettings } = useShared();
  /** The language the user says the text is in: null while they have not said it. */
  const [source, setSource] = useState<string | null>(null);
  const [waiting, setWaiting] = useState(false);
  const { data, error, reload } = useData<Translated>(() => api.translate(doc, range[0], range[1], source).finally(() => setWaiting(false)), [doc, String(range), source]);
  const { data: settings, set: setSettings } = useData(api.settings, []);
  const target = settings ? settings.translator_target || LANG.toUpperCase() : data?.target ?? '';
  /** It stays chosen for the next ones, so it goes to the settings. */
  const into = async (translator_target: string) => {
    setWaiting(true);
    try {
      setSettings(await api.saveSettings({ translator_target }));
    } finally {
      reload();
    }
  };
  const [slow, setSlow] = useState(false);
  const [copied, setCopied] = useState(false);
  const loading = waiting || (!data && !error);
  useEffect(() => {
    setSlow(false);
    if (!loading) return;
    const timer = setTimeout(() => setSlow(true), 4000);
    return () => clearTimeout(timer);
  }, [loading]);

  const box = useRef<HTMLDivElement>(null);
  const place = () => {
    const el = box.current;
    const root = view.current;
    if (!el || !root) return;
    const at = whereChosen(root);
    const around = root.getBoundingClientRect();
    const height = el.offsetHeight;
    // Under the selection; over it where there is no room; and at the foot of the document when the selection takes it all or left the screen.
    const foot = Math.min(around.bottom, innerHeight) - height - GAP;
    const top = !at || at.bottom < around.top || at.top > around.bottom ? foot
      : at.bottom + GAP <= foot ? at.bottom + GAP
      : at.top - GAP - height >= around.top ? at.top - GAP - height : foot;
    el.style.top = `${Math.max(GAP, top)}px`;
    el.style.left = `${Math.max(GAP, Math.min(at?.left ?? around.left + GAP, innerWidth - el.offsetWidth - GAP))}px`;
  };
  useLayoutEffect(place);
  useEffect(() => {
    let frame = 0;
    const again = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(place); };
    // Before the shortcuts of the Reader, where Esc lets go of the selection.
    const escape = (e: KeyboardEvent) => { if (e.key === 'Escape' && !(e.target as HTMLElement).closest('dialog')) { e.stopImmediatePropagation(); onClose(); } };
    addEventListener('scroll', again, true);
    addEventListener('resize', again);
    addEventListener('keydown', escape, true);
    return () => { cancelAnimationFrame(frame); removeEventListener('scroll', again, true); removeEventListener('resize', again); removeEventListener('keydown', escape, true); };
  }, [onClose]);

  const copy = async () => {
    await navigator.clipboard.writeText(data!.translation);
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  };
  return (
    <div ref={box} role="group" aria-label={tr`Tradução`} className="card fixed z-30 shadow-lg p-3 max-w-[calc(100vw-16px)]" style={{ width: WIDTH }}>
      <div className="flex items-center gap-2 mb-2 text-xs text-muted">
        <span className="flex-1 truncate">{data && ENGINES[data.engine]}</span>
        <select className="input" aria-label={tr`Idioma do texto`} title={tr`Idioma do texto. Mude se o programa errou`} value={source ?? data?.source ?? ''} onChange={(e) => { setWaiting(true); setSource(e.target.value); }}>
          <option value="">{tr`outro idioma`}</option>
          {data?.source && !LANGUAGES[data.source] && <option value={data.source}>{data.source}</option>}
          {Object.entries(LANGUAGES).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
        </select>
        <span aria-hidden>→</span>
        <select className="input" aria-label={tr`Traduzir para`} title={tr`Traduzir para. Vale também para as próximas traduções`} value={target} onChange={(e) => into(e.target.value)}>
          {!target && <option value="" />}
          {Object.entries(LANGUAGES).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
        </select>
        <button className="btn" onClick={onClose} aria-label={tr`Fechar a tradução`} title={tr`Fechar (Esc)`}>×</button>
      </div>
      <div aria-live="polite" className="overflow-y-auto max-h-[40vh]">
        {loading ? <p className="text-muted">{tr`Traduzindo…`}{slow && <span className="block text-xs mt-1">{tr`Com o Ollama, a primeira vez demora mais, enquanto o modelo abre.`}</span>}</p>
          : error ? <ErrorNote>{error}</ErrorNote>
          : <>
              <p className={`quote ${data!.sentence ? 'font-semibold' : ''}`}>{data!.translation}</p>
              {data!.sentence && <p className="mt-2 pt-2 border-t border-line"><span className="label">{tr`Na frase`}</span><span className="quote">{data!.sentence}</span></p>}
            </>}
      </div>
      {!loading && (
        <div className="flex gap-1.5 mt-2">
          {error ? <button className="btn" onClick={openSettings}>{tr`Abrir as configurações`}</button> : <button className="btn" onClick={copy}>{copied ? tr`Copiado.` : tr`Copiar a tradução`}</button>}
        </div>
      )}
    </div>
  );
}
