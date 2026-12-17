import calendar
import datetime
import time

import pytest

from conftest import CONFIG, Clock, FakeRng
from wnem.scheduler import DAY, HOUR, SM2Scheduler


def local(y, m, d, hh=12, mm=0, ss=0):
    return int(time.mktime((y, m, d, hh, mm, ss, 0, 0, -1)))


def utc_midnight(y, m, d):
    return calendar.timegm((y, m, d, 0, 0, 0))


NOW = local(2026, 6, 10, 12)


def make(db, now=NOW, **cfg):
    config = dict(CONFIG, **cfg)
    return SM2Scheduler(db, config, clock=Clock(now), rng=FakeRng())


# Time helpers.

def test_midnight_utc_is_local_date_as_utc(builder):
    s = make(builder.done())
    assert s.midnight_UTC(local(2026, 6, 10, 0, 0, 1)) == utc_midnight(2026, 6, 10)
    assert s.midnight_UTC(local(2026, 6, 10, 23, 59)) == utc_midnight(2026, 6, 10)
    assert s.midnight_UTC(local(2026, 6, 11, 0, 0, 1)) == utc_midnight(2026, 6, 11)


def test_card_due_from_day_starts_at_local(builder):
    s = make(builder.done())
    due = utc_midnight(2026, 6, 10)
    assert s.adjusted_now(local(2026, 6, 10, 2, 59, 59)) < due
    assert s.adjusted_now(local(2026, 6, 10, 3, 0, 1)) >= due
    s.config["day_starts_at"] = 0
    assert s.adjusted_now(local(2026, 6, 10, 0, 0, 1)) >= due


def test_today_start_and_end(builder):
    s = make(builder.done(), now=local(2026, 6, 10, 2))  # before 3:00 -> still yesterday
    start, end = s.today_start_and_end()
    assert start == local(2026, 6, 9, 3) and end - start == DAY


# Grading.

def new_card(builder, **kw):
    f = builder.fact(f="front", b="back")
    cid = builder.card(f, **kw)
    db = builder.done()
    return db, db.card(cid)


@pytest.mark.parametrize("grade,days", [(0, 0), (1, 0), (2, 1), (3, 3), (4, 4), (5, 7)])
def test_first_grade_of_unseen_card(builder, grade, days):
    db, card = new_card(builder)
    s = make(db)
    interval = s.grade_answer(card, grade)
    assert interval == days * DAY
    assert (card.grade, card.easiness, card.acq_reps, card.acq_reps_since_lapse) == \
        (grade, 2.5, 1, 1)
    assert card.last_rep == NOW
    if grade >= 2:
        assert card.next_rep == utc_midnight(2026, 6, 10 + days)
    else:
        assert card.next_rep == NOW


def test_acquisition_stays(builder):
    db, card = new_card(builder, grade=0, next_rep=NOW - 100, last_rep=NOW - 100,
                        acq_reps=1, acq_reps_since_lapse=1)
    s = make(db)
    assert s.grade_answer(card, 1) == 0
    assert (card.grade, card.acq_reps, card.acq_reps_since_lapse) == (1, 2, 2)


@pytest.mark.parametrize("grade,days", [(2, 1), (3, 1), (4, 1), (5, 2)])
def test_acquisition_to_retention(builder, grade, days):
    db, card = new_card(builder, grade=1, next_rep=NOW - 100, last_rep=NOW - 100,
                        acq_reps=1, acq_reps_since_lapse=1)
    s = make(db)
    assert s.grade_answer(card, grade) == days * DAY  # FakeRng picks first choice
    assert card.acq_reps == 2


def test_lapse(builder):
    db, card = new_card(builder, grade=4, next_rep=utc_midnight(2026, 6, 10),
                        last_rep=NOW - 6 * DAY, acq_reps=2, ret_reps=3,
                        acq_reps_since_lapse=2, ret_reps_since_lapse=3)
    s = make(db)
    assert s.grade_answer(card, 0) == 0
    assert (card.ret_reps, card.lapses, card.acq_reps_since_lapse,
            card.ret_reps_since_lapse) == (4, 1, 0, 0)
    assert card.next_rep == card.last_rep == NOW


def test_first_retention_rep_is_six_days(builder):
    db, card = new_card(builder, grade=3, next_rep=utc_midnight(2026, 6, 10),
                        last_rep=NOW - DAY, acq_reps=2, acq_reps_since_lapse=2)
    s = make(db)
    assert s.grade_answer(card, 4) == 6 * DAY
    assert card.next_rep == utc_midnight(2026, 6, 16)


@pytest.mark.parametrize("grade,easiness", [(2, 2.34), (3, 2.36), (4, 2.5), (5, 2.6)])
def test_retention_on_time(builder, grade, easiness):
    last = NOW - 10 * DAY
    db, card = new_card(builder, grade=4, next_rep=utc_midnight(2026, 6, 10),
                        last_rep=last, acq_reps=2, ret_reps=2, ret_reps_since_lapse=2)
    s = make(db)
    interval = s.grade_answer(card, grade, start_time=NOW)
    assert card.easiness == pytest.approx(easiness)
    assert interval == int(10 * DAY * card.easiness)


