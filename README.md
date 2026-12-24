# Cotejo

Bancada de leitura e análise de citações para quem pesquisa em história. Lê os livros e artigos do seu acervo, extrai quem cada um cita, em que página e com que trecho, e ajuda a transformar isso em argumento. Roda no seu computador, e a interface é em português.

*A local-only workbench for reading and citation analysis, made for historians: it extracts footnote, author-date and numeric citations from PDFs and EPUBs, without AI, and maps who cites whom. The interface is in Portuguese.*

- **Biblioteca:** obras, autores e conjuntos de leitura. Importa coleções do Zotero, PDF, BibTeX e referências do OpenAlex.
- **Leitor:** o PDF ou o EPUB com cada citação marcada no texto, ao lado da nota e dos destaques do Zotero. Ali se confirma, corrige ou cria uma citação, e se destaca e codifica o texto.
- **Códigos:** os temas que você dá aos destaques, com cores e memorandos.
- **Mapas:** quem cita quem, comparação entre autores, linha do tempo, correntes historiográficas, vocabulário e fontes primárias.
- **Dissertação:** perguntas ao acervo, lacunas, fichamento em `.docx`, hipóteses com trechos a favor e contra, conferência de citações e referências (ABNT) e uma visão de todos os capítulos juntos.

## Antes de usar

É um projeto pessoal, feito para uma pesquisa e publicado como está. As citações são extraídas por regras e **contêm erros**: confira no Leitor antes de citar.

Só foi testado no Windows, com o Zotero 10.

## Instalar e abrir

Você precisa do [uv](https://docs.astral.sh/uv/), para o Python, e do [bun](https://bun.sh/), para a interface. Baixe o projeto e, no PowerShell, na pasta dele:

```powershell
.\start.ps1
```

Na primeira vez, o programa instala o que falta e monta a interface. Depois, abra http://127.0.0.1:8000/. Se o Windows não deixar rodar o arquivo, use `powershell -ExecutionPolicy Bypass -File .\start.ps1`.

Para abrir com um clique, faça um atalho para `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<pasta do projeto>\abrir.ps1"`.

O acervo começa vazio e fica em `data\meu_acervo.db`. Para usar outro: `.\start.ps1 -DbName outro.db`. Quando uma versão nova muda o formato do banco, uma cópia do anterior vai antes para `data\backups`.

## Seus dados

- **O programa só atende neste computador.** Suas obras, notas e capítulos não saem dele. A única consulta à internet é a importação pelo OpenAlex, quando você pede.
- **Zotero:** o programa lê os arquivos onde estão e nunca mexe neles nem no banco do Zotero. A única coisa que ele muda lá são os destaques que você faz, altera ou codifica no Leitor, e quem grava é o próprio Zotero, depois de pedir sua permissão.
- **Inteligência artificial:** vem desligada e nada depende dela. Em Configurações dá para ligar um modelo local do [Ollama](https://ollama.com/).

## O que não funciona sozinho

Duas telas dependem de outros programas do autor. Sem eles, elas avisam que não os encontraram, e o resto funciona normalmente:

- **Tablet**, que manda obras para um leitor de Android: precisa do [cotejo-android](https://github.com/gsteiners/cotejo-android) em uma pasta ao lado desta, com esse nome, e de uma conta no Koofr.
- **MAXQDA**, que leva obras codificadas para um projeto do MAXQDA: o programa que faz isso ainda não foi publicado.

## Origem e créditos

- O código partiu de [qqap/stacks-referee](https://github.com/qqap/stacks-referee), sob licença MIT, e ainda usa parte dele. Os primeiros commits deste repositório são os do projeto original.
- A ideia vem do Stacks e do The Referee, de Evgeny Morozov, que não tem relação com este projeto.
- Foi desenvolvido com o [Claude Code](https://claude.com/claude-code).

## Licença

[AGPL-3.0](LICENSE): você pode usar, mudar e distribuir, desde que mantenha o código aberto sob a mesma licença. A leitura de PDF usa o [PyMuPDF](https://github.com/pymupdf/PyMuPDF), também AGPL. As partes que vêm do projeto original continuam sob a [licença MIT](LICENSES/MIT-stacks-referee.txt) do seu autor.

## Para desenvolver

```powershell
cd backend; uv run python -m unittest        # testes, em uma pasta temporária
cd frontend; bun run dev                     # interface na porta 5173, com o servidor aberto na 8000
```

A organização do código está em [CLAUDE.md](CLAUDE.md).
