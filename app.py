"""WNEMOSYNE web server: Mnemosyne review, card browser and statistics.

Runs under personal-app-hub (see ..\\personal-app-hub\\APP_GUIDE.md) or directly:
    python app.py   ->  http://localhost:8080/
"""
import html
import math
import mimetypes
import os
import re
import threading

from flask import Flask, abort, jsonify, request, send_from_directory

from broker_client import IdleExit, bind_address
from wnem import render
from wnem.cardtypes import BUILTIN, editable_type
from wnem.activation import Activation, from_json
from wnem.edit import Duplicates, EditError, Editor
from wnem.db import Database
from wnem.review import ReviewController, StaleCard
from wnem.scheduler import DAY, SM2Scheduler
from wnem.settings import Settings, EDITABLE, validate_scheduler, validate_tag_styles
from wnem.stats import Stats

# The Windows registry often maps .js to text/plain; browsers then refuse ES modules.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")

app = Flask(__name__, static_folder=STATIC, static_url_path="/static")
app.wsgi_app = IdleExit(600).wsgi(app.wsgi_app)

_lock = threading.RLock()
_state = {}


def state():
    """Open the database and create the scheduler on first use (keeps /health fast)."""
    if "rc" not in _state:
        settings = Settings()
        db = Database(settings.ensure_db(), settings["max_ret_reps_since_lapse"])
        scheduler = SM2Scheduler(db, settings)
        _state.update(settings=settings, db=db, scheduler=scheduler,
                      rc=ReviewController(db, scheduler, settings["machine_id"]))
    return _state


@app.after_request
def no_cache_api(resp):
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.errorhandler(Exception)
def api_error(e):
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e
    if isinstance(e, EditError):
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
            if "db" in _state:
                _state["db"].close()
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

def review_json():
    s = state()
    rc, db, sch = s["rc"], s["db"], s["scheduler"]
    card = None
    if rc.card is not None:
        r = render.render_card(db, rc.card)
        card = {"id": rc.card._id, "question": r["question"],
                "answer": r["answer"] if rc.state == "SELECT GRADE" else None,
                "tags": rc.card.tags, "grade": rc.card.grade,
                "sister_count": db.con.execute("select count() from cards where _fact_id=?",
                                               (rc.card._fact_id,)).fetchone()[0],
                "fact_view_id": rc.card.fact_view_id}
    scheduled, non_memorised, active = rc.counters()
    messages, sch.messages[:] = list(sch.messages), []
    last = rc.last_interval
    return {"state": rc.state, "card": card, "learning_ahead": rc.learning_ahead,
            "counters": {"scheduled": scheduled, "non_memorised": non_memorised,
                         "active": active},
            "last_interval_days": None if last is None else math.ceil(last / DAY),
            "messages": messages}


@app.get("/api/review")
def review_get():
    with _lock:
        return jsonify(review_json())


@app.post("/api/review/show")
def review_show():
    with _lock:
        state()["rc"].show_answer()
        return jsonify(review_json())


@app.post("/api/review/grade")
def review_grade():
    body = request.get_json(force=True)
    with _lock:
        try:
            state()["rc"].grade_answer(int(body["grade"]), body.get("card_id"))
        except StaleCard as e:
            return jsonify(review_json() | {"error": str(e)}), 409
        return jsonify(review_json())


@app.post("/api/review/reset")
def review_reset():
    """Rebuild the queue, e.g. after the database was changed elsewhere."""
    with _lock:
        s = state()
        s["scheduler"].reset()
        s["rc"].learning_ahead = False
        s["rc"].reload_counters()
        s["rc"].show_new_question()
        return jsonify(review_json())


# Cards.

SORTS = {"question": "question", "answer": "answer", "tags": "tags", "grade": "grade",
         "next_rep": "next_rep", "last_rep": "last_rep", "easiness": "easiness",
         "lapses": "lapses", "reps": "acq_reps + ret_reps", "created": "creation_time",
         "id": "_id"}


