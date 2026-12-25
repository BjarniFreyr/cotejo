# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Cotejo is a local-only workbench for reading and citation analysis, made for research in history. A FastAPI + SQLite backend serves a built React SPA. The interface and the messages are in Portuguese or English, as the user chooses in the settings; what is stored is in Portuguese, and code and comments are in English (see Languages).

The header warns when the Python files are newer than the running server (`outdated`, in `/api/bootstrap`), as `dist` is read at each visit and Python is not.

Python is managed with `uv`, the frontend with `bun`.

## Commands

```powershell
.\start.ps1                                          # 127.0.0.1:8000 on data\meu_acervo.db
cd backend; uv run python -m unittest                # all tests; they use a temporary folder and a fake Ollama
cd backend; uv run python -m unittest tests.test_api
cd backend; uv run python -m app.measure              # reads again the works the user checked and compares; exit 1 if one got worse
cd frontend; bun install; bun run build              # tsc -b && vite build; there is no linter
cd frontend; bun run lang                             # every text of the interface has its English, and none was left out of `tr`
```

- The backend serves `frontend/dist`, so frontend changes appear only after `bun run build`. `start.ps1` builds only when `dist` is missing, and does not reload Python changes. For HMR, run `bun run dev` (port 5173, proxies `/api` to :8000).
- To try things out, copy `data/` elsewhere and set `COTEJO_DATA_DIR` to the copy (it holds the database, `pdfs/` and `backups/`; `COTEJO_DB_PATH` overrides the database alone). Both are read once, when `app.db` is imported.
- `data/` may hold months of somebody's corrections. Never delete it or run an experiment on it.
- Start the server with `python -m uvicorn`: the `uvicorn` launcher in the venv breaks when the project folder moves.

## Boundaries

- The Zotero library is the user's. Read only: never write to `zotero.sqlite`, and never move, change or delete a file there. The one thing the program changes in Zotero are highlights, on the user's action, by asking Zotero itself (`zotero_write.py`).
- Zotero answers at port 23119. A copy of the program started to try things needs `COTEJO_ZOTERO_URL` pointing elsewhere, or it could write in the real library.
- The works, the dissertation and the notes stay on the user's computer. The only outside requests are the OpenAlex import and, for who chose DeepL as the translator, the passage to translate with the text around it: each only when the user asks for it. A copy of the program started to try things needs `COTEJO_DEEPL_URL` pointing elsewhere, or it could spend the user's characters.

## Languages

- Portuguese is the language of the source, and the key of each translation: the same text in two places has one translation. A new text needs its English in the same change, and both checks below fail without it.
- Frontend: `` tr`Abrir ${name}` ``, or `` trn`…` `` when what goes inside has elements and not only text, from `lang/index.ts`, with the English in `lang/en.ts`. After `##` comes the sense of a word that has two in English. The language is read once, when the page loads (`LANG`, `LOCALE`), so constants outside components may use `tr`; `keepLanguage` changes it and loads the page again. `bun run lang` finds texts with no English and Portuguese left outside `tr`.
- Backend: `english.py` has the catalogue, and `language.py` uses it on the way out. Raise `HTTPException` in Portuguese as always: `main.py` translates its `detail`. In an answer, the fields in `language.SPOKEN` are translated by `Answer`, also when they come from the database (the explanation of a citation, the error of a file); any other text goes through `language.say`. In the catalogue `{}` is a value as it is, and `{*}` one that is itself in the catalogue. `tests/test_language.py` reads the code and fails if something raised or said has no English.
- Never store English, and never compare with a text that was already translated: what is stored is compared by the rules, the undo and the tablet.
- What belongs to the user or to the sources is not translated: titles, codes, collections, names of archives and newspapers, and references, which are always in ABNT. `measure.py` speaks only Portuguese.
- The choice is `language` in `app_settings`. `language.begin` makes the first one: Portuguese when there are works already, and what the browser asks for when there are none. The prompts of the AI, the starters of the vocabulary and the CSV (`csv.ts`) follow it, and the search takes its fields in both (`autor:`, `author:`).
- The words of the addresses (`#/leitor`, `?obra=`) are Portuguese in both.

## Backend (`backend/app`)

