import { ChangeEvent, FormEvent, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { tr } from '../lang';
import { go } from '../route';
import { Dialog, ErrorNote, Tabs, useAction } from '../ui';

const SOURCES = { pdf: 'PDF', bibtex: 'BibTeX', openalex: 'OpenAlex' };

/** Asks for the text of a work without its citations, wherever works are brought. Unchecked to begin with. */
export const ReadingOnly = (input: { name?: string; checked?: boolean; onChange?: (e: ChangeEvent<HTMLInputElement>) => void }) => (
  <label className="flex items-center gap-1.5 text-xs text-muted" title={tr`Para textos de disciplina e avulsos: dá para ler, destacar, codificar e levar ao tablet, e eles não entram nos mapas de citações. As citações podem ser lidas depois, na Biblioteca ou no Leitor.`}>
    <input type="checkbox" value="true" {...input} />{tr`Só leitura (não extrair citações)`}
  </label>
);

export function ImportDialog({ onClose }: { onClose: () => void }) {
  const { refresh, focus, watchReading, watchReview } = useShared();
  const [source, setSource] = useState<keyof typeof SOURCES>('pdf');
  const [done, setDone] = useState('');
  const { busy, error, run } = useAction();

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setDone('');
    run(async () => {
      if (source === 'pdf') {
        if (!form.get('year')) form.delete('year');
        const r = await api.importPdf(form);
        watchReading();
        watchReview();
        await refresh();
        onClose();
        go('biblioteca', r.work_id);
      } else if (source === 'bibtex') {
        const file = form.get('file') as File;
        const r = await api.importBibtex(file.size ? await file.text() : String(form.get('bibtex')));
        setDone(r.imported_count ? tr`${r.imported_count} referências novas no acervo.` : tr`Nenhuma referência nova: já estavam no acervo ou o texto não é BibTeX.`);
        await refresh();
      } else {
        const r = await api.importOpenAlex({
          query: String(form.get('query')),
          entity_type: String(form.get('entity_type')),
          max_works: 20,
          harvest_citations: form.has('citing'),
        });
        setDone(tr`${r.thinker_name}: ${r.works_added} obras novas e ${r.citing_edges_added} ligações de citação.`);
        await refresh();
      }
    });
  };

  return (
    <Dialog title={tr`Importar`} onClose={onClose}>
      <Tabs value={source} options={SOURCES} onChange={(s) => { setSource(s); setDone(''); }} />
      <form key={source} onSubmit={submit} className="space-y-3 mt-4">
        {source === 'pdf' && (
          <>
            <input className="field" type="file" name="file" accept="application/pdf,.pdf" required aria-label={tr`Arquivo PDF`} />
            <label className="block"><span className="label">{tr`Título`}</span><input className="field" name="title" placeholder={tr`Em branco, uso a primeira linha do PDF`} /></label>
            <label className="block"><span className="label">{tr`Autores, separados por ponto e vírgula`}</span><input className="field" name="authors" /></label>
            <div className="grid grid-cols-3 gap-3">
              <label><span className="label">{tr`Ano`}</span><input className="field" name="year" type="number" min="1000" max="2100" /></label>
              <label className="col-span-2"><span className="label">{tr`Editora ou revista`}</span><input className="field" name="venue" /></label>
            </div>
            <ReadingOnly name="reading_only" />
            {focus && <p className="text-muted text-xs">{tr`O foco do acervo está em ${focus.name}. Um PDF importado por aqui não é de nenhuma coleção do Zotero, e só aparece na lista com Todo o acervo.`}</p>}
          </>
        )}
        {source === 'bibtex' && (
          <>
            <input className="field" type="file" name="file" accept=".bib,.txt" aria-label={tr`Arquivo BibTeX`} />
            <label className="block"><span className="label">{tr`ou cole aqui`}</span><textarea className="field font-mono" name="bibtex" rows={8} /></label>
          </>
        )}
        {source === 'openalex' && (
          <>
            <p className="text-muted text-xs">{tr`Busca um catálogo público na internet. Sai do computador só o que você escrever abaixo. Vêm as referências, não os textos.`}</p>
            <select className="field" name="entity_type" aria-label={tr`Buscar por`}>
              <option value="author">{tr`Obras de um autor`}</option>
              <option value="topic">{tr`Obras sobre um assunto`}</option>
            </select>
            <input className="field" name="query" required minLength={2} placeholder={tr`Nome do autor ou assunto`} aria-label={tr`Nome do autor ou assunto`} />
            <label className="flex gap-2 text-xs"><input type="checkbox" name="citing" />{tr`Trazer também quem cita as três obras mais citadas do autor`}</label>
          </>
        )}
        <ErrorNote>{error}</ErrorNote>
        {done && <p role="status">{done}</p>}
        <button className="btn btn-primary" disabled={busy}>
          {busy ? (source === 'pdf' ? tr`Lendo o PDF…` : tr`Importando…`) : tr`Importar`}
        </button>
      </form>
    </Dialog>
  );
}
