import { DragEvent, MouseEvent, useRef, useState } from 'react';
import { tr } from '../lang';
import { href } from '../route';
import { Code, CodedPassages, CodeTree, pageLabel } from '../types';
import { Chip, find } from './shared';

type Item = CodedPassages['groups'][number]['items'][number];
/** Changing the codes of a highlight: those being dragged from the tree, dropping them on it, and taking one off. */
export interface EditCodes { dragged: Code[]; onAdd: (item: Item, codes: Code[]) => void; onRemove: (item: Item, path: string) => void }

/** A highlight with its codes, wherever they are listed. With `edit`, it takes those dragged over it, and each can be taken off. */
export function CodedItem({ item: i, tree, edit: given }: { item: Item; tree: CodeTree | null; edit?: EditCodes }) {
  const link = useRef<HTMLAnchorElement>(null);
  const [over, setOver] = useState(false);
  const edit = i.embedded ? undefined : given; // Zotero does not let one inside the PDF file be changed
  const codes = edit?.dragged.filter((c) => !i.codes.some((p) => p.toLowerCase() === c.key)) ?? [];
  /**
   * A click on the passage is one on the link of its page, with the same keys, so the window of codes treats both alike. The passage is
   * not a link itself: browsers do not let the words of one be selected by dragging. Selecting them, to copy, is not a click.
   */
  const open = (e: MouseEvent) => {
    const selection = getSelection();
    if (selection?.toString() && selection.containsNode(e.currentTarget, true)) return;
    const { ctrlKey, metaKey, shiftKey } = e;
    link.current!.dispatchEvent(new window.MouseEvent('click', { bubbles: true, cancelable: true, view: window, ctrlKey, metaKey, shiftKey }));
  };
  return (
    <article className={`border-t border-line py-2.5 mt-2 ${codes.length && over ? 'rounded bg-accent/20 outline outline-1 outline-accent' : ''}`}
      onDragOver={(e: DragEvent) => { if (!codes.length) return; e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; setOver(true); }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); }}
      onDrop={(e) => { setOver(false); if (!codes.length) return; e.preventDefault(); edit!.onAdd(i, codes); }}>
      {i.text && <p className="quote cursor-pointer rounded-r hover:bg-raised" style={{ borderLeft: `3px solid ${i.color || 'var(--color-line)'}`, paddingLeft: 10 }} title={tr`Abrir no Leitor`} onClick={open}>{i.text}</p>}
      {i.comment && <p className="mt-1 whitespace-pre-wrap">{i.comment}</p>}
      {i.cites && <p className="text-xs text-muted mt-1">{tr`Cita ${i.cites}`}</p>}
      <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
        <a ref={link} className="link text-xs mr-1" href={href('leitor', i.work_id, { h: i.id.slice(1) })}>{i.page_num || i.printed_page ? pageLabel(i) : tr`Abrir no Leitor`}</a>
        {i.codes.map((p) => <Chip key={p} path={p} code={find(tree, p.toLowerCase())} onRemove={edit && (() => edit.onRemove(i, p))} />)}
      </div>
    </article>
  );
}