def test_retention_late_grade_2_uses_scheduled_interval(builder):
    db, card = new_card(builder, grade=4, next_rep=utc_midnight(2026, 6, 1),
                        last_rep=local(2026, 5, 25), ret_reps=2, ret_reps_since_lapse=2)
    s = make(db)
    expected = s.true_scheduled_interval(card)
    assert s.grade_answer(card, 2, start_time=NOW) == expected
    assert card.easiness == pytest.approx(2.34)


def test_retention_early_grade_5_keeps_easiness_and_scheduled_interval(builder):
    db, card = new_card(builder, grade=4, next_rep=utc_midnight(2026, 6, 20),
                        last_rep=local(2026, 6, 5), ret_reps=2, ret_reps_since_lapse=2)
    s = make(db)
    expected = s.true_scheduled_interval(card)
    assert s.grade_answer(card, 5, start_time=NOW) == expected
    assert card.easiness == 2.5


def test_max_interval(builder):
    db, card = new_card(builder, grade=4, next_rep=utc_midnight(2026, 6, 10),
                        last_rep=NOW - 400 * DAY, ret_reps=5, ret_reps_since_lapse=5)
    s = make(db, max_scheduled_interval_days=30)
    assert s.grade_answer(card, 4, start_time=NOW) == 30 * DAY


def test_noise_bounds(builder):
    import random
    s = SM2Scheduler(builder.done(), dict(CONFIG), clock=Clock(NOW), rng=random.Random(1))
    for _ in range(200):
        assert s.calculate_interval_noise(0) == 0
        assert s.calculate_interval_noise(5 * DAY) in (0, DAY)
        assert abs(s.calculate_interval_noise(30 * DAY)) <= 3 * DAY
        assert abs(s.calculate_interval_noise(100 * DAY)) <= 5 * DAY


def test_sister_cards_not_on_same_day(builder):
    f = builder.fact(f="x", b="y")
    a = builder.card(f, "2.1")
    b = builder.card(f, "2.2", grade=2, next_rep=utc_midnight(2026, 6, 11),
                     last_rep=NOW - DAY, acq_reps=1)
    db = builder.done()
    s = make(db)
    card = db.card(a)
    s.grade_answer(card, 2)  # 1 day -> would land on the sister's day
    assert card.next_rep == utc_midnight(2026, 6, 12)


def test_log_row(builder):
    db, card = new_card(builder)
    s = make(db)
    s.grade_answer(card, 4, start_time=NOW - 5, thinking_time=3.7)
    row = db.con.execute("""select event_type, timestamp, object_id, grade, easiness,
        acq_reps, ret_reps, lapses, acq_reps_since_lapse, ret_reps_since_lapse,
        scheduled_interval, actual_interval, thinking_time, next_rep, scheduler_data
        from log""").fetchall()
    assert row == [(9, NOW, card.id, 4, 2.5, 1, 0, 0, 1, 0, 0, 0, 3,
                    utc_midnight(2026, 6, 14), 0)]


# Queue.

def test_queue_stage_1_shortest_interval_first(builder):
    f1, f2 = builder.fact(f="a"), builder.fact(f="b")
    long_ = builder.card(f1, grade=4, next_rep=utc_midnight(2026, 6, 9),
                         last_rep=NOW - 50 * DAY)
    short = builder.card(f2, grade=4, next_rep=utc_midnight(2026, 6, 10),
                         last_rep=NOW - 3 * DAY)
    builder.card(builder.fact(f="c"))  # unseen, not in stage 1
    s = make(builder.done())
    assert [s.next_card()._id, s.next_card()._id] == [short, long_]


def test_queue_grade_0_twice_and_unseen_skip_memorised_sisters(builder):
    f1 = builder.fact(f="a")
    zero = builder.card(f1, grade=0, next_rep=NOW, last_rep=NOW, acq_reps=1)
    f2 = builder.fact(f="b")
    u1 = builder.card(f2, "2.1")
    u2 = builder.card(f2, "2.2")
    s = make(builder.done())
    s.rebuild_queue()
    assert s._card_ids_in_queue.count(zero) == 2
    assert u1 in s._card_ids_in_queue and u2 not in s._card_ids_in_queue


def test_nothing_due_then_learn_ahead(builder):
    f = builder.fact(f="a")
    cid = builder.card(f, grade=4, next_rep=utc_midnight(2026, 6, 20), last_rep=NOW - DAY)
    s = make(builder.done())
    assert s.next_card() is None
    assert s.next_card(learn_ahead=True)._id == cid


def test_counters(builder):
    f = builder.fact(f="a")
    builder.card(f, grade=4, next_rep=utc_midnight(2026, 6, 10), last_rep=NOW - DAY)
    builder.card(builder.fact(f="b"), grade=1, next_rep=NOW, last_rep=NOW)
    builder.card(builder.fact(f="c"), active=0)
    s = make(builder.done())
    assert (s.scheduled_count(), s.non_memorised_count(), s.active_count()) == (1, 1, 2)
