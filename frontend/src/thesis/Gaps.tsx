import { api } from '../api';
import { tr } from '../lang';
import { Checked, cut, ExportCsv, Filters, Passages, scopeKey, times, useEscape, useMap, useScope, WithPanel } from '../maps/shared';
import { Empty, Loading, Tabs, useData } from '../ui';
import { Coverage } from './Coverage';

const VIEWS = { '': tr`Obras`, autores: tr`Autores` };

/** What the works of the library cite and the user does not have, work by work or by author. */
export function Gaps() {
  const { params, change } = useMap();
  const view = params.get('ver') === 'autores' ? 'autores' : '';
  return (
    <>
      <div className="mb-3"><Tabs value={view} options={VIEWS} onChange={(v) => change({ ver: v || null, s: null })} /></div>
      {view ? <Coverage /> : <MissingWorks />}
    </>
  );
}

function MissingWorks() {
  const scope = useScope();
  const { chosen, choose } = useMap();
  const { data, error } = useData(() => api.gaps(scope), [scopeKey(scope)]);
  useEscape(() => chosen && choose(null));
  const open = data?.sources.find((s) => s.key === chosen);
  const sheet = async () => [[tr`Autor`, tr`Título`, tr`Ano`, tr`Obras que citam`, tr`Citações`], ...(await api.gaps(scope, true)).sources.map((s) => [s.author, s.title, s.year || null, s.works, s.ids.length])];
  return (
    <>
      <div className="mb-4"><Filters /></div>
      {!data ? <Loading error={error} /> : !data.total ? <Empty title={tr`Nenhuma lacuna`}>{tr`Nada que duas obras do acervo citem está faltando na sua biblioteca, com estes filtros.`}</Empty> : (
        <WithPanel panel={open ? <Passages title={open.title} note={open.author} ids={open.ids} onBack={() => choose(null)} /> : <p className="text-muted">{tr`Escolha uma obra para ver quem a cita e o que diz dela.`}</p>}>
          <section className="card p-3 min-w-0">
            <div className="flex items-start gap-3 mb-2">
              <p className="text-xs text-muted flex-1 px-1.5">
                {tr`${times(data.total, tr`obra citada`, tr`obras citadas`)} por duas ou mais obras do acervo e que não estão ${data.zotero ? tr`nele nem no seu Zotero` : tr`nele`}${data.total > data.sources.length && tr`; as ${data.sources.length} primeiras`}.${!data.zotero && tr` Não consegui ler o Zotero, então você pode já ter algumas.`} Uma tradução ou um título muito diferente pode aparecer aqui mesmo que você tenha a obra.`}
              </p>
              <ExportCsv name={tr`lacunas`} rows={sheet} />
            </div>
            <table className="w-full text-xs">
              <thead className="text-muted text-left"><tr><th className="p-1.5 font-normal">{tr`Obra`}</th><th className="p-1.5 font-normal text-right">{tr`Obras que citam`}</th><th className="p-1.5 font-normal text-right">{tr`Citações`}</th></tr></thead>
              <tbody>
                {data.sources.map((s) => (
                  <tr key={s.key} className={`border-t border-line hover:bg-raised ${s.key === chosen ? 'bg-raised' : ''}`}>
                    <td className="p-1.5"><button className="text-left hover:text-accent" aria-pressed={s.key === chosen} onClick={() => choose(s.key)}><span className="block">{cut(s.title, 150)}{s.year ? ` (${s.year})` : ''}</span><span className="block text-muted">{s.author}</span></button></td>
                    <td className="p-1.5 text-right tabular-nums">{s.works}</td>
                    <td className="p-1.5 text-right tabular-nums text-muted">{s.ids.length}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Checked of={data.reviewed} className="px-1.5 mt-2" />
          </section>
        </WithPanel>
      )}
    </>
  );
}