@app.get("/api/cards")
def cards_list():
    a = request.args
    where, args = [], []
    for word in (a.get("q") or "").split():
        where.append("(question like ? or answer like ? or tags like ?)")
        args += [f"%{word}%"] * 3
    if a.get("tag"):
        where.append("""_id in (select _card_id from tags_for_card join tags
                        on tags._id = tags_for_card._tag_id where tags.name = ?)""")
        args.append(a["tag"])
    if a.get("active") in ("0", "1"):
        where.append("active = ?")
        args.append(int(a["active"]))
    sql_where = ("where " + " and ".join(where)) if where else ""
    order = SORTS.get(a.get("sort", "id"), "_id") + (" desc" if a.get("desc") == "1" else "")
    limit = min(int(a.get("limit", 100)), 500)
    offset = int(a.get("offset", 0))
    with _lock:
        db = state()["db"]
        total = db.con.execute(f"select count() from cards {sql_where}", args).fetchone()[0]
        rows = db.con.execute(
            f"""select _id, question, answer, tags, grade, next_rep, last_rep, easiness,
            acq_reps + ret_reps, lapses, active from cards {sql_where}
            order by {order}, _id limit ? offset ?""", args + [limit, offset]).fetchall()
    keys = ["id", "question", "answer", "tags", "grade", "next_rep", "last_rep",
            "easiness", "reps", "lapses", "active"]
    cards = [dict(zip(keys, r)) for r in rows]
    for c in cards:
        c["question"], c["answer"] = plain(c["question"]), plain(c["answer"])
    return jsonify(total=total, offset=offset, cards=cards)


_TAG_RE = re.compile(r"<[^>]*>")


def plain(text):
    """One-line text for the card list: pregenerated columns may hold HTML."""
    return html.unescape(_TAG_RE.sub(" ", text or "")).replace("\n", " ").strip()


@app.get("/api/cards/<int:card_id>")
def card_detail(card_id):
    with _lock:
        s = state()
        db = s["db"]
        card = db.card(card_id)
        if card is None:
            abort(404)
        history = db.con.execute(
            """select timestamp, grade, easiness, scheduled_interval, actual_interval,
            thinking_time, next_rep from log where event_type=9 and object_id=?
            order by timestamp""", (card.id,)).fetchall()
        result = card.to_dict() | render.render_card(db, card)
        result["history"] = [dict(zip(["timestamp", "grade", "easiness", "scheduled_interval",
                                       "actual_interval", "thinking_time", "next_rep"], h))
                             for h in history]
        result["adjusted_now"] = s["scheduler"].adjusted_now()
        ct = editable_type(card.card_type_id)
        result["edit_type"] = ct.to_dict() if ct else None
        result["fields"] = db.fact_data(card._fact_id)
        result["tag_names"] = [n for (n,) in db.con.execute(
            """select name from tags join tags_for_card on tags._id = tags_for_card._tag_id
            where _card_id=? and name != '__UNTAGGED__' order by name""", (card_id,))]
        result["sister_count"] = db.con.execute(
            "select count() from cards where _fact_id=?", (card._fact_id,)).fetchone()[0]
    return jsonify(result)


# Adding, editing and deleting.

def parse_tags(value):
    if isinstance(value, list):
        return [str(t) for t in value]
    return [t for t in str(value or "").split(",")]


def modify(action, cls=Editor):
    """Run action(editor, state) in one transaction; commit or roll back."""
    with _lock:
        s = state()
        db = s["db"]
        try:
            result = action(cls(db), s)
            db.commit()
        except Duplicates as e:
            db.con.rollback()
            return jsonify(error=str(e), duplicates=e.facts), 409
        except EditError as e:
            db.con.rollback()
            return jsonify(error=str(e)), 400
        except Exception:
            db.con.rollback()
            raise
        return jsonify(result)


@app.get("/api/card_types")
def card_types():
    return jsonify([t.to_dict() for t in BUILTIN.values()])


@app.post("/api/cards")
def card_add():
    body = request.get_json(force=True)

    def action(ed, s):
        ids = ed.add(str(body.get("card_type_id")), body.get("fields") or {},
                     parse_tags(body.get("tags")), int(body.get("grade", -1)),
                     scheduler=s["scheduler"], force=bool(body.get("force")))
        s["rc"].cards_added()
        return {"ids": ids}
    return modify(action)


@app.post("/api/cards/<int:card_id>")
def card_edit(card_id):
    body = request.get_json(force=True)

    def action(ed, s):
        ids = ed.edit(card_id, body.get("fields") or {}, parse_tags(body.get("tags")))
        s["rc"].cards_edited(ids)
        return {"ids": ids}
    return modify(action)


