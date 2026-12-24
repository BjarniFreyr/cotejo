import { FormEvent, ReactNode, useEffect, useState } from 'react';
import { api } from '../api';
import { LOCALE, tr } from '../lang';
import { cut, times } from '../maps/shared';
import { Chapter, ChapterPlace, Dissertation } from '../types';
import { ErrorNote, Loading, useAction, useData } from '../ui';

export const many = (n: number) => n.toLocaleString(LOCALE);
/** `Capítulo 1. As origens` is `Capítulo 1` where there is little room. */
export const shortChapter = (c: Chapter) => cut(/^cap[íi]tulo\s+\w+/i.exec(c.name)?.[0] ?? c.name, 22);

/** The chapters in the user's folder, for the screens that read them all. They are read again when the user comes back from Word. */
export function OfDissertation({ children }: { children: (d: Dissertation) => ReactNode }) {
  const { data, error, set, reload } = useData(api.dissertation, []);
  useEffect(() => {
    const again = () => { reload().catch(() => {}); };
    addEventListener('focus', again);
    return () => removeEventListener('focus', again);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!data) return <Loading error={error} />;
  if (!data.folder || data.missing) return <Start data={data} onChange={set} />;
  return (
    <>
      <Folder data={data} onChange={set} />
      {data.chapters.length ? children(data) : <p className="text-muted">{tr`Nenhum capítulo com texto nos arquivos marcados.`}</p>}
    </>
  );
}

function FolderForm({ value, onChange, label }: { value: string; onChange: (d: Dissertation) => void; label: string }) {
  const { busy, error, run } = useAction();
  const send = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const folder = String(new FormData(e.currentTarget).get('folder'));
    run(async () => onChange(await api.chooseDissertation({ folder })));
  };
  return (
    <form onSubmit={send}>
      <div className="flex gap-2"><input className="field" name="folder" required defaultValue={value} placeholder={tr`C:\\Users\\...\\Dissertação`} aria-label={tr`Pasta da dissertação`} /><button className="btn btn-primary whitespace-nowrap" disabled={busy}>{label}</button></div>
      <p className="text-xs text-muted mt-2">{tr`No Explorador de Arquivos, clique na pasta com o botão direito, escolha “Copiar como caminho” e cole aqui.`}</p>
      <ErrorNote>{error}</ErrorNote>
    </form>
  );
}

function Start({ data, onChange }: { data: Dissertation; onChange: (d: Dissertation) => void }) {
  const { busy, error, run } = useAction();
  return (
    <div className="card p-6 max-w-2xl mx-auto mt-6">
      <h2 className="title mb-2">{data.missing ? tr`A pasta não está mais no lugar` : tr`Onde está a dissertação?`}</h2>
      <p className="mb-4">{data.missing ? <>{tr`Não encontrei`} <strong className="break-all">{data.folder}</strong>{tr`. Diga onde ela está agora.`}</> : tr`Diga em que pasta ficam os capítulos em .docx, um por arquivo ou todos em um só. O programa lê os arquivos onde estão, sem copiar nem alterar, e lê de novo quando você os salva no Word.`}</p>
      <FolderForm value="" onChange={onChange} label={tr`Usar esta pasta`} />
      {data.example && <p className="mt-5 pt-4 border-t border-line">{tr`Ainda não tem capítulos?`} <button className="link" disabled={busy} onClick={() => run(async () => onChange(await api.chooseDissertation({ folder: data.example })))}>{tr`Ver com uma dissertação de exemplo`}</button></p>}
      <ErrorNote>{error}</ErrorNote>
    </div>
  );
}