- `routes/*` are thin; logic lives in `services/*`, which take a `sqlite3.Connection` and use raw SQL. `db_session()` commits on exit and rolls back on exception.
- `SCHEMA_SQL` in `db.py` creates missing tables. Anything else (a new column, a data fix) is a function appended to `MIGRATIONS`; never edit or reorder one that has already run. `PRAGMA user_version` counts them, and a backup goes to `data/backups` before any run.
- `citation_events` is the central table: one row per citation that counts, with quote, note text, `page_num` (position in the file), `printed_page` (the number to cite), `stance` and `engagement_depth`. Maps, ledgers and currents are computed from it, on demand. Enum values are documented as comments in `SCHEMA_SQL`.
- Re-extracting a work replaces its citation events, except those the user reviewed (`review != ''`), so event ids are not stable. Hypothesis evidence therefore stores a copy of the passage, and links to it use the work and page. Evidence that came from highlights has `event_id` null and the Zotero key in `highlight`.
- The FTS tables cut words as if they were English (`aprendizes` becomes `aprend`): build queries with `search.fts_query`, which allows for it.
- The search of the library is `services/finder.py`; its docstring has what may be written and how works are ranked. It says why each work is there (`found`), and `GET /api/works/{id}/found` has its passages, each of a kind (highlight, comment, text or note). A work that has what was asked in its title or authors always comes before one that only speaks of it (`_by_name`), and `parse` asks the library, by `reach`, which words belong to `autor:`, `titulo:` or `codigo:`. The words of the pages are in an index of its own, in memory, by `documents.readings`; `works_fts` serves it only for a text without pages, and `search.py` has the looser search of the questions and the one inside a book.
- `works_fts` and `passages_fts` have no triggers: code that changes `works` or `citation_events` must call `rebuild_fts(conn)` or update the FTS rows.
- The files of a work are rows of `documents`; the main one (`is_main`) is the PDF or EPUB its citations come from. Read a file through `documents.resolve_document`. Delete one only through `db.resolve_upload`, which accepts nothing outside `data/pdfs`: the other files belong to the user's Zotero.
- A year of 0 means unknown.
- Older names survive in the database: `thinkers` are authors, `schools` are currents ("correntes"), which nest through `parent_id`.
- `works.reading_only` is a work the user only wants to read: its text is read, as the Reader, the search and the tablet need it, and the citation engine does not run (`cites=False`). Its file is `read` like any other. Asking to read its citations clears it. A followed collection has its own `reading_only`, for the works that arrive later; importing and synchronising never change it in a work already here.
- Reading a file is `documents.read_document`: `ingestor.parse_document` (no database, may run in another process), then `ingestor.store_reading`. The citations come from the engine below.

### Maps

- `services/maps.py` computes the maps of works (`/api/maps/*`), and its docstring lists them; `citation_engine.py` still has those of authors (`/api/universe`). Every point carries the ids of its citations, and `POST /api/maps/passages` reads them, 500 at a time. A new map must do the same: `maps.checked` counts from those ids how many the user reviewed, and `<Checked>` shows it.
- Two citations are of the same work when `maps.CITED` is equal; `maps.scope` is the filter by current, collection and year. A collection always takes those inside it, and `maps.scope(conn, collection=…)` is the only place that says which works are in one: the library, the maps of authors and `ask.py` use it too, where `None` means all the works and an empty set none.
- `maps.book` divides a book by its outline, by the headings of its notes or by pages: `_divide` picks, from how much of the text the longest stretch takes.
- A map is limited in two ways: `only`, the works that cite, and `events`, the citations that count. `routes/_scope.py` (`Scope`) makes both from the filters of the address, and every map takes both. `events` comes from `coded.events`: the citations in the highlights with the codes chosen, or one under them. An address that takes codes and no other filter uses `Coded`: `?code=a&code=b` adds them up and `&match=and` crosses them, highlight by highlight. One about citations uses `Counted`, which adds `reviewed` and `stance` (`maps.kept`), and `Scope` has them all; the tables of `matrix.py` count highlights and ignore these two.
- A list the screen cuts takes `whole=true` for all its rows, which is what the CSV asks for.
- `coded.table` is the map of codes and whom they cite. One code chosen opens in those under it; many are the columns, side by side. What it could not place in the text it says (`lost`), and does not hide.
- `matrix.py` has the tables that count highlights and not citations: codes by work, collection or current, and codes together. Their cells carry `marks`, ids of highlights, read by `POST /api/codes/marks`; `ids` are always of citations, and `maps.checked` counts every `ids` it finds. The rows follow the rule of the columns of `coded.table`, so the three agree on what a code stands for.
- `groups.py` puts works in groups by collection or current, one level at a time, for `matrix.py` and the colours of the network. What is in no group is in the last, with an empty key.
- `currents.py` is the tree of currents, and `crossing.py` who cites them: the detail of a current, the search and the suggestions of authors, and the map that crosses two (`/api/maps/currents`). A member with a work here is in `school_members`; one who is only cited is a name in `school_names`, which `ensure_thinker` moves when a work arrives. Read members with `currents.members`, which has both. Citations are found by name (`names.same_person`), as few have `cited_thinker_id`.
- `vocabulary.py` (`/api/vocabulary`) counts the user's words and places in the text, and not in citations: it takes only the works of `Scope`, and its cells carry no ids. Its docstring has how a way of writing is matched and what text counts. Bibliographies and indexes are left out (`_leave_out_lists`), and notes are apart. Counts and texts are kept in memory by `documents.readings`, as in `held.py`. `STARTERS` is the list suggested to the user; what they have is in the table `vocabulary`.
- `coupling.py` has the works that cite the same works, and `apud.py` what is cited at second hand and whether the user has the original. Both join the spellings of a work with `bridge.gather`.
- `held.py` says which citations a highlight has (`citations_in`), for the maps, the checking and the excerpts. Places are computed and kept in memory until `documents.readings` changes: whatever rewrites `pages` must go through `pages.save_pages`, which counts.
- `primary_sources.py` takes archive, fund, series and box out of the text of a note. It is a set of tables and patterns, and nothing is stored, so changing it needs no new reading.
- `collections` and `collection_works` mirror the Zotero collections that hold our works. Synchronising rewrites them.

