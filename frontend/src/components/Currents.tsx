import { FormEvent, useEffect, useState } from 'react';
import { api } from '../api';
import { tr } from '../lang';
import { times } from '../maps/shared';
import { go, href, useRoute } from '../route';
import { CitedPerson, CurrentDetail, CurrentNode, yearLabel } from '../types';
import { ErrorNote, Loading, useAction, useData } from '../ui';

/** Historiographical currents: a tree of groups of authors, and which works draw on each. */
export function Currents() {
  const { params } = useRoute();
  const selected = Number(params.get('corrente')) || null;
  const { data, error, reload } = useData(api.currents, []);
  const action = useAction();
  if (!data) return <Loading error={error} />;

  const create = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    action.run(async () => {
      const c = await api.createCurrent({ name: String(f.get('name')), parent_id: Number(f.get('parent')) || null });
      form.reset();
      await reload();
      go('mapas', 'correntes', { corrente: c.id });
    });
  };
  const flat = (nodes: CurrentNode[], level = 0): { node: CurrentNode; level: number }[] => nodes.flatMap((node) => [{ node, level }, ...flat(node.children, level + 1)]);
  const all = flat(data);

  return (
    <div className="grid lg:grid-cols-[300px_1fr] gap-4 items-start">
      <section className="card p-4">
        <h2 className="font-semibold mb-2">{tr`Correntes historiográficas`}</h2>
        {!all.length && <p className="text-muted mb-3">{tr`Agrupe autores por corrente, como “Nova história militar”, e veja que obras do acervo se apoiam em cada uma. Com duas, dá para ver quem lê as duas.`}</p>}
        {all.map(({ node, level }) => (
          <a key={node.id} href={href('mapas', 'correntes', { corrente: node.id })} style={{ paddingLeft: 8 + level * 16 }}
            className={`row flex items-center gap-2 pr-2 py-1 ${node.id === selected ? 'bg-raised' : ''}`}>
            <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: node.color }} />
            <span className="flex-1 truncate">{node.name}</span><span className="text-muted text-xs">{node.authors}</span>
          </a>
        ))}
        <form onSubmit={create} className="mt-4 space-y-2">
          <input className="field" name="name" required placeholder={tr`Nova corrente`} aria-label={tr`Nome da nova corrente`} />
          {all.length > 0 && (
            <select className="field" name="parent" aria-label={tr`Dentro de`}>
              <option value="">{tr`No nível principal`}</option>
              {all.map(({ node }) => <option key={node.id} value={node.id}>{tr`Dentro de ${node.name}`}</option>)}
            </select>
          )}
          <button className="btn btn-primary" disabled={action.busy}>{tr`Criar`}</button>
          <ErrorNote>{action.error}</ErrorNote>
        </form>
        {all.length > 1 && <p className="mt-4 pt-3 border-t border-line"><a className="link" href={href('mapas', 'cruzar', { ca: selected })}>{tr`Cruzar duas correntes`}</a></p>}
      </section>
      {selected && <Detail key={selected} id={selected} onChange={reload} />}
    </div>
  );
}

