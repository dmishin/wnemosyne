"""Wnemosyne: review, browse, edit and activate the cards of a Mnemosyne 2.x database, in a
desktop window (pywebview). The page talks to this Flask app over HTTP on a free local port.

    pythonw app.py [--config DIR] [--debug]
"""
import argparse
import contextlib
import ctypes
import json
import math
import mimetypes
import msvcrt
import os
import sys
import threading
from urllib.parse import urlsplit

NO_CONSOLE = sys.stdout is None     # pythonw. Checked before pywebview sets it to devnull.

import webview
from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server

from wnem import location, render
from wnem.activation import Activation, from_json
from wnem.cardtypes import BUILTIN, editable_type
from wnem.db import Database
from wnem.edit import Duplicates, EditError, Editor
from wnem.review import NothingToUndo, ReviewController, StaleCard
from wnem.scheduler import DAY, SM2Scheduler
from wnem.settings import (EDITABLE, Settings, validate_scheduler, validate_search_engines,
                           validate_tag_styles)
from wnem.stats import Stats

# The Windows registry often maps .js to text/plain; WebView2 then refuses ES modules.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")

app = Flask(__name__, static_folder=STATIC, static_url_path="/static")


class Session:
    """The open database, the scheduler with its in-memory queue, and the review state."""

    def __init__(self, settings):
        self.settings = settings
        path = settings.db_path()
        if not os.path.exists(path):
            location.create_empty(path)
        self.db = Database(path, settings["max_ret_reps_since_lapse"])
        self.scheduler = SM2Scheduler(self.db, settings)
        self.rc = ReviewController(self.db, self.scheduler, settings["machine_id"])


S = None                        # the Session, opened by main() before the window
window = None
_lock = threading.RLock()       # one request at a time touches the database and the queue


@contextlib.contextmanager
def locked():
    with _lock:
        yield S


@contextlib.contextmanager
def transaction():
    """Locked; commits at the end, or rolls back if the block raises."""
    with locked() as s:
        try:
            yield s
            s.db.commit()
        except BaseException:
            s.db.con.rollback()
            raise


def body():
    return request.get_json(force=True) or {}


@app.before_request
def same_origin_only():
    """Any web page open in a browser can send requests to 127.0.0.1. Refuse other host names
    (DNS rebinding) and writes from pages of other sites."""
    origin = request.headers.get("Origin")
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost") or \
            request.method != "GET" and origin and urlsplit(origin).netloc != request.host:
        abort(403)


@app.errorhandler(Exception)
def api_error(e):
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, Duplicates):
        return jsonify(error=str(e), duplicates=e.facts), 409
    if isinstance(e, (EditError, ValueError)):
        return jsonify(error=str(e)), 400
    app.logger.exception("request failed")
    return jsonify(error=f"{type(e).__name__}: {e}"), 500


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.post("/api/quit")
def quit_app():
    """Ctrl+Q: close the window; main() then closes the database and exits."""
    threading.Timer(0.1, window.destroy).start()
    return jsonify(ok=True)


# window.prefs: what a web page would keep in localStorage, kept in settings.json ("ui") instead.
# localStorage belongs to the origin, which includes the port, and the port changes at each start.
# Same interface as localStorage (string values); changes are sent to the server in order.
PREFS_JS = """window.prefs = (() => {
  const v = %s;
  let pending = null, busy = false;
  const post = (body) => fetch("/api/prefs", {method: "POST", keepalive: true,
    headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  function flush() {
    if (busy || !pending) return;
    const body = pending;
    pending = null;
    busy = true;
    post(body).catch(() => {}).finally(() => { busy = false; flush(); });
  }
  const change = (k, x) => { (pending ||= {})[k] = x; flush(); };
  addEventListener("pagehide", () => { if (pending) { post(pending); pending = null; } });
  return {
    getItem: (k) => Object.hasOwn(v, k) ? v[k] : null,
    setItem(k, x) { x = String(x); if (v[k] !== x) { v[k] = x; change(k, x); } },
    removeItem(k) { if (Object.hasOwn(v, k)) { delete v[k]; change(k, null); } },
  };
})();
"""


@app.get("/prefs.js")
def prefs_js():
    with locked() as s:
        values = json.dumps(s.settings.get("ui") or {}, ensure_ascii=False)
    r = Response(PREFS_JS % values.replace("</", "<\\/"), mimetype="text/javascript")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.post("/api/prefs")
