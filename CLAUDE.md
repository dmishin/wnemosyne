# WNEMOSYNE

A web port of the PyQt app Mnemosyne 2.9 (spaced repetition flashcards). It works on the **same SQLite
database format**. The UI is rewritten as a web page, shown in a desktop window by pywebview
(WebView2); a small Flask server on a free local port serves the page and its JSON API.

## Scope

In scope:
- **Scheduling:** a faithful port of the SM2 scheduler, so the web app and the desktop app agree.
- **Learning:** the review screen with question, show answer, grades 0–5, counters and learn ahead.
- **Viewing cards:** a browser with search, tag filter, sorting and card details; the current
  card's statistics on the review screen (I), as Mnemosyne's "Current card" page.
- **Adding, editing and deleting cards** of the built-in types 1 (front-to-back), 2 (both ways) and
  3 (vocabulary), with tags. This includes the initial grade on add, a duplicate warning, edit
  and delete from both the browser and the review screen, and "Edit last added" (Ctrl+E) in the
  add dialog, which returns to the dialog as it was.
- **Activating cards and saved sets:** choose card types / fact views and tags (active tags, or all
  but forbidden tags), live count, apply; save, load, rename and delete named sets.
- **Viewing statistics:** schedule, grades, easiness, cards learned and retention; one filter (all, active
  or a tag) for all the charts. Tags without active cards (subtags included) are grayed out: the
  schedule counts only active cards.
- **Settings page:** data location (database file and media folder, whether they exist, copy;
  select another folder, move the data there, import a Mnemosyne database), scheduler options, and custom CSS per tag for
  the card text (stored in settings.json as `tag_styles`, never in the database), and web search
  engines (`search_engines`).
- **Word search:** selecting text in any question or answer box pops up "Search in…" with the
  engines for the card's tags (an engine without tags is for all cards; a tag covers its subtags);
  an item opens the engine in a new tab.

Out of scope: card type management and changing a card's type; cloze and user-defined card types
(they are shown, but cannot be added or edited); uploading media; import and export; sync; plugins; science logs; LaTeX; the
pronouncer; configuration dialogs. Only Mnemosyne features that the UI above needs are ported.

## Reference sources (C:\Users\dim\Prog\mnemosyne-2.9\)

| Piece | Ported from |
|---|---|
| Scheduler | `mnemosyne/libmnemosyne/schedulers/SM2_mnemosyne.py`, `libmnemosyne/scheduler.py` (`midnight_UTC`, `adjusted_now`) |
| Review flow, counters | `libmnemosyne/review_controllers/SM2_controller.py` |
| Queue queries | `libmnemosyne/databases/SQLite.py` (`cards_due_for_ret_rep` … `has_already_warned_today`) |
| Counts, statistics | `libmnemosyne/databases/SQLite_statistics.py`, `libmnemosyne/statistics_pages/*` |
| Log rows | `libmnemosyne/databases/SQLite_logging.py`, `openSM2sync/log_entry.py` (EventTypes) |
| Card types | `libmnemosyne/card_types/front_to_back.py` (1), `both_ways.py` (2), `vocabulary.py` (3) |
| Add / edit / delete | `libmnemosyne/controllers/default_controller.py` (`create_new_cards`, `edit_card_and_sisters`, `delete_facts_and_their_cards`), `databases/SQLite.py` (`add_fact`, `add_card`, `update_card`, `delete_card`, tags, `duplicates_for_fact`) |
| Activate cards, saved sets | `pyqt_ui/activate_cards_dlg.py`, `criterion_wdgt_default.py`, `tag_tree_wdgt.py`, `libmnemosyne/tag_tree.py`, `databases/SQLite_criterion_applier.py`, `SQLite.py` (`add_criterion`, `update_criterion`, `set_current_criterion`) |
| Activation on add/edit | `libmnemosyne/criteria/default_criterion.py` (`apply_to_card`), `SQLite.py` `add_tag`, `delete_tag` |
| Rendering | `libmnemosyne/renderers/html_css.py`, `filters/escape_to_html.py`, `filters/expand_paths.py` |
| Config defaults | `libmnemosyne/configuration.py` |
| Old web UI (behaviour only) | `mnemosyne/web_server/web_server.py`, `review_wdgt.py` |

