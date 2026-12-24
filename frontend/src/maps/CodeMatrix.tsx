import { useMemo } from 'react';
import { api } from '../api';
import { Row } from '../csv';
import { tr } from '../lang';
import { href } from '../route';
import { CodeMatrix as Matrix, MatrixBy } from '../types';
import { Empty, Loading, Tabs, useData } from '../ui';
import { Cell, Heat, Marks, RowChoice, rowsSay, useChosen, useRowCodes } from './Heat';
import { cut, ExportCsv, fullWork, scopeKey, shortWork, times, useEscape, useMap, useScope, WithPanel } from './shared';

const BY: Record<MatrixBy, string> = { work: tr`Obras`, collection: tr`Coleções`, current: tr`Correntes` };
const FILTER = { collection: 'colecao', current: 'corrente' };
const MEASURES = { '': tr`Contagem`, parte: tr`% da coluna` };
const percent = (share: number) => (share < 0.01 ? '<1%' : `${Math.round(share * 100)}%`);

/** How much of each code there is in each work, collection or current. */
export function CodeMatrix() {
  const scope = useScope();
  const { params, change } = useMap();
  const { tree, each } = useRowCodes();
  const by = (params.get('por') ?? 'work') as MatrixBy;
  const relative = params.get('medida') === 'parte';
  const { data, error } = useData(() => api.codeMatrix(scope, by, each).then((d) => ({ ...d, by })), [scopeKey(scope), by, each, tree]);
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 mb-4">
        <Tabs value={by} options={BY} onChange={(por) => change({ por: por === 'work' ? null : por, s: null })} />
        <Tabs value={relative ? 'parte' : ''} options={MEASURES} onChange={(medida) => change({ medida: medida || null })} />
        <RowChoice />
      </div>
      {!data ? <Loading error={error} /> : !data.highlights ? <Empty title={tr`Nenhum destaque codificado`}>{tr`Mude os filtros, ou codifique seus destaques no Leitor, com a tecla E.`}</Empty>
        : !data.rows.length ? <Empty title={tr`Nenhum destaque com estes códigos`}>{tr`Mude os filtros ou os códigos.`}</Empty>
          : data.by !== 'work' && data.columns.every((c) => !c.key) && !scope[data.by] ? (
            data.by === 'current' ? <Empty title={tr`Nenhuma corrente com obras codificadas`}>{tr`Ponha os autores em`} <a className="link" href={href('mapas', 'correntes')}>{tr`correntes`}</a> {tr`para comparar o que cada uma tem de cada código.`}</Empty>
              : <Empty title={tr`Nenhuma coleção com obras codificadas`}><a className="link" href={href('biblioteca', 'zotero')}>{tr`Sincronize com o Zotero`}</a> {tr`para trazer as coleções.`}</Empty>
          ) : <Table data={data} by={data.by} relative={relative} />}
    </>
  );
}

