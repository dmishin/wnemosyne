"""WNEMOSYNE web server: Mnemosyne review, card browser and statistics.

Runs under personal-app-hub (see ..\\hub\\APP_GUIDE.md) or directly:
    python app.py   ->  http://localhost:8080/
"""
import contextlib
import math
import mimetypes
import msvcrt
import os
import threading

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

import hub_client_core as hubapp
from wnem import render
from wnem.activation import Activation, from_json
from wnem.cardtypes import BUILTIN, editable_type
from wnem.db import Database
from wnem.edit import Duplicates, EditError, Editor
from wnem.review import NothingToUndo, ReviewController, StaleCard
from wnem.scheduler import DAY, SM2Scheduler
from wnem.settings import (EDITABLE, Settings, validate_scheduler, validate_search_engines,
                           validate_tag_styles)
from wnem.stats import Stats

# The Windows registry often maps .js to text/plain; browsers then refuse ES modules.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")

app = Flask(__name__, static_folder=STATIC, static_url_path="/static")

_lock = threading.RLock()       # one request at a time touches the database and the queue


class InstanceLocked(Exception):
    pass


def lock_instance(folder):
    """Hold a lock on <data>/instance.lock while the database is open, so that two app processes
    (say the hub's and the desktop window's) never work on the same data folder at once. The OS
    releases it when the process dies."""
    f = open(os.path.join(folder, "instance.lock"), "a+b")
    try:
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        raise InstanceLocked("The database is open in another Wnemosyne instance (the hub's or "
                             "the desktop window). Quit that one first.") from None
    return f


class Session:
    """The open database, the scheduler with its in-memory queue, and the review state."""

    def __init__(self):
        self.settings = Settings()
        self.lock = lock_instance(self.settings.folder)
        try:
            self.db = Database(self.settings.ensure_db(), self.settings["max_ret_reps_since_lapse"])
        except BaseException:
            self.lock.close()
            raise
        self.scheduler = SM2Scheduler(self.db, self.settings)
        self.rc = ReviewController(self.db, self.scheduler, self.settings["machine_id"])

    def close(self):
        self.db.close()
        self.lock.close()


_session = None


def session():
    """Open the database on first use (keeps /health fast). Call with _lock held."""
    global _session
    if _session is None:
        _session = Session()
    return _session


@contextlib.contextmanager
def locked():
    with _lock:
        yield session()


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


@app.after_request
def no_cache_api(resp):
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(Exception)
def api_error(e):
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, InstanceLocked):
        return jsonify(error=str(e)), 409
    if isinstance(e, Duplicates):
        return jsonify(error=str(e), duplicates=e.facts), 409
    if isinstance(e, (EditError, ValueError)):
        return jsonify(error=str(e)), 400
    app.logger.exception("request failed")
    return jsonify(error=f"{type(e).__name__}: {e}"), 500


@app.get("/health")
def health():
    return "ok"


@app.post("/api/quit")
def quit_app():
    """Exit the server. Every change is already committed; under the hub the next
    request starts the app again."""
    def exit_soon():
        with _lock:                 # wait for a request that is writing
            if _session is not None:
                _session.close()
            os._exit(0)
    threading.Timer(0.3, exit_soon).start()
    return jsonify(ok=True)


@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/favicon.ico")
def favicon():
    return send_from_directory(STATIC, "favicon.ico")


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
            last_rep = b.get("last_rep")
            s.rc.grade_answer(int(b["grade"]), b.get("card_id"),
                              None if last_rep is None else int(last_rep))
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


@app.post("/api/review/reset")
def review_reset():
    """Rebuild the queue, e.g. after the database was changed elsewhere."""
    with locked() as s:
        s.rc.forget_undo()
        s.scheduler.reset()
        s.rc.learning_ahead = False
        s.rc.reload_counters()
        s.rc.show_new_question()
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
    db_path = os.path.abspath(st.db_path())
    return {"paths": {"database": db_path, "media": db_path + "_media",
                      "source_db": st.get("source_db"),
                      "settings_file": os.path.abspath(st.path)},
            "scheduler": {k: st.get(k) for k in EDITABLE},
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


if __name__ == "__main__":
    hubapp.utf8_output()
    opts = hubapp.options(600, data_dir=None)  # --port, --idle; data: wnem/settings.py
    print(f"wnemosyne on http://{opts.host}:{opts.port}/ (data: {Settings().folder})", flush=True)
    hubapp.serve(app, opts)