The sample database is `mnemosyne-2.9\mnemosyne.db` with `mnemosyne.db_media\`. It holds 7549 cards, of
which 1989 are active, and uses only card types 1 and 2.

## Database facts and rules

- The tables are `cards` (with pregenerated `question`, `answer` and `tags` text, and an `active` flag),
  `facts`, `data_for_fact` (`_fact_id`, `key`, `value`), `tags`, `tags_for_card`, `criteria`, `log`,
  `global_variables` (version 4) and `media`.
- `cards.fact_view_id` selects the question and answer keys: `1.1` f→b, `2.1` f→b, `2.2` b→f,
  `3.1` f→p_1,m_1,n and `3.2` m_1→f,p_1,n.
- `next_rep` is stored as midnight UTC of the due date. Use `adjusted_now()` (local time zone and
  `day_starts_at`) only when querying.
- Log event types: LOADED_DATABASE=4, SAVED_DATABASE=5, ADDED_CARD=6, EDITED_CARD=7, DELETED_CARD=8,
  REPETITION=9, ADDED_TAG=10, DELETED_TAG=12, ADDED_FACT=16, EDITED_FACT=17, DELETED_FACT=18,
  ADDED_CRITERION=25, EDITED_CRITERION=26, DELETED_CRITERION=27, WARNED_TOO_MANY_CARDS=29. A repetition row writes the card's state *after*
  grading. Every row has `object_id` = the object's text `id`, not `_id`.
- Ids of new facts, cards and tags come from `rand_uuid()`: 22 characters from Mnemosyne's
  62-character alphabet.
- Every card has at least one tag (`__UNTAGGED__` if none). `cards.tags` is the sorted tag string
  without `__UNTAGGED__`. `cards.question` and `cards.answer` are the plain-text render: the fact
  values of the view's keys joined with `\n`. Both must be regenerated on every add or edit.
- Criterion `_id=1` (`__DEFAULT__`) is the current activation, stored as
  `repr((deactivated {(card_type_id, fact_view_id)}, active {tag _id}, forbidden {tag _id}))`. New and
  edited cards get `active` from it. A new tag is added to the active set of every criterion, unless
  a parent tag is inactive (then it is deactivated, or forbidden where forbidden tags are used). A
  deleted tag is removed from all criteria. Each criterion change is logged as EDITED_CRITERION.
- **Never change the schema.** Write only what Mnemosyne itself writes for these operations.
- **Commit after every grade**, so that a crash or a killed process loses nothing.
- **Never open a database the desktop Mnemosyne has open.** The app works on its own database,
  `db_path`. Import only copies a Mnemosyne database (often the user's real one, open in the
  desktop app): with its `-journal`, and the copy is rolled back and checked. The replaced
  database is kept as `<db>.bak` (with `<db>.bak_media`).
- A missing database is created empty, as Mnemosyne's `SQLite.new()` does (`wnem/schema.sql`,
  `__UNTAGGED__` tag, `__DEFAULT__` criterion with it active, nothing logged).
- **One app process per user.** `main()` locks `<settings folder>/instance.lock` (`msvcrt.locking`,
  released by the OS when the process ends); a second start shows "already running" and exits.

## Architecture

```
app.py              main(): --config (settings folder), instance lock, Session (db, scheduler, review
                    controller) opened before the window, Flask on a free 127.0.0.1 port in a
                    thread, pywebview window; when it closes, close the db and exit.
                    Thin routes; locked() / transaction() hold the one global lock
                    (transaction() commits or rolls back); errors map to 400/409/500
wnem/settings.py    settings.json: db path, scheduler config (Mnemosyne defaults), tag_styles,
                    search_engines
wnem/location.py    data location: new empty database, safe copy, move, import (with .bak)
wnem/db.py          sqlite3 access: Card dataclass, queue queries, counters, card list / detail
                    queries, tags, log rows and event types, rand_uuid, EditError
wnem/scheduler.py   SM2 port; queue kept in memory (rebuilt after restart, as Mnemosyne does on load)
wnem/review.py      review controller: state EMPTY / SELECT SHOW / SELECT GRADE / SELECT AHEAD, counters
wnem/render.py      question/answer HTML from data_for_fact + fact views; newline→<br>; media src → /media/
wnem/cardtypes.py   built-in card types: fields, fact views, required and unique keys
wnem/edit.py        add / edit / delete facts and cards, and their tags (the caller notifies the
                    review controller)
wnem/activation.py  all criterion logic: stored form, is_active, new / deleted tags; current
                    criterion and saved sets; applying a criterion to all cards
