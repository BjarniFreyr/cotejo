import { FormEvent, useState } from 'react';
import { api } from '../api';
import { useShared } from '../App';
import { Dialog, ErrorNote, Loading, useAction, useData } from '../ui';

export function SettingsDialog({ onClose }: { onClose: () => void }) {
  const { refresh, watchReview } = useShared();
  const { data, error: loadError } = useData(api.settings, []);
  const { data: models } = useData(api.aiModels, []);
  const [provider, setProvider] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const chosen = provider ?? data?.llm_provider;

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
    if (chosen === 'ollama') body.ai_review = body.ai_review ? '1' : '';
    run(async () => {
      await api.saveSettings(body);
      await refresh();
      watchReview();
      onClose();
    });
  };

  return (
    <Dialog title="Configurações" onClose={onClose}>
      {!data ? <Loading error={loadError} /> : (
        <form onSubmit={submit} className="space-y-3">
          <label className="block">
            <span className="label">Inteligência artificial</span>
            <select className="field" name="llm_provider" value={chosen} onChange={(e) => setProvider(e.target.value)}>
              <option value="none">Desligada</option>
              <option value="ollama">Ollama, neste computador</option>
            </select>
          </label>
          <p className="text-muted text-xs">
            {chosen === 'ollama'
              ? 'O modelo roda aqui e nenhum texto do acervo sai do computador. O Ollama precisa estar instalado e aberto.'
              : 'Tudo funciona sem IA: as buscas devolvem os trechos, só não vem um comentário sobre eles.'}
          </p>
          {chosen === 'ollama' && (
            <>
              <label className="block"><span className="label">Modelo</span>
                {models?.length ? (
                  <select className="field" name="llm_model" required defaultValue={data.llm_model || (models.find((m) => m.sees) ?? models[0]).name}>
                    {data.llm_model && !models.some((m) => m.name === data.llm_model) && <option value={data.llm_model}>{data.llm_model} (não instalado)</option>}
                    {models.map((m) => <option key={m.name} value={m.name}>{m.name}{m.sees ? ' (também lê imagens)' : ''}</option>)}
                  </select>
                ) : <input className="field" name="llm_model" required defaultValue={data.llm_model} placeholder="Como aparece em “ollama list”" />}
              </label>
              {models && !models.length && <p className="text-muted text-xs">O Ollama não respondeu. Abra o Ollama para eu listar os modelos.</p>}
              <label className="flex gap-2">
                <input type="checkbox" name="ai_review" value="1" defaultChecked={data.ai_review === '1'} />
                <span>Revisar as citações com a IA<span className="block text-muted text-xs">Ela lê todas as notas em segundo plano, sem saber o que o programa leu, e o Leitor mostra as diferenças. Leva cerca de 1 hora a cada 1.000 notas. Nenhuma citação muda sem você aceitar.</span></span>
              </label>
              <label className="block"><span className="label">Endereço</span><input className="field" name="ollama_base_url" defaultValue={data.ollama_base_url} /></label>
            </>
          )}
          <label className="block">
            <span className="label">E-mail enviado ao OpenAlex (opcional)</span>
            <input className="field" name="openalex_email" type="email" defaultValue={data.openalex_email} />
          </label>
          <label className="block">
            <span className="label">Pasta de dados do Zotero, onde fica o zotero.sqlite</span>
            <input className="field" name="zotero_dir" defaultValue={data.zotero_dir} placeholder="Em branco, uso a que está nas preferências do Zotero" />
          </label>
          <label className="block">
            <span className="label">Pasta dos anexos vinculados do Zotero</span>
            <input className="field" name="zotero_attachments" defaultValue={data.zotero_attachments} placeholder="Em branco, uso a que está nas preferências do Zotero" />
          </label>
          <ErrorNote>{error}</ErrorNote>
          <button className="btn btn-primary" disabled={busy}>Salvar</button>
        </form>
      )}
    </Dialog>
  );
}
