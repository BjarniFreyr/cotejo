<h1><img src="frontend/public/icon-192.png" alt="" width="44" align="top"> Cotejo</h1>

<p align="center"><img src="docs/cotejo.jpg" alt="Cotejo: the Reader, with the citations marked in the text beside the note of each, and over it the codes, the library network and the map of a book"></p>

A workbench for reading and citation analysis, made for research in history. It reads the books and articles of your library, extracts whom each one cites, on what page and in what passage, and helps turn that into an argument. It runs on your own computer and works without AI, and the interface is in **English** or **Brazilian Portuguese**.

*Cotejo* is Portuguese for setting texts side by side to compare them.

- **Library:** works, authors and reading sets. Imports Zotero collections, PDF, BibTeX and references from OpenAlex.
- **Reader:** the PDF or EPUB with each citation marked in the text, beside its note and your Zotero highlights. There you confirm, correct or add a citation, and highlight and code the text.
- **Codes:** the themes you give to the highlights, with colours and memos.
- **Maps:** who cites whom, authors compared, a timeline, historiographical currents, vocabulary and primary sources.
- **Dissertation:** questions to the library, gaps, excerpts in `.docx`, hypotheses with passages for and against, the checking of citations and references (ABNT, the Brazilian norm) and a view of all the chapters together.

The library in the picture is invented.

## Before you use it

This is a personal project, made for one piece of research and published as it is. Citations are extracted by rules, from footnotes, endnotes, author-date and numeric systems, and **they contain errors**: check them in the Reader before you cite.

It has only been tested on Windows, with Zotero 10.

## Install and open

You need [uv](https://docs.astral.sh/uv/), for Python, and [bun](https://bun.sh/), for the interface. Download the project and, in PowerShell, in its folder:

```powershell
.\start.ps1
```

The first time, the program installs what is missing and builds the interface. Then open http://127.0.0.1:8000/. If Windows does not let the file run, use `powershell -ExecutionPolicy Bypass -File .\start.ps1`.

To open it with one click, make a shortcut to `powershell.exe -NoProfile -ExecutionPolicy Bypass -File "<project folder>\abrir.ps1"`.

The library starts empty and is kept in `data\meu_acervo.db`. To use another: `.\start.ps1 -DbName other.db`. When a new version changes the format of the database, a copy of the old one goes first to `data\backups`.

## Language

An empty library opens in the language of your browser: Portuguese if that is what it asks for first, and English otherwise. To change it, open **Settings** (**Configurações**, in Portuguese) and choose under *Language · Idioma*.

The choice changes the interface, the messages, the `.docx` and CSV files and what is asked of the AI, if you turn it on. CSV files follow it too: `;` and a decimal comma in Portuguese, `,` and a decimal point in English. Your works, codes and notes stay as they are, and references are always written in the ABNT norm.

The works themselves can be in any language: no rule for finding citations depends on it.

## Your data

- **The program only answers on this computer.** Your works, notes and chapters do not leave it. The only requests to the internet are the OpenAlex import and, if you choose DeepL as the translator, the passage you ask to translate, with the text around it.
- **Zotero:** the program reads the files where they are and never touches them or Zotero's database. The one thing it changes there are the highlights you make, change or code in the Reader, and it is Zotero itself that writes them, after asking for your permission.
- **Artificial intelligence:** it comes turned off, and nothing depends on it. In Settings you can turn on a local [Ollama](https://ollama.com/) model, and have Ollama opened and closed with Cotejo.
- **Translation:** select a passage in the Reader and press T. It also comes turned off. In Settings you choose a local model (`ollama pull translategemma:12b`, or `translategemma:4b` for a smaller graphics card) or DeepL, with your own API key.

## What does not work by itself

Two screens depend on other programs by the author. Without them, the screens say that they were not found, and the rest works as usual:

- **Tablet**, which sends works to a reader for Android: it needs [cotejo-android](https://github.com/gsteiners/cotejo-android) in a folder beside this one, with that name, and a Koofr account.
- **MAXQDA**, which takes coded works to a MAXQDA project: the program that does it has not been published yet.

## Origin and credits

- The code began as [qqap/stacks-referee](https://github.com/qqap/stacks-referee), under the MIT licence, and still uses part of it. The first commits of this repository are those of the original project.
- The idea comes from Stacks and The Referee, by Evgeny Morozov, who has no connection with this project.
- The author decided what the program should do, and used it in their own research. Apart from what comes from the original project, the code was written by AI, with [Claude Code](https://claude.com/claude-code), from Anthropic.

## Licence

[AGPL-3.0](LICENSE): you may use, change and distribute it, as long as you keep the code open under the same licence. PDFs are read with [PyMuPDF](https://github.com/pymupdf/PyMuPDF), also AGPL. The parts that come from the original project remain under the [MIT licence](LICENSES/MIT-stacks-referee.txt) of its author.

## Development

```powershell
cd backend; uv run python -m unittest        # tests, in a temporary folder
cd frontend; bun run lang                    # every text of the interface has its English
cd frontend; bun run dev                     # interface on port 5173, with the server open on 8000
```

How the code is organised is in [CLAUDE.md](CLAUDE.md).
