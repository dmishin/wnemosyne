"""Statistics, ported from libmnemosyne/statistics_pages/*.py and
databases/SQLite_statistics.py. Mnemosyne runs one query per day; here each series is
one query, bucketed into the same days (local midnight + day_starts_at, DST-safe).
"""
import bisect
import datetime
import time

from . import db as ev
from .scheduler import DAY, HOUR

EASINESS_BINS = 24          # statistics_wdgts_plotting.EasinessWdgt: range (1.3, 3.7), 24 bins
EASINESS_MIN, EASINESS_MAX = 1.3, 3.7


class Stats:

    def __init__(self, db, scheduler):
        self.db = db
        self.con = db.con
        self.sch = scheduler
        self.day_starts_at = scheduler.config["day_starts_at"]

    def start_of_day_n_days_ago(self, n):
        """SQLite_statistics.start_of_day_n_days_ago."""
        timestamp = self.sch.clock() - n * DAY - self.day_starts_at * HOUR
        date_only = datetime.date.fromtimestamp(timestamp)
        return int(time.mktime(date_only.timetuple())) + self.day_starts_at * HOUR

    def _day_starts(self, days):
        """Start of each day from `days` ago to today, plus the end of today."""
        starts = [self.start_of_day_n_days_ago(n) for n in range(days, -1, -1)]
        return starts + [self.start_of_day_n_days_ago(-1)]

    def _per_day(self, sql, args, days):
        """Count rows whose first column (a timestamp) falls in each past day."""
        bounds = self._day_starts(days)
        counts = [0] * (days + 1)
        for (ts,) in self.con.execute(sql, [bounds[0], bounds[-1]] + list(args)):
            i = bisect.bisect_right(bounds, ts) - 1
            if 0 <= i <= days:
                counts[i] += 1
        return counts

    # Day series. Index 0 is `days` ago, the last entry is today.

    def cards_added(self, days):
        return self._per_day("""select timestamp from log where ?<=timestamp and timestamp<?
            and event_type=?""", [ev.ADDED_CARD], days)

    def cards_learned(self, days):
        return self._per_day("""select timestamp from log where ?<=timestamp and timestamp<?
            and event_type=? and grade>=2 and ret_reps==0""", [ev.REPETITION], days)

    def reviews(self, days):
        return self._per_day("""select timestamp from log where ?<=timestamp and timestamp<?
            and event_type=?""", [ev.REPETITION], days)

    def retention(self, days):
        """Percentage of scheduled reviews graded >= 2, or None on days without any."""
        seen = self._per_day("""select timestamp from log where ?<=timestamp and timestamp<?
            and event_type=? and scheduled_interval!=0""", [ev.REPETITION], days)
        correct = self._per_day("""select timestamp from log where ?<=timestamp and
            timestamp<? and event_type=? and scheduled_interval!=0 and grade>=2""",
                                [ev.REPETITION], days)
        return [round(100.0 * c / s, 1) if s else None for c, s in zip(correct, seen)]

    def scheduled_past(self, days):
        """card_count_scheduled_n_days_ago for each past day, from the scheduled counts
        that LOADED_DATABASE / SAVED_DATABASE log rows record per machine."""
        bounds = self._day_starts(days)
        actual = [{} for _ in range(days + 1)]
        projected = [{} for _ in range(days + 1)]
        for ts, count, machine in self.con.execute(
                """select timestamp, acq_reps, object_id from log where ?<=timestamp
                and timestamp<? and (event_type=? or event_type=?)""",
                (bounds[0], bounds[-1], ev.LOADED_DATABASE, ev.SAVED_DATABASE)):
            i = bisect.bisect_right(bounds, ts) - 1
            if not 0 <= i <= days or count is None:
                continue
            target = projected[i] if machine and machine.endswith(".fut") else actual[i]
            if machine not in target or target[machine] < count:
                target[machine] = count
        return [min(a.values()) if a else (max(p.values()) if p else 0)
                for a, p in zip(actual, projected)]

    def scheduled_future(self, days):
        """Today (all cards due now, overdue included), then the cards becoming due on each
        of the next `days` days (active cards only)."""
        return [self.sch.scheduled_count()] + \
            [self.sch.card_count_scheduled_n_days_from_now(n) for n in range(1, days + 1)]

    def count_before(self, days, sql, args):
        """Log rows before the first day of the range: the base of a cumulative series."""
        return self.con.execute(sql, [self.start_of_day_n_days_ago(days)] + list(args)
                                ).fetchone()[0]

    def added_before(self, days):
        return self.count_before(days, "select count() from log where timestamp<? and "
                                 "event_type=?", [ev.ADDED_CARD])

    def learned_before(self, days):
        return self.count_before(days, "select count() from log where timestamp<? and "
                                 "event_type=? and grade>=2 and ret_reps==0", [ev.REPETITION])

    def retention_smoothed(self, days, window=7):
        """Retention over the `window` days ending on each day, weighted by reviews."""
        seen = self._per_day("""select timestamp from log where ?<=timestamp and timestamp<?
            and event_type=? and scheduled_interval!=0""", [ev.REPETITION], days + window - 1)
        correct = self._per_day("""select timestamp from log where ?<=timestamp and
            timestamp<? and event_type=? and scheduled_interval!=0 and grade>=2""",
                                [ev.REPETITION], days + window - 1)
        result = []
        for i in range(window - 1, len(seen)):
            s_, c_ = sum(seen[i - window + 1:i + 1]), sum(correct[i - window + 1:i + 1])
            result.append(round(100.0 * c_ / s_, 1) if s_ else None)
        return result

    # Card distributions.

    def _card_filter(self, cards):
        """SQL condition and args for 'all', 'active' or 'tag:<name>' (tag subtree)."""
        if cards == "active":
            return "active=1", []
        if cards.startswith("tag:"):
            name = cards[4:]
            return ("""_id in (select _card_id from tags_for_card join tags
                on tags._id = tags_for_card._tag_id where tags.name = ? or tags.name like ?
                escape '\\')""",
                    [name, name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                     + "::%"])
        return "1", []

    def grades(self, cards="all"):
        """Card counts for grade -1 (not seen) and 0..5."""
        where, args = self._card_filter(cards)
        counts = dict(self.con.execute(
            f"select grade, count() from cards where {where} group by grade", args))
        return [counts.get(g, 0) for g in range(-1, 6)]

    def easiness(self, cards="all"):
        """Histogram of easiness of seen cards: 24 bins from 1.3 to 3.7."""
        where, args = self._card_filter(cards)
        bins = [0] * EASINESS_BINS
        width = (EASINESS_MAX - EASINESS_MIN) / EASINESS_BINS
        for (e,) in self.con.execute(
                f"select easiness from cards where grade>=0 and {where}", args):
            if e is None or not EASINESS_MIN - 1e-9 <= e <= EASINESS_MAX + 1e-9:
                continue
            i = min(int((e - EASINESS_MIN) / width + 1e-9), EASINESS_BINS - 1)
            bins[i] += 1
        return bins

    def summary(self, days):
        today_reviews = self.reviews(0)[0]
        retention = self.retention(days)
        seen = self._per_day("""select timestamp from log where ?<=timestamp and timestamp<?
            and event_type=? and scheduled_interval!=0""", [ev.REPETITION], days)
        total_seen = sum(seen)
        weighted = sum((r or 0) * s for r, s in zip(retention, seen))
        return {"active": self.sch.active_count(),
                "scheduled": self.sch.scheduled_count(),
                "non_memorised": self.sch.non_memorised_count(),
                "reviews_today": today_reviews,
                "retention": round(weighted / total_seen, 1) if total_seen else None,
                "total": self.con.execute("select count() from cards").fetchone()[0]}

    def all(self, days, cards="all"):
        today = self.start_of_day_n_days_ago(0)
        return {"days": days, "cards": cards, "today_start": today,
                "summary": self.summary(days),
                "scheduled_future": self.scheduled_future(days),
                "added": self.cards_added(days),
                "added_before": self.added_before(days),
                "learned": self.cards_learned(days),
                "learned_before": self.learned_before(days),
                "retention_smoothed": self.retention_smoothed(days),
                "reviews": self.reviews(days),
                "retention": self.retention(days),
                "grades": self.grades(cards),
                "easiness": self.easiness(cards),
                "easiness_bins": [round(EASINESS_MIN + i * 0.1, 1)
                                  for i in range(EASINESS_BINS)]}
