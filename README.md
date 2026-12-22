# wnemosyne

A desktop app for a Mnemosyne 2.x database, written as a web page in a pywebview window: review cards; browse, add, edit and delete them;
choose which cards are active, with saved sets; and see statistics. It uses the SM2 scheduler, ported from Mnemosyne 2.9, so the web app and the desktop app
schedule cards the same way.

## Run

```
pythonw app.py         # the app in its own window, no console
python app.py --debug  # with a console and the web inspector (F12)
python -m pytest -q    # tests
```

The dependencies are Flask and pywebview (`python -m pip install flask pywebview`; on Windows it
uses the built-in WebView2), and pytest for the tests. `python tools/make_shortcut.py` (needs
pywin32) adds "Wnemosyne" to the Start menu, with its icon (`--desktop`: on the desktop); pin it to the
taskbar from there.

The settings are in `%APPDATA%\Wnemosyne\settings.json`; the log and the browser profile in
`%LOCALAPPDATA%\Wnemosyne`. `db_path` in the settings says where the database is (by default
`mnemosyne.db` in the settings folder). If it does not exist, the app copies `source_db` (by
default `C:/Users/dim/Dropbox/Lang/mnemosyne.db`) there, together with its `_media` folder, and
from then on works on that copy. If the desktop Mnemosyne has
the database open, the copy gets its last saved state. To use another database, edit `db_path` or
`source_db` in the settings and restart. Do not point the app at a database that the desktop
Mnemosyne has open. Only one Wnemosyne can run at a time. Selecting a word in a card offers
web searches, which open in the system browser.

See [CLAUDE.md](CLAUDE.md) for the design, scope and plan. [LEAVING_THE_HUB.md](LEAVING_THE_HUB.md) is a
general guide to turning a personal-app-hub app into a desktop app like this one.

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
| Ctrl+Q | Quit |

Letter keys also work with a non-Latin keyboard layout (e.g. Russian): they then go by the
key's position on a QWERTY keyboard.

## License

Wnemosyne is a modified version of parts of [Mnemosyne](https://mnemosyne-proj.org/) 2.9, by
Peter Bienstman, Ed Bartosh and other contributors: ported to a web page in a desktop window by Dmitry Shintyakov, since
December 2026. It is not an official Mnemosyne project release.

Like Mnemosyne, it is under the GNU Affero General Public License v3, with Mnemosyne's extra
provision about its name. See [LICENSE](LICENSE).
