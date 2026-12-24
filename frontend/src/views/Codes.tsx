import { FormEvent, ReactNode, useEffect, useRef, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { AimBanner, useAim } from '../codes/Aim';
import { CodedItem, EditCodes } from '../codes/CodedItem';
import { CodePicker } from '../codes/CodePicker';
import { openCodesWindow } from '../codes/popout';
import { Query, add, combine, isCrossed, toggle, wantedIn } from '../codes/query';
import { Chip, CodeColors, Combine, Path, above, find, isUnder, listOf, nameOf } from '../codes/shared';
import { Tree } from '../codes/Tree';
import { HighlightsButton } from '../components/Evidence';
import { tr } from '../lang';
import { Filters, OutsideOption, codeParams, scopeKey, times, useMap, useScope } from '../maps/shared';
import { href } from '../route';
import { announce } from '../sync';
import { Code, CodedPassages, CodeTree, HighlightChange, yearLabel } from '../types';
import { Dialog, Empty, ErrorNote, Loading, fileName, saveFile, useAction, useData } from '../ui';

const UNDO: Record<NonNullable<CodeTree['undoable']>['action'], string> = { create: tr`a criação de`, describe: tr`a mudança em`, rename: tr`o novo nome de`, join: tr`a junção de`, delete: tr`a exclusão de` };
// The groups of codes of the search, in the address, a code in each line.
const GROUPS: Record<keyof Query, string> = { e: tr`com todos`, ou: tr`com algum`, nao: tr`sem` };
const NAMES = Object.keys(GROUPS) as (keyof Query)[];
const NOTHING: Query = { e: [], ou: [], nao: [] };

type Act = (work: () => Promise<CodeTree>, then?: (t: CodeTree) => void) => Promise<void>;

/**
 * The tree of codes, what can be done to each, and the passages that have them. In a window of its own (`windowed`) it also puts codes on
 * what is selected in the Reader; when that window is narrow, the tree and the passages take turns (`ver`, in the address).
 */
export function Codes({ windowed = false }: { windowed?: boolean }) {
  const { codes: tree, watchCodes, watchOutbox, focus } = useShared();
  const { params, change } = useMap();
  const { busy, error, run } = useAction();
  const [creating, setCreating] = useState<string | null>(null);
  const aim = useAim();
  useEffect(() => watchCodes(), [watchCodes]);
  /** Makes a change; the code it was about, with the name it has now, stays chosen. */
  const act: Act = (work, then) => run(async () => {
    const t = await work();
    setDid(null);
    watchCodes(t);
    watchOutbox();
    announce({ what: 'marks' });
    aim.forget();
    then?.(t);
  });
  // The codes dragged from the tree, those whose name is taken where they would go, and what came of it.
  const [heldKeys, setHeld] = useState<string[]>([]);
  const [clash, setClash] = useState<{ codes: Code[]; to: Code | null; same: Code[] } | null>(null);
  const [did, setDid] = useState<Did | null>(null);
  const drop = useDialogAction(act);
  const asked = useRef(NOTHING);
  if (!tree) return <Loading />;
  // A code that was renamed or deleted is not asked for any more.
  const query = Object.fromEntries(NAMES.map((g) => [g, listOf(params.get(g)).filter((k) => find(tree, k))])) as Query;
  const seeing = !!params.get('ver');
  const see = (on: boolean) => change({ ver: on ? 1 : null }, true);
  const ask = (q: Query, step = false, more = {}) => change({ ...Object.fromEntries(NAMES.map((g) => [g, q[g].join('\n') || null])), ...more }, step);
  const chosen = wantedIn(query);
  // What can be done to a code is shown when it is the only one.
  const code = chosen.length === 1 ? find(tree, chosen[0]) : undefined;
  const choose = (key: string, step = true) => ask({ ...NOTHING, e: [key] }, step, windowed && step ? { ver: 1 } : {});
  const undo = tree.undoable;

  // ---- codes dragged from the tree, and the codes of a passage
  asked.current = query;
  /** What was asked of a code, or of one inside it, is asked by the name it has now. */
  const follow = (moves: [from: string, to: string][]) => {
    const now = asked.current;
    const renamed = (keys: string[]) => [...new Set(keys.map((k) => { const m = moves.find(([from]) => isUnder(k, from)); return m ? m[1] + k.slice(m[0].length) : k; }))];
    const next = { e: renamed(now.e), ou: renamed(now.ou), nao: renamed(now.nao) };
    if (JSON.stringify(next) !== JSON.stringify(now)) ask(next);
  };
  const newPath = (c: Code, to: Code | null) => (to ? `${to.path}/${nameOf(c.path)}` : nameOf(c.path));
  const place = (codes: Code[], to: Code | null, join: boolean) => {
    setDid(null);
    const moves = codes.map((c): [string, string] => [c.key, (join ? to!.path : newPath(c, to)).toLowerCase()]);
    drop.inDialog(() => api.moveCodes(codes.map((c) => c.key), to?.path ?? '', join), (t) => {
      setClash(null);
      follow(moves);
      const [one] = codes;
      const many = codes.length > 1;
      const where = to?.path.split('/').join(' › ');
      const memos = join && !!to!.memo && codes.some((c) => c.memo && c.memo !== to!.memo);
      const said = join ? (many ? tr`${codes.length} códigos foram juntados a “${nameOf(to!.path)}”.${memos && tr` Os memos de todos ficaram.`}` : tr`“${nameOf(one.path)}” foi juntado a “${nameOf(to!.path)}”.${memos && tr` Os dois memos ficaram.`}`)
        : where ? (many ? tr`${codes.length} códigos estão agora em ${where}.` : tr`“${nameOf(one.path)}” está agora em ${where}.`)
          : many ? tr`${codes.length} códigos estão agora no primeiro nível.` : tr`“${nameOf(one.path)}” está agora no primeiro nível.`;
      setDid({ said, undo: () => { setDid(null); drop.inDialog(() => api.undoCode(t.undoable!.id), () => { if (!join) follow(moves.map(([from, now]) => [now, from])); }); } });
    });
  };
  const onDrop = (dragged: Code[], to: Code | null, join: boolean) => {
    setHeld([]);
    // Those already there stay as they are, and so does the one the others join.
    const codes = dragged.filter((c) => (join ? c.key !== to!.key : newPath(c, to).toLowerCase() !== c.key));
    // Moving is not joining: when two would have the same name in the new place, the user decides.
    const paths = codes.map((c) => newPath(c, to).toLowerCase());
    const same = join ? [] : codes.filter((_, n) => find(tree, paths[n]) || paths.indexOf(paths[n]) !== n);
    if (same.length) setClash({ codes, to, same });
    else place(codes, to, join);
  };
  const changeMark = (work: number, change: () => Promise<HighlightChange>, said = '') => {
    setDid(null);
    drop.run(async () => {
      const { undoable } = await change();
      watchCodes();
      watchOutbox();
      announce({ what: 'marks', work });
      if (said) setDid({ said, undo: () => changeMark(work, () => api.undoHighlight(undoable!.id)) });
    });
  };
  const held = tree.codes.filter((c) => heldKeys.includes(c.key));
  const edit: EditCodes = {
    dragged: held,
    onAdd: (item, codes) => {
      setHeld([]);
      changeMark(item.work_id, () => api.codeHighlights([Number(item.id.slice(1))], { add: codes.map((c) => c.path) }),
        codes.length > 1 ? tr`${codes.length} códigos foram aplicados ao destaque.` : tr`“${nameOf(codes[0].path)}” foi aplicado ao destaque.`);
    },
    onRemove: (item, path) => changeMark(item.work_id, () => api.codeHighlights([Number(item.id.slice(1))], { remove: [path.toLowerCase()] }), tr`“${nameOf(path)}” foi tirado do destaque.`),
  };
  const dragging = { codes: held, disabled: busy || drop.busy, onStart: (codes: Code[]) => setHeld(codes.map((c) => c.key)), onEnd: () => setHeld([]), onDrop };
  return (
    <div className={`h-full grid grid-cols-[minmax(0,1fr)] md:grid-cols-[20rem_minmax(0,1fr)] ${windowed ? 'grid-rows-[minmax(0,1fr)] lg:grid-cols-[24rem_minmax(0,1fr)]' : ''}`}>
      <div className={`border-r border-line p-3 flex flex-col min-h-0 ${!windowed ? 'max-md:max-h-96' : seeing ? 'max-md:hidden' : ''}`}>
        {windowed && <AimBanner {...aim} />}
        <div className="flex gap-1.5 mb-2">
          <button className="btn btn-primary" onClick={() => setCreating('')}>{tr`Novo código`}</button>
          <button className="btn min-w-0 truncate" disabled={!undo || busy} title={undo ? tr`Desfazer ${UNDO[undo.action]} “${undo.label}”` : tr`Nada para desfazer`} onClick={() => act(() => api.undoCode(undo!.id))}>{windowed ? tr`Desfazer nos códigos` : tr`Desfazer`}</button>
          {!windowed && <button className="btn ml-auto" onClick={() => openCodesWindow(Object.fromEntries(params))} title={tr`Os códigos em uma janela ao lado do Leitor, para codificar sem cobrir a página`}>{tr`Janela separada`}</button>}
        </div>
        {tree.codes.length ? <Tree chosen={chosen} excluded={query.nao} onChoose={choose} onToggle={(key) => ask(toggle(query, key))} aim={windowed ? { codes: aim.aim && !aim.aim.locked ? aim.aim.codes : null, onApply: aim.apply } : undefined} dragging={dragging} /> : <p className="text-muted text-xs">{tree.synced ? tr`Nenhum código ainda.` : tr`Sincronize com o Zotero para trazer os códigos que você já tem.`}</p>}
        {focus && tree.codes.length > 0 && <p className="text-xs text-muted mt-2">{tr`A árvore e os números dela são de todo o acervo. Os trechos seguem o foco, ${focus.name}.`}</p>}
        {windowed && chosen.length > 0 && <button className="btn btn-primary mt-2 md:hidden truncate" onClick={() => see(true)}>{code ? tr`Ver ${nameOf(code.path)}` : tr`Ver os trechos dos ${chosen.length} códigos`}</button>}
      </div>
      <div className={`overflow-y-auto min-h-0 p-4 ${windowed && !seeing ? 'max-md:hidden' : ''}`}>
        <div className="max-w-4xl mx-auto">
          {windowed && <button className="btn mb-3 md:hidden" onClick={() => see(false)}>{tr`← Todos os códigos`}</button>}
          <ErrorNote>{error}</ErrorNote>
          {code && <Details key={code.key} code={code} tree={tree} busy={busy} act={act} onRenamed={(t) => choose(t.key, false)} onDeleted={() => ask(NOTHING)} onCreateIn={() => setCreating(`${code.path}/`)} />}
          {tree.codes.length ? <Found tree={tree} query={query} onQuery={ask} busy={busy} act={act} edit={edit} /> : (
            <Empty title={tr`Nenhum código ainda`}>{tr`Crie um aqui, ou selecione um trecho no Leitor e aperte E. Os códigos são etiquetas do Zotero, as mesmas do plugin QDA Codes.`}</Empty>
          )}
        </div>
      </div>
      {clash ? (
        <Dialog title={clash.codes.length > 1 ? tr`Há códigos com o mesmo nome` : tr`Juntar dois códigos`} onClose={() => setClash(null)}>
          {clash.codes.length > 1 ? (
            <>
              <p>{clash.to ? tr`Em ${clash.to.path.split('/').join(' › ')} já há, ou haveria, outro código com o nome destes. Cada um se junta ao outro, e os dois memos ficam.` : tr`No primeiro nível já há, ou haveria, outro código com o nome destes. Cada um se junta ao outro, e os dois memos ficam.`}</p>
              <ul className="mt-3 max-h-64 overflow-y-auto space-y-1">{clash.same.map((c) => <li key={c.key}><Path path={c.path} /></li>)}</ul>
            </>
          ) : <Joined code={clash.codes[0]} other={find(tree, newPath(clash.codes[0], clash.to).toLowerCase())!} />}
          <ErrorNote>{drop.error}</ErrorNote>
          <button className="btn btn-primary mt-4" disabled={drop.busy} onClick={() => place(clash.codes, clash.to, false)}>{drop.busy ? tr`Aguarde…` : clash.codes.length > 1 ? tr`Mover e juntar` : tr`Juntar`}</button>
        </Dialog>
      ) : <Dropped busy={drop.busy} error={drop.error} did={did} onClose={() => { drop.clear(); setDid(null); }} />}
      {creating != null && (
        <Dialog title={tr`Novo código`} onClose={() => setCreating(null)}>
          <NameForm start={creating} button={tr`Criar`} busy={busy} error={error} onSave={(name) => act(() => api.createCode(name), (t) => { setCreating(null); choose(t.key); })}>
            <p className="text-xs text-muted">{tr`A barra separa os níveis:`} <em>{tr`tema/subtema`}</em>.</p>
          </NameForm>
        </Dialog>
      )}
    </div>
  );
}

interface Did { said: string; undo: () => void }

/** What came of codes that were dragged or taken off, over both sides of the screen, as they may have been dropped in either. */
function Dropped({ busy, error, did, onClose }: { busy: boolean; error: string; did: Did | null; onClose: () => void }) {
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    if (!did) return;
    const timer = setTimeout(() => close.current(), 12000);
    return () => clearTimeout(timer);
  }, [did]);
  const shown = busy || error || did;
  return (
    <div role="status" className={shown ? 'fixed bottom-6 left-1/2 -translate-x-1/2 z-20 card shadow-lg px-4 py-2 flex items-center gap-3 w-max max-w-[calc(100vw-2rem)]' : 'sr-only'}>
      {busy ? tr`Aguarde…` : error ? <span className="text-[#ffb4b4]">{error}</span> : did && <><span>{did.said}</span><button className="link" onClick={did.undo}>{tr`Desfazer`}</button></>}
      {!busy && shown && <button className="text-muted hover:text-white" aria-label={tr`Fechar`} onClick={onClose}>×</button>}
    </div>
  );
}