### Citation engine (`services/citations/`)

- `engine.py` has the overview. `engine.read` finds everything that may be a citation, in every system at once; `engine.choose` decides which systems the book really uses; `store.save` writes. No AI, and no rule depends on the language of the book.
- A new kind of note only has to produce `SourceNote`s in `notes.py`; a new in-text system, `Mention`s, like `author_date.py` and `numeric.py`.
- A note called by an asterisk (`notes._starred`) is a hole in the text and nothing else: it has no number to be counted, and its citations are not read.
- `unlinked.py` reads the notes of an EPUB that come at the end by chapter, with no number and no link, under a title such as “References”. Nothing calls them: their passage is a guess from what they say and from their order (`SourceNote.placed`), `sure` with medium confidence and `likely` with low, which goes to the checking queue. The note has no marker, and the citation is known by the place of its note (`origins_json`), so that a better guess does not lose what the user corrected.
- The profile of a document is `documents.profile_json`; what the user switched on or off, `profile_set_json` (`{"footnote": false}`), wins over it.
- `cited_sources` has each work or primary source once. `citation_events.cited_kind` is `work` or the kind of primary source; the maps of authors only take `work`. `via_source_id` is the work an *apud* was read in.
- `identify.relink` joins citations already read to works that arrived later. It only fills which work it is, so it is the one change to `citation_events` that does not go through `corrections.py`. Call it after adding works.
- The confidence of a citation and the rule that decided it (`explanation`) come from `resolve.py`. `names.py` says when two spellings are one author.
- Before changing a rule, run `app.measure` (it opens the database in `data/`, which updates it, and the first run writes the baseline: use a copy); a change that makes a format worse is refused. `services/answers.py` turns what the user checked into the answers, and picks the sample shown in the Reader. The baseline is `data/gabarito.json`; `--aceitar` replaces it, which is the user's decision.
- When many notes have no marker, `notes._look` asks `pdf.Eyes` for the picture of the pages and `digits.py` reads the raised numbers there (numpy, no AI): the text layer of a scan often has `^^` for `38`. It costs about a quarter of a second a page, up to `LOOK_SECONDS` a book. A number read there counts only if it fits the sequence of the notes.
- Regular expressions run over whole books of bad OCR: watch for backtracking.

### Positions and corrections

