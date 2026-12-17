import os
import shutil

import pytest

from conftest import CONFIG, SAMPLE_DB, Clock, FakeRng
from wnem import db as ev
from wnem.activation import Activation, from_json, to_json
from wnem.db import ADDED_CRITERION, DELETED_CRITERION
from wnem.db import Database
from wnem.edit import EditError
from wnem.review import SELECT_SHOW, ReviewController
from wnem.scheduler import SM2Scheduler
from test_edit import criterion, log, setup
from test_scheduler import NOW


def cards(builder):
    """Cards: a(ja) 1.1, b(ja, hard) 2.1 + 2.2, c(untagged) 1.1."""
    db, ed, untagged = setup(builder, active={"UNTAGGED"})
    [a] = ed.add("1", {"f": "a", "b": "A"}, ["ja"])
    b1, b2 = ed.add("2", {"f": "b", "b": "B"}, ["ja", "hard"])
    [c] = ed.add("1", {"f": "c", "b": "C"}, [])
    db.commit()
    tag = {n: i for i, n in db.con.execute("select _id, name from tags")}
    return db, Activation(db, clock=Clock(NOW)), tag, (a, b1, b2, c)


def active(db):
    return {r[0] for r in db.con.execute("select _id from cards where active=1")}


def test_apply_active_tags(builder):
    db, act, tag, (a, b1, b2, c) = cards(builder)
    data = [set(), {tag["ja"]}, set()]
    assert act.count(data) == 3
    act.apply(data)
    assert active(db) == {a, b1, b2}
    assert criterion(db) == (set(), {tag["ja"]}, set())
    assert log(db)[-1] == (ev.EDITED_CRITERION, "__DEFAULT__")


def test_apply_forbidden_and_deactivated_views(builder):
    db, act, tag, (a, b1, b2, c) = cards(builder)
    everything = act.tag_ids()
    act.apply([set(), everything, {tag["hard"]}])
    assert active(db) == {a, c}
    act.apply([{("2", "2.2")}, everything, set()])
    assert active(db) == {a, b1, c}
    assert act.count([{("1", "1.1")}, everything, set()]) == 2


def test_empty_sets_rejected(builder):
    db, act, tag, _ = cards(builder)
    with pytest.raises(EditError):
        act.apply([set(), set(), set()])
    with pytest.raises(EditError):
        act.apply([set(), act.tag_ids(), act.tag_ids()])
    all_views = {(t["id"], v["id"]) for t in act.card_types() for v in t["views"]}
    with pytest.raises(EditError):
        act.save_set("x", [all_views, act.tag_ids(), set()])


def test_saved_sets(builder):
    db, act, tag, _ = cards(builder)
    data = [set(), {tag["ja"]}, set()]
    _id = act.save_set("Japanese", data)
    set_id = db.con.execute("select id from criteria where _id=?", (_id,)).fetchone()[0]
    assert len(set_id) == 22 and log(db)[-1] == (ADDED_CRITERION, set_id)
    assert act.save_set("Japanese", [set(), {tag["hard"]}, set()]) == _id      # update
    assert log(db)[-1] == (ev.EDITED_CRITERION, set_id)
    act.apply([set(), {tag["hard"]}, set()], name="Japanese")
    st = act.state()
    assert st["current_name"] == "Japanese"
    assert [(s["name"], s["is_current"]) for s in st["sets"]] == [("Japanese", True)]
    act.rename_set(_id, "Hard ones")
    assert act.state()["sets"][0]["name"] == "Hard ones"
    act.save_set("Other", data)
    with pytest.raises(EditError):
        act.rename_set(_id, "Other")
    act.delete_set(_id)
    assert log(db)[-1] == (DELETED_CRITERION, set_id)
    assert [s["name"] for s in act.state()["sets"]] == ["Other"]
    with pytest.raises(EditError):
        act.delete_set(1)


def test_state_lists_card_types_and_tags(builder):
    db, act, tag, _ = cards(builder)
    st = act.state()
    types = {t["id"]: t for t in st["card_types"]}
    assert [v["count"] for v in types["2"]["views"]] == [1, 1]
    assert types["3"]["views"][0]["count"] == 0
    assert {t["name"]: t["count"] for t in st["tags"]} == \
        {"__UNTAGGED__": 1, "ja": 3, "hard": 2}
    assert from_json(to_json([{("2", "2.2")}, {1, 2}, set()])) == [{("2", "2.2")}, {1, 2}, set()]


def test_review_keeps_current_card_if_still_active(builder):
    db, act, tag, (a, b1, b2, c) = cards(builder)
    rc = ReviewController(db, SM2Scheduler(db, dict(CONFIG), clock=Clock(NOW), rng=FakeRng()))
    current = rc.card._id
    act.apply([set(), act.tag_ids(), set()])
    rc.reset_but_try_to_keep_current_card()
    assert rc.card._id == current and rc.state == SELECT_SHOW
    others = act.tag_ids() - {t for (t,) in db.con.execute(
        "select _tag_id from tags_for_card where _card_id=?", (current,))}
    act.apply([set(), others, set()])
    rc.reset_but_try_to_keep_current_card()
    assert rc.card is None or rc.card._id != current
    assert rc.active_count == len(active(db))


@pytest.mark.skipif(not os.path.exists(SAMPLE_DB), reason="sample database not present")
def test_sample_database_sets_match_stored_active_flags(tmp_path):
    path = str(tmp_path / "sample.db")
    shutil.copyfile(SAMPLE_DB, path)
    db = Database(path)
    act = Activation(db)
    st = act.state()
    assert st["current_name"] == "jap" and [s["name"] for s in st["sets"]] == ["ge", "jap"]
    # Re-applying the current criterion reproduces the stored active flags.
    before = active(db)
    act.apply(from_json(st["current"]), "jap")
    assert active(db) == before
    ge = from_json(next(s for s in st["sets"] if s["name"] == "ge")["data"])
    assert act.count(ge) == 4862