const Joined = ({ code, other }: { code: Code; other: Code }) => <p>{tr`Já existe`} <strong>{other.path}</strong>{tr`. Os destaques de`} <strong>{code.path}</strong> {tr`passam para ele, e os dois memos ficam.`}</p>;

function NameForm({ start, button, busy, error, onSave, onChange, children }: { start: string; button: string; busy: boolean; error: string; onSave: (name: string) => void; onChange?: (name: string) => void; children: ReactNode }) {
  const [name, setName] = useState(start);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current!.setSelectionRange(start.length, start.length), []);
  const submit = (e: FormEvent) => { e.preventDefault(); onSave(name); };
  return (
    <form onSubmit={submit} className="space-y-3">
      <input ref={input} data-first className="field" aria-label={tr`Nome do código`} maxLength={250} required value={name} onChange={(e) => { setName(e.target.value); onChange?.(e.target.value); }} />
      {children}
      <ErrorNote>{error}</ErrorNote>
      <button className="btn btn-primary" disabled={busy || !name.trim()}>{busy ? tr`Aguarde…` : button}</button>
    </form>
  );
}

const tidy = (name: string) => name.replace(/^\s*cod:/i, '').split('/').map((p) => p.trim().replace(/\s+/g, ' ')).filter(Boolean).join('/');