@app.post("/api/cards/<int:card_id>/delete")
def card_delete(card_id):
    def action(ed, s):
        ids = ed.delete(card_id)
        s["rc"].cards_deleted(ids)
        return {"ids": ids}
    return modify(action)


@app.get("/api/tags")
def tags():
    with _lock:
        rows = state()["db"].con.execute(
            """select tags.name, count(tags_for_card._card_id) from tags
            left join tags_for_card on tags._id = tags_for_card._tag_id
            where tags.name != '__UNTAGGED__' group by tags._id order by tags.name""").fetchall()
    return jsonify([{"name": n, "count": c} for n, c in rows])


# Statistics.

@app.get("/api/stats")
def statistics():
    days = int(request.args.get("days", 30))
    if days not in (7, 30, 90, 180, 365):
        abort(400)
    cards = request.args.get("cards", "all")
    with _lock:
        s = state()
        return jsonify(Stats(s["db"], s["scheduler"]).all(days, cards))


# Activating cards and saved sets.

@app.get("/api/activation")
def activation_state():
    with _lock:
        return jsonify(Activation(state()["db"]).state())


@app.post("/api/activation/count")
def activation_count():
    body = request.get_json(force=True)
    with _lock:
        act = Activation(state()["db"])
        data = from_json(body)
        return jsonify(count=act.count(data), empty=act.is_empty(data))


@app.post("/api/activation/apply")
def activation_apply():
    body = request.get_json(force=True)

    def action(act, s):
        act.apply(from_json(body.get("data") or {}), str(body.get("name") or ""))
        s["rc"].reset_but_try_to_keep_current_card()
        return act.state()
    return modify(action, Activation)


@app.post("/api/activation/sets")
def activation_save_set():
    body = request.get_json(force=True)

    def action(act, s):
        act.save_set(str(body.get("name") or ""), from_json(body.get("data") or {}))
        return act.state()
    return modify(action, Activation)


@app.post("/api/activation/sets/<int:set_id>")
def activation_rename_set(set_id):
    body = request.get_json(force=True)

    def action(act, s):
        act.rename_set(set_id, str(body.get("name") or ""))
        return act.state()
    return modify(action, Activation)


@app.post("/api/activation/sets/<int:set_id>/delete")
def activation_delete_set(set_id):
    def action(act, s):
        act.delete_set(set_id)
        return act.state()
    return modify(action, Activation)


# Settings.

def settings_json(s):
    st = s["settings"]
    db_path = os.path.abspath(st.db_path())
    return {"paths": {"database": db_path, "media": db_path + "_media",
                      "source_db": st.get("source_db"),
                      "settings_file": os.path.abspath(st.path)},
            "scheduler": {k: st.get(k) for k in EDITABLE},
            "tag_styles": st.get("tag_styles") or {}}


@app.get("/api/settings")
def settings_get():
    with _lock:
        return jsonify(settings_json(state()))


@app.post("/api/settings")
def settings_set():
    body = request.get_json(force=True)
    with _lock:
        s = state()
        try:
            sched = validate_scheduler(body.get("scheduler") or {})
            styles = validate_tag_styles(body["tag_styles"]) if "tag_styles" in body else None
        except ValueError as e:
            return jsonify(error=str(e)), 400
        st = s["settings"]
        changed = {k: v for k, v in sched.items() if st.get(k) != v}
        st.update(changed)
        if styles is not None:
            st["tag_styles"] = styles
        st.save()
        if changed:             # the scheduler reads the settings; rebuild its queue
            s["rc"].reset_but_try_to_keep_current_card()
        return jsonify(settings_json(s))


@app.post("/api/preview")
def preview():
    """Render the cards a fact would make, without saving anything."""
    body = request.get_json(force=True)
    ct = editable_type(str(body.get("card_type_id") or ""))
    if ct is None:
        return jsonify(error="This card type cannot be previewed."), 400
    data = {k: str(v) for k, v in (body.get("fields") or {}).items() if str(v).strip()}
    return jsonify([{"view": v.name, "question": render.body(data, v.q_keys),
                     "answer": render.body(data, v.a_keys)} for v in ct.views])


@app.get("/media/<path:path>")
def media(path):
    with _lock:
        folder = state()["db"].media_dir()
    return send_from_directory(folder, path)


if __name__ == "__main__":
    host, port = bind_address()
    print(f"wnemosyne on http://{host}:{port}/ (data: {Settings().folder})", flush=True)
    app.run(host=host, port=port, threaded=True)