def prefs_set():
    """{key: string, or null to remove}: the page's preferences (theme, last card type, ...)."""
    changes = request.get_json(silent=True)
    if not isinstance(changes, dict):
        abort(400)
    with locked() as s:
        ui = s.settings.setdefault("ui", {})
        for k, v in changes.items():
            if v is None:
                ui.pop(k, None)
            else:
                ui[k] = str(v)
        s.settings.save()
    return jsonify(ok=True)


# Review.

def review_json(s):
    rc, db = s.rc, s.db
    card = None
    if rc.card is not None:
        r = render.render_card(db, rc.card)
        card = {"id": rc.card._id, "question": r["question"],
                "answer": r["answer"] if rc.state == "SELECT GRADE" else None,
                "tags": rc.card.tags, "grade": rc.card.grade, "last_rep": rc.card.last_rep,
                "sister_count": db.sister_count(rc.card._fact_id),
                "fact_view_id": rc.card.fact_view_id}
    scheduled, non_memorised, active = rc.counters()
    messages, s.scheduler.messages[:] = list(s.scheduler.messages), []
    last = rc.last_interval
    return {"state": rc.state, "card": card, "learning_ahead": rc.learning_ahead,
            "counters": {"scheduled": scheduled, "non_memorised": non_memorised,
                         "active": active},
            "last_interval_days": None if last is None else math.ceil(last / DAY),
            "can_undo": rc.can_undo(),
            "messages": messages}


@app.get("/api/review")
def review_get():
    with locked() as s:
        return jsonify(review_json(s))


@app.post("/api/review/show")
def review_show():
    with locked() as s:
        s.rc.show_answer()
        return jsonify(review_json(s))


@app.post("/api/review/grade")
def review_grade():
    b = body()
    with locked() as s:         # grade_answer commits
        try:
            s.rc.grade_answer(int(b["grade"]), b.get("card_id"))
        except StaleCard as e:
            return jsonify(review_json(s) | {"error": str(e)}), 409
        return jsonify(review_json(s))


@app.post("/api/review/undo")
def review_undo():
    """Take back the last grade; the card is shown again with its answer."""
    with locked() as s:         # undo commits
        try:
            s.rc.undo()
        except NothingToUndo as e:
            return jsonify(review_json(s) | {"error": str(e)}), 409
        return jsonify(review_json(s))


# Cards.

@app.get("/api/cards")
def cards_list():
    a = request.args
    with locked() as s:
        total, cards = s.db.card_list(
            q=a.get("q") or "", tag=a.get("tag") or "",
            active=int(a["active"]) if a.get("active") in ("0", "1") else None,
            sort=a.get("sort", "id"), desc=a.get("desc") == "1",
            offset=int(a.get("offset", 0)), limit=min(int(a.get("limit", 100)), 500))
    for c in cards:
        c["question"], c["answer"] = render.one_line(c["question"]), render.one_line(c["answer"])
    return jsonify(total=total, offset=int(a.get("offset", 0)), cards=cards)


@app.get("/api/cards/<int:card_id>")
def card_detail(card_id):
    with locked() as s:
        db = s.db
        card = db.card(card_id)
        if card is None:
            abort(404)
        ct = editable_type(card.card_type_id)
        return jsonify(card.to_dict() | render.render_card(db, card) | {
            "history": db.card_history(card),
            "adjusted_now": s.scheduler.adjusted_now(),
            # The "Current card" statistics page (statistics_pages/current_card.py).
            "next_rep_text": s.scheduler.next_rep_to_interval_string(card.next_rep)
            if card.grade >= 0 else None,
            "last_rep_text": s.scheduler.last_rep_to_interval_string(card.last_rep)
            if card.grade >= 0 else None,
            "thinking_time": db.thinking_time(card),
            "edit_type": ct.to_dict() if ct else None,
            "fields": db.fact_data(card._fact_id),
            "tag_names": db.tag_names_for_card(card_id),
            "sister_count": db.sister_count(card._fact_id)})


def parse_tags(value):
    if isinstance(value, list):
        return [str(t) for t in value]
    return str(value or "").split(",")


@app.get("/api/card_types")
def card_types():
    return jsonify([t.to_dict() for t in BUILTIN.values()])


@app.post("/api/cards")
def card_add():
    b = body()
    with transaction() as s:
        ids = Editor(s.db).add(str(b.get("card_type_id")), b.get("fields") or {},
                               parse_tags(b.get("tags")), int(b.get("grade", -1)),
                               scheduler=s.scheduler, force=bool(b.get("force")))
        s.rc.cards_added()
    return jsonify(ids=ids)


@app.post("/api/cards/<int:card_id>")
def card_edit(card_id):
    b = body()
    with transaction() as s:
        ids = Editor(s.db).edit(card_id, b.get("fields") or {}, parse_tags(b.get("tags")))
        s.rc.cards_edited(ids)
    return jsonify(ids=ids)


