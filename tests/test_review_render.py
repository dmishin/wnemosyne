import os
import shutil

import pytest

from conftest import CONFIG, SAMPLE_DB, Clock, FakeRng
from wnem import render
from wnem.db import Database
from wnem.review import (SELECT_AHEAD, SELECT_GRADE, SELECT_SHOW, NothingToUndo,
                         ReviewController, StaleCard)
from wnem.scheduler import SM2Scheduler
from test_scheduler import NOW


def controller(db, now=NOW):
    s = SM2Scheduler(db, dict(CONFIG), clock=Clock(now), rng=FakeRng())
    return ReviewController(db, s, machine_id="test-machine")


def test_review_flow_commits(builder):
    for i in range(4):
        builder.card(builder.fact(f=f"q{i}", b=f"a{i}"))
    db = builder.done()
    rc = controller(db)
    assert rc.state == SELECT_SHOW
    first = rc.card
    rc.show_answer()
    assert rc.state == SELECT_GRADE
    rc.grade_answer(5, first._id)
    assert rc.state == SELECT_SHOW and rc.card._id != first._id
    assert rc.counters() == (0, 3, 4)
    # Persisted: another connection sees it.
    other = Database(db.path)
    assert other.card(first._id).grade == 5
    assert other.con.execute("select count() from log where event_type=9").fetchone()[0] == 1
    assert other.con.execute("select object_id from log where event_type=4").fetchone()[0] \
        == "test-machine"


def test_stale_card_rejected(builder):
    builder.card(builder.fact(f="q"))
    builder.card(builder.fact(f="r"))
    rc = controller(builder.done())
    with pytest.raises(StaleCard):
        rc.grade_answer(3, card_id=rc.card._id + 1000)


def other_card(db, rc):
    """An active card that is not the controller's current card."""
    (_id,) = db.con.execute("select _id from cards where _id<>? and active=1 limit 1",
                            (rc.card._id,)).fetchone()
    return db.card(_id)


def test_grade_after_restart_adopts_client_card(builder):
    for i in range(5):
        builder.card(builder.fact(f=f"q{i}"))
    db = builder.done()
    rc = controller(db)              # the restarted process, with its own current card
    current = rc.card
    shown = other_card(db, rc)       # the card the stale page still shows
    rc.show_answer()
    before = db.con.execute("select count() from log where event_type=9").fetchone()[0]
    rc.grade_answer(4, shown._id, shown.last_rep)
    assert db.card(shown._id).grade == 4
    assert db.card(current._id).grade == -1
    assert db.con.execute("select count() from log where event_type=9").fetchone()[0] \
        == before + 1
    assert rc.card._id == current._id and rc.state == SELECT_SHOW   # not lost: comes next
    # The same stale request again: the card was graded since, so it is refused.
    with pytest.raises(StaleCard):
        rc.grade_answer(4, shown._id, shown.last_rep)


def test_adopt_refused(builder):
    builder.card(builder.fact(f="q"))
    builder.card(builder.fact(f="r"))
    db = builder.done()
    rc = controller(db)
    target = other_card(db, rc)
    with pytest.raises(StaleCard):          # no last_rep: old client
        rc.grade_answer(3, target._id)
    with pytest.raises(StaleCard):          # nonexistent
        rc.grade_answer(3, 99999, 0)
    db.con.execute("update cards set active=0 where _id=?", (target._id,))
    with pytest.raises(StaleCard):          # inactive
        rc.grade_answer(3, target._id, target.last_rep)


def test_learn_ahead_state(builder):
    from test_scheduler import utc_midnight
    builder.card(builder.fact(f="q"), grade=4, next_rep=utc_midnight(2026, 6, 20),
                 last_rep=NOW - DAY_, ret_reps=1)
    rc = controller(builder.done())
    assert rc.state == SELECT_AHEAD and rc.card is None
    rc.show_answer()
    assert rc.state == SELECT_SHOW and rc.card is not None


DAY_ = 86400


