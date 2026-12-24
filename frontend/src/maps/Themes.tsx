import { useMemo, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { above, Dot, find, nameOf, namesOf } from '../codes/shared';
import { Row } from '../csv';
import { tr } from '../lang';
import { href } from '../route';
import { CodeLimit, ThemesBy, ThemesMap } from '../types';
import { Empty, Loading, Tabs, useData } from '../ui';
import { Checked, codeParams, cut, ExportCsv, Hint, inkOn, Passages, scopeKey, shade, theseCodes, times, useCodeLimit, useEscape, useMap, useScope, WithPanel } from './shared';

const BY: Record<ThemesBy, string> = { author: tr`Autores`, work: tr`Obras`, primary: tr`Fontes primárias` };
const FIRST = 60;
const labelOf = (r: ThemesMap['rows'][number]) => (r.year ? `${r.label} (${r.year})` : r.label);

/** Whom each code cites: the codes in the columns, from the first ones down to those inside the one chosen. Many chosen are side by side. */
export function Themes() {
  const scope = useScope();
  const { codes: tree } = useShared();
  const { params, change } = useMap();
  const by = (params.get('por') ?? 'author') as ThemesBy;
  const codes = useCodeLimit();
  const only = codes.code?.length === 1 ? codes.code[0] : '';
  const { data, error } = useData(() => api.themes(scope, by), [scopeKey(scope), by, tree]);
  const path = find(tree, only)?.path ?? only;
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 mb-4">
        <Tabs value={by} options={BY} onChange={(por) => change({ por: por === 'author' ? null : por, s: null })} />
        {codes.code && (
          <p className="text-muted">
            <button className="link" onClick={() => change({ ...codeParams({}), s: null }, true)}>{tr`Todos os códigos`}</button>
            {only && [...above(path), path].map((p) => <span key={p}> › {p === path ? <strong className="text-[#e8ecf3]">{nameOf(p)}</strong> : <button className="link" onClick={() => change({ codigo: p.toLowerCase(), s: null }, true)}>{nameOf(p)}</button>}</span>)}
          </p>
        )}
      </div>
      {!data ? <Loading error={error} /> : !data.highlights ? (
        <Empty title={codes.code ? tr`Nenhum trecho com ${theseCodes(codes)}` : tr`Nenhum trecho codificado`}>{codes.code ? tr`Mude os filtros ou os códigos.` : tr`Codifique seus destaques no Leitor, com a tecla E, e aqui aparece quem é citado em cada tema.`}</Empty>
      ) : <Table key={`${scopeKey(scope)}|${by}`} data={data} by={by} codes={codes} />}
    </>
  );
}

