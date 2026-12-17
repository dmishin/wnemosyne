import pytest

from conftest import CONFIG, Clock, FakeRng
from wnem import db as ev
from wnem.edit import (ALPHABET, Duplicates, EditError, Editor, numeric_string_cmp_key,
                       retain_only_child_tags)
from wnem.review import SELECT_SHOW, ReviewController
from wnem.scheduler import DAY, SM2Scheduler
from test_scheduler import NOW, utc_midnight


def setup(builder, active=(), forbidden=(), deactivated=(), extra_criteria=()):
    """Database with the __UNTAGGED__ tag and a current criterion."""
    con = builder.con
    untagged = con.execute("insert into tags(id, name) values('__UNTAGGED__', '__UNTAGGED__')"
                           ).lastrowid
    act = {untagged if a == "UNTAGGED" else a for a in active}
    con.execute("insert into criteria(_id, id, name, type, data) values(1, '__DEFAULT__', '',"
                " 'default', ?)", (repr((set(deactivated), act, set(forbidden))),))
    for i, (ident, data) in enumerate(extra_criteria, start=2):
        con.execute("insert into criteria(_id, id, name, type, data) values(?,?,?,?,?)",
                    (i, ident, ident, "default", repr(data)))
    db = builder.done()
    return db, Editor(db, clock=Clock(NOW)), untagged


def log(db):
    return [(t, o) for t, o in db.con.execute(
        "select event_type, object_id from log order by _id")]


def criterion(db, _id=1):
    return eval(db.con.execute("select data from criteria where _id=?", (_id,)).fetchone()[0])


