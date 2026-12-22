# wnemosyne

A web front end for a Mnemosyne 2.x database: review cards; browse, add, edit and delete them;
choose which cards are active, with saved sets; and see statistics. It uses the SM2 scheduler, ported from Mnemosyne 2.9, so the web app and the desktop app
schedule cards the same way.

## Run

```
python app.py          # http://localhost:8080/
python -m pytest -q    # tests
```

The dependencies are Flask and the hub's client library (`python -m pip install -e ../hubapp-core`), and pytest for the tests.

On the first run the app creates `data/settings.json`. It copies `source_db` (by default
`C:/Users/dim/Dropbox/Lang/mnemosyne.db`), together with its `_media` folder, to
`data/mnemosyne.db`, and from then on works on that copy. If the desktop app has the database
open, the copy gets its last saved state. To use another database, edit `db_path`
or `source_db` in the settings and restart. Do not point the app at a database that the desktop
Mnemosyne has open.

Under personal-app-hub, the data folder is `APP_DATA_DIR`. See [CLAUDE.md](CLAUDE.md) for the
design, scope and plan.

## Desktop window

```
pythonw desktop.py     # the app in its own window (pywebview), no console, no browser
```

It needs `python -m pip install pywebview` (on Windows it uses the built-in WebView2). The window
uses the hub's data folder, `..\hub\data\wnemosyne`, so it shares the database copy and settings
with the hub (`--data DIR` for another folder). Only one of them can have the database open: the
other one reports "open in another Wnemosyne instance" until the first is quit (Ctrl+Q in the
window, Stop in the hub). Word search opens the system browser. For a shortcut, point it at
`pythonw.exe "<this folder>\desktop.py"`.

## Keys (review)

| Key | Action |
|---|---|
| Space / Enter | Show answer (or start learning ahead when nothing is due) |
| 0 – 5 | Grade |
| Ctrl+Z / Backspace | Undo grade: show the previous card again and grade it anew (up to 20 back) |
| E | Edit the current card |
| A | Add cards (anywhere) |
| Ctrl+Enter | Save in the add/edit dialog |
| Ctrl+D | Activate a saved set: ↑/↓ or 1–9, then Enter |
| Ctrl+P | Preview in the add/edit dialog |
| Ctrl+Q | Quit: stop the server and close the window |

Letter keys also work with a non-Latin keyboard layout (e.g. Russian): they then go by the
key's position on a QWERTY keyboard.

## License

Wnemosyne is a modified version of parts of [Mnemosyne](https://mnemosyne-proj.org/) 2.9, by
Peter Bienstman, Ed Bartosh and other contributors: ported to a web app by Dmitry Shintyakov, since
December 2026. It is not an official Mnemosyne project release.

Like Mnemosyne, it is under the GNU Affero General Public License v3, with Mnemosyne's extra
provision about its name. See [LICENSE](LICENSE).