wnem/stats.py       statistics as JSON series (one bucketed log scan per request)
static/             index.html + ES modules (app.js router, util.js, review.js, cards.js, editor.js,
                    activate.js, quickset.js, stats.js, settings.js, search.js = word search menu,
                    cardstats.js = one card's statistics),
                    style.css, icons (made by tools/make_icons.py)
tests/              pytest; fixtures use a temp copy of a small generated DB (and the sample DB if present)
```

API:
- `GET /api/review`: state, card (question HTML, plus answer HTML once shown) and counters.
  It has no DB side effects; building the queue in memory is allowed.
- `POST /api/review/show`: show the answer, or start learn ahead in the SELECT AHEAD state.
- `POST /api/review/grade {card_id, grade}`: the grade and the next card.
- `POST /api/review/undo`: take back the last grade (not in Mnemosyne; up to 20, in memory only):
  restore the card row, delete the log rows that grade wrote, restore the queue, show the card
  with its answer. Adding, editing, deleting, activating and scheduler changes forget the
  undo history. 409 if there is nothing to undo or the card changed since. `can_undo` is in
  every review reply.
- `GET /api/cards?q=&tag=&sort=&desc=&offset=&limit=`: a list built from the pregenerated columns.
- `GET /api/cards/<_id>`: the rendered card plus its scheduling fields, history, `thinking_time`
  `{average, total}`, and `last_rep_text` / `next_rep_text` (Mnemosyne's interval strings).
- `GET /api/tags`: `[{id, name, count, active}]` (cards, active cards with the tag).
- `GET /api/card_types`: the editable types with their fields.
- `POST /api/cards {card_type_id, fields, tags, grade, force}`: add cards. Returns 409 with the
  duplicates unless `force` is set.
- `POST /api/cards/<_id> {fields, tags}`: edit the card's fact; tags apply to all sister cards.
- `POST /api/cards/<_id>/delete`: delete the fact and all its sister cards.
- `GET /api/activation`: current criterion, saved sets, card type tree and tags, with counts.
- `POST /api/activation/count {deactivated, active, forbidden}`: how many cards would be active.
- `POST /api/activation/apply {data, name}`: make it current and apply it to all cards; `name` is
  the saved set's name when one is loaded. The review queue is rebuilt, keeping the current card
  if it is still active.
- `POST /api/activation/sets {name, data}` (adds, or updates the set with that name),
  `POST /api/activation/sets/<_id> {name}` (renames), `POST /api/activation/sets/<_id>/delete`.
- `GET /api/stats?days=<7|30|90|180|365>&cards=<all|active|tag:name>`: all statistics in one
  response: summary counters (always of all cards); per-day series for the last `days` days
  (index 0 = `days` ago, last = today): `reviews`, `added`, `learned`, `retention`,
  `retention_smoothed` (7-day window), with `added_before` / `learned_before` as bases for
  cumulative lines; `scheduled_future` = today (all due, overdue included) and the next `days`
  days; `grades` (-1..5) and `easiness` (24 bins from 1.3). All but the summary are for the
  `cards` filter (a tag includes its subtags; log rows are matched to cards by id, so those of
  deleted cards count only under `all`).
- `GET /api/settings`: scheduler options, `tag_styles`, `search_engines` (`[{name, url, tags}]`,
  `%s` in the URL = the selected text). `POST /api/settings {scheduler, tag_styles, search_engines}`:
  validated; a scheduler change rebuilds the review queue.
- `GET /api/data`: `{database, media, database_exists, media_exists}`.
  `POST /api/data/select`, `/api/data/move`, `/api/data/import {force}` open a native folder or
  file dialog (or take `path` from the body: tests) and reopen the session: queue, undo history
  and review state start afresh. Select works on `<folder>/mnemosyne.db` (new and empty if
  missing); move refuses a folder that already has data; import is 409 `{cards, path, backup}`
  when the current database has cards and `force` is not set. Errors leave the old location open.
- `POST /api/preview {card_type_id, fields}`: the rendered cards of a fact, nothing saved.
- `POST /api/quit`: close the window (Ctrl+Q); the app then exits.
- `GET /prefs.js`, `POST /api/prefs`: the page's preferences (see Desktop window).
- `GET /media/<path>`: a file from the `<db>_media` folder.

## Desktop window (pywebview)

- The page and the server live and die together: one window, one process, no idle exit.
- `same_origin_only()` refuses host names other than 127.0.0.1/localhost (DNS rebinding) and
  writes whose `Origin` is another site: any page in the user's browser can reach the port.
- `window.open` (word search) opens the system browser: pywebview's default
  `OPEN_EXTERNAL_LINKS_IN_BROWSER`. The page has no pywebview-specific code.
- `text_select=True` (pywebview disables selection by default; word search needs it),
  `private_mode=False` with the WebView2 profile in `%LOCALAPPDATA%\Wnemosyne\webview`.
- The page's preferences (night mode, last card type and tags in the add dialog, statistics modes)
  are in settings.json → `ui`, through `window.prefs` (`GET /prefs.js`, loaded first in `index.html`,
  with the values inlined; `POST /api/prefs {key: value|null}`). Same interface as localStorage,
  which must not be used: it belongs to the origin, and the port changes at each start.
- Under `pythonw` output goes to `%LOCALAPPDATA%\Wnemosyne\wnemosyne.log`. `NO_CONSOLE` is checked before
  `import webview`, which replaces a missing stdout with devnull.
- On this machine the Windows registry maps `.js` to `text/plain`, so app.py fixes the types with
  `mimetypes.add_type` (WebView2 refuses ES modules otherwise).
- Window icon: `static/favicon.ico` (`webview.start(icon=)`), with its own AppUserModelID so that
  the taskbar does not group it with Python. `tools/make_shortcut.py` makes the Start-menu
  shortcut with the same identity (pywin32), so that a pinned button and the window are one.

## Conventions

- Use the system Python 3.13 (`python.exe`), with no virtualenv. The only dependencies are Flask and
  pywebview; pytest is for the tests.
- Run tests: `python -m pytest -q`
- Run: `pythonw app.py` (`python app.py --debug` for a console and the web inspector, F12). The log
  line gives the server's URL, for trying the API with curl while the window is open.
- Files, as Windows apps keep them: settings in `%APPDATA%\Wnemosyne\settings.json`; log and
  WebView2 profile in `%LOCALAPPDATA%\Wnemosyne`; the database wherever `db_path` says (relative:
  to the settings folder). `--config DIR` puts all of it in DIR (tests, trials on a copy).
  The settings page changes `db_path` (select, move, import). On this machine `db_path` is
  `%LOCALAPPDATA%\Wnemosyne\mnemosyne.db`: the database the app used under the hub, moved there
  from `..\apps\hub\data\wnemosyne` in 2026-12.
- Private project: no work tracking.
- Letter shortcuts use `letterKey(e)` (util.js), so that they work in non-Latin layouts.
- Commit each phase. End commit messages with the Co-Authored-By line.

## Plan

- [x] 0. git init, .gitignore
- [x] 1. This spec
- [x] A. Skeleton: app.py, settings + first-run DB copy, static shell, icons, README
- [x] B. DB + SM2 scheduler + review controller port, with pytest (grade transitions, queue stages,
      noise, midnight_UTC/adjusted_now, log row format)
- [x] C. Review UI: keys 0–5, space/enter = show; counters; learn-ahead prompt; media
- [x] D. Browse (read-only): paged table, search, tag filter, sorting, details pane,
      deep link `#/cards/<id>`
- [x] G. Add / edit / delete: cardtypes.py, edit.py with tests (log rows, ids, pregenerated columns,
      tags + criterion, duplicates, queue update), API, editor dialog in the browser and the review
      screen (shortcut E = edit, A = add), delete with confirmation, deep link `#/cards/<id>/edit`
- [x] H. Activate cards page (`#/activate`) with saved sets: click a set to load it, double-click
      to load and apply; changing anything unloads the set (as in Mnemosyne). Ctrl+D anywhere opens a quick
      picker of saved sets (1–9 / arrows + Enter applies)
- [x] E. Statistics (`#/stats`): KPI tiles; schedule (past as recorded + next N days), reviews,
      retention, cards learned and added per day over 7–365 days; grades and easiness for all /
      active / a tag. Hand-written SVG charts with hover tooltips and a table view per chart
- [x] F. Ran under personal-app-hub until 2026-12; then a desktop app (pywebview), without the
      hub. Its database is in `%LOCALAPPDATA%\Wnemosyne` (settings: `db_path`).

### Verification
- `python -m pytest -q` passes.
- Review a few cards in the window. Then check in sqlite that `cards.grade`, `next_rep` and
  `last_rep` changed and that new `log` rows have event_type 9.
- Compare the counters with Mnemosyne 2.9 (`run.bat`) on another copy of the same database.