def test_add_both_ways(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    ids = ed.add("2", {"f": "dog", "b": "Hund", "x": "ignored"}, ["animals"])
    assert len(ids) == 2
    rows = db.con.execute("""select id, card_type_id, fact_view_id, question, answer, tags,
        grade, next_rep, last_rep, easiness, acq_reps, creation_time, active from cards
        order by _id""").fetchall()
    assert [r[1:] for r in rows] == [
        ("2", "2.1", "dog", "Hund", "animals", -1, -1, -1, 2.5, 0, NOW, 1),
        ("2", "2.2", "Hund", "dog", "animals", -1, -1, -1, 2.5, 0, NOW, 1)]
    assert all(len(r[0]) == 22 and set(r[0]) <= set(ALPHABET) for r in rows)
    fact_id = db.con.execute("select id from facts").fetchone()[0]
    assert db.fact_data(db.card(ids[0])._fact_id) == {"f": "dog", "b": "Hund"}
    tag = db.con.execute("select _id, id from tags where name='animals'").fetchone()
    assert criterion(db)[1] == {1, tag[0]}       # new tag activated
    assert log(db) == [(ev.ADDED_TAG, tag[1]), (ev.EDITED_CRITERION, "__DEFAULT__"),
                       (ev.ADDED_FACT, fact_id), (ev.ADDED_CARD, rows[0][0]),
                       (ev.ADDED_CARD, rows[1][0])]
    assert db.con.execute("select count() from tags_for_card where _tag_id=?",
                          (tag[0],)).fetchone()[0] == 2


def test_add_untagged_follows_criterion(builder):
    db, ed, untagged = setup(builder, active=set())    # __UNTAGGED__ not active
    [cid] = ed.add("1", {"f": "q", "b": "a"}, [])
    assert db.card(cid).active == 0 and db.card(cid).tags == ""
    assert db.con.execute("select _tag_id from tags_for_card").fetchall() == [(untagged,)]


def test_add_deactivated_view(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"}, deactivated={("2", "2.2")})
    a, b = ed.add("2", {"f": "q", "b": "a"}, [])
    assert (db.card(a).active, db.card(b).active) == (1, 0)


def test_new_tag_under_inactive_parent_stays_inactive(builder):
    db, ed, _ = setup(builder, active=set())
    ed.get_or_create_tag("lang")
    # 'lang' itself was activated (no parent); deactivate it, then add a child.
    _lang = db.con.execute("select _id from tags where name='lang'").fetchone()[0]
    crit = criterion(db)
    crit[1].discard(_lang)
    db.con.execute("update criteria set data=? where _id=1", (repr(crit),))
    child = ed.get_or_create_tag("lang::ja")
    assert child not in criterion(db)[1]


def test_new_tag_goes_to_forbidden_where_used(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"},
                      extra_criteria=[("saved", (set(), set(), {99}))])
    t = ed.get_or_create_tag("new")
    assert t in criterion(db, 1)[1]
    assert t in criterion(db, 2)[2] and t not in criterion(db, 2)[1]


def test_add_with_initial_grade(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    sch = SM2Scheduler(db, dict(CONFIG), clock=Clock(NOW), rng=FakeRng())
    a, b = ed.add("2", {"f": "q", "b": "a"}, [], grade=4, scheduler=sch)
    ca, cb = db.card(a), db.card(b)
    assert (ca.grade, ca.acq_reps, ca.last_rep) == (4, 1, NOW)
    assert ca.next_rep == utc_midnight(2026, 6, 14) and cb.next_rep == ca.next_rep + DAY
    assert [t for t, _ in log(db)].count(ev.REPETITION) == 2


def test_add_validation_and_duplicates(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    with pytest.raises(EditError):
        ed.add("2", {"f": "only front"}, [])
    with pytest.raises(EditError):
        ed.add("5", {"text": "cloze"}, [])
    ed.add("1", {"f": "same", "b": "x"}, [])
    with pytest.raises(Duplicates) as e:
        ed.add("1", {"f": "same", "b": "y"}, [])
    assert e.value.facts == [{"f": "same", "b": "x"}]
    ed.add("2", {"f": "same", "b": "y"}, [])           # other card type: no duplicate
    ed.add("1", {"f": "same", "b": "y"}, [], force=True)
    assert db.con.execute("select count() from facts").fetchone()[0] == 3


def test_edit(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    a, b = ed.add("2", {"f": "dog", "b": "Hund"}, ["old"])
    old = db.con.execute("select _id, id from tags where name='old'").fetchone()
    db.con.execute("delete from log")
    sisters = ed.edit(b, {"f": "cat", "b": "Katze", "n": "x"}, ["new", "z::sub", "z"])
    assert sorted(sisters) == [a, b]
    assert db.fact_data(db.card(a)._fact_id) == {"f": "cat", "b": "Katze"}
    rows = db.con.execute("select question, answer, tags, modification_time from cards "
                          "order by _id").fetchall()
    assert rows == [("cat", "Katze", "new, z::sub", NOW), ("Katze", "cat", "new, z::sub", NOW)]
    assert db.con.execute("select count() from tags where name in ('old', 'z')").fetchone()[0] == 0
    assert old[0] not in criterion(db)[1]
    events = log(db)
    assert events[0][0] == ev.EDITED_FACT
    assert [t for t, _ in events].count(ev.EDITED_CARD) == 2
    assert (ev.DELETED_TAG, old[1]) in events


def test_edit_can_deactivate(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    [a] = ed.add("1", {"f": "q", "b": "a"}, [])
    crit = criterion(db)
    t = db.con.execute("insert into tags(id, name) values('t', 'bad')").lastrowid
    db.con.execute("update criteria set data=? where _id=1", (repr((crit[0], crit[1], {t})),))
    ed.edit(a, {"f": "q", "b": "a"}, ["bad"])
    assert db.card(a).active == 0


def test_delete(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    a, b = ed.add("2", {"f": "dog", "b": "Hund"}, ["gone"])
    [keep] = ed.add("1", {"f": "x", "b": "y"}, ["kept"])
    ids = {r[0] for r in db.con.execute("select id from cards where _id in (?,?)", (a, b))}
    db.con.execute("delete from log")
    assert sorted(ed.delete(a)) == [a, b]
    assert db.con.execute("select count() from cards").fetchone()[0] == 1
    assert db.con.execute("select count() from facts").fetchone()[0] == 1
    assert db.con.execute("select count() from data_for_fact").fetchone()[0] == 2
    assert db.con.execute("select count() from tags_for_card").fetchone()[0] == 1
    names = {r[0] for r in db.con.execute("select name from tags")}
    assert names == {"__UNTAGGED__", "kept"}
    events = log(db)
    assert {o for t, o in events if t == ev.DELETED_CARD} == ids
    assert [t for t, _ in events][:3] == [ev.DELETED_CARD, ev.DELETED_CARD, ev.DELETED_FACT]
    assert ev.DELETED_TAG in [t for t, _ in events]
    assert db.card(keep) is not None


def test_review_controller_follows_edits(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    sch = SM2Scheduler(db, dict(CONFIG), clock=Clock(NOW), rng=FakeRng())
    rc = ReviewController(db, sch)
    assert rc.state == "EMPTY"
    ed.add("1", {"f": "q1", "b": "a1"}, [])
    ed.add("1", {"f": "q2", "b": "a2"}, [])
    db.commit()
    rc.cards_added()
    assert rc.state == SELECT_SHOW
    first = rc.card._id
    rc.cards_deleted(ed.delete(first))
    assert rc.card is not None and rc.card._id != first
    assert rc.counters() == (0, 1, 1)
    second = rc.card._id
    rc.cards_deleted(ed.delete(second))
    assert rc.state == "EMPTY"


def test_tag_helpers():
    assert retain_only_child_tags(["a", "a::b", " c ", ""]) == ["a::b", "c"]
    assert sorted(["abc10", "abc2", "Abc1"], key=numeric_string_cmp_key) == \
        ["Abc1", "abc2", "abc10"]
