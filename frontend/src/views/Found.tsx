import { KeyboardEvent, useEffect, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { Chip, find } from '../codes/shared';
import { tr } from '../lang';
import { href } from '../route';
import { FoundHit, FoundPlace, HIGHLIGHT_COLORS, Work, WorkFound, pageLabel } from '../types';
import { ErrorNote, useAction } from '../ui';

/** What is asked in the search of the library. */
export interface Asked { q: string; place: FoundPlace; wide: boolean }

export const PLACES: Record<FoundPlace, string> = { '': tr`Em tudo`, title: tr`Título e autor`, marks: tr`Meus destaques`, comments: tr`Meus comentários`, text: tr`Texto`, notes: tr`Notas da obra` };
const NAMED = { title: tr`no título`, author: tr`no autor`, other: tr`nos dados da obra` };

/** What a passage is, to see only some. */
export type HitKind = 'mark' | 'comment' | 'text' | 'note';
const KINDS: Record<HitKind, string> = { mark: tr`Destaques`, comment: tr`Comentários`, text: tr`Texto`, note: tr`Notas` };
export const kindOf = (h: FoundHit): HitKind => (h.kind === 'mark' ? (h.in_comment ? 'comment' : 'mark') : h.in_note ? 'note' : 'text');
const SAID: Record<HitKind, string> = { mark: tr`destaque seu`, comment: tr`comentário seu`, text: tr`texto`, note: tr`nota` };

export const hitKey = (h: FoundHit) => (h.kind === 'mark' ? `m${h.id}` : `p${h.document_id}.${[...h.start, ...h.end].join('.')}`);
/** Where a passage is in the Reader. */
export const hitPlace = (h: FoundHit, main?: number | null) => (h.kind === 'mark' ? { h: h.id } : { d: h.document_id === main ? null : h.document_id, t: [...h.start, ...h.end].join('.') });

/** What the Reader needs to go on from one passage to the next: see `reader/Trail.tsx`. */
export interface Trailed { work: number; asked: Asked; kind: HitKind | ''; main: number | null; back: string }
const TRAIL = 'cotejo.trilha';
export function trailOf(work: number): Trailed | null {
  try { const t = JSON.parse(sessionStorage.getItem(TRAIL) ?? 'null'); return t?.work === work ? t : null; } catch { return null; }
}
export const forgetTrail = () => sessionStorage.removeItem(TRAIL);

/** The passages that were open, and how far down the list was: they are there again when the user comes back from the Reader. */
type Open = { all: Awaited<ReturnType<typeof api.foundIn>>; kind: HitKind | '' };
export const seen = { search: '', open: new Map<number, Open>(), top: 0 };
/** Forgets them if what is asked now is something else. */
export function seeing(search: string) {
  if (seen.search !== search) Object.assign(seen, { search, open: new Map(), top: 0 });
}

export const Parts = ({ parts }: { parts: FoundHit['parts'] }) => (
  <>{parts.map(([text, found], i) => (found ? <mark key={i} className="bg-[#ffd400]/30 text-inherit rounded-sm">{text}</mark> : <span key={i}>{text}</span>))}</>
);

function Hit({ work, hit: h, main, onOpen }: { work: number; hit: FoundHit; main: number | null; onOpen: () => void }) {
  const { codes } = useShared();
  return (
    <a data-result className="row block py-1 px-2 text-xs" href={href('leitor', work, hitPlace(h, main))} onClick={onOpen} title={tr`Abrir este trecho no Leitor`}>
      <span className="flex gap-2.5">
        <span className="w-1 shrink-0 rounded-sm" style={{ background: h.kind === 'mark' ? h.color || 'var(--color-line)' : 'var(--color-line)' }} title={h.kind === 'mark' ? tr`Destaque seu (${HIGHLIGHT_COLORS[h.color] ?? h.color})` : tr`Não é destaque seu`} />
        <span className="min-w-0 flex-1 leading-relaxed">
          <Parts parts={h.parts} />
          <span className="text-muted whitespace-nowrap"> · {SAID[kindOf(h)]}{(h.page_num > 0 || h.printed_page) && `, ${pageLabel(h)}`}</span>
          {h.kind === 'mark' && h.codes.map((p) => <span key={p} className="ml-1.5"><Chip path={p} code={find(codes, p.toLowerCase())} /></span>)}
        </span>
      </span>
    </a>
  );
}

/** Why a work is among the results, and its passages: some of them, if they were asked for with the works, and all of them with the button. */
export function Found({ work, found: f, asked }: { work: Work; found: WorkFound; asked: Asked }) {
  const [open, setOpen] = useState<Open | null>(() => seen.open.get(work.id) ?? null);
  const { busy, error, run } = useAction();
  const main = work.main_document ?? null;
  const show = (next: Open | null) => {
    if (next) seen.open.set(work.id, next);
    else seen.open.delete(work.id);
    setOpen(next);
  };
  // A highlight may have changed in the Reader since they were shown.
  useEffect(() => { if (open) api.foundIn(work.id, asked).then((all) => show({ ...open, all }), () => {}); }, []);

  const total = f.marks + f.pages;
  const where = [
    ...f.named.map((n) => NAMED[n]),
    f.marks > 0 && (f.marks === 1 ? tr`em 1 destaque seu` : tr`em ${f.marks} destaques seus`),
    f.pages > 0 && tr`em ${f.pages} ${f.chapters ? (f.pages === 1 ? tr`capítulo` : tr`capítulos`) : f.pages === 1 ? tr`página` : tr`páginas`}`,
    f.apart && tr`no texto, mas sem estarem juntas numa página`,
  ].filter(Boolean).join(' · ');
  if (!where) return null;
  const every = open ? [...open.all.marks, ...open.all.pages] : [];
  const there = (Object.keys(KINDS) as HitKind[]).filter((k) => every.some((h) => kindOf(h) === k));
  const kind = open && there.includes(open.kind as HitKind) ? open.kind : '';
  const hits = open ? every.filter((h) => !kind || kindOf(h) === kind) : f.hits;
  const follow = () => sessionStorage.setItem(TRAIL, JSON.stringify({ work: work.id, asked, kind, main, back: location.hash } satisfies Trailed));
  return (
    <div className="px-1 pb-2">
      <p className="px-2 text-xs text-muted flex flex-wrap items-center gap-x-3 gap-y-1">
        <span>{where}</span>
        {total > 0 && (
          <button className="btn py-0.5" disabled={busy} aria-expanded={!!open} onClick={() => (open ? show(null) : run(async () => show({ all: await api.foundIn(work.id, asked), kind: '' })))}>
            {busy ? tr`Buscando…` : open ? tr`Fechar os trechos` : tr`Ver os trechos`}
          </button>
        )}
      </p>
      <ErrorNote>{error}</ErrorNote>
      {open && there.length > 1 && (
        <div className="px-2 pt-1.5 flex flex-wrap gap-1 text-xs" role="group" aria-label={tr`Que trechos mostrar`}>
          {(['', ...there] as const).map((k) => (
            <button key={k} className="btn py-0.5" aria-pressed={k === kind} onClick={() => show({ ...open, kind: k })}>
              {k ? KINDS[k] : tr`Todos`} <span className="text-muted">{k ? every.filter((h) => kindOf(h) === k).length : every.length}</span>
            </button>
          ))}
        </div>
      )}
      {hits.length > 0 && (
        <div className={open ? 'max-h-96 overflow-y-auto mt-1' : 'mt-1'}>
          {hits.map((h) => <Hit key={hitKey(h)} work={work.id} hit={h} main={main} onOpen={follow} />)}
          {!!open?.all.left_out && <p className="px-2 pt-1 text-xs text-muted">{tr`Ficaram de fora ${open.all.left_out} destaques ou páginas. Mais uma palavra na busca diminui a lista.`}</p>}
        </div>
      )}
    </div>
  );
}

/** The arrows go from the field to the results, and from one to another. */
export function stepResults(e: KeyboardEvent<HTMLElement>) {
  if ((e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || e.ctrlKey || e.metaKey || e.altKey || e.shiftKey || (e.target as HTMLElement).closest('select')) return;
  const all = [...e.currentTarget.querySelectorAll<HTMLElement>('#busca, [data-result]')];
  const at = all.indexOf(e.target as HTMLElement);
  const next = all[at + (e.key === 'ArrowDown' ? 1 : -1)];
  if (at < 0 || !next) return;
  e.preventDefault();
  next.focus();
}

const EXAMPLES: [string, string][] = [
  [tr`teatro pagamento`, tr`as duas palavras; vêm antes as obras que as têm na mesma página ou no mesmo destaque`],
  [tr`"livro de contas"`, tr`as palavras juntas, como estão`],
  [tr`teatro -ópera`, tr`deixa de fora os trechos com “ópera”`],
  [tr`autor: ana silva`, tr`só as obras dela; com ou sem espaço, e também vale titulo:`],
  [tr`autor: silva atores`, tr`o que as obras de Silva dizem de atores`],
  ['ano:1990-2005', tr`publicadas nesses anos; ano:1990- é de 1990 em diante`],
  [tr`codigo:formação`, tr`só os destaques com esse código ou um dentro dele`],
  ['ensai*', tr`o que começa com essas letras; com quatro ou mais, o * é dispensável`],
];

export const HowToSearch = ({ onTry }: { onTry: (q: string) => void }) => (
  <div className="card p-3 mt-2 text-xs">
    <table><tbody>
      {EXAMPLES.map(([q, says]) => <tr key={q}><td className="pr-4 py-0.5 whitespace-nowrap align-top"><button className="link" onClick={() => onTry(q)}><code>{q}</code></button></td><td className="py-0.5 text-muted">{says}</td></tr>)}
    </tbody></table>
    <p className="text-muted mt-2">{tr`Acentos e maiúsculas não contam, e o plural acha o singular. O que o título ou o autor já dizem não precisa estar no trecho:`} <code>{tr`silva pagamento`}</code> {tr`acha as páginas sobre pagamento nas obras de Silva.`}</p>
  </div>
);