def test_render_views(builder):
    f = builder.fact(f="front\nline", b='<img src="pic.jpg">')
    c1 = builder.card(f, "2.1")
    c2 = builder.card(f, "2.2")
    db = builder.done()
    r1 = render.render_card(db, db.card(c1))
    assert "front<br>line" in r1["question"]
    assert 'src="/media/pic.jpg"' in r1["answer"]
    r2 = render.render_card(db, db.card(c2))
    assert "pic.jpg" in r2["question"] and "front" in r2["answer"]


def test_escape_to_html():
    assert render.escape_to_html("a < b") == "a &lt; b"
    assert render.escape_to_html("<b>x</b>\ny") == "<b>x</b><br>y"
    assert render.escape_to_html("<table>\n<tr></tr></table>\n") == \
        "<table>\n<tr></tr></table><br>"


def test_expand_paths_keeps_absolute():
    assert render.expand_paths('<img src="http://x/a.png">') == '<img src="http://x/a.png">'
    assert render.expand_paths('<audio src="s/a b#1.mp3">') == \
        '<audio src="/media/s/a b%231.mp3">'


@pytest.mark.skipif(not os.path.exists(SAMPLE_DB), reason="sample database not present")
def test_sample_database_smoke(tmp_path):
    path = str(tmp_path / "sample.db")
    shutil.copyfile(SAMPLE_DB, path)
    db = Database(path)
    import time
    s = SM2Scheduler(db, dict(CONFIG), clock=time.time)
    rc = ReviewController(db, s)
    expected = db.con.execute("select count() from cards where active=1").fetchone()[0]
    assert rc.active_count == expected
    for _ in range(30):
        if rc.card is None:
            break
        render.render_card(db, rc.card)
        rc.show_answer()
        rc.grade_answer(4, rc.card._id)
    assert db.con.execute("select count() from cards where grade<-1").fetchone()[0] == 0


def log_count(db):
    return db.con.execute("select count() from log").fetchone()[0]


def test_undo_restores_card_log_and_queue(builder):
    for i in range(6):
        builder.card(builder.fact(f=f"q{i}"))
    db = builder.done()
    rc = controller(db)
    assert not rc.can_undo()
    first = rc.card
    before_row = db.card(first._id)
    logs, counters = log_count(db), rc.counters()
    rc.show_answer()
    rc.grade_answer(4, first._id)
    second = rc.card
    assert rc.can_undo() and log_count(db) == logs + 1
    rc.undo()
    assert rc.card._id == first._id and rc.state == SELECT_GRADE
    assert Database(db.path).card(first._id) == before_row      # committed
    assert log_count(db) == logs and rc.counters() == counters
    rc.grade_answer(2, first._id)                                 # re-rate
    assert db.card(first._id).grade == 2
    assert rc.card._id == second._id                              # same queue order
    assert log_count(db) == logs + 1


def test_undo_several_and_forget(builder):
    for i in range(6):
        builder.card(builder.fact(f=f"q{i}"))
    db = builder.done()
    rc = controller(db)
    ids = []
    for _ in range(3):
        ids.append(rc.card._id)
        rc.grade_answer(5, rc.card._id)
    for _id in reversed(ids):
        assert rc.undo()._id == _id
    assert all(db.card(_id).grade == -1 for _id in ids)
    with pytest.raises(NothingToUndo):
        rc.undo()
    rc.grade_answer(5, rc.card._id)
    rc.cards_added()
    with pytest.raises(NothingToUndo):
        rc.undo()


def test_undo_refused_if_card_changed(builder):
    for i in range(4):
        builder.card(builder.fact(f=f"q{i}"))
    db = builder.done()
    rc = controller(db)
    graded = rc.grade_answer(5, rc.card._id)
    db.con.execute("update cards set grade=1 where _id=?", (graded._id,))
    with pytest.raises(NothingToUndo):
        rc.undo()
    assert db.card(graded._id).grade == 1 and not rc.can_undo()
