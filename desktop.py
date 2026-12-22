"""WNEMOSYNE in its own desktop window (pywebview), without the hub or a browser.

    pythonw desktop.py              # no console window
    python desktop.py --data DIR    # another data folder

The data folder defaults to the hub's (..\\hub\\data\\wnemosyne), so the window and the hub share
the same database copy and settings. app.py locks the folder: only one of them can have it open.
"""
import argparse
import os
import sys
import threading
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
HUB_DATA = os.path.normpath(os.path.join(HERE, "..", "hub", "data", "wnemosyne"))


def parse_args():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", default=HUB_DATA, help=f"data folder (default: {HUB_DATA})")
    p.add_argument("--debug", action="store_true", help="enable the web inspector (F12)")
    return p.parse_args()


class Api:
    """Called from the page as window.pywebview.api.<name>()."""

    def __init__(self):
        self._window = None         # private: pywebview does not expose _names to the page

    def open_url(self, url):
        """Open a link (e.g. a word search) in the system browser."""
        if str(url).startswith(("http://", "https://")):
            webbrowser.open(url)

    def quit(self):
        self._window.destroy()


def main():
    args = parse_args()
    data = os.path.abspath(args.data)
    os.makedirs(data, exist_ok=True)
    if sys.stdout is None:          # pythonw: no console; keep the output in a log
        sys.stdout = sys.stderr = open(os.path.join(data, "desktop.log"), "a",
                                       encoding="utf-8", buffering=1)
    os.environ["APP_DATA_DIR"] = data

    import webview
    from werkzeug.serving import make_server
    import app

    server = make_server("127.0.0.1", 0, app.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"wnemosyne desktop on {url} (data: {data})", flush=True)

    api = Api()
    api._window = webview.create_window("Wnemosyne", url, js_api=api, width=1200, height=850,
                                        min_size=(700, 500), text_select=True, zoomable=True)
    webview.start(private_mode=False, storage_path=os.path.join(data, "webview"),
                  debug=args.debug)

    # The window is closed. Every change is already committed; wait for a request in flight.
    with app._lock:
        if app._session is not None:
            app._session.close()
    os._exit(0)


if __name__ == "__main__":
    main()
