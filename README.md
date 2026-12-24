# wnemosyne

Wnemosyne is a port of Mnemosyne 2.x with pywebview interface instead of pyqt. It uses the SM2 scheduler, ported from Mnemosyne 2.9, so the web app and the desktop app
schedule cards the same way.

Why? Because I liked it more, and web interface is easier to customize.

Additional features:
 - Configurable styles per tag: you can now set separate font for your Japanese cards
 - Configurable quick search engines: search selected word in the online dictionaries
 - Night mode in the UI
 - Cumulative plots in the statistics page
 - Can undo grading and card addition

AI use: Wnemosyne is a vibeware (those part of it that was not taken directly from the Mnemosyne)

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
`%LOCALAPPDATA%\Wnemosyne`. The database and its media folder are where Settings → Data says (by
default `mnemosyne.db` in the settings folder; created empty if missing). There you can select
another folder, move the data to a new one, or import a Mnemosyne database: it is copied, so the
desktop Mnemosyne may have it open (the copy gets its last saved state), and the replaced database
is kept as `.bak`. Only one Wnemosyne can run at a time. Selecting a word in a card offers
web searches, which open in the system browser.

See [CLAUDE.md](CLAUDE.md) for the design, scope and plan.

## Keys (review)

| Key | Action |
|---|---|
| Space / Enter | Show answer (or start learning ahead when nothing is due) |
| 0 – 5 | Grade |
| Ctrl+Z / Backspace | Undo grade: show the previous card again and grade it anew (up to 20 back) |
| E | Edit the current card |
| I | Statistics of the current card |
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