function Details({ code, tree, busy, act, onRenamed, onDeleted, onCreateIn }: {
  code: Code; tree: CodeTree; busy: boolean; act: Act;
  onRenamed: (t: CodeTree) => void; onDeleted: () => void; onCreateIn: () => void;
}) {
  const [memo, setMemo] = useState(code.memo);
  useEffect(() => setMemo(code.memo), [code.memo]);
  const save = useRef(() => {});
  save.current = () => { if (memo.trim() !== code.memo) act(() => api.describeCode(code.key, { memo })); };
  useEffect(() => () => save.current(), []);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [picking, setPicking] = useState<'move' | 'join' | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [to, setTo] = useState('');
  const { inDialog, ...action } = useDialogAction(act);
  const under = tree.codes.filter((c) => c.key !== code.key && isUnder(c.key, code.key));
  const inside = under.length;
  const alike = under.every((c) => c.color === code.color);
  const pinned = tree.pinned.includes(code.key);
  const wanted = tidy(to);
  const other = wanted.toLowerCase() !== code.key ? find(tree, wanted.toLowerCase()) : undefined;
  const open = (name: string) => { setTo(name); setRenaming(name); };
  return (
    <section className="card p-4 mb-5 space-y-3">
      <div>
        {above(code.path).length > 0 && <p className="text-xs text-muted">{above(code.path).pop()!.split('/').join(' › ')} ›</p>}
        <h1 className="title">{nameOf(code.path)}</h1>
        <p className="text-xs text-muted mt-1">
          {tr`${times(code.own, tr`destaque`, tr`destaques`)} com este código${code.total > code.own && tr` · ${code.total} contando os códigos dentro dele`}${code.elsewhere > 0 && tr` · mais ${code.elsewhere} em obras que não estão no Cotejo`}`}
          {code.total > 0 && <> · <a className="link" href={href('mapas', 'temas', { codigo: code.key })}>{tr`Quem é citado nestes trechos`}</a></>}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <CodeColors value={code.color} disabled={busy} onPick={(color) => color !== code.color && act(() => api.describeCode(code.key, { color }))} />
        {inside > 0 && (
          <button className="btn" disabled={busy || alike} onClick={() => act(() => api.describeCode(code.key, { color: code.color, children: true }))}
            title={alike ? tr`A cor já é a mesma em todos` : code.color ? tr`Dá esta cor a todos os códigos dentro deste` : tr`Tira a cor de todos os códigos dentro deste`}>{inside === 1 ? tr`Aplicar ao subcódigo` : tr`Aplicar aos ${inside} subcódigos`}</button>
        )}
      </div>
      <div>
        <label className="label" htmlFor="memo">Memo</label>
        <textarea id="memo" className="field" rows={Math.min(14, Math.max(3, memo.split('\n').length + 1))} value={memo} onChange={(e) => setMemo(e.target.value)} onBlur={() => save.current()} placeholder={tr`O que este código quer dizer, quando usar e quando não usar`} />
        {memo.trim() !== code.memo && <p className="text-xs text-muted mt-1">{tr`Salvo ao sair do campo.`}</p>}
      </div>
      <div className="flex flex-wrap gap-1.5">
        <button className="btn" disabled={busy} onClick={() => open(code.path)}>{tr`Mudar o nome…`}</button>
        <button className="btn" disabled={busy} onClick={() => setPicking('move')}>{tr`Mover para dentro de…`}</button>
        <button className="btn" disabled={busy} onClick={() => setPicking('join')}>{tr`Juntar a outro…`}</button>
        <button className="btn" disabled={busy} onClick={onCreateIn}>{tr`Novo código dentro`}</button>
        <button className="btn" disabled={busy} onClick={() => act(() => api.describeCode(code.key, { pinned: !pinned }))} title={tr`Os fixados vêm primeiro na lista, e Ctrl+Shift+1 a 9 os aplicam no Leitor`}>{pinned ? tr`Soltar` : tr`Fixar`}</button>
        <button className="btn btn-danger" disabled={busy} onClick={() => setDeleting(true)}>{tr`Excluir…`}</button>
      </div>

      {picking && (
        <CodePicker title={picking === 'move' ? tr`Mover para dentro de qual código?` : tr`Juntar a qual código?`} create={picking === 'move'} without={(c) => (picking === 'move' ? isUnder(c.key, code.key) : c.key === code.key || isUnder(c.key, code.key))}
          onClose={() => setPicking(null)} onPick={(path) => { const name = picking === 'move' ? `${path}/${nameOf(code.path)}` : path; setPicking(null); open(name); }} />
      )}
      {renaming != null && (
        <Dialog title={other ? tr`Juntar dois códigos` : tr`Mudar o nome ou o lugar`} onClose={() => setRenaming(null)}>
          <NameForm start={renaming} button={other ? tr`Juntar` : tr`Mudar`} busy={action.busy} error={action.error} onChange={setTo}
            onSave={(name) => (tidy(name) === code.path ? setRenaming(null) : inDialog(() => api.renameCode(code.key, name), (t) => { setRenaming(null); onRenamed(t); }))}>
            {other ? <Joined code={code} other={other} /> : <p className="text-xs text-muted">{tr`A barra separa os níveis. Sem ela, o código fica no primeiro.`}</p>}
            {inside > 0 && <p className="text-xs text-muted">{inside === 1 ? tr`O código que está dentro dele vai junto.` : tr`Os ${inside} códigos que estão dentro dele vão junto.`}</p>}
            <p className="text-xs text-muted">{tr`Muda em todos os destaques do seu Zotero. Se você codificou no tablet, sincronize-o antes.`}</p>
          </NameForm>
        </Dialog>
      )}
      {deleting && <Deleting tree={tree} keys={[code.key]} act={act} onClose={() => setDeleting(false)} onDeleted={onDeleted} />}
    </section>
  );
}

