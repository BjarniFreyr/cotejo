import { useEffect, useRef, useState } from 'react';
import { useShared } from '../App';
import { tr } from '../lang';
import { order, useOtherReader } from '../sync';
import { Chip, find } from './shared';

/** What is selected in the Reader of another window, and putting codes on it from here. */
export function useAim() {
  const reader = useOtherReader();
  const [problem, setProblem] = useState('');
  const [sending, setSending] = useState(false);
  // How the changes of the work were before those made from here: only what came after is undone from here.
  const [since, setSince] = useState<{ work: number; undo: number } | null>(null);
  const aim = reader?.aim ?? null;
  useEffect(() => setProblem(''), [aim?.key]);
  const ask = async (what: Parameters<typeof order>[1]) => {
    if (!reader || sending || reader.busy) return;
    setSending(true);
    setProblem((await order(reader.id, what)) ?? tr`O Leitor não respondeu. Ele pode ter sido fechado.`);
    setSending(false);
  };
  const apply = (path: string, on: boolean, stay = false) => {
    if (!aim || aim.locked || reader!.busy) return;
    if (since?.work !== reader!.work) setSince({ work: reader!.work, undo: reader!.undo?.id ?? 0 });
    ask({ do: 'code', aim: aim.key, path, on, stay });
  };
  const last = since && reader?.work === since.work && reader.undo && reader.undo.id > since.undo ? reader.undo : null;
  const undo = () => { if (last) ask({ do: 'undo', id: last.id }); };

  const onKey = useRef<(e: KeyboardEvent) => void>(() => {});
  onKey.current = (e) => {
    if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 'z' || !last || (e.target as HTMLElement).closest('dialog, textarea, select, input:not([type=checkbox])')) return;
    e.preventDefault();
    undo();
  };
  useEffect(() => {
    const listen = (e: KeyboardEvent) => onKey.current(e);
    addEventListener('keydown', listen);
    return () => removeEventListener('keydown', listen);
  }, []);
  return { reader, aim, apply, last, undo, problem: problem || (since ? reader?.error ?? '' : ''), forget: () => setSince(null) };
}

/** Always of the same height, so that the codes below do not move when something is selected in the Reader. */
export function AimBanner({ reader, aim, apply, last, undo, problem }: ReturnType<typeof useAim>) {
  const { codes: tree } = useShared();
  const what = !aim ? '' : aim.marks > 1 ? tr`${aim.marks} destaques escolhidos` : aim.marks ? tr`Destaque` : tr`Trecho marcado`;
  return (
    <section className={`card h-40 shrink-0 mb-2 p-2.5 flex flex-col gap-1.5 ${aim && !aim.locked ? 'border-accent/60' : ''}`} aria-label={tr`Selecionado no Leitor`}>
      <p className="text-xs text-muted truncate shrink-0" title={reader?.title}>{tr`No Leitor`}{what && <> · <span className="text-[#e8ecf3]">{what}</span></>}{reader?.title && ` · ${reader.title}`}</p>
      {!aim ? (
        <p className="text-xs text-muted flex-1">{reader ? tr`Marque um trecho ou selecione um destaque no Leitor, e aplique os códigos daqui. Ou arraste um código até um destaque de lá.` : tr`Nenhum Leitor aberto. Com uma obra aberta em outra janela, os códigos podem ser aplicados daqui.`}</p>
      ) : (
        <>
          {aim.text && <p className="quote text-[13px]! leading-snug! line-clamp-2 shrink-0 border-l-4 pl-2" style={{ borderColor: aim.color || 'var(--color-line)' }}>{aim.text}</p>}
          <div className="flex flex-wrap gap-1 content-start flex-1 min-h-0 overflow-y-auto">
            {aim.locked ? <p className="text-xs text-muted">{aim.locked}</p>
              : aim.codes.length ? aim.codes.map((k) => <Chip key={k} path={k} code={find(tree, k)} onRemove={() => apply(find(tree, k)?.path ?? k, false)} />)
                : <span className="text-xs text-muted">{aim.marks > 1 ? tr`Nenhum código em todos eles.` : tr`Sem códigos.`}</span>}
          </div>
        </>
      )}
      <p className="text-xs text-muted shrink-0 flex gap-2" role="status">
        {problem ? <span className="text-[#ffb4b4] flex-1 min-w-0 truncate" title={problem}>{problem}</span>
          : <span className="flex-1 min-w-0 truncate">{aim && !aim.locked && (reader!.sequence ? tr`+ aplica e vem o próximo; com Shift, fica neste` : tr`+ aplica o código; o nome mostra os trechos`)}</span>}
        {last && <button className="link shrink-0" title={tr`Desfazer ${last.label} (Ctrl+Z)`} onClick={undo}>{tr`Desfazer`}</button>}
      </p>
    </section>
  );
}