function Folder({ data, onChange }: { data: Dissertation; onChange: (d: Dissertation) => void }) {
  const [open, setOpen] = useState(false);
  const { busy, error, run } = useAction();
  const put = (body: Parameters<typeof api.chooseDissertation>[0]) => run(async () => onChange(await api.chooseDissertation(body)));
  const names = data.files.map((f) => f.name);
  const move = (at: number, by: number) => { const order = [...names]; order.splice(at + by, 0, ...order.splice(at, 1)); put({ order }); };
  const wrong = data.files.filter((f) => f.error);
  const words = data.chapters.reduce((n, c) => n + c.words, 0);
  return (
    <section className="card px-4 py-3 mb-4 text-xs">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className="flex-1 min-w-60">
          {data.is_example && <strong className="text-[#ffb38a]">{tr`Exemplo, com texto inventado.`} </strong>}
          {tr`${times(data.chapters.length, tr`capítulo`, tr`capítulos`)}, ${many(words)} palavras, ${times(data.references, tr`referência`, tr`referências`)}.`}
          <span className="text-muted break-all"> {data.folder}</span>
        </p>
        <button className="btn" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? tr`Fechar` : data.is_example ? tr`Usar a minha pasta` : tr`Pasta e capítulos`}</button>
      </div>
      {wrong.map((f) => <ErrorNote key={f.name}>{`${f.name}: ${f.error}`}</ErrorNote>)}
      {open && (
        <div className="grid lg:grid-cols-2 gap-6 mt-3 pt-3 border-t border-line">
          <div>
            <h3 className="font-semibold mb-1">{tr`Arquivos da pasta, na ordem da leitura`}</h3>
            <ul>
              {data.files.map((f, i) => (
                <li key={f.name} className="flex items-center gap-2 py-0.5">
                  <label className="flex-1 min-w-0 flex items-center gap-2"><input type="checkbox" checked={f.on} disabled={busy} onChange={() => put({ off: data.files.filter((x) => (x === f ? f.on : !x.on)).map((x) => x.name) })} /><span className="truncate">{f.name}</span></label>
                  <span className="text-muted">{!f.on ? tr`fora` : f.error ? tr`com erro` : f.chapters ? times(f.chapters, tr`capítulo`, tr`capítulos`) : tr`só referências ou capa`}</span>
                  <button className="btn px-1.5" disabled={busy || !i} aria-label={tr`Subir ${f.name}`} onClick={() => move(i, -1)}>↑</button>
                  <button className="btn px-1.5" disabled={busy || i === names.length - 1} aria-label={tr`Descer ${f.name}`} onClick={() => move(i, 1)}>↓</button>
                </li>
              ))}
            </ul>
          </div>
          <div><h3 className="font-semibold mb-2">{tr`Outra pasta`}</h3><FolderForm value={data.is_example ? '' : data.folder} onChange={(d) => { onChange(d); setOpen(false); }} label={tr`Usar esta pasta`} /></div>
          <ErrorNote>{error}</ErrorNote>
        </div>
      )}
    </section>
  );
}

/** Some text of a chapter, with what was found in it. There is no way to open Word at a place, so the section says where it is. */
export function InChapter({ place, children }: { place: ChapterPlace; children?: ReactNode }) {
  return (
    <article className="border-t border-line py-2.5">
      <p className="quote">{place.before}<mark className="bg-[#ffd400] text-black rounded-sm">{place.hit}</mark>{place.after}</p>
      {(place.section || place.note > 0 || children) && <p className="text-xs text-muted mt-1">{[place.note > 0 && tr`Nota ${place.note}`, place.section].filter(Boolean).join(' · ')}{children}</p>}
    </article>
  );
}

/** Places by chapter, with the first ones of each. */
export function ByChapter<T extends ChapterPlace>({ places, chapters, note }: { places: T[]; chapters: Chapter[]; note?: (p: T, at: number) => ReactNode }) {
  const [shown, setShown] = useState(30);
  let last = '';
  return (
    <>
      {places.slice(0, shown).map((p, i) => {
        const head = p.chapter !== last && chapters.find((c) => c.key === p.chapter)?.name;
        last = p.chapter;
        return <div key={i}>{head && <h3 className="font-semibold mt-4 mb-1">{head}</h3>}<InChapter place={p}>{note?.(p, i)}</InChapter></div>;
      })}
      {places.length > shown && <button className="btn w-full" onClick={() => setShown(shown + 50)}>{tr`Mostrar mais (${places.length - shown})`}</button>}
    </>
  );
}