- A place in a document is a pair: page number and offset in that page's text. Passages, markers and notes are intervals between two places; `start_page = 0` means the passage was not found. In an EPUB, a "page" is one file of the spine and `printed_page` may be a chapter and a paragraph (`“Cap. 2”, § 14`): show it with `pageLabel()` or `pages.page_ref()`.
- `services/pages.py` defines `Page` and `flow()`, the running text of several pages that remembers where each character came from. `services/pdf.py` and `services/epub.py` produce the pages.
- `pages.number_pages` finds the running heads and feet, which stay in `Page.text` and out of `body_start`/`body_end`: taking text out of a page would move every place already stored in it. A line far from the edge needs to come back in much of the book to count, or the days of a diary and `Ibid.` would go. After changing the rule, compare all the works before and after, and have the ones it changes read again with a migration (`_m13_…`).
- What is painted or copied in the Reader goes around heads and notes by `piecesOf` (`reader/text.ts`), which has the rules of `flow` and of `piecesOf` in the tablet: a change to one goes to the three.
- PyMuPDF is not thread-safe: use it only inside `pdf.py`, which holds a lock and opens files only while it needs them.
- Every correction goes through `services/corrections.py`, which records the whole rows before and after it in `citation_edits`. Except for `identify.relink`, never change `citation_events` on the user's behalf anywhere else, or undo and re-reading break.
- `corrections.update_all` says which work many citations are of, in every work at once. Its edits share a `batch`, and undoing one undoes them all, or none if one was corrected later.
- `services/checking.py`: what there is to check in the highlights of a work (`within`), closing it, and the most cited works with the ways they were written. A citation is in a highlight when it has some of its passage or the number of its note (`held.py`). `closings` keeps how things were on that day, and `closed` compares, so nothing has to reopen a work: a change to codes that reaches many works must call `follow_codes`, and a new reading calls `after_reading`.
- `comment_notes` knows a note by its number and first words, as the ids of notes change with each reading.
- `origins_json` tells which extracted citations a row stands for. `reapply` uses it after each new reading, so that what was corrected or rejected does not come back.

### Codes

- A code is a tag `cod: theme/subtheme` on a highlight, and a Zotero plugin of the author's, QDA Codes (`zotero-qda-codes`), and the tablet app use the same ones. `services/codebook.py` has the rules of names and of the note with colours and memos, with no database: it must do as `qda-codes.js` does.
- `services/codes.py` puts codes on highlights and changes the codes themselves. Renaming and deleting read Zotero again and reach everything there with the code: works that are not here, the trash, and items that are not highlights (`coded_elsewhere`, `item_tag_queue`). `code_edits` undoes them; coding a highlight is an edit of `highlights.py` like any other.
- Two spellings are one code when `codebook.key_of` is equal. Never compare tags. Whether something has the codes of a filter is `codebook.has_codes` and, in the frontend, `hasCodes`: a change to one goes to both.
- `code_meta` keeps the deleted codes too. One that comes back is `revived`: the plugin writes an empty record over it, and `Book.join` explains how the memo survives. Join the note before `Book.remember`, and send it last (`zotero_write.py`).
- `services/joining.py` suggests highlights that are pieces of one, and joins them.

### Dissertation

- `services/bridge.py`: two collections compared, and the works that are missing. It uses `maps.CITED` and then joins what was written in two ways; its rows carry the ids of their citations, as in the maps.
- `services/coverage.py`: how much of what is cited of each author is here, only in Zotero or missing. It takes the groups of `bridge.gather` and joins the short forms of a title inside one author (`_join`), which would not be safe between authors. `thesis/Coverage.tsx` is its screen, a tab of `Gaps.tsx`.
- `services/abnt.py` writes references and citations (NBR 6023:2018, NBR 10520:2023) as runs `(text, style)`. The data come from `zotero.Library.details`, read when needed: place, edition and translator are not in our database, on purpose.
- `services/docx.py` reads and writes `.docx` with the standard library. `services/excerpts.py` gathers highlights and passages to export, and says what each cites (`say_cited`).
- `services/manuscript.py` reviews a chapter; its docstring has the steps. It reuses the citation engine (`author_date.find`, `parse_note`, `resolve`, `bibliography._entry`). The file is never kept, only the findings, in `manuscripts`. The key of a finding says what it is about and not where it is: change how keys are made and what the user dismissed comes back.
- `services/dissertation.py` reads all the chapters, the `.docx` of a folder of the user, where they are: never write there. What the user chose is in `app_settings`, under `dissertation`; the files are kept in memory and read again when they change. It takes the citations from `manuscript.py`, and its words and places are those of `vocabulary.py`. `people.py` says who is named in each chapter and whether the text tells who they are, with rules and no AI: after changing one, try it on the text of real works, and not only on the example. `support.py` has the weight of each work and collection, and the coded highlights that were not used.
- A folder `exemplo-dissertacao/`, which does not come with the program, would have chapters to try those screens with. Without it the button is hidden and its test is skipped.
- `services/quotes.py` finds a quotation in the pages of a work and says which words differ. It has no database and no dependency on the rest.
- To check a rule of the review, run it over the author-date works of the corpus and not only over the tests: their text brings what nobody would invent.

