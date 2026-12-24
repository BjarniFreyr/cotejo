import { ReactNode } from 'react';
import { tr } from '../lang';
import { times } from '../maps/shared';
import { href } from '../route';
import type { Checking } from '../types';
import { Dialog, ErrorNote } from '../ui';

export const dayOf = (at: string) => at.slice(0, 10).split('-').reverse().join('/');

/** What is missing for a work to be closed, each with the way to deal with it. */
export function ClosingDialog({ checking, unchecked, busy, error, onSequence, onCheck, onBare, onClosed, onClose }: {
  checking: Checking;
  /** The citations out of the coded highlights that nobody checked, and that do not have to be. */
  unchecked: number;
  busy: boolean;
  error: string;
  onSequence: () => void;
  onCheck: () => void;
  onBare: () => void;
  onClosed: (closed: boolean) => void;
  onClose: () => void;
}) {
  const { closing: c, notes, unplaced } = checking;
  const bare = notes.filter((n) => !n.is_comment).length;
  const left = c.uncoded.length + c.pending.length + c.unsent + (c.reading ? 1 : 0);
  const isClosed = !!c.closed_at && !c.reopened;
  return (
    <Dialog title={isClosed ? tr`Obra fechada` : tr`Fechar a obra`} onClose={onClose}>
      {isClosed ? <p>{tr`Você fechou esta obra em ${dayOf(c.closed_at)}. Se um destaque ou uma citação dos trechos codificados mudar, ela reabre sozinha.`}</p>
        : c.closed_at ? <p>{tr`Você a fechou em ${dayOf(c.closed_at)}, e ela reabriu: ${c.reopened}.`}</p>
          : <p className="text-muted">{tr`Fechar quer dizer que todos os destaques têm código e que as citações dos trechos codificados foram conferidas.`}</p>}
      {left > 0 && !isClosed && <h3 className="font-semibold mt-4 mb-1">{tr`Falta`}</h3>}
      {!isClosed && (
        <ul className="divide-y divide-line">
          {c.reading && <Item>{tr`Terminar a leitura das citações, que está na fila.`}</Item>}
          {c.uncoded.length > 0 && <Item action={tr`Codificar em sequência`} onGo={onSequence}>{tr`${times(c.uncoded.length, tr`destaque sem código`, tr`destaques sem código`)}. Os que não servem podem ser excluídos.`}</Item>}
          {c.pending.length > 0 && <Item action={tr`Conferir`} onGo={onCheck}>{tr`${times(c.pending.length, tr`citação para conferir`, tr`citações para conferir`)} nos trechos codificados.`}</Item>}
          {c.unsent > 0 && <li className="flex items-center gap-3 py-2"><span className="flex-1">{tr`${times(c.unsent, tr`mudança`, tr`mudanças`)} nos destaques que o Zotero ainda não recebeu.`}</span><a className="btn" href={href('biblioteca', 'zotero')}>{tr`Ver o que falta`}</a></li>}
        </ul>
      )}
      {!left && !isClosed && <p className="mt-4">{tr`Não falta nada.`}</p>}
      {(bare > 0 || unplaced.length > 0) && (
        <>
          <h3 className="font-semibold mt-4 mb-1">{tr`Vale olhar, mas não impede de fechar`}</h3>
          <ul className="divide-y divide-line">
            {bare > 0 && <Item action={tr`Ver as notas`} onGo={onBare}>{tr`${times(bare, tr`nota chamada`, tr`notas chamadas`)} nos seus destaques, sem nenhuma citação reconhecida.`}</Item>}
            {unplaced.length > 0 && <Item>{tr`${times(unplaced.length, tr`destaque não foi encontrado`, tr`destaques não foram encontrados`)} no texto de onde vêm as citações, e não sei quais estão ${unplaced.length === 1 ? tr`nele` : tr`neles`}.`}</Item>}
          </ul>
        </>
      )}
      {!isClosed && unchecked > 0 && <p className="text-xs text-muted mt-4">{tr`${unchecked === 1 ? tr`A outra citação desta obra continua como o programa a leu` : tr`As outras ${unchecked} citações desta obra continuam como o programa as leu`}, com o grau de confiança de cada leitura.`}</p>}
      <ErrorNote>{error}</ErrorNote>
      <div className="flex gap-2 mt-4">
        {isClosed ? <button className="btn" disabled={busy} onClick={() => onClosed(false)}>{tr`Reabrir`}</button>
          : <button className="btn btn-primary" disabled={busy || left > 0} onClick={() => onClosed(true)}>{c.closed_at ? tr`Marcar como fechada de novo` : tr`Marcar como fechada`}</button>}
      </div>
    </Dialog>
  );
}

const Item = ({ children, action, onGo }: { children: ReactNode; action?: string; onGo?: () => void }) => (
  <li className="flex items-center gap-3 py-2"><span className="flex-1">{children}</span>{action && <button className="btn" onClick={onGo}>{action}</button>}</li>
);
