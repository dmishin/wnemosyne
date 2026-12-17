# WNEMOSYNE

A web port of the PyQt app Mnemosyne 2.9 (spaced repetition flashcards). It works on the **same SQLite
database format**. The UI is rewritten for the browser. The app is a small web server written for
personal-app-hub (`..\personal-app-hub\APP_GUIDE.md`).

## Scope

In scope:
- **Scheduling:** a faithful port of the SM2 scheduler, so the web app and the desktop app agree.
- **Learning:** the review screen with question, show answer, grades 0–5, counters and learn ahead.
- **Viewing cards:** a read-only browser with search, tag filter, sorting and card details.
- **Viewing statistics:** schedule, grades, easiness, cards learned and retention.

Out of scope: adding, editing or deleting cards; card types; activating cards (the existing `cards.active`
is used as is); import and export; sync; plugins; science logs; LaTeX; the pronouncer; configuration
dialogs. Only Mnemosyne features that the UI above needs are ported.

## Reference sources (C:\Users\dim\Prog\mnemosyne-2.9\)

| Piece | Ported from |
|---|---|
| Scheduler | `mnemosyne/libmnemosyne/schedulers/SM2_mnemosyne.py`, `libmnemosyne/scheduler.py` (`midnight_UTC`, `adjusted_now`) |
| Review flow, counters | `libmnemosyne/review_controllers/SM2_controller.py` |
| Queue queries | `libmnemosyne/databases/SQLite.py` (`cards_due_for_ret_rep` … `has_already_warned_today`) |
| Counts, statistics | `libmnemosyne/databases/SQLite_statistics.py`, `libmnemosyne/statistics_pages/*` |
| Log rows | `libmnemosyne/databases/SQLite_logging.py`, `openSM2sync/log_entry.py` (EventTypes) |
| Card types | `libmnemosyne/card_types/front_to_back.py` (1), `both_ways.py` (2), `vocabulary.py` (3) |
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
- Log event types: REPETITION=9, LOADED_DATABASE=4, SAVED_DATABASE=5, ADDED_CARD=6,
  WARNED_TOO_MANY_CARDS=29. A repetition row writes the card's state *after* grading, with
  `object_id = cards.id` (the text id, not `_id`).
- **Never change the schema.** Only the cards' repetition columns are written, plus new `log` rows.
- **Commit after every grade**, because the hub can kill the app at any moment.
- **Never open a database the desktop Mnemosyne has open.** By default the app works on its own copy in
  `APP_DATA_DIR`.

## Architecture

```
app.py              Flask app: routes, bind_address(), IdleExit(600), one global lock around DB/scheduler
broker_client.py    copied from personal-app-hub (do not edit)
wnem/settings.py    APP_DATA_DIR/settings.json: db path, source db, scheduler config (Mnemosyne defaults)
wnem/db.py          sqlite3 access: Card dataclass, queue queries, counters, update card, log rows
wnem/scheduler.py   SM2 port; queue kept in memory (rebuilt after restart, as Mnemosyne does on load)
wnem/review.py      review controller: state EMPTY / SELECT SHOW / SELECT GRADE / SELECT AHEAD, counters
wnem/render.py      question/answer HTML from data_for_fact + fact views; newline→<br>; media src → /media/
wnem/stats.py       statistics as JSON series
static/             index.html + ES modules (app.js router, util.js, review.js, cards.js, stats.js),
                    style.css, icons (made by tools/make_icons.py), manifest.json
tests/              pytest; fixtures use a temp copy of a small generated DB (and the sample DB if present)
```

API:
- `GET /health`
- `GET /api/review`: state, card (question HTML, plus answer HTML once shown) and counters.
  It has no DB side effects; building the queue in memory is allowed.
- `POST /api/review/show`: show the answer, or start learn ahead in the SELECT AHEAD state.
- `POST /api/review/grade {card_id, grade}`: the grade and the next card.
- `GET /api/cards?q=&tag=&sort=&desc=&offset=&limit=`: a list built from the pregenerated columns.
- `GET /api/cards/<_id>`: the rendered card plus its scheduling fields.
- `GET /api/tags`
- `GET /api/stats/<name>`: one of `schedule`, `grades`, `easiness`, `learned`, `added` or `retention`.
- `GET /media/<path>`: a file from the `<db>_media` folder.

## Hub contract (from APP_GUIDE.md)

- Listen on `127.0.0.1:$PORT`. Without the hub the app uses port 8080 (`bind_address()`).
- Data lives in `APP_DATA_DIR`. Without the hub it is `./data`.
- `ready_path = "/health"`. Answer quickly: the database is opened lazily.
- GET must not change anything important, because the hub retries GET once.
- `IdleExit(600)`. The app may be killed at any time, so there is no reliance on exit handlers.
- The hub serves only the icons itself: `static_dir` is the repo root, and `static_paths` lists the exact
  files (`/static/favicon.ico`, `/static/icon.svg`, …), because an exact path maps to `static_dir` + path.
  It does not serve `/static/*`: on this machine the Windows registry maps `.js` to `text/plain`, the
  hub's aiohttp `FileResponse` sends that type, and browsers refuse ES modules sent as `text/plain`.
  The app itself fixes the types with `mimetypes.add_type` in app.py.

## Conventions

- Use the system Python 3.13 (`python.exe`), with no virtualenv. The only dependency is Flask; pytest is
  for the tests.
- Run tests: `python -m pytest -q`
- Run directly: `python app.py`, then open http://localhost:8080/
- Settings: `data/settings.json` (or `APP_DATA_DIR/settings.json`). `source_db` is copied to
  `db_path`, together with its `_media` folder, on the first run if `db_path` does not exist.
- Private project: no work tracking.
- Commit each phase. End commit messages with the Co-Authored-By line.

## Plan

- [x] 0. git init, .gitignore
- [x] 1. This spec
- [x] A. Skeleton: app.py, settings + first-run DB copy, /health, static shell, icons, README
- [x] B. DB + SM2 scheduler + review controller port, with pytest (grade transitions, queue stages,
      noise, midnight_UTC/adjusted_now, log row format)
- [x] C. Review UI: keys 0–5, space/enter = show; counters; learn-ahead prompt; media
- [x] D. Browse (read-only): paged table, search, tag filter, sorting, details pane,
      deep link `#/cards/<id>`
- [ ] E. Statistics: schedule (next 7/30/365 days), grades, easiness histogram, cards learned and
      added per day, retention score per day. Hand-written SVG charts (read the dataviz skill first)
- [x] F. Registered in `..\personal-app-hub\apps.toml` as `[apps.wnemosyne]`. Under the hub the data
      is in `..\personal-app-hub\data\wnemosyne`.

### Verification
- `python -m pytest -q` passes.
- Review a few cards at http://localhost:8080. Then check in sqlite that `cards.grade`, `next_rep` and
  `last_rep` changed and that new `log` rows have event_type 9.
- Compare the counters with Mnemosyne 2.9 (`run.bat`) on another copy of the same database.
- After F: http://wnemosyne.localhost:8000/ starts the app, and the log is `logs/wnemosyne.log`.