### Zotero

- `services/zotero.py` reads: it copies `zotero.sqlite` and its `-wal`, loads the copy into memory and builds a `Library`. `services/zotero_sync.py` writes to our database. Importing and synchronising are the same comparison, so a second run must change nothing; if extraction starts to change a column that comes from Zotero (`FIELDS`), that breaks.
- `highlights` mirrors the Zotero annotations, with the changes in `highlight_queue` over them. Each synchronisation rewrites it, so never store anything else of ours there.
- `services/highlights.py` makes, changes and undoes highlights: every change goes through it, as `_put` keeps the mirror and the queue together. The queue holds states (how it was in Zotero, how it is now), not steps. `merge` joins base, mine and theirs: tags are added up, and only the same unit (`UNITS`) changed on both sides asks the user.
- `services/zotero_write.py` is the only module that asks Zotero to write, through its local API and with the user's permission. It reads each highlight again before sending. Whatever reads Zotero and then writes in the mirror holds `highlights.mirror_lock`.
- A highlight must be the same to Zotero, the QDA Codes plugin and the tablet app: its place is `annotationPosition` as Zotero writes it. `highlights._in_pdf` makes the boxes and `epub_address.py` the address in an EPUB, which counts nodes as Zotero does and not as the standard says.
- Highlights that are inside the PDF (`embedded`) cannot be changed: Zotero would lose the change when the file is read again.
- The reading queue is `documents.status`, worked by one background thread in `services/documents.py`. It resumes when the program opens, and takes first the works that are only to be read, which are quick.
- `zotero_collections` lists the collections that synchronising follows; `zotero_ignored`, the items the user deleted here.
- The tests build a small fake library in `tests/test_zotero.py`, and the PDFs and EPUB they read in `tests/files.py` (`footnoted_pdf` makes one with notes at the foot). The folders come from the settings or from Zotero's `prefs.js`.

### MAXQDA

- `services/maxqda.py` takes closed works to MAXQDA; its docstring has the steps. The PDFs and the codes are made by another program, `plugin_maxqda` (not published), looked for beside this folder: it is used from there and never changed. Its scripts print, exit and use PyMuPDF, so they run in another process (`_apart`).
- `maxqda_works` keeps how each work was when last taken, and `_differences` says what changed. What is added to `_state` must allow for the works taken before, which do not have it.
- A project (`.mqda`, `.mx24`) of the user is only written on their click. A copy always goes to a new file (`_beside`): the script would write over an earlier copy they may be working in.
- The tests of it are skipped when `plugin_maxqda` is not on the computer. To try it on a project, use a copy.

### Tablet

- The reader for Android is another project, `cotejo-android`, looked for beside this folder. What makes its packages is there too, in `pack`, and only reads from here. The highlights made in the tablet come through zotero.org.
- It imports `db` (`db_session`, `DB_PATH`, `MIGRATIONS`), `documents.resolve_document`, `zotero.open_library`, `llm_provider.get_settings`, `highlights.place_on`, `pages.load_pages` and, in its test, `tests`. After changing one of these, or a table or column of pages, notes, highlights, citations or `tablet_requests`, run `bun run test:pack` there.
- The reader has the rules of `flow`, `_in_pdf` and `highlights.merge` written again: a change to one goes to both.
- `services/tablet.py` sends works to the tablet through the user's Koofr, by running `pack/send.py` of that folder in another process, and says which are there; its docstring has the steps. The password never comes here. What was last known is in `data/tablet.json`, a copy that may be lost. Any copy of the program you start to try things needs `COTEJO_KOOFR_URL` pointing elsewhere, or it could write in the real Koofr.
- `services/tablet_requests.py` has the corrections of citations asked in the tablet, which come from Koofr (`pedidos.json`) or from a file; its docstring has the steps, and `src/requests.ts` of the reader their shape: a change to one goes to both. Nothing changes until the user clicks, and then it goes through `corrections.py`. What does not fit any more is for the user to choose. A change of passage (`resize`) is apart from what is said of the work: `_but_for_passages` sees to it that one does not make the other a conflict. A citation made there (`create`) is known by `made`, as it has no origins yet: each change of it is a new request, and the one before is undone first or, if it was corrected here, both become one question. `tablet_requests` keeps what was dealt with, which the next package tells the tablet: never delete its rows.
- `views/TabletRequests.tsx` is its screen, inside `views/Tablet.tsx`.
- `useTablet` asks Koofr when a screen opens (`look`), which changes nothing. `sync`, on the user's click, goes both ways: it applies the requests that have no conflict and then sends the works of Koofr that changed here (`update`). `TabletSync` is its button in the library and in the screen of Zotero. Whatever corrects citations outside the Reader calls `announce({ what: 'citations' })`, or the Readers of other windows show them as they were.
- `views/Chosen.tsx` is the bar of the works marked in the library with Ctrl or Shift, which `Library` keeps (`mark`); it acts only on the marked ones that are on the screen. Its requests take many ids (`/api/works/starred`, `/reread`, `/delete`, `POST /api/bundles/{id}/items`), and reading again goes through the reading queue (`documents.read_again`), unlike `reextract`, of one work, which the screen waits for.
- `views/Tablet.tsx` has `useTablet` (one for the screen, given to the parts), the label, the part in the panel of a work and the list at `#/biblioteca/tablet`.