function Table({ data, by, codes }: { data: ThemesMap; by: ThemesBy; codes: CodeLimit }) {
  const { codes: tree } = useShared();
  const scope = useScope();
  const { chosen, choose, change } = useMap();
  const [over, setOver] = useState<{ row: string; column: number } | null>(null);
  const [shown, setShown] = useState(FIRST);
  useEscape(() => chosen && choose(null));
  const color = useMemo(() => shade(Math.max(1, ...data.rows.flatMap((r) => r.cells.map((c) => c.ids.length)))), [data]);
  const inside = new Set((tree?.codes ?? []).flatMap((c) => above(c.key)));
  const many = (codes.code?.length ?? 0) > 1;
  const only = many ? '' : codes.code?.[0] ?? '';
  // With a code that has none inside it there is one column, and it would say what the total does; so would each one of codes that are crossed.
  const columns = codes.match || (data.columns.length === 1 && data.columns[0].key === only) ? [] : data.columns;
  const pathIn = (key: string) => find(tree, key)?.path ?? key;
  // Two codes chosen in different places of the tree may have the same name.
  const nameIn = (key: string) => (key === only ? tr`só ${nameOf(pathIn(key))}` : data.columns.some((c) => c.key !== key && nameOf(c.key) === nameOf(key)) ? pathIn(key).split('/').join(' › ') : nameOf(pathIn(key)));

  /** All the rows, with the whole path of each code, which has no room on the screen. */
  const sheet = async (): Promise<Row[]> => {
    const { columns: found, rows } = data.total > data.rows.length ? await api.themes(scope, by, true) : data;
    const above: string[] = []; // the archive and the funds a row is in, which come before it
    return [
      [...(by === 'author' ? [tr`Autor`, tr`Títulos citados`] : by === 'work' ? [tr`Autor`, tr`Título`, tr`Ano`] : [tr`Fonte`, tr`Dentro de`, tr`Tipo ou nível`]), tr`Obras que citam`, tr`Citações`, ...columns.map((c) => `${c.key === only ? tr`só ` : ''}${pathIn(c.key)}`)],
      ...rows.map((r) => {
        above.splice(r.depth, Infinity, r.label);
        const cells = new Map(r.cells.map((c) => [found[c.column].key, c.ids.length]));
        return [...(by === 'author' ? [r.label, r.detail] : by === 'work' ? [r.detail, r.label, r.year || null] : [r.label, above.slice(0, r.depth).join(' › '), r.detail]), r.works, r.ids.length, ...columns.map((c) => cells.get(c.key) ?? 0)];
      }),
    ];
  };

  // What was chosen: a cell, or a whole row or column.
  const [kind, theme, who] = chosen.split('\n');
  const row = data.rows.find((r) => r.key === who);
  const at = data.columns.findIndex((c) => c.key === theme);
  const picked = kind === 'o' && at >= 0 ? { title: nameIn(theme), note: BY[by].toLowerCase(), ids: data.columns[at].ids }
    : kind === 'l' && row ? { title: cut(labelOf(row), 160), note: cut(row.detail, 160), ids: row.ids }
      : kind === 'c' && row && at >= 0 ? { title: cut(labelOf(row), 160), note: tr`em ${nameIn(theme)}`, ids: row.cells.find((c) => c.column === at)?.ids ?? [] } : null;
  const hinted = over && data.rows.find((r) => r.key === over.row);
  const hintedIds = hinted?.cells.find((c) => c.column === over!.column)?.ids;

  return (
    <WithPanel panel={picked?.ids.length ? <Passages {...picked} onBack={() => choose(null)} /> : <About data={data} by={by} codes={codes} />}>
      <div className="card overflow-hidden min-w-0">
        <Hint action={data.rows.length > 0 && <ExportCsv name={tr`temas-e-citacoes-${{ author: tr`autores`, work: tr`obras`, primary: tr`fontes` }[by]}`} rows={sheet} />}>{hinted && hintedIds ? <><b className="text-[#e8ecf3]">{cut(labelOf(hinted), 90)}</b> {tr`em ${nameIn(data.columns[over!.column].key)}: ${times(hintedIds.length)}.`}</> : tr`O número é o de citações. Clique nele, num nome ou num código para ler os trechos; ▾ abre os códigos que estão dentro de um.`}</Hint>
        {!data.rows.length ? <p className="text-muted p-4">{tr`Não há citação de ${by === 'primary' ? tr`fonte primária` : tr`obra`} nestes trechos${(scope.reviewed || scope.stance) && tr`, com estes filtros`}.`}</p> : (
          <div className="overflow-auto max-h-[calc(100vh-280px)]">
            <table className="border-separate border-spacing-0.5 text-xs" onMouseLeave={() => setOver(null)}>
              <thead>
                <tr>
                  <th className="sticky left-0 top-0 z-20 bg-card align-bottom font-normal text-left text-muted px-2">{data.total > data.rows.length ? tr`${data.rows.length} primeiros, de ${data.total}` : ''}</th>
                  <th className="sticky top-0 z-10 bg-card align-bottom font-normal text-muted text-right px-1.5">{tr`Obras que citam`}</th>
                  <th className="sticky top-0 z-10 bg-card align-bottom font-normal text-muted text-right px-1.5">{tr`Citações`}</th>
                  {columns.map((c, n) => (
                    <th key={c.key} className={`sticky top-0 z-10 bg-card align-bottom p-0 font-normal ${over?.column === n ? 'text-white' : 'text-muted'}`}>
                      <div className="flex flex-col items-center gap-1 pb-0.5">
                        <button className="[writing-mode:vertical-rl] rotate-180 max-h-40 overflow-hidden text-ellipsis whitespace-nowrap py-1 w-8 leading-8 hover:text-white" aria-pressed={kind === 'o' && theme === c.key}
                          title={tr`${find(tree, c.key)?.path ?? c.key}: ${times(c.ids.length)} em ${times(c.highlights, tr`destaque`, tr`destaques`)}`} onClick={() => choose(`o\n${c.key}`)}>{nameIn(c.key)}</button>
                        <Dot color={find(tree, c.key)?.color} />
                        {c.key !== only && inside.has(c.key) ? <button className="hover:text-white text-base leading-4 px-1.5" aria-label={tr`Abrir ${c.key}`} title={tr`Ver os códigos que estão dentro dele`} onClick={() => change({ ...codeParams({ code: [c.key] }), s: null }, true)}>▾</button> : <span className="h-4" />}
                      </div>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.slice(0, shown).map((r) => (
                  <tr key={r.key} className={kind === 'l' && who === r.key ? 'bg-raised' : ''}>
                    <th className="sticky left-0 z-10 bg-card font-normal text-left min-w-64 w-80 max-w-80 pr-2 py-1" style={{ paddingLeft: 8 + r.depth * 16 }}>
                      <button className="text-left hover:text-white" aria-pressed={kind === 'l' && who === r.key} onClick={() => choose(`l\n\n${r.key}`)}>
                        <span className="line-clamp-2">{labelOf(r)}</span>{r.detail && <span className="text-muted line-clamp-1">{r.detail}</span>}
                      </button>
                    </th>
                    <td className="text-right tabular-nums px-1.5">{r.works}</td>
                    <td className="text-right tabular-nums px-1.5"><button className="hover:text-white" aria-label={`${labelOf(r)}: ${times(r.ids.length)}`} onClick={() => choose(`l\n\n${r.key}`)}>{r.ids.length}</button></td>
                    {columns.map((c, n) => {
                      const cell = r.cells.find((x) => x.column === n);
                      if (!cell) return <td key={c.key} className="w-8 min-w-8 h-7 bg-page rounded-sm" onMouseEnter={() => setOver({ row: r.key, column: n })} />;
                      const fill = color(cell.ids.length);
                      const here = kind === 'c' && theme === c.key && who === r.key;
                      return (
                        <td key={c.key} className="p-0 h-7">
                          <button className="w-8 h-full min-h-7 rounded-sm tabular-nums" style={{ background: fill, color: inkOn(fill), outline: here ? '2px solid #fff' : undefined }}
                            aria-label={`${labelOf(r)}, ${nameIn(c.key)}: ${times(cell.ids.length)}`} onClick={() => choose(`c\n${c.key}\n${r.key}`)}
                            onMouseEnter={() => setOver({ row: r.key, column: n })} onFocus={() => setOver({ row: r.key, column: n })}>{cell.ids.length}</button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
            {data.rows.length > shown && <button className="btn m-2" onClick={() => setShown(shown + 100)}>{tr`Mostrar mais (${data.rows.length - shown})`}</button>}
          </div>
        )}
        <Checked of={data.reviewed} className="px-3 py-2 border-t border-line" />
      </div>
    </WithPanel>
  );
}

/** What the table counts, and what it cannot. */
function About({ data, by, codes }: { data: ThemesMap; by: ThemesBy; codes: CodeLimit }) {
  const { codes: tree } = useShared();
  const { change } = useMap();
  const { reviewed, stance } = useScope();
  const passages = ({ code = [], match }: CodeLimit) => href('codigos', null, { [match || code.length < 2 ? 'e' : 'ou']: code.join('\n') });
  const other = by === 'primary' ? data.citations.work : data.citations.primary;
  return (
    <>
      <h2 className="title mb-2">{codes.code ? namesOf(tree, codes) : tr`Quem é citado em cada tema`}</h2>
      <p className="text-xs text-muted">
        {tr`${data.citing} de ${times(data.highlights, tr`destaque codificado tem`, tr`destaques codificados têm`)} citação${(reviewed || stance) && tr` que passa pelos filtros`}`}{codes.code && <>. <a className="link" href={passages(codes)}>{tr`Ver os trechos`}</a></>}.
      </p>
      {data.lost > 0 && <p className="text-xs text-muted mt-2">{tr`${data.lost === 1 ? tr`1 ficou de fora: não foi achado` : tr`${data.lost} ficaram de fora: não foram achados`} no texto de onde vêm as citações, ou a obra ainda não foi lida.`}</p>}
      {other > 0 && <p className="text-xs text-muted mt-2">{tr`Estes trechos citam também ${by === 'primary' ? tr`obras` : tr`fontes primárias`}:`} <button className="link" onClick={() => change({ por: by === 'primary' ? null : 'primary', s: null })}>{times(other)}</button>.</p>}
      <p className="text-xs text-muted mt-2">{tr`Uma citação conta quando o destaque pega parte do trecho dela ou o número da nota. ${codes.match ? tr`Só entram os destaques que têm todos os códigos escolhidos.` : tr`Se o destaque tem dois códigos, ela conta nos dois, e uma vez só no total.`} A bibliografia final fica de fora.`}</p>
      {!codes.match && data.silent.length > 0 && (
        <>
          <h3 className="font-semibold mt-4 mb-1">{tr`Códigos sem citação de ${by === 'primary' ? tr`fonte primária` : tr`obra`}`}</h3>
          <ul className="text-xs">
            {data.silent.map((s) => <li key={s.key} className="flex gap-2 py-0.5"><a className="link flex-1 min-w-0" href={passages({ code: [s.key] })}>{nameOf(find(tree, s.key)?.path ?? s.key)}</a><span className="text-muted">{times(s.highlights, tr`destaque`, tr`destaques`)}</span></li>)}
          </ul>
        </>
      )}
    </>
  );
}