function Detail({ id, onChange }: { id: number; onChange: () => Promise<void> }) {
  const { data: c, error: loadError, set } = useData(() => api.current(id), [id]);
  const { error, run } = useAction();
  if (!c) return <Loading error={loadError} />;
  const apply = (work: Promise<CurrentDetail>) => run(async () => { set(await work); await onChange(); });
  const max = Math.max(1, ...c.citing_works.map((w) => w.citations));

  return (
    <section className="card p-5 space-y-5">
      <div className="flex gap-3 items-center">
        <input type="color" aria-label={tr`Cor`} className="w-8 h-8 bg-transparent" defaultValue={c.color} onBlur={(e) => e.target.value !== c.color && apply(api.updateCurrent(id, { color: e.target.value }))} />
        <input className="field title" aria-label={tr`Nome`} defaultValue={c.name} onBlur={(e) => e.target.value.trim() && e.target.value !== c.name && apply(api.updateCurrent(id, { name: e.target.value }))} />
        <button className="btn btn-danger" onClick={() => confirm(tr`Apagar a corrente “${c.name}”? Os autores continuam no acervo.`) && run(async () => { await api.deleteCurrent(id); go('mapas', 'correntes'); await onChange(); })}>{tr`Apagar`}</button>
      </div>
      <ErrorNote>{error}</ErrorNote>
      <textarea className="field" rows={2} aria-label={tr`Descrição`} placeholder={tr`Descrição`} defaultValue={c.description} onBlur={(e) => e.target.value !== c.description && apply(api.updateCurrent(id, { description: e.target.value }))} />
      <div>
        <h3 className="font-semibold mb-2">{tr`Autores`}</h3>
        <div className="flex flex-wrap gap-2 mb-2">
          {c.members.map((m) => (
            <span key={`${m.school_id}-${m.name}`} className="btn flex gap-2" title={m.works ? tr`${times(m.citations)} em ${times(m.works, tr`obra`, tr`obras`)} de outros autores` : tr`Nenhuma obra de outro autor cita`}>
              {m.id ? <a href={href('biblioteca', null, { autor: m.id })}>{m.name}{m.school_id !== id && ` (${m.school_name})`}</a> : <span>{m.name}{m.school_id !== id && ` (${m.school_name})`}</span>}
              <span className="text-muted text-xs self-center">{m.works}</span>
              {m.school_id === id && <button aria-label={tr`Tirar ${m.name}`} onClick={() => apply(api.removeFromCurrent(id, m.name))}>×</button>}
            </span>
          ))}
        </div>
        <FindPerson has={(name) => c.members.some((m) => m.name === name && m.school_id === id)} onPick={(name) => apply(api.addToCurrent(id, [name]))} />
        {c.members.length > 0 && <Suggested key={c.members.map((m) => m.name).join('|')} id={id} onPick={(name) => apply(api.addToCurrent(id, [name]))} />}
      </div>
      <div>
        <h3 className="font-semibold mb-2">{tr`Obras do acervo que citam esta corrente`}</h3>
        {!c.citing_works.length && <p className="text-muted">{tr`Nenhuma até agora.`}</p>}
        {c.citing_works.map((w) => (
          <div key={w.work_id} className="grid grid-cols-[minmax(0,1fr)_160px_40px] gap-3 items-center py-1 text-xs">
            <a className="link truncate" href={href('biblioteca', w.work_id)}>{w.title} ({yearLabel(w.year)})</a>
            <span className="h-2 rounded bg-[#338ced]" style={{ width: `${(w.citations / max) * 100}%` }} />
            <span className="text-right tabular-nums">{w.citations}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

/** Finds an author among all who are cited, whether or not a work of theirs is here. */
function FindPerson({ has, onPick }: { has: (name: string) => boolean; onPick: (name: string) => void }) {
  const [typed, setTyped] = useState('');
  const [q, setQ] = useState('');
  useEffect(() => { const wait = setTimeout(() => setQ(typed.trim()), 250); return () => clearTimeout(wait); }, [typed]);
  const { data, error } = useData(() => (q.length > 1 ? api.findPeople(q) : Promise.resolve([])), [q]);
  const pick = (p: CitedPerson) => { setTyped(''); setQ(''); onPick(p.name); };
  return (
    <div className="max-w-md">
      <input className="field" type="search" value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={tr`Adicionar autor: procure entre todos os citados`} aria-label={tr`Adicionar autor`} />
      <ErrorNote>{error}</ErrorNote>
      {q.length > 1 && typed.trim() === q && data && (
        <ul className="card mt-1 max-h-72 overflow-y-auto" aria-label={tr`Autores encontrados`}>
          {data.map((p) => (
            <li key={p.name}><button className="row w-full text-left px-2 py-1.5 flex gap-3 items-baseline" disabled={has(p.name)} onClick={() => pick(p)}>
              <span className="flex-1">{p.name}</span><span className="text-xs text-muted">{has(p.name) ? tr`já está` : p.works ? tr`citado em ${times(p.works, tr`obra`, tr`obras`)}` : tr`não é citado`}</span>
            </button></li>
          ))}
          {!data.length && <li className="text-muted p-2">{tr`Ninguém com esse nome entre os citados. Só o sobrenome já basta para procurar.`}</li>}
        </ul>
      )}
    </div>
  );
}

/** Who is cited by the works that cite this current. Whether they are of it is for the user to say. */
function Suggested({ id, onPick }: { id: number; onPick: (name: string) => void }) {
  const { data, error } = useData(() => api.suggestedPeople(id), [id]);
  if (!data) return <Loading error={error} />;
  if (!data.length) return null;
  return (
    <div className="mt-4">
      <p className="text-xs text-muted mb-2">{tr`Citados pelas mesmas obras que citam esta corrente. Isso não quer dizer que sejam dela: escolha os que forem.`}</p>
      <div className="flex flex-wrap gap-2">
        {data.map((p) => <button key={p.name} className="btn" title={tr`Citado em ${times(p.works, tr`obra`, tr`obras`)}; ${p.with_it} também ${p.with_it === 1 ? tr`cita` : tr`citam`} esta corrente`} onClick={() => onPick(p.name)}>+ {p.name} <span className="text-muted text-xs">{tr`${p.with_it} de ${p.works}`}</span></button>)}
      </div>
    </div>
  );
}