### Translation

- `services/translation.py` translates what is selected in the Reader (key T), with the engine of the setting `translator`: `ollama` or `deepl`. Its docstring has the steps. It does not depend on the AI being on, and has a model of its own (`translator_model`, TranslateGemma). Nothing is stored. The language of the translation is `translator_target`, apart from that of the interface; the box has it too, and changing it there keeps it.
- Always send what is around the passage: alone, `company` in a book on the theatre becomes a firm. One to three words come with the translation of their sentence. The prompt is the one TranslateGemma was trained with: compare a change to it over real sentences, also of single words, which it easily answers with a list.
- The card seldom has room for two models, so `ai_queue` waits while there are translations being asked for (`resting`).
- The key of DeepL is in `app_settings`, and so in the backups. The page only gets whether there is one (`_shown`, in `routes/ingest.py`): never send it, log it or put it in an address.
- `reader/Translation.tsx` is the box beside the selection. It finds it by `data-chosen`, which `PdfPages` and `DocumentView` put on what is selected, and does not take the focus. The second view (`quiet`) has no translation, as it has no selection of ours.

### AI and streaming

- AI is off by default and every feature must work without it. `llm_provider` is the only module that calls a model (`stream_llm` for text, `ask_json` for an answer in a schema, `ask_text` for the translator); the only provider is a local Ollama. Adding one that sends text out of this computer is the user's decision.
- `services/ollama.py` opens Ollama with the program (setting `ollama_start`) and closes only the one it opened, with the processes of the models, also when the window of the server is closed. It is opened by `llm_provider.wake`, which waits until it answers: when the program opens, when the settings are saved, when the queue of the AI starts, and when the user asks for a translation or a comment. Not at each note, so that one the user closes stays closed.
- SSE events are `data: {json}` with `type` = `step | heartbeat | text_delta | done | error`. Don't hold a DB connection open while the model writes: open one `db_session()` to read and another to save.

- The review of citations by AI (setting `ai_review`) has three parts. `ai_reader.py`: what is asked about one note, and what is believed of the answer (names, titles and years that are not in the note are dropped). `ai_review.py`: `compare` puts that beside the engine's citations and gives opinions, `agrees | fix | reject | add`, kept in `ai_opinions`. `ai_queue.py`: the thread that works through `notes.ai_read = 0`.
- The model must never see the engine's answer, or it repeats it. An opinion changes nothing: only `ai_review.accept`, on the user's click, does, through `corrections.py`.
- `ai_answers` caches by the text of the note and `ai_reader.VERSION`: raise it when the prompt changes. `ai_opinions` is computed again after each reading and correction; `ai_dismissed` remembers what the user refused.

### Local-only guard (`security.py`)

- Requests must name a local Host, and changes must come from the program's own page. Bodies are capped at 5 MiB, except those of `UPLOADS`; a new upload endpoint needs its own line there.
- The CSP is `'self'` only: bundle fonts and scripts, never load them from a CDN.

## Frontend (`frontend/src`)

