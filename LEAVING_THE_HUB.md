# Leaving the hub: from a hub app to a desktop app

How to turn an app written for the hub ([../hub/APP_GUIDE.md](../hub/APP_GUIDE.md)) into a plain desktop app: the
same Flask server and web page, shown in its own window by [pywebview](https://pywebview.flowrl.com/)
(WebView2 on Windows). The page keeps talking to the server over HTTP, so the API, the static files
and the tests stay as they are. Done first for this app, `app-wnemosyne` (December 2026); its [app.py](app.py) is
the worked example. Then for `app-axvlediani`, `app-comiclib` and `app-medialib`, which share
[desktop.py](../app-comiclib/desktop.py): the code below as a module (folders, settings.json, lock,
window, same-origin check, `window.prefs`). Copy it for the next app.

## When it fits

- The app is something you open, use and close, mostly on its own: a reader, a library, a review tool.
- It does not have to be reachable when its window is closed.

Keep the hub, or run a plain server, for services that other programs call (an MCP server, an
embedder used by other apps) and for apps you want as a browser tab among others.

## What changes

| Hub app | Desktop app |
|---|---|
| The hub starts it on the first request and kills it when it wants | `pythonw app.py` (a shortcut); closing the window exits |
| `PORT` from the hub | A free port, picked at start (`make_server(..., 0, ...)`) |
| `APP_DATA_DIR` holds everything | Settings in `%APPDATA%\<App>\settings.json`; log and WebView2 profile in `%LOCALAPPDATA%\<App>`; the data wherever the settings say |
| Idle exit, quit path, `IdleExit` holds | Nothing: the process lives exactly as long as the window |
| The hub serves `/static/*` | Flask serves it (it does by default with `static_folder`) |
| Log in `hub/logs/<name>.log` | `%LOCALAPPDATA%\<App>\<name>.log` under `pythonw` |
| The page's `localStorage` | `window.prefs`, kept in settings.json (see Gotchas) |
| Tools call `http://<name>.localhost:8000/api/...`, the hub starts the app | The app writes its URL to `<settings>\url`; a tool posts there, or does the work itself when the app is closed |
| `hub_client_core`, `hubapp.toml` | pywebview |

## Steps

1. `python -m pip install pywebview` (Windows needs the WebView2 runtime, which Windows 10/11 have).
2. Replace the `if __name__ == "__main__":` block with a `main()` like the one below.
3. Remove what only the hub needed (next section).
4. Settings and data (see [Files](#files)): move the app's settings file from `hub\data\<name>\`
   to `%APPDATA%\<App>\`, and set the data path in it to the existing data, absolute. The data
   itself need not move. Stop the hub's instance first.
5. Remove `[apps.<name>]` from `hub\apps.toml` and press Reload on the admin page (or
   `POST /api/reload` with the header `X-Hub`).
6. Make a shortcut (below), and update the app's README and CLAUDE.md: entry point, file locations,
   dependencies, no hub contract.

## Files

The usual Windows layout:

- **Settings:** `%APPDATA%\<App>\settings.json` (roams with the user; Mnemosyne itself keeps its
  config in `%APPDATA%\Mnemosyne`). Also the single-instance lock.
- **Log and WebView2 profile:** `%LOCALAPPDATA%\<App>\` (machine-local; the profile is a cache).
- **Data** (databases, libraries, media): wherever a path in the settings points, absolute. That is
  the only place that knows it. By default: the settings folder for small data, or
  `%LOCALAPPDATA%\<App>` for large, machine-local data such as thumbnails and caches (comiclib,
  medialib; their main() writes the default into the settings, so it is visible there).
- `--config DIR` puts all of it into DIR: for tests, and for trying the app on a copy.

## The entry point

```python
import argparse, ctypes, msvcrt, os, sys, threading
from urllib.parse import urlsplit

NO_CONSOLE = sys.stdout is None     # pythonw. Must be checked BEFORE importing webview (see Gotchas).

import webview
from flask import abort, request
from werkzeug.serving import make_server

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ID = "Notes"                        # folder names and the taskbar identity
window = None


@app.before_request
def same_origin_only():
    """Any page in a browser can send requests to 127.0.0.1. Refuse other host names (DNS
    rebinding) and writes from pages of other sites."""
    origin = request.headers.get("Origin")
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost") or \
            request.method != "GET" and origin and urlsplit(origin).netloc != request.host:
        abort(403)


@app.post("/api/quit")                  # if the page has a Quit button or Ctrl+Q
def quit_app():
    threading.Timer(0.1, window.destroy).start()
    return {"ok": True}


def lock_instance(folder):
    """A second start must not open the same data. The OS releases the lock at exit."""
    f = open(os.path.join(folder, "instance.lock"), "a+b")
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def message(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Notes", 0x10)


def main():
    global window
    p = argparse.ArgumentParser()
    p.add_argument("--config", help="settings folder; the log and the profile then go there too")
    p.add_argument("--debug", action="store_true", help="web inspector (F12)")
    args = p.parse_args()
    config = os.path.abspath(args.config or os.path.join(os.environ["APPDATA"], APP_ID))
    local = config if args.config else os.path.join(os.environ["LOCALAPPDATA"], APP_ID)
    os.makedirs(config, exist_ok=True)
    os.makedirs(local, exist_ok=True)
    if NO_CONSOLE:
        sys.stdout = sys.stderr = open(os.path.join(local, "notes.log"), "a", encoding="utf-8",
                                       buffering=1)
    lock = lock_instance(config)
    if lock is None:
        return message("Notes is already running.")
    # Read config/settings.json, open the data it points to, before the window: report
    # failures with message().

    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Notes on {url}", flush=True)
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # own taskbar button
    window = webview.create_window("Notes", url, width=1200, height=850, min_size=(700, 500),
                                   text_select=True, zoomable=True)
    webview.start(private_mode=False, storage_path=os.path.join(local, "webview"),
                  icon=os.path.join(HERE, "static", "favicon.ico"), debug=args.debug)
    # The window is closed: close databases here (under the app's lock, if it has one).
    os._exit(0)                         # do not wait for the server thread or pythonnet


if __name__ == "__main__":
    main()
```

## What to remove

- `import hub_client_core`, `hubapp.options()`, `hubapp.serve()`, `hubapp.utf8_output()` (the log
  file above is UTF-8), `hubapp.toml`, the `/health` route.
- Idle handling: `idle_exit`, `IdleExit`, `with idle:`, `hold()`/`release()`, `at_exit()`. Close
  resources after `webview.start()` returns instead.
- `same_site_writes(app)` from `hub_client_core.web`: replaced by `same_origin_only()` above, which
  also checks the host name. `bad()` and `body()` from `hub_client_core.web` are a few lines each:
  copy them into the app if it uses them.
- `JobRunner`: copy `hub_client_core/jobs.py` into the app without the idle parts (comiclib and
  medialib have `jobs.py`), or use a plain `threading.Thread` and a progress dict that the page
  polls. A job ends when the window closes. To ask first only while a job runs, add a handler to
  `window.events.closing` that returns False to keep the window (`closing()` in comiclib's app.py).
  `confirm_close=True` asks every time.
- Child processes are no longer killed with the app (the hub ran apps in a Job Object): a player
  started with `Popen` keeps playing after the window closes.
- Code that exists because the hub could kill the app under an open page: lazy opening of the
  database to answer `/health` fast, recovery of state the page holds after a restart, "the app has
  quit" screens, `window.close()` tricks. The page and the server now live and die together.
- The PWA files: `manifest.json`, `icon-192.png`, `icon-512.png` and their `<link>` tags. Keep
  `favicon.ico` (window and shortcut icon) and whatever icon the page itself shows.
- Rules from the hub guide that no longer apply: "GET must not change anything" (the hub retried
  GET), "answer `ready_path` within 20 s". Saving data as you go is still right: a crash or Task
  Manager kills the app just the same.

## Gotchas

- **localStorage is lost at every start:** it belongs to the origin, and the origin includes the
  port, which is new at every start. Keep the page's preferences in settings.json instead:
  `GET /prefs.js` returns a classic script that defines `window.prefs` (`getItem`, `setItem`,
  `removeItem`, as localStorage) with the values inlined, and sends changes to `POST /api/prefs`,
  which saves them under `ui`. Load it first in `<head>` (before any script that reads preferences
  before first paint), then replace `localStorage.` with `prefs.` (or `window.prefs.` where a local
  variable is called `prefs`). See `desktop.py`, or `/prefs.js` in this app's app.py.
- **`pythonw` output:** pywebview, when imported, replaces a missing `sys.stdout` with `devnull`.
  Test `sys.stdout is None` before `import webview`, or the log file is never made and errors vanish.
- **Text selection is off by default** in pywebview. Pass `text_select=True`.
- **Private mode is on by default:** localStorage, IndexedDB and cookies are thrown away at exit.
  Pass `private_mode=False` and a `storage_path` in the data folder.
- **New windows go to the system browser:** `window.open()` and links with `target="_blank"` open
  in the default browser (`OPEN_EXTERNAL_LINKS_IN_BROWSER`). Good for external links; internal
  links must not use `_blank`.
- **Downloads are off by default.** For `send_file(..., as_attachment=True)` or `<a download>`, set
  `webview.settings["ALLOW_DOWNLOADS"] = True` before `webview.start()`. Uploads with
  `<input type="file">` work.
- **`window.close()` does nothing.** Quit through the server (`/api/quit` above) or the window's X.
- **JavaScript MIME type:** on this machine the registry maps `.js` to `text/plain`, and WebView2
  refuses ES modules then. Keep `mimetypes.add_type("text/javascript", ".js")` (and `text/css`).
- **Closing takes a few seconds:** WebView2 shuts down slowly; `os._exit(0)` after `webview.start()`
  makes sure nothing else keeps the process alive.
- **Debugging:** `python app.py --debug` keeps a console and opens the web inspector. The log line
  gives the URL, so curl and the tests can talk to the running server; a browser tab on that URL
  works too (with only one instance open on the data).
- WebView2 asks for `/favicon.ico`; a 404 in the log for it is harmless.
- **Cold start** of WebView2 can take several seconds before the page is requested; the window is
  blank until then.

## Shortcut

The window sets its own taskbar identity (`SetCurrentProcessExplicitAppUserModelID(APP_ID)`), so it
does not group with other Python programs. A shortcut must carry the same identity
(`System.AppUserModel.ID`), or a pinned taskbar button and the running window are two buttons.
`WScript.Shell` cannot set it; pywin32 can. Copy [tools/make_shortcut.py](tools/make_shortcut.py), change
`APP_ID` and the names, and run it: it makes a Start-menu shortcut to `pythonw.exe "<app>\app.py"`
with `static\favicon.ico` as icon. Pin it to the taskbar or Start from there.

## Tools that call the app

Scripts that used the hub URL (for example a download tool's hook that adds a file) find the app
through `<settings folder>\url`, which `main()` writes after the server starts and removes at exit.
The instance lock tells whether the app runs: if the script can take the lock, the app is closed,
and the script does the work itself, through the app's own route on Flask's test client, which
gives the same result and output (`tools/add_comic.py` in comiclib, `tools/add_video.py` in medialib).

## Tests

Flask's test client keeps working. Two changes: give the app its settings folder directly instead
of through `APP_DATA_DIR`, and if `main()` opens the database, have the test fixture do the same
(`app.S = app.Session(...)`). The test client's host is `localhost`, which `same_origin_only()`
allows.
