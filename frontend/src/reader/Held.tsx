import { useState } from 'react';
import { tr } from '../lang';
import { href } from '../route';
import { AiSuggestion, BareNote, Citation, Cited, pageLabel } from '../types';
import { CitedForm } from './CitationPanel';

/** The citations in one highlight, to be checked without leaving it, and the notes in it where none was read. */
export function Held({ work, citations, bare, suggestions, same, busy, onConfirm, onReject, onSave, onCreate, onComment }: {
  work: number;
  citations: Citation[];
  bare: BareNote[];
  /** What the language model read in another way. */
  suggestions: Map<number | null, AiSuggestion>;
  /** How many other citations of the same work there are in this book. */
  same: (c: Citation) => number;
  busy: boolean;
  onConfirm: (c: Citation) => void;
  onReject: (c: Citation) => void;
  onSave: (c: Citation, body: Cited & { everywhere: boolean }) => Promise<unknown>;
  onCreate: (n: BareNote, body: Cited) => Promise<unknown>;
  onComment: (n: BareNote) => void;
}) {
  /** What is being written: `c` and the id of a citation, or `n` and that of a note. */
  const [editing, setEditing] = useState('');
  const pending = bare.filter((n) => !n.is_comment);
  if (!citations.length && !pending.length) return null;
  return (
    <section>
      <h3 className="label">{citations.length ? tr`Citações neste destaque (${citations.length})` : tr`Notas neste destaque`}</h3>
      <ul className="space-y-2">
        {citations.map((c) => (
          <li key={c.id} className="card p-2 text-xs space-y-1.5">
            {editing === `c${c.id}` ? <CitedForm work={work} citation={c} same={same(c)} onCancel={() => setEditing('')} onSave={(body) => onSave(c, body).then(() => setEditing(''))} /> : (
              <>
                <p>
                  <a className="link font-medium" href={href('leitor', work, { c: c.id })} title={tr`Abrir esta citação`}>{c.cited_author_name || tr`Autor não identificado`}</a>
                  <span className="block text-muted">{c.cited_title || tr`Título não identificado`}{c.cited_year ? `, ${c.cited_year}` : ''} · {pageLabel(c)}</span>
                </p>
                {c.note_text && <details><summary className="text-muted">{tr`Ler a nota`}</summary><p className="leading-relaxed whitespace-pre-line mt-1">{c.note_text}</p></details>}
                {!c.review && suggestions.has(c.id) && <p className="text-muted">{tr`A IA leu outra coisa aqui.`} <a className="link" href={href('leitor', work, { c: c.id })}>{tr`Ver`}</a></p>}
                <p className="flex flex-wrap items-center gap-1.5">
                  {c.review ? <span className="text-muted mr-1">{tr`Conferida`}</span> : <button className="btn btn-primary" disabled={busy} onClick={() => onConfirm(c)}>{tr`Confirmar`}</button>}
                  <button className="btn" disabled={busy} onClick={() => setEditing(`c${c.id}`)}>{tr`Corrigir`}</button>
                  <button className="btn btn-danger" disabled={busy} onClick={() => onReject(c)}>{tr`Não é citação`}</button>
                </p>
              </>
            )}
          </li>
        ))}
        {pending.map((n) => (
          <li key={`n${n.id}`} className="card p-2 text-xs space-y-1.5">
            <p className="text-muted">{tr`Nota ${n.number}: nenhuma citação reconhecida.`}</p>
            <p className="leading-relaxed line-clamp-6" title={n.text}>{n.text}</p>
            {editing === `n${n.id}` ? <CitedForm work={work} about={n.text.slice(0, 120)} onCancel={() => setEditing('')} onSave={(body) => onCreate(n, body).then(() => setEditing(''))} /> : (
              <p className="flex flex-wrap gap-1.5">
                <button className="btn" disabled={busy} onClick={() => setEditing(`n${n.id}`)}>{tr`Criar citação…`}</button>
                <button className="btn" disabled={busy} onClick={() => onComment(n)}>{tr`É só comentário`}</button>
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
