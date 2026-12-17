import os
import shutil
import time

import pytest

from conftest import CONFIG, SAMPLE_DB, Clock, FakeRng
from wnem import db as ev
from wnem.db import Database
from wnem.scheduler import DAY, SM2Scheduler
from wnem.stats import Stats
from test_edit import setup
from test_scheduler import NOW, local


def stats_for(db, now=NOW):
    return Stats(db, SM2Scheduler(db, dict(CONFIG), clock=Clock(now), rng=FakeRng()))


def add_log(db, event, ts, **kw):
    cols = ["event_type", "timestamp"] + list(kw)
    db.con.execute(f"insert into log({','.join(cols)}) values({','.join('?' * len(cols))})",
                   [event, ts] + list(kw.values()))


def test_day_buckets_follow_day_starts_at(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    st = stats_for(db)                     # NOW = 2026-06-10 12:00 local, day starts at 3:00
    add_log(db, ev.ADDED_CARD, local(2026, 6, 10, 2, 59))   # still yesterday
    add_log(db, ev.ADDED_CARD, local(2026, 6, 10, 3, 0))    # today
    add_log(db, ev.ADDED_CARD, local(2026, 6, 8, 12))       # 2 days ago
    add_log(db, ev.ADDED_CARD, local(2026, 6, 1, 12))       # out of range
    assert st.cards_added(3) == [0, 1, 1, 1]


def test_retention_and_learned(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    st = stats_for(db)
    t = local(2026, 6, 10, 9)
    add_log(db, ev.REPETITION, t, grade=4, ret_reps=3, scheduled_interval=DAY)
    add_log(db, ev.REPETITION, t, grade=1, ret_reps=4, scheduled_interval=DAY)
    add_log(db, ev.REPETITION, t, grade=3, ret_reps=0, scheduled_interval=0)   # learned
    assert st.retention(1) == [None, 50.0]
    assert st.cards_learned(1) == [0, 1]
    assert st.reviews(1) == [0, 3]
    assert st.summary(1)["retention"] == 50.0 and st.summary(1)["reviews_today"] == 3


def test_scheduled_past_takes_min_over_machines_max_per_machine(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    st = stats_for(db)
    t = local(2026, 6, 9, 10)
    add_log(db, ev.LOADED_DATABASE, t, object_id="pc", acq_reps=40)
    add_log(db, ev.SAVED_DATABASE, t + 60, object_id="pc", acq_reps=30)
    add_log(db, ev.LOADED_DATABASE, t, object_id="phone", acq_reps=35)
    add_log(db, ev.LOADED_DATABASE, local(2026, 6, 8, 10), object_id="pc.fut", acq_reps=12)
    assert st.scheduled_past(2) == [12, 35, 0]


def test_grades_easiness_and_tag_subtree(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    sch = SM2Scheduler(db, dict(CONFIG), clock=Clock(NOW), rng=FakeRng())
    ed.add("1", {"f": "a", "b": "A"}, ["lang::ja"], grade=4, scheduler=sch)
    ed.add("1", {"f": "b", "b": "B"}, ["lang"], grade=2, scheduler=sch)
    ed.add("1", {"f": "c", "b": "C"}, ["other"])
    ed.add("1", {"f": "d", "b": "D"}, ["language"])        # not in the 'lang' subtree
    db.con.execute("update cards set easiness=3.7 where question='b'")
    st = stats_for(db)
    assert st.grades() == [2, 0, 0, 1, 0, 1, 0]
    assert st.grades("tag:lang") == [0, 0, 0, 1, 0, 1, 0]
    assert st.grades("tag:lang::ja") == [0, 0, 0, 0, 0, 1, 0]
    e = st.easiness("tag:lang")
    assert sum(e) == 2 and e[12] == 1 and e[23] == 1     # 2.5 -> bin 12, 3.7 -> last bin


@pytest.mark.skipif(not os.path.exists(SAMPLE_DB), reason="sample database not present")
def test_sample_matches_mnemosyne_per_day_queries(tmp_path):
    path = str(tmp_path / "sample.db")
    shutil.copyfile(SAMPLE_DB, path)
    db = Database(path)
    # The sample's last activity is 2026-02-10; look at the 90 days before.
    now = local(2026, 2, 11, 12)
    st = stats_for(db, now)
    days = 90
    learned, retention, past = st.cards_learned(days), st.retention(days), st.scheduled_past(days)
    for k, n in enumerate(range(days, -1, -1)):
        s = st.start_of_day_n_days_ago(n)
        exp_learned = db.con.execute("""select count() from log where ?<=timestamp and
            timestamp<? and event_type=9 and grade>=2 and ret_reps==0""", (s, s + DAY)
                                     ).fetchone()[0]
        assert learned[k] == exp_learned, n
        seen = db.con.execute("""select count() from log where ?<=timestamp and timestamp<?
            and event_type=9 and scheduled_interval!=0""", (s, s + DAY)).fetchone()[0]
        ok = db.con.execute("""select count() from log where ?<=timestamp and timestamp<?
            and event_type=9 and scheduled_interval!=0 and grade>=2""", (s, s + DAY)
                            ).fetchone()[0]
        assert retention[k] == (round(100.0 * ok / seen, 1) if seen else None), n
    assert sum(learned) > 0 and any(r is not None for r in retention) and max(past) > 0
    assert sum(st.grades("active")) == 1989
    assert len(st.scheduled_future(30)) == 31 and st.scheduled_future(1)[0] == st.sch.scheduled_count()


def test_smoothed_retention_and_cumulative_bases(builder):
    db, ed, _ = setup(builder, active={"UNTAGGED"})
    st = stats_for(db)
    # 4 days ago: 1 of 2 correct; today: 2 of 2 correct; nothing in between.
    for d, g in ((4, 4), (4, 0), (0, 5), (0, 3)):
        add_log(db, ev.REPETITION, local(2026, 6, 10 - d, 9), grade=g, ret_reps=2,
                scheduled_interval=DAY)
    add_log(db, ev.ADDED_CARD, local(2026, 5, 1, 9))          # before the range
    add_log(db, ev.ADDED_CARD, local(2026, 6, 9, 9))          # in the range
    add_log(db, ev.REPETITION, local(2026, 5, 1, 9), grade=2, ret_reps=0, scheduled_interval=0)
    # Window of 7 days ending on each day: 5 and 6 days ago see nothing yet.
    assert st.retention_smoothed(5, window=7) == [None, 50.0, 50.0, 50.0, 50.0, 75.0]
    assert st.retention_smoothed(5, window=1) == st.retention(5)
    assert st.added_before(3) == 1 and st.learned_before(3) == 1