/** The dialogs show their own errors, as they cover the page. */
function useDialogAction(act: Act) {
  const { busy, error, run, clear } = useAction();
  return { busy, error, run, clear, inDialog: (work: () => Promise<CodeTree>, then: (t: CodeTree) => void) => run(async () => { const t = await work(); await act(() => Promise.resolve(t), then); }) };
}

/** Asks before deleting codes, and says what goes with each: those inside it go too, also when they were not chosen. */
function Deleting({ tree, keys, act, onClose, onDeleted }: { tree: CodeTree; keys: string[]; act: Act; onClose: () => void; onDeleted: () => void }) {
  const { busy, error, inDialog } = useDialogAction(act);
  const tops = tree.codes.filter((c) => keys.includes(c.key) && !above(c.key).some((k) => keys.includes(k)));
  const all = tree.codes.filter((c) => tops.some((t) => isUnder(c.key, t.key))).length;
  const reach = (c: Code) => times(c.total + c.elsewhere, tr`destaque`, tr`destaques`);
  const within = (c: Code) => {
    const inside = tree.codes.filter((o) => o.key !== c.key && isUnder(o.key, c.key)).length;
    return inside > 0 && tr`, com ${inside === 1 ? tr`o que está` : tr`os ${inside} que estão`} dentro dele`;
  };
  return (
    <Dialog title={tops.length === 1 ? tr`Excluir “${nameOf(tops[0].path)}”?` : tr`Excluir ${all} códigos?`} onClose={onClose}>
      {tops.length === 1 ? <p>{tr`O código sai de ${reach(tops[0])} do seu Zotero${within(tops[0])}. Os destaques ficam.`}</p> : (
        <>
          <p>{tr`Eles saem de todos os destaques do seu Zotero. Os destaques ficam, e a exclusão se desfaz de uma vez.`}</p>
          <ul className="mt-3 max-h-64 overflow-y-auto space-y-1">
            {tops.map((c) => <li key={c.key}><Path path={c.path} /> <span className="text-xs text-muted">{reach(c)}{within(c)}</span></li>)}
          </ul>
        </>
      )}
      <ErrorNote>{error}</ErrorNote>
      <button className="btn btn-danger mt-4" disabled={busy} onClick={() => inDialog(() => api.deleteCodes(tops.map((c) => c.key)), () => { onClose(); onDeleted(); })}>{busy ? tr`Aguarde…` : tr`Excluir`}</button>
    </Dialog>
  );
}

