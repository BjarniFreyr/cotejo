import { DependencyList, ReactNode, useCallback, useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { tr } from './lang';
import { STANCES } from './types';

/** Loads on mount and whenever `deps` change; answers that arrive out of order are ignored. */
export function useData<T>(load: () => Promise<T>, deps: DependencyList) {
  const [state, setState] = useState<{ data: T | null; error: string }>({ data: null, error: '' });
  const turn = useRef(0);
  const reload = useCallback(() => {
    const mine = ++turn.current;
    return load().then(
      (data) => { if (mine === turn.current) setState({ data, error: '' }); },
      (e) => { if (mine === turn.current) setState({ data: null, error: e.message }); },
    );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    reload();
    return () => { turn.current++; };
  }, [reload]);
  /** An answer still on its way is older than this. */
  const set = useCallback((data: T) => { turn.current++; setState({ data, error: '' }); }, []);
  return { ...state, reload, set };
}

/** Runs a button's work, keeping it disabled meanwhile and holding on to the error. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    setError('');
    try {
      await work();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run, clear: () => setError('') };
}

export const ErrorNote = ({ children }: { children: ReactNode }) => (children ? <p role="alert" className="error">{children}</p> : null);

export function Loading({ error }: { error?: string }) {
  return error ? <ErrorNote>{error}</ErrorNote> : <p className="text-muted p-4">{tr`Carregando…`}</p>;
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="card p-8 text-center max-w-xl mx-auto my-8">
      <h2 className="title">{title}</h2>
      <div className="text-muted mt-2">{children}</div>
    </div>
  );
}

export function Dialog({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    ref.current!.showModal(); // it gives the focus to the first button, unless a field is marked to have it
    ref.current!.querySelector<HTMLElement>('[data-first]')?.focus();
  }, []);
  return (
    <dialog ref={ref} onClose={onClose} onMouseDown={(e) => e.target === ref.current && ref.current!.close()}
      className={`card m-auto p-0 text-inherit w-full ${wide ? 'max-w-3xl' : 'max-w-lg'}`}>
      <div className="p-5">
        <div className="flex items-center mb-4">
          <h2 className="title flex-1">{title}</h2>
          <button className="btn" onClick={() => ref.current!.close()}>{tr`Fechar`}</button>
        </div>
        {children}
      </div>
    </dialog>
  );
}

export function Tabs<T extends string>({ value, options, onChange }: { value: T; options: Record<T, string>; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="flex flex-wrap gap-1">
      {(Object.keys(options) as T[]).map((k) => (
        <button key={k} role="tab" aria-selected={k === value} className="tab" onClick={() => onChange(k)}>{options[k]}</button>
      ))}
    </div>
  );
}

export function Stance({ value }: { value: string }) {
  const s = STANCES[value] ?? STANCES.cites;
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-muted whitespace-nowrap">
      <span className="w-2 h-2 rounded-full" style={{ background: s.color }} />{s.label}
    </span>
  );
}

export const Markdown = ({ children }: { children: string }) => (
  <div className="prose"><ReactMarkdown remarkPlugins={[remarkGfm]}>{children}</ReactMarkdown></div>
);

export const download = (name: string, content: string, type: string) => saveFile(name, new Blob([content], { type: `${type};charset=utf-8` }));

export function saveFile(name: string, content: Blob) {
  const url = URL.createObjectURL(content);
  Object.assign(document.createElement('a'), { href: url, download: name }).click();
  URL.revokeObjectURL(url);
}

export const fileName = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');

export const saveSvg = (svg: SVGSVGElement, name: string) =>
  download(`${fileName(name)}.svg`, new XMLSerializer().serializeToString(svg), 'image/svg+xml');