@app.post("/api/cards/<int:card_id>/delete")
def card_delete(card_id):
    with transaction() as s:
        ids = Editor(s.db).delete(card_id)
        s.rc.cards_deleted(ids)
    return jsonify(ids=ids)


@app.get("/api/tags")
def tags():
    with locked() as s:
        return jsonify(s.db.tags_with_counts())


# Statistics.

@app.get("/api/stats")
def statistics():
    days = int(request.args.get("days", 30))
    if days not in (7, 30, 90, 180, 365):
        abort(400)
    with locked() as s:
        return jsonify(Stats(s.db, s.scheduler).all(days, request.args.get("cards", "all")))


# Activating cards and saved sets. Each change returns the new activation state.

@app.get("/api/activation")
def activation_state():
    with locked() as s:
        return jsonify(Activation(s.db).state())


@app.post("/api/activation/count")
def activation_count():
    data = from_json(body())
    with locked() as s:
        act = Activation(s.db)
        return jsonify(count=act.count(data), empty=act.is_empty(data))


@app.post("/api/activation/apply")
def activation_apply():
    b = body()
    with transaction() as s:
        act = Activation(s.db)
        act.apply(from_json(b.get("data") or {}), str(b.get("name") or ""))
        s.rc.reset_but_try_to_keep_current_card()
        return jsonify(act.state())


@app.post("/api/activation/sets")
def activation_save_set():
    b = body()
    with transaction() as s:
        act = Activation(s.db)
        act.save_set(str(b.get("name") or ""), from_json(b.get("data") or {}))
        return jsonify(act.state())


@app.post("/api/activation/sets/<int:set_id>")
def activation_rename_set(set_id):
    b = body()
    with transaction() as s:
        act = Activation(s.db)
        act.rename_set(set_id, str(b.get("name") or ""))
        return jsonify(act.state())


@app.post("/api/activation/sets/<int:set_id>/delete")
def activation_delete_set(set_id):
    with transaction() as s:
        act = Activation(s.db)
        act.delete_set(set_id)
        return jsonify(act.state())


# Settings.

def settings_json(st):
    return {"scheduler": {k: st.get(k) for k in EDITABLE},
            "tag_styles": st.get("tag_styles") or {},
            "search_engines": st.get("search_engines") or []}


@app.get("/api/settings")
def settings_get():
    with locked() as s:
        return jsonify(settings_json(s.settings))


@app.post("/api/settings")
def settings_set():
    b = body()
    sched = validate_scheduler(b.get("scheduler") or {})
    styles = validate_tag_styles(b["tag_styles"]) if "tag_styles" in b else None
    engines = validate_search_engines(b["search_engines"]) if "search_engines" in b else None
    with locked() as s:
        st = s.settings
        changed = {k: v for k, v in sched.items() if st.get(k) != v}
        st.update(changed)
        if styles is not None:
            st["tag_styles"] = styles
        if engines is not None:
            st["search_engines"] = engines
        st.save()
        if changed:             # the scheduler reads the settings; rebuild its queue
            s.rc.reset_but_try_to_keep_current_card()
        return jsonify(settings_json(st))


# Data location: the database file and its media folder.

def data_json(st):
    db_path = os.path.abspath(st.db_path())
    return {"database": db_path, "media": location.media_dir(db_path),
            "database_exists": os.path.isfile(db_path),
            "media_exists": os.path.isdir(location.media_dir(db_path))}


@app.get("/api/data")
def data_get():
    with locked() as s:
        return jsonify(data_json(s.settings))


def ask_path(kind, start):
    """The path in the request body (tests), else one from a native dialog; None if cancelled.
    Called without the lock: the dialog waits for the user."""
    if body().get("path"):
        return str(body()["path"])
    if kind == "folder":
        r = window.create_file_dialog(webview.FileDialog.FOLDER, directory=start)
    else:
        r = window.create_file_dialog(webview.FileDialog.OPEN, directory=start,
                                      file_types=("Mnemosyne database (*.db)", "All files (*.*)"))
    return r[0] if r else None


def reopen(change):
    """Close the database, run change(settings) (it may move files and change db_path), and open
    a new Session on the result: queue, undo history and review state start afresh. If that
    fails, the previous location is opened again and the error is raised."""
    global S
    with _lock:
        st = S.settings
        old = st["db_path"]
        S.db.close()
        try:
            change(st)
            S = Session(st)
        except BaseException:
            if st["db_path"] != old:
                st["db_path"] = old
                st.save()
            S = Session(st)
            raise
        return data_json(st)