- Five areas in `views/`: `Library`, `Reader`, `Codes`, `Maps`, `Thesis`. `Zotero` is the import screen, at `#/biblioteca/zotero`, `CitedWorks` corrects a cited work everywhere, at `#/biblioteca/citadas`, and `Maxqda` takes closed works there, at `#/biblioteca/maxqda`. `route.ts` holds the hash routing (`#/leitor/2?c=1379`; `t=page.offset.page.offset` marks a stretch of text); build links with `href()`, so state worth returning to lives in the address.
- `reader/` holds the parts of the Reader: `HighlightPanel` (one highlight), `Translation` (what is selected, translated), `Search` (words in the book), `PdfPages` (server-drawn images with boxes over them, only for the pages near the screen), `DocumentView` (EPUB as text), `Overview` (outline and strip), `CitationPanel` (also `CitedForm`, the form of a cited work, and `BareNotePanel`, a note without citations), `Held` (the citations of a highlight), `Closing` (closing a work), `Profile` (how the work cites), and `text.ts` (page cache, places and ranges, and `doubtsOf`, which says what goes in the checking queue). `views/Reader.tsx` puts them together. Call `forgetPages()` when a work may have been read again, and `refreshPage()` when only the highlights of a page changed.
- `reader/zoom.ts` has the zoom (`useZoom`, `useWheelZoom`): a number, and the mode in which a PDF page fills the column. What is being read must stay on the screen when the zoom or the width of the column changes. In `PdfPages` the position is worked out while rendering, and `view` keeps a height always with the width it was seen at: apart, a late scroll event applies the change twice. The image is asked for again only when the width settles.
- The ends of a passage are dragged by handles (`data-edge`), in `PdfPages` and, for an EPUB, in `Text` of `DocumentView`. There they hang from the first and the last letter, so they need no measuring and follow the lines; `wordIn` says what word is under the pointer and leaves out the number of a note.
- `reader/Second.tsx` is the second view of the document, or of a cited work. It is `DocumentView` with `quiet`: it marks nothing, remembers no place, has no shortcuts and says nothing to `sync.ts`; its state is its own, and the Reader only says what to open (`Opened`). Whatever is added to `DocumentView` or `PdfPages` must respect `quiet`.
- `reader/Appearance.tsx` has the themes and the letters (`useLook`, given to both views as `look`), the reading mode (`usePanelsOpen`) and the menu `Aa`. In a PDF a theme changes only the `<img>`; what is laid over it uses `--blend`, `multiply` on light paper and `screen` on dark. In an EPUB it sets the colour variables of the column.
- `reader/Splitter.tsx` has the widths of the side panels and the share of the second view, as variables of the grid in `views/Reader.tsx`; dragging changes the variable without rendering the Reader. The right panel may be closed: whatever only makes sense in it must call `setPanel(true)`.
- `reader/Marks.tsx` is the list of highlights (filters, coding in sequence or many at once) and the dialog that joins pieces. `codes/` has what the areas share: `CodePicker` (the list opened with E), `CodeChoice` (the filter by one or many codes, in the Reader, maps and dissertation), `CodedItem` (a highlight with its codes, in a list), `Tree`, `query.ts` (what is asked in the area of codes: all of `e`, some of `ou`, none of `nao`) and `shared.tsx` (`keyOf`, `pathOf`, `hasCodes`, `Chip`). In the address, many codes are one parameter with a code in each line, as names may have commas.
- `sync.ts` is how the windows of the program talk, by `BroadcastChannel`: what changed (`announce`, `useChanges`), what a Reader has open (`useTellReader`, `useOtherReader`) and what is asked of it (`order`, `useOrders`). `watchCodes` and `watchOutbox` already tell the others; whatever changes highlights must also call `announce({ what: 'marks' })`. An order carries the `key` of what it is about and says put or take off, never switch, and the Reader does it with the functions of its own buttons: do not change highlights from another window in any other way, or its undo and its pages fall behind.
- The codes in a window of their own are `#/codigos?janela=1`: `App.tsx` shows `CodesWindow`, without the header. `codes/popout.ts` opens it, keeps its size and sends its links outside (`openOutside`, which takes any link that is not of `#/codigos`); `codes/Aim.tsx` is what is selected in the Reader and what is done to it. There the name of a code shows its passages and only the button of the line applies it. In a narrow window `?ver=1` shows the passages in place of the tree.
- `maps/` holds the maps of works, one file each, and `shared.tsx` what they have in common: `useMap` (what is chosen, in `?s=` of the address), `useScope` and `Filters` (`CitationFilters` and `useCitationLimit` alone where the other filters make no sense, `CodeFilter` and `useCodeLimit` where only codes do; `citationParams` and `codeParams` put them in a link), `WithPanel`, `Passages` and `SideBySide`. `Heat.tsx` is what the tables of codes share, with `Marks`, the panel of highlights that takes the place of `Passages` there. `Network.tsx` colours at most six groups, with colours checked in every pair, as any two may be side by side; the rest are grey. Those of authors are in `components/`. `views/Maps.tsx` lists all.
- `thesis/` holds the parts of the dissertation, one file each, and `views/Thesis.tsx` lists them. `Whole.tsx` and `Support.tsx` are about all the chapters, inside `OfDissertation` (`Folder.tsx`), which asks for the folder and reads again when the window gets the focus. They use the panels, filters and `useMap` of `maps/shared.tsx`, which keeps the state in the address of whatever area it is in.
- A code is dragged from `codes/Tree.tsx` with the drag and drop of the browser: inside another, onto the `Juntar` that shows up over it, to the first level, or onto a passage (`edit` of `CodedItem`, which also takes codes off). One of those chosen takes them all along. `views/Codes.tsx` keeps what is being dragged and does it, with `api.codeHighlights` and `api.moveCodes`, which is one change to undo however many they are, and where a code does not vanish when the last one leaves it. A move that would find a code of the same name asks before joining them.
- From the window of codes it also goes to the highlights of the Reader, in the pages and in the list. `codes/drop.ts` (`useCodeDrop`) receives it there. It carries only the names, one in each line, which the browser shows when they are dropped and not before, and there is no order of `sync.ts`: the Reader puts them on (`dropCode`), so its undo and its pages follow. It never takes a code off, and a `quiet` view takes none.
- `components/AreaNav.tsx` is the menu of the maps and of the dissertation: the groups, and under them the screens of the one that is open. It remembers the last screen of each group (`sessionStorage`); what goes along in the address is `params`, which in the maps is `kept`. The current and the years, which the maps of one work and of authors do not have, wait in `sessionStorage` until the user goes back by the menu.
- `views/Found.tsx` shows, in the library, where a search was found, and has the examples of `Como buscar`. What is searched is in the address (`q`, `onde`, `tambem`), which `Library` keeps as the user goes from one work to another. `seen` keeps the passages that were open and the scroll while the user is in the Reader, where `reader/Trail.tsx` goes from one passage to the next (F3) with what `Found` left in `sessionStorage`.
- `components/HelpDialog.tsx` is the window of shortcuts, opened with `?` or by the button of the header, also in the window of codes. Its list is written by hand: a shortcut that is added or changed must be written there too.
- `csv.ts` writes the CSV of every screen, for Excel and R in the language chosen (`;` and decimal comma in Portuguese, `,` and point in English, BOM in both), and `ExportCsv`, in `maps/shared.tsx`, is the button. Its cells have whole titles, never `cut`, a year of 0 is empty, and names in one cell are joined by `listed`. Rows the screen leaves out must be asked for with `whole`.
- `api.ts` lists every endpoint. `types.ts` also holds the labels and colours of stances and depths. `ui.tsx` has the shared pieces: `useData` (load, ignoring stale answers), `useAction` (busy and error of a button), `Dialog` (mark with `data-first` the field that gets the cursor), `Tabs`.
- The focus of the library (`focus.ts`) is a collection chosen in the header, kept in the browser (`cotejo.foco`). It is only the value the screens begin with: the server knows nothing of it, and gets a `collection` like any other. A screen with a filter takes it from `useCollection()` (or `useScope()`), where the `colecao` of the address wins and `colecao=todas` (`WHOLE`) is the whole library in spite of the focus; one without a filter uses `focus` of `useShared()` and says so with `<FocusNote>`. A new screen that shows works must do one or the other. Leave it out where the user chooses the collections (the bridge), where one work is open (the Reader) and where the task is about the whole library (cited works, tablet, MAXQDA, the review of a chapter, the whole dissertation). It is not `maps/Focus.tsx`, which is about one cited work.
- `useShared()` gives totals, authors, reading sets and whether AI is on; call `refresh()` after changing any of them. It also gives the reading queue: call `watchReading()` after anything that may put files in it, `watchOutbox()` after changing a highlight, and `watchCodes()` after changing a code or what has it.
- Component classes (`card`, `btn`, `field`…) are in `index.css`. Chart colours were checked for colour-blind readers on the dark surface; re-check before changing them.
- Show pages with `pageLabel()` and years with `yearLabel()`.

## Origin

The code began as `qqap/stacks-referee` (MIT). Some modules still have much of it (`citation_engine.py`, `ingestor.py`, `db.py`, the two charts of authors): keep `LICENSES/MIT-stacks-referee.txt`.
