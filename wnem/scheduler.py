"""SM2 scheduler, ported from libmnemosyne/schedulers/SM2_mnemosyne.py and
libmnemosyne/scheduler.py. Behaviour must stay identical to Mnemosyne 2.9, so that the
web app and the desktop app can share a database.

All times are integer POSIX timestamps. next_rep of retention cards is midnight UTC of
the due date; time zone and day_starts_at only come in through adjusted_now().
"""
import calendar
import copy
import datetime
import random
import time

HOUR = 60 * 60
DAY = 24 * HOUR


class SM2Scheduler:

    def __init__(self, db, config, clock=time.time, rng=random):
        self.db = db
        self.config = config        # dict-like, keys as in Mnemosyne's config
        self.clock = clock          # injectable for tests
        self.rng = rng
        self.messages = []          # information for the user (main_widget().show_information)
        self._warned_about_too_many_cards = False
        self.reset()

    # Time helpers (scheduler.py).

    def midnight_UTC(self, timestamp):
        try:
            date_only = datetime.date.fromtimestamp(timestamp).timetuple()
        except (OverflowError, OSError, ValueError):
            date_only = datetime.date.fromtimestamp(2**31 - 2).timetuple()
        return int(calendar.timegm(date_only))

    def adjusted_now(self, now=None):
        if now is None:
            now = self.clock()
        now -= self.config["day_starts_at"] * HOUR
        if time.localtime(now).tm_isdst and time.daylight:
            now -= time.altzone
        else:
            now -= time.timezone
        return int(now)

    def next_rep_to_interval_string(self, next_rep, now=None):
        """'tomorrow', 'in 2 months', '3 days overdue', ... (scheduler.py)."""
        if now is None:
            now = self.adjusted_now()
        d = (next_rep - now) / DAY
        if d >= 365:
            return "in %.1f years" % (d / 365.)
        if d >= 62:
            return f"in {int(d / 31)} months"
        if d >= 31:
            return "in 1 month"
        if d >= 1:
            return f"in {int(d) + 1} days"
        if d >= 0:
            return "tomorrow"
        if d >= -1:
            return "today"
        if d >= -2:
            return "1 day overdue"
        if d >= -31:
            return f"{int(-d)} days overdue"
        if d >= -62:
            return "1 month overdue"
        if d >= -365:
            return f"{int(-d / 31)} months overdue"
        return "%.1f years overdue" % (-d / 365.)

    def last_rep_to_interval_string(self, last_rep, now=None):
        """'today', 'yesterday', '5 days ago', ... (scheduler.py): both snapped to midnight UTC."""
        if now is None:
            now = self.clock()
        shift = self.config["day_starts_at"] * HOUR
        d = (self.midnight_UTC(last_rep - shift) - self.midnight_UTC(now - shift)) / DAY
        if d > -1:
            return "today"
        if d > -2:
            return "yesterday"
        if d > -31:
            return f"{int(-d)} days ago"
        if d > -62:
            return "1 month ago"
        if d > -365:
            return f"{int(-d / 31.)} months ago"
        return "%.1f years ago" % (-d / 365.)

    def true_scheduled_interval(self, card):
        interval = card.next_rep - card.last_rep
        if card.grade < 2:
            return interval
        interval += self.config["day_starts_at"] * HOUR
        if time.localtime(self.clock()).tm_isdst and time.daylight:
            interval += time.altzone
        else:
            interval += time.timezone
        return int(interval)

    def today_start_and_end(self):
        timestamp = self.clock() - self.config["day_starts_at"] * HOUR
        date_only = datetime.date.fromtimestamp(timestamp)
        start_of_day = int(time.mktime(date_only.timetuple()))
        start_of_day += self.config["day_starts_at"] * HOUR
        return start_of_day, start_of_day + DAY

    # Queue.

    def reset(self, new_only=False):
        self._card_ids_in_queue = []
        self._fact_ids_in_queue = []
        self._fact_ids_memorised = self._fact_ids_learned_today()
        self._card_id_last = None
        self.new_only = new_only
        self.stage = 3 if new_only else 1

    def set_initial_grade(self, cards, grade):
        """Initial grading of new sister cards, on different days (set_initial_grade).
        Logs a repetition per card; the caller writes the cards."""
        new_interval = self.calculate_initial_interval(grade)
        new_interval += self.calculate_interval_noise(new_interval)
        last_rep = int(self.clock())
        next_rep = self.midnight_UTC(last_rep + new_interval)
        for card in cards:
            card.grade = grade
            card.easiness = 2.5
            card.acq_reps = 1
            card.acq_reps_since_lapse = 1
            card.last_rep = last_rep
            card.next_rep = next_rep
            next_rep += DAY
            self.db.log_repetition(last_rep, card, scheduled_interval=0, actual_interval=0,
                                   thinking_time=0)

    def calculate_initial_interval(self, grade):
        return (0, 0, 1 * DAY, 3 * DAY, 4 * DAY, 7 * DAY)[grade]

    def calculate_interval_noise(self, interval):
        if interval == 0:
            noise = 0
        elif interval <= 10 * DAY:
            noise = self.rng.choice([0, DAY])
        elif interval <= 60 * DAY:
            noise = self.rng.uniform(-3 * DAY, 3 * DAY)
        else:
            noise = self.rng.uniform(-0.05 * interval, 0.05 * interval)
        return int(noise)

    def avoid_sister_cards(self, card):
        while self.db.sister_card_count_scheduled_between(
                card, card.next_rep, card.next_rep + DAY):
            card.next_rep += DAY

    def rebuild_queue(self, learn_ahead=False):
        db = self.db
        if not db.active_count():
            return
        self._card_ids_in_queue = []
        self._fact_ids_in_queue = []
        self._warned_about_too_many_cards = self._already_warned_today()

        # Stage 1: scheduled cards, shortest interval first.
        if self.stage == 1:
            sort_key = "random" if self.config["randomise_scheduled_cards"] else "interval"
            for _card_id, _fact_id in db.cards_due_for_ret_rep(
                    self.adjusted_now(), sort_key=sort_key, limit=50):
                self._card_ids_in_queue.append(_card_id)
                self._fact_ids_in_queue.append(_fact_id)
            if len(self._card_ids_in_queue):
                return
            self.stage = 2

        # Stage 2: relearn cards that lapsed.
        limit = self.config["non_memorised_cards_in_hand"]
        non_memorised_in_queue = 0
        if self.stage == 2:
            for _card_id, _fact_id in db.cards_to_relearn(grade=1, sort_key="-interval"):
                if _fact_id not in self._fact_ids_in_queue:
                    if non_memorised_in_queue < limit:
                        self._card_ids_in_queue.append(_card_id)
                        self._fact_ids_in_queue.append(_fact_id)
                        non_memorised_in_queue += 1
                    if non_memorised_in_queue == limit:
                        break
            for _card_id, _fact_id in db.cards_to_relearn(grade=0, sort_key="-interval"):
                if _fact_id not in self._fact_ids_in_queue:
                    if non_memorised_in_queue < limit:
                        self._card_ids_in_queue.append(_card_id)
                        self._card_ids_in_queue.append(_card_id)
                        self._fact_ids_in_queue.append(_fact_id)
                        non_memorised_in_queue += 1
                    if non_memorised_in_queue == limit:
                        break
            self.rng.shuffle(self._card_ids_in_queue)
            if non_memorised_in_queue == limit:
                return
            if len(self._card_ids_in_queue) == 0:
                self.stage = 3

        # Stage 3: cards seen before but never memorised.
        if self.stage <= 3:
            for _card_id, _fact_id in db.cards_new_memorising(grade=1):
                if _fact_id not in self._fact_ids_in_queue:
                    if non_memorised_in_queue < limit:
                        self._card_ids_in_queue.append(_card_id)
                        self._fact_ids_in_queue.append(_fact_id)
                        non_memorised_in_queue += 1
                    if non_memorised_in_queue == limit:
                        break
            for _card_id, _fact_id in db.cards_new_memorising(grade=0):
                if _fact_id not in self._fact_ids_in_queue:
                    if non_memorised_in_queue < limit:
                        self._card_ids_in_queue.append(_card_id)
                        self._card_ids_in_queue.append(_card_id)
                        self._fact_ids_in_queue.append(_fact_id)
                        non_memorised_in_queue += 1
                    if non_memorised_in_queue == limit:
                        break
            self.rng.shuffle(self._card_ids_in_queue)
            if non_memorised_in_queue == limit:
                return
            if len(self._card_ids_in_queue) == 0:
                self.stage = 4

        # Stage 4: unseen cards, keeping away from sister cards as long as possible.
        if self.stage <= 4:
            sort_key = "random" if self.config["randomise_new_cards"] else ""
            for _card_id, _fact_id in db.cards_unseen(sort_key=sort_key,
                                                      limit=min(limit, 50)):
                if _fact_id not in self._fact_ids_in_queue \
                        and _fact_id not in self._fact_ids_memorised:
                    self._card_ids_in_queue.append(_card_id)
                    self._fact_ids_in_queue.append(_fact_id)
                    non_memorised_in_queue += 1
                    if non_memorised_in_queue == limit:
                        self.stage = 3 if self.new_only else 2
                        return
            if non_memorised_in_queue < limit:
                for _card_id, _fact_id in db.cards_unseen(sort_key=sort_key,
                                                          limit=min(limit, 50)):
                    if _fact_id not in self._fact_ids_in_queue:
                        self._card_ids_in_queue.append(_card_id)
                        self._fact_ids_in_queue.append(_fact_id)
                        non_memorised_in_queue += 1
                        if non_memorised_in_queue == limit:
                            self.stage = 3 if self.new_only else 2
                            return
            if len(self._card_ids_in_queue) == 0:
                self.stage = 5

        # Stage 5: learn ahead, only on request.
        if not learn_ahead:
            self.stage = 3 if self.new_only else 2
            return
        for _card_id, _fact_id in db.cards_learn_ahead(self.adjusted_now(),
                                                       sort_key="next_rep", limit=50):
            self._card_ids_in_queue.append(_card_id)
        self.stage = 2

    def is_in_queue(self, card):
        return card._id in self._card_ids_in_queue

    def remove_from_queue_if_present(self, _card_id):
        """Takes the card's _id (Mnemosyne passes the card)."""
        for _ in range(2):
            if _card_id in self._card_ids_in_queue:
                self._card_ids_in_queue.remove(_card_id)

    def next_card(self, learn_ahead=False):
        db = self.db
        if len(self._card_ids_in_queue) == 0:
            self.rebuild_queue(learn_ahead)
            if len(self._card_ids_in_queue) == 0:
                return None
        _card_id = self._card_ids_in_queue.pop(0)
        if self._card_id_last:
            while _card_id == self._card_id_last:
                if len(self._card_ids_in_queue) == 0:
                    self.rebuild_queue(learn_ahead)
                    if len(self._card_ids_in_queue) == 0:
                        return None
                    if set(self._card_ids_in_queue) == {_card_id}:
                        return db.card(_card_id)
                _card_id = self._card_ids_in_queue.pop(0)
        self._card_id_last = _card_id
        return db.card(_card_id)

    def is_prefetch_allowed(self, card_to_grade):
        if self._card_ids_in_queue and card_to_grade._id == self._card_ids_in_queue[0]:
            return False
        return len(self._card_ids_in_queue) >= 3

    # Grading.

    def grade_answer(self, card, new_grade, start_time=None, thinking_time=0,
                     dry_run=False):
        """Port of SM2Mnemosyne.grade_answer. start_time is when the question was
        shown (Mnemosyne's stopwatch start); thinking_time is in seconds.
        Updates card in place and writes the log row, but does not update the cards
        table (the caller does, like SM2Controller)."""
        if dry_run:
            card = copy.copy(card)
        if start_time is None:
            start_time = self.clock()
        adjusted_now = self.adjusted_now()
        if adjusted_now - DAY >= card.next_rep:
            timing = "LATE"
        elif adjusted_now < card.next_rep:
            timing = "EARLY"
        else:
            timing = "ON TIME"
        scheduled_interval = self.true_scheduled_interval(card)
        if not dry_run and card.grade < 2 and new_grade >= 2:
            self._fact_ids_memorised.append(card._fact_id)
        if card.grade == -1:
            actual_interval = 0
        else:
            actual_interval = int(start_time) - card.last_rep
        if card.grade == -1:
            card.easiness = 2.5
            card.acq_reps = 1
            card.acq_reps_since_lapse = 1
            new_interval = self.calculate_initial_interval(new_grade)
        elif card.grade in (0, 1) and new_grade in (0, 1):
            card.acq_reps += 1
            card.acq_reps_since_lapse += 1
            new_interval = 0
        elif card.grade in (0, 1) and new_grade in (2, 3, 4, 5):
            card.acq_reps += 1
            card.acq_reps_since_lapse += 1
            if new_grade == 2:
                new_interval = DAY
            elif new_grade == 3:
                new_interval = self.rng.choice([1, 1, 2]) * DAY
            elif new_grade == 4:
                new_interval = self.rng.choice([1, 2, 2]) * DAY
            else:
                new_interval = 2 * DAY
            if not dry_run and card.grade == 0:
                if card._id in self._card_ids_in_queue:
                    self._card_ids_in_queue.remove(card._id)
        elif card.grade in (2, 3, 4, 5) and new_grade in (0, 1):
            card.ret_reps += 1
            card.lapses += 1
            card.acq_reps_since_lapse = 0
            card.ret_reps_since_lapse = 0
            new_interval = 0
        else:  # Retention phase, staying there.
            card.ret_reps += 1
            card.ret_reps_since_lapse += 1
            if timing in ("LATE", "ON TIME"):
                if new_grade == 2:
                    card.easiness -= 0.16
                if new_grade == 3:
                    card.easiness -= 0.14
                if new_grade == 5:
                    card.easiness += 0.10
                if card.easiness < 1.3:
                    card.easiness = 1.3
            if card.ret_reps_since_lapse == 1:
                new_interval = 6 * DAY
            else:
                if new_grade in (2, 3):
                    if timing in ("ON TIME", "EARLY"):
                        new_interval = actual_interval * card.easiness
                    else:
                        new_interval = scheduled_interval
                if new_grade == 4:
                    new_interval = actual_interval * card.easiness
                if new_grade == 5:
                    if timing == "EARLY":
                        new_interval = scheduled_interval
                    else:
                        new_interval = actual_interval * card.easiness
                if new_interval < DAY:
                    new_interval = DAY
        new_interval = int(new_interval)
        max_days = self.config.get("max_scheduled_interval_days")
        if max_days and new_interval > max_days * DAY:
            new_interval = max_days * DAY
        if dry_run:
            return new_interval
        new_interval += self.calculate_interval_noise(new_interval)
        now = self.clock()
        card.grade = new_grade
        card.last_rep = int(now)
        if new_grade >= 2:
            card.next_rep = self.midnight_UTC(card.last_rep + new_interval)
            self.avoid_sister_cards(card)
        else:
            card.next_rep = card.last_rep
        self._warn_too_many_cards(now)
        self.db.log_repetition(now, card, scheduled_interval, actual_interval,
                               thinking_time)
        return new_interval

    # Counters.

    def scheduled_count(self):
        return self.db.scheduled_count(self.adjusted_now())

    def non_memorised_count(self):
        return self.db.non_memorised_count()

    def active_count(self):
        return self.db.active_count()

    def card_count_scheduled_n_days_from_now(self, n):
        """n >= 1: cards becoming due on day n (tomorrow = 1)."""
        now = self.adjusted_now()
        return self.db.card_count_scheduled_between(now + (n - 1) * DAY, now + n * DAY)

    # Helpers.

    def _fact_ids_learned_today(self):
        start, end = self.today_start_and_end()
        return self.db.fact_ids_newly_learned_today(start, end) + \
            self.db.fact_ids_forgotten_and_learned_today(start, end)

    def _warn_too_many_cards(self, now):
        if len(self._fact_ids_memorised) == 15 and not self._warned_about_too_many_cards:
            self.messages.append(
                "You've memorised 15 new or failed cards. If you do this for many days, "
                "you could get a big workload later.")
            self._warned_about_too_many_cards = True
            self.db.log_warn_about_too_many_cards(now)

    def _already_warned_today(self):
        if self._warned_about_too_many_cards:
            return True
        start, end = self.today_start_and_end()
        return self.db.has_already_warned_today(start, end)