def current_folder():
    with locked() as s:
        return os.path.dirname(os.path.abspath(s.settings.db_path()))


@app.post("/api/data/select")
def data_select():
    """Work on <folder>/mnemosyne.db; a new empty database if there is none."""
    folder = ask_path("folder", current_folder())
    if not folder:
        return jsonify(cancelled=True)
    return jsonify(reopen(lambda st: st.set_location(folder)))


@app.post("/api/data/move")
def data_move():
    """Move the database and its media folder to another folder."""
    with locked() as s:
        if not os.path.isfile(s.settings.db_path()):
            raise ValueError("There is no database to move.")
    folder = ask_path("folder", current_folder())
    if not folder:
        return jsonify(cancelled=True)

    def move(st):
        new = location.move_data(os.path.abspath(st.db_path()), folder)
        st.set_location(os.path.dirname(new))
    return jsonify(reopen(move))


@app.post("/api/data/import")
def data_import():
    """Replace the database with a copy of a Mnemosyne database (and its media); the current
    one is kept as .bak. 409 with the card count if it has cards and force is not set."""
    src = ask_path("file", current_folder())
    if not src:
        return jsonify(cancelled=True)
    location.check_sqlite_file(src)
    with locked() as s:
        cards = s.db.con.execute("select count() from cards").fetchone()[0]
    if cards and not body().get("force"):
        return jsonify(cards=cards, path=src,
                       backup=location.backup_path(os.path.abspath(S.settings.db_path()))), 409
    return jsonify(reopen(lambda st: location.import_db(src, os.path.abspath(st.db_path()))))


@app.post("/api/preview")
def preview():
    """Render the cards a fact would make, without saving anything."""
    b = body()
    ct = editable_type(str(b.get("card_type_id") or ""))
    if ct is None:
        raise EditError("This card type cannot be previewed.")
    data = {k: str(v) for k, v in (b.get("fields") or {}).items() if str(v).strip()}
    return jsonify([{"view": v.name, "question": render.body(data, v.q_keys),
                     "answer": render.body(data, v.a_keys)} for v in ct.views])


@app.get("/media/<path:path>")
def media(path):
    with locked() as s:
        folder = s.db.media_dir()
    return send_from_directory(folder, path)


def lock_instance(folder):
    """Lock <data>/instance.lock, so that a second start does not open the same database.
    The OS releases the lock when the process ends. Returns the open file, or None."""
    f = open(os.path.join(folder, "instance.lock"), "a+b")
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        return f
    except OSError:
        f.close()
        return None


def message(text):
    ctypes.windll.user32.MessageBoxW(None, text, "Wnemosyne", 0x10)


APP_ID = "Wnemosyne"            # folder names, and the taskbar identity (tools/make_shortcut.py)


def main():
    global S, window
    p = argparse.ArgumentParser(description="Wnemosyne in a desktop window.")
    p.add_argument("--config", help=r"settings folder (default: %%APPDATA%%\Wnemosyne); "
                   "the log and the browser profile then go there too")
    p.add_argument("--debug", action="store_true", help="web inspector (F12), log to console")
    args = p.parse_args()
    # Settings roam with the user; the log and the WebView2 profile are local. The database
    # is wherever settings.json says (db_path).
    config = os.path.abspath(args.config or os.path.join(os.environ["APPDATA"], APP_ID))
    local = config if args.config else os.path.join(os.environ["LOCALAPPDATA"], APP_ID)
    os.makedirs(config, exist_ok=True)
    os.makedirs(local, exist_ok=True)
    if NO_CONSOLE:
        sys.stdout = sys.stderr = open(os.path.join(local, "wnemosyne.log"), "a",
                                       encoding="utf-8", buffering=1)
    lock = lock_instance(config)
    if lock is None:
        return message("Wnemosyne is already running.")
    try:
        settings = Settings(config)
        S = Session(settings)
    except Exception as e:
        return message(f"Cannot open the database:\n\n{e}")

    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Wnemosyne on {url} (settings: {settings.path}, database: {settings.db_path()})",
          flush=True)
    # Own taskbar button and icon, not Python's.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    window = webview.create_window("Wnemosyne", url,
                                   width=1200, height=850, min_size=(700, 500),
                                   text_select=True, zoomable=True)
    webview.start(private_mode=False, storage_path=os.path.join(local, "webview"),
                  icon=os.path.join(STATIC, "favicon.ico"), debug=args.debug)
    with _lock:                     # let a request in progress finish; all is committed
        S.db.close()
    os._exit(0)                     # do not wait for the server thread or pythonnet


if __name__ == "__main__":
    main()