// --------------------------------------------------------------------------- the passages

function Found({ tree, query, onQuery, busy, act, edit }: { tree: CodeTree; query: Query; onQuery: (q: Query) => void; busy: boolean; act: Act; edit: EditCodes }) {
  const { params, change } = useMap();
  const scope = useScope();
  const [adding, setAdding] = useState<keyof Query | null>(null);
  const [deleting, setDeleting] = useState(false);
  const chosen = wantedIn(query);
  const crossed = isCrossed(query);
  const branch = params.get('dentro') !== 'nao';
  const work = Number(params.get('obra'));
  const any = chosen.length + query.nao.length > 0;
  const works = useData(() => api.works({ sort: 'title', held: true, collection: scope.collection ?? '' }), [scope.collection]);
  const { data, error } = useData(
    () => (any ? api.codedPassages({ every: query.e, some: query.ou, none: query.nao, branch, work_id: work || undefined, ...scope }) : Promise.resolve(null)),
    [JSON.stringify(query), branch, work, scopeKey(scope), tree],
  );
  if (!any) return <Empty title={tr`Escolha um código`}>{tr`À esquerda está a árvore. Clique em um código para ver os trechos que o têm, ou marque vários para somar, cruzar ou excluir.`}</Empty>;
  const name = [query.e.join(tr` e `), query.ou.join(tr` ou `), query.nao.length ? tr`sem ${query.nao.join(', ')}` : ''].filter(Boolean).join(' · ');
  const tally = data && data.total > 0 && <Tally data={data} name={name} />;
  const wanted = (
    <div className="flex flex-wrap items-center gap-2">
      {chosen.length < 2 && <h2 className="font-semibold">{tr`Trechos`}</h2>}
      {NAMES.map((g) => query[g].length > 0 && (
        <span key={g} className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs text-muted">{query[g].length === 1 && g !== 'nao' ? tr`com` : GROUPS[g]}</span>
          {query[g].map((k) => <Chip key={k} path={k} code={find(tree, k)} onRemove={() => onQuery({ ...query, [g]: query[g].filter((x) => x !== k) })} />)}
        </span>
      ))}
      <button className="btn" onClick={() => setAdding('e')} title={tr`Trechos que têm também este código`}>{tr`+ e`}</button>
      <button className="btn" disabled={!!crossed} onClick={() => setAdding('ou')} title={crossed ? tr`Estes códigos estão cruzados. Para que um ou outro baste, use Somar` : tr`Trechos que têm um ou outro`}>{tr`+ ou`}</button>
      <button className="btn" onClick={() => setAdding('nao')} title={tr`Trechos que não têm este código`}>{tr`+ sem`}</button>
    </div>
  );
  return (
    <>
      {chosen.length > 1 ? (
        <section className="card p-4 mb-4 space-y-3" aria-label={tr`Códigos escolhidos`}>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="title flex-1">{tr`${chosen.length} códigos ${crossed ? tr`cruzados` : crossed === null ? tr`combinados` : tr`somados`}`}</h1>
            <Combine every={crossed} onChange={(every) => onQuery(combine(query, every))} />
            <button className="btn" onClick={() => onQuery(NOTHING)}>{tr`Limpar seleção`}</button>
            <button className="btn btn-danger" disabled={busy} onClick={() => setDeleting(true)}>{tr`Excluir os ${chosen.length}…`}</button>
          </div>
          {wanted}
          {tally}
          {tally && crossed !== null && !query.nao.length && <p className="text-xs"><a className="link" href={href('mapas', 'temas', codeParams({ code: chosen, match: crossed ? 'and' : undefined }))}>{tr`Quem é citado nestes trechos`}</a></p>}
        </section>
      ) : wanted}
      <div className={`flex flex-wrap items-center gap-2 mb-4 ${chosen.length > 1 ? '' : 'mt-2'}`}>
        <select className="input max-w-64" aria-label={tr`Obra`} value={work || ''} onChange={(e) => change({ obra: e.target.value })}>
          <option value="">{tr`Todas as obras`}</option>
          <OutsideOption works={works.data?.items} value={work} />
          {works.data?.items.map((w) => <option key={w.id} value={w.id}>{w.title} ({yearLabel(w.year)})</option>)}
        </select>
        <Filters citations={false} />
        <label className="flex gap-1.5 text-xs"><input type="checkbox" checked={branch} onChange={(e) => change({ dentro: e.target.checked ? null : 'nao' })} />{tr`Contar os códigos dentro deles`}</label>
      </div>
      {!data ? <Loading error={error} /> : !data.total ? <p className="text-muted">{tr`Nenhum trecho com essa combinação${scope.collection && tr`, nas obras da coleção escolhida acima`}.`}</p> : (
        <div key={name}>
          {chosen.length < 2 && <div className="mb-3">{tally}</div>}
          {data.groups.map((g) => <Group key={g.work.id} group={g} tree={tree} edit={edit} />)}
        </div>
      )}
      {deleting && <Deleting tree={tree} keys={chosen} act={act} onClose={() => setDeleting(false)} onDeleted={() => onQuery(NOTHING)} />}
      {adding && <CodePicker title={adding === 'e' ? tr`Que têm também…` : adding === 'ou' ? tr`Ou têm…` : tr`E não têm…`} create={false} without={(c) => chosen.includes(c.key) || query.nao.includes(c.key)} onClose={() => setAdding(null)} onPick={(path) => { setAdding(null); onQuery(add(query, adding, path.toLowerCase())); }} />}
    </>
  );
}

