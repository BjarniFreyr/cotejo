import { ReactNode, useEffect, useRef, useState } from 'react';
import { Chip, find, isCode, keyOf, pathOf } from '../codes/shared';
import { tr } from '../lang';
import { CodeTree, HIGHLIGHT_COLORS, HIGHLIGHT_KINDS, Highlight, WorkFile, zoteroLink } from '../types';
import { ErrorNote } from '../ui';

export const placeLabel = (h: Highlight, file: WorkFile) =>
  h.page_label ? `p. ${h.page_label}` : file.format === 'pdf' && h.page_num ? tr`p. ${h.page_num} do PDF` : file.format.toUpperCase();
export const onText = (h: Highlight) => h.kind === 'highlight' || h.kind === 'underline';

/** The eight colours of Zotero; the keys 1 to 8 choose them. */
export function Colors({ value, disabled, onPick }: { value?: string; disabled?: boolean; onPick: (color: string) => void }) {
  return (
    <span className="inline-flex gap-1.5" role="group" aria-label={tr`Cor`}>
      {Object.entries(HIGHLIGHT_COLORS).map(([c, name], i) => (
        <button key={c} disabled={disabled} className={`w-6 h-6 rounded ${c === value ? 'ring-2 ring-white' : 'hover:ring-2 hover:ring-muted'} disabled:opacity-50`} style={{ background: c }}
          title={tr`${name} (tecla ${i + 1})`} aria-label={name} aria-pressed={c === value} onClick={() => onPick(c)} />
      ))}
    </span>
  );
}

/** One of the user's highlights, and what can be changed in it. */
export function HighlightPanel({ highlight: h, file, position, busy, error, onChange, onDelete, onList, onStep, onShow, onCopy, codes, last, onCode, onUncode, onRepeat, onJoinNext, children }: {
  highlight: Highlight;
  file: WorkFile;
  position: string;
  busy: boolean;
  error: string;
  onChange: (body: { kind?: string; color?: string; comment?: string }) => void;
  onDelete: () => void;
  onList: () => void;
  onStep: (by: number) => void;
  onShow: () => void;
  onCopy: () => void;
  codes: CodeTree | null;
  /** The code used last, to put again. */
  last?: string;
  onCode: () => void;
  onUncode: (key: string) => void;
  onRepeat: () => void;
  /** Absent when there is no other highlight after this one. */
  onJoinNext?: () => void;
  /** The citations it holds. */
  children?: ReactNode;
}) {
  const [comment, setComment] = useState(h.comment);
  useEffect(() => setComment(h.comment), [h.comment]);
  const save = useRef(() => {});
  save.current = () => { if (comment !== h.comment) onChange({ comment }); };
  useEffect(() => () => save.current(), []); // the panel may close while the comment is being written
  const locked = !!h.embedded;

  return (
    <div className="flex flex-col min-h-0 flex-1">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-line">
        <button className="btn" onClick={onList} title={tr`Voltar à lista (Esc)`}>{tr`Lista`}</button>
        <span className="text-xs text-muted flex-1 text-center tabular-nums">{position}</span>
        <button className="btn" onClick={() => onStep(-1)} title={tr`Destaque anterior (K)`} aria-label={tr`Destaque anterior`}>↑</button>
        <button className="btn" onClick={() => onStep(1)} title={tr`Próximo destaque (J)`} aria-label={tr`Próximo destaque`}>↓</button>
      </div>
      <div className="overflow-y-auto flex-1 p-3 space-y-4">
        <p className="text-xs text-muted">{HIGHLIGHT_KINDS[h.kind]} · {placeLabel(h, file)}{h.waiting ? tr` · ainda não está no Zotero` : ''}</p>
        <ErrorNote>{error}</ErrorNote>
        {h.text && <blockquote className="quote border-l-4 pl-3" style={{ borderColor: h.color || 'var(--color-line)' }}>{h.text}</blockquote>}
        {locked ? (
          <p className="text-xs text-muted">{tr`Este destaque está dentro do arquivo PDF, feito em outro programa, e por enquanto só pode ser visto aqui. Para poder mudá-lo, importe as anotações do arquivo no Zotero e depois sincronize.`}</p>
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <Colors value={h.color} onPick={(color) => color !== h.color && onChange({ color })} />
            {onText(h) && <button className="btn" onClick={() => onChange({ kind: h.kind === 'underline' ? 'highlight' : 'underline' })}>{h.kind === 'underline' ? tr`Trocar por destaque` : tr`Trocar por sublinhado`}</button>}
          </div>
        )}
        <div>
          <p className="label">{tr`Códigos`}</p>
          <div className="flex flex-wrap gap-1.5 items-center">
            {h.tags.filter(isCode).map((t) => <Chip key={t} path={pathOf(t)} code={find(codes, keyOf(t))} onRemove={locked ? undefined : () => onUncode(keyOf(t))} />)}
            {!locked && <button className="btn btn-primary" disabled={busy} onClick={onCode} title={tr`Tecla E`}>{tr`Codificar`}</button>}
            {!locked && last && !h.tags.some((t) => isCode(t) && pathOf(t) === last) && <button className="btn max-w-full truncate" disabled={busy} onClick={onRepeat} title={tr`Aplicar de novo ${last} (tecla R)`}>{tr`Repetir ${last}`}</button>}
          </div>
        </div>
        {children}
        <div>
          <label className="label" htmlFor="comentario">{tr`Comentário`}</label>
          <textarea id="comentario" className="field min-h-24" rows={Math.min(14, Math.max(4, comment.split('\n').length + 1))} value={comment} readOnly={locked} onChange={(e) => setComment(e.target.value)}
            onBlur={() => save.current()} onKeyDown={(e) => { if (e.key === 'Escape' || (e.key === 'Enter' && (e.ctrlKey || e.metaKey))) { e.stopPropagation(); e.currentTarget.blur(); } }} />
          {comment !== h.comment && <p className="text-xs text-muted mt-1">{tr`Salvo ao sair do campo.`}</p>}
        </div>
        {h.tags.some((t) => !isCode(t)) && <div><p className="label">{tr`Outras etiquetas`}</p><p className="text-xs">{h.tags.filter((t) => !isCode(t)).join(' · ')}</p></div>}
        <div className="flex flex-wrap gap-1.5">
          <button className="btn" onClick={onShow}>{tr`Ver na página`}</button>
          {h.text && <button className="btn" onClick={onCopy}>{tr`Copiar com referência`}</button>}
          {!locked && onJoinNext && <button className="btn" disabled={busy} onClick={onJoinNext}>{tr`Juntar com o seguinte…`}</button>}
          <a className="btn" href={zoteroLink(file, { page: file.format === 'pdf' ? h.page_num : 0, annotation: h.zotero_key })}>{tr`Abrir no Zotero`}</a>
          {!locked && <button className="btn btn-danger" disabled={busy} onClick={onDelete} title={tr`Vai para a lixeira do Zotero (tecla X)`}>{tr`Excluir`}</button>}
        </div>
        {!locked && onText(h) && <p className="text-xs text-muted">{file.format === 'pdf' ? tr`Para mudar o trecho, arraste as pontas dele na página ou marque outro.` : tr`Para mudar o trecho, marque outro no texto.`}</p>}
      </div>
    </div>
  );
}
