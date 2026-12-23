"""Statistics, ported from libmnemosyne/statistics_pages/*.py and
databases/SQLite_statistics.py. Mnemosyne runs one query per day; here one scan of the
log is bucketed into the same days (local midnight + day_starts_at, DST-safe).
"""
import bisect
import datetime
import time

from . import db as ev
from .scheduler import DAY, HOUR

EASINESS_BINS = 24          # statistics_wdgts_plotting.EasinessWdgt: range (1.3, 3.7), 24 bins
EASINESS_MIN, EASINESS_MAX = 1.3, 3.7
SMOOTHING = 7               # days in the window of retention_smoothed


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

    def _log_filter(self, cards):
        """SQL condition and args on log rows for the cards of _card_filter. The log knows
        cards only by id, so rows of deleted cards drop out of any filter but 'all'."""
        if cards == "all":
            return "1", []
        where, args = self._card_filter(cards)
        return f"object_id in (select id from cards where {where})", args

    def _per_day(self, days, cards="all"):
        """Per-day counts from one scan of the log, index 0 = `days` ago, last = today:
        added, reviews, learned (first grade >= 2), seen and correct (scheduled reviews,
        and those graded >= 2: the base of retention). `cards` as in _card_filter."""
        bounds = self._day_starts(days)
        out = {k: [0] * (days + 1) for k in ("added", "reviews", "learned", "seen", "correct")}
        where, args = self._log_filter(cards)
        for ts, event, grade, ret_reps, scheduled in self.con.execute(
                f"""select timestamp, event_type, grade, ret_reps, scheduled_interval from log
                where ?<=timestamp and timestamp<? and event_type in (?, ?) and {where}""",
                [bounds[0], bounds[-1], ev.ADDED_CARD, ev.REPETITION] + args):
            i = bisect.bisect_right(bounds, ts) - 1
            if not 0 <= i <= days:
                continue
            if event == ev.ADDED_CARD:
                out["added"][i] += 1
                continue
            passed = grade is not None and grade >= 2      # NULLs count as in SQL
            out["reviews"][i] += 1
            if passed and ret_reps == 0:
                out["learned"][i] += 1
            if scheduled:
                out["seen"][i] += 1
                out["correct"][i] += passed
        return out

    @staticmethod
    def _retention(seen, correct, window=1):
        """Percentage correct over the `window` days ending on each day (None without
        reviews); the first window - 1 days only serve as lead."""
        result = []
        for i in range(window - 1, len(seen)):
            s_, c_ = sum(seen[i - window + 1:i + 1]), sum(correct[i - window + 1:i + 1])
            result.append(round(100.0 * c_ / s_, 1) if s_ else None)
        return result

    # Day series. Index 0 is `days` ago, the last entry is today.

    def cards_added(self, days):
        return self._per_day(days)["added"]

    def cards_learned(self, days):
        return self._per_day(days)["learned"]

    def reviews(self, days):
        return self._per_day(days)["reviews"]

    def retention(self, days):
        """Percentage of scheduled reviews graded >= 2, or None on days without any."""
        d = self._per_day(days)
        return self._retention(d["seen"], d["correct"])

    def retention_smoothed(self, days, window=SMOOTHING):
        """Retention over the `window` days ending on each day, weighted by reviews."""
        d = self._per_day(days + window - 1)
        return self._retention(d["seen"], d["correct"], window)

    def scheduled_future(self, days, cards="all"):
        """Today (all cards due now, overdue included), then the cards becoming due on each
        of the next `days` days (active cards only, those of `cards` among them)."""
        if cards in ("all", "active"):
            return [self.sch.scheduled_count()] + \
                [self.sch.card_count_scheduled_n_days_from_now(n) for n in range(1, days + 1)]
        # The scheduler's queries (db.scheduled_count, card_count_scheduled_between), filtered.
        where, args = self._card_filter(cards)
        now, max_reps = self.sch.adjusted_now(), self.db.max_ret_reps_since_lapse
        due = [row[0] for row in self.con.execute(
            f"""select next_rep from cards where active=1 and grade>=2
            and ret_reps_since_lapse<=? and next_rep<? and {where}""",
            [max_reps, now + days * DAY] + args)]
        out = [0] * (days + 1)
        for t in due:
            out[0 if t <= now else int((t - now) // DAY) + 1] += 1
        return out

    def totals_before(self, days, cards="all"):
        """(cards added, cards learned) before the first day of the range: the bases of
        the cumulative series."""
        where, args = self._log_filter(cards)
        return tuple(self.con.execute(
            f"""select count(case when event_type=? then 1 end),
            count(case when event_type=? and grade>=2 and ret_reps=0 then 1 end)
            from log where timestamp<? and {where}""",
            [ev.ADDED_CARD, ev.REPETITION, self.start_of_day_n_days_ago(days)] + args
        ).fetchone())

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

    def summary(self, days, per_day=None):
        d = per_day or self._per_day(days)
        seen, correct = sum(d["seen"]), sum(d["correct"])
        return {"active": self.sch.active_count(),
                "scheduled": self.sch.scheduled_count(),
                "non_memorised": self.sch.non_memorised_count(),
                "reviews_today": d["reviews"][-1],
                "retention": round(100.0 * correct / seen, 1) if seen else None,
                "total": self.con.execute("select count() from cards").fetchone()[0]}

    def all(self, days, cards="all", over="all"):
        """Everything for the page: `over` filters the day series and the schedule, `cards`
        the distributions (both as in _card_filter); the summary is always of all cards."""
        lead = SMOOTHING - 1
        long = self._per_day(days + lead, over)         # with the lead of the 7-day window
        d = {k: v[lead:] for k, v in long.items()}      # the range itself
        added_before, learned_before = self.totals_before(days, over)
        return {"days": days, "cards": cards, "over": over,
                "today_start": self.start_of_day_n_days_ago(0),
                "summary": self.summary(days, d if over == "all" else None),
                "scheduled_future": self.scheduled_future(days, over),
                "added": d["added"], "added_before": added_before,
                "learned": d["learned"], "learned_before": learned_before,
                "reviews": d["reviews"],
                "retention": self._retention(d["seen"], d["correct"]),
                "retention_smoothed": self._retention(long["seen"], long["correct"], SMOOTHING),
                "grades": self.grades(cards),
                "easiness": self.easiness(cards),
                "easiness_bins": [round(EASINESS_MIN + i * 0.1, 1)
                                  for i in range(EASINESS_BINS)]}