/** How many passages there are, and what to do with them all. */
function Tally({ data, name }: { data: CodedPassages; name: string }) {
  const { busy, error, run } = useAction();
  const ids = data.groups.flatMap((g) => g.items).filter((i) => i.text || i.comment).map((i) => i.id);
  return (
    <>
      <div className="flex items-center gap-3">
        <p className="text-xs text-muted flex-1">{tr`${times(data.total, tr`trecho`, tr`trechos`)} em ${times(data.groups.length, tr`obra`, tr`obras`)}${ids.length < data.total && tr`; aparecem ${ids.length}`}`}</p>
        <HighlightsButton ids={ids.map((i) => Number(i.slice(1)))} origin={name.slice(0, 600)} />
        <button className="btn" disabled={busy || !ids.length} title={tr`Os trechos com a referência ABNT, a página, seu comentário e o que cada um cita, num documento do Word`} onClick={() => run(async () => saveFile(`${fileName(name)}.docx`, await api.exportExcerpts(name.slice(0, 300), ids, true)))}>{busy ? tr`Montando…` : tr`Baixar .docx`}</button>
      </div>
      <ErrorNote>{error}</ErrorNote>
    </>
  );
}

function Group({ group: { work, total, items }, tree, edit }: { group: CodedPassages['groups'][number]; tree: CodeTree; edit: EditCodes }) {
  const [shown, setShown] = useState(20);
  return (
    <section className="card p-4 mb-3">
      <h3 className="title">{work.title} <span className="text-muted font-normal text-xs">{work.author} · {yearLabel(work.year)} · {times(total, tr`trecho`, tr`trechos`)}</span></h3>
      {items.slice(0, shown).map((i) => <CodedItem key={i.id} item={i} tree={tree} edit={edit} />)}
      {items.length > shown && <button className="btn w-full mt-2" onClick={() => setShown(shown + 100)}>{tr`Mostrar mais (${items.length - shown})`}</button>}
    </section>
  );
}