function Table({ data, by, relative }: { data: Matrix; by: MatrixBy; relative: boolean }) {
  const { params, change } = useMap();
  const { codes, each, heads } = useRowCodes();
  const at = useChosen();
  useEscape(() => (at.cell || at.row || at.column != null) && at.choose(null));
  const works = new Map(data.works.map((w) => [String(w.id), w]));
  const nameOfColumn = (c: Matrix['columns'][number]) => (by === 'work' ? shortWork(works.get(c.key)!) : c.label);
  const named = heads(data.rows.map((r) => r.key));

  const { rows, columns, cells } = useMemo(() => {
    const cells = new Map<string, Map<string, Cell>>();
    data.rows.forEach((r, i) => cells.set(r.key, new Map(r.cells.map((x) => {
      const column = data.columns[x.column];
      return [column.key, {
        value: relative ? x.share * 100 : x.marks.length, text: relative ? percent(x.share) : x.marks.length,
        says: tr`${named[i].title} em ${nameOfColumn(column)}: ${x.marks.length} dos ${times(column.highlights, tr`destaque codificado`, tr`destaques codificados`)} (${percent(x.share)}).`,
      }];
    }))));
    return {
      cells,
      rows: data.rows.map((r, i) => ({ ...named[i], total: relative ? percent(r.marks.length / data.highlights) : r.marks.length })),
      columns: data.columns.map((c) => ({
        key: c.key, name: nameOfColumn(c), total: c.highlights,
        title: `${by === 'work' ? c.label : `${c.label}, ${times(c.works.length, tr`obra`, tr`obras`)}`}: ${times(c.highlights, tr`destaque codificado`, tr`destaques codificados`)}`,
        open: by !== 'work' && c.more ? () => change({ [FILTER[by]]: c.key, s: null }, true) : undefined,
      })),
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, relative]);

  const row = data.rows.find((r) => r.key === (at.cell?.row ?? at.row));
  const n = data.columns.findIndex((c) => c.key === (at.cell?.column ?? at.column));
  const column = data.columns[n];
  const ids = at.cell ? row?.cells.find((c) => c.column === n)?.marks : at.row != null ? row?.marks : column && [...new Set(data.rows.flatMap((r) => r.cells.find((c) => c.column === n)?.marks ?? []))];
  const title = row && named[data.rows.indexOf(row)].title.split('/').join(' › ');
  const sheet = (): Row[] => {
    const part = (share: number) => Math.round(share * 10000) / 100;
    return [
      // A percentage says little without the number it is of.
      [tr`Código`, relative ? tr`% de todos [${data.highlights}]` : tr`Destaques`, ...data.columns.map((c) => `${by === 'work' ? fullWork(works.get(c.key)!) : c.label}${relative ? ` [${c.highlights}]` : ''}`)],
      ...data.rows.map((r, i) => {
        const cells = new Map(r.cells.map((c) => [c.column, relative ? part(c.share) : c.marks.length]));
        return [named[i].full, relative ? part(r.marks.length / data.highlights) : r.marks.length, ...data.columns.map((_, n) => cells.get(n) ?? 0)];
      }),
    ];
  };
  const link = () => {
    if (!row || (at.cell && !column?.key)) return undefined; // those in no group cannot be asked for there
    const kept = Object.fromEntries(['colecao', 'corrente', 'de', 'ate'].map((k) => [k, params.get(k)]));
    return href('codigos', null, { ...kept, ...(at.cell && { [by === 'work' ? 'obra' : FILTER[by]]: column.key }), e: row.key, dentro: each ? 'nao' : null });
  };
  return (
    <WithPanel panel={ids?.length ? (
      <Marks ids={ids} title={title ?? cut(column.label, 160)} note={title ? column && cut(column.label, 160) : codes.length ? tr`com os códigos das linhas` : null} link={link()} />
    ) : <About data={data} by={by} relative={relative} says={rowsSay(codes, each)} />}>
      <Heat rows={rows} columns={columns} cells={cells} total={relative ? tr`De todos` : tr`Destaques`}
        action={<ExportCsv name={tr`codigos-por-${{ work: tr`obra`, collection: tr`colecao`, current: tr`corrente` }[by]}${relative && tr`-porcentagem`}`} rows={sheet} />}
        hint={tr`${relative ? tr`A porcentagem é dos destaques codificados da coluna.` : tr`O número é o de destaques.`} Clique nele, num código ou num nome para ler os trechos; ▾ abre o que está dentro.`} />
    </WithPanel>
  );
}

function About({ data, by, relative, says }: { data: Matrix; by: MatrixBy; relative: boolean; says: string }) {
  return (
    <>
      <h2 className="title mb-2">{tr`Onde está cada código`}</h2>
      <p className="text-xs text-muted">{tr`${times(data.highlights, tr`destaque codificado`, tr`destaques codificados`)} em ${times(data.works.length, tr`obra`, tr`obras`)}. As obras sem destaque codificado não aparecem.`}</p>
      <p className="text-xs text-muted mt-2">{tr`${says} Um destaque com dois códigos conta nas duas linhas.`}</p>
      {relative ? <p className="text-xs text-muted mt-2">{tr`A porcentagem é a parte dos destaques codificados da coluna que tem o código, para que um livro com centenas de destaques possa ser comparado com um artigo. A soma pode passar de 100%. O número embaixo de cada nome é o total: com poucos destaques, a porcentagem diz pouco.`}</p>
        : <p className="text-xs text-muted mt-2">{tr`Obras com muitos destaques ficam mais claras só por isso. Para compará-las, use`} <strong>{tr`% da coluna`}</strong>.</p>}
      {by !== 'work' && <p className="text-xs text-muted mt-2">{tr`${by === 'collection' ? tr`As colunas são as coleções do primeiro nível ou, com uma escolhida no filtro, as que estão dentro dela.` : tr`As colunas são as correntes do primeiro nível ou, com uma escolhida no filtro, as que estão dentro dela. A corrente de uma obra é a dos seus autores.`} Uma obra que está em duas conta nas duas.`}</p>}
    </>
  );
}
