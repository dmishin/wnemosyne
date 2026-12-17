"""Review controller, ported from libmnemosyne/review_controllers/SM2_controller.py.

States: EMPTY (no active cards), SELECT SHOW (question shown), SELECT GRADE (answer
shown), SELECT AHEAD (nothing due; showing the answer means 'learn ahead').
"""

EMPTY = "EMPTY"
SELECT_SHOW = "SELECT SHOW"
SELECT_GRADE = "SELECT GRADE"
SELECT_AHEAD = "SELECT AHEAD"


class StaleCard(Exception):
    """The client graded a card that is not the current one (e.g. a second tab)."""


class ReviewController:

    def __init__(self, db, scheduler, machine_id=None):
        self.db = db
        self.scheduler = scheduler
        self.card = None
        self.state = EMPTY
        self.learning_ahead = False
        self.start_time = None      # stopwatch start: question shown
        self.thinking_time = 0      # seconds from question to answer
        self.last_interval = None   # seconds, of the last graded card
        self.reload_counters()
        if machine_id:
            self.db.log_loaded_database(scheduler.clock(), machine_id, *self.counters())
            self.db.commit()
        self.show_new_question()

    def reload_counters(self):
        s = self.scheduler
        self.scheduled_count = s.scheduled_count()
        self.non_memorised_count = s.non_memorised_count()
        self.active_count = s.active_count()

    def counters(self):
        return self.scheduled_count, self.non_memorised_count, self.active_count

    def show_new_question(self):
        if self.active_count == 0:
            self.reload_counters()
        if self.active_count == 0:
            self.state, self.card = EMPTY, None
        else:
            self.card = self.scheduler.next_card(self.learning_ahead)
            self.state = SELECT_SHOW if self.card is not None else SELECT_AHEAD
        self.start_time = self.scheduler.clock()

    def show_answer(self):
        if self.state == SELECT_AHEAD:
            self.learning_ahead = True
            self.show_new_question()
        elif self.state == SELECT_SHOW:
            self.thinking_time = self.scheduler.clock() - self.start_time
            self.state = SELECT_GRADE

    def grade_answer(self, grade, card_id=None):
        """Grade the current card and pull in the next question. Commits."""
        if self.card is None or self.state not in (SELECT_SHOW, SELECT_GRADE):
            raise StaleCard("no card to grade")
        if card_id is not None and card_id != self.card._id:
            raise StaleCard(f"card {card_id} is not the current card")
        if not 0 <= grade <= 5:
            raise ValueError("grade must be 0..5")
        if self.state == SELECT_SHOW:   # graded without showing the answer
            self.thinking_time = self.scheduler.clock() - self.start_time
        card_to_grade = self.card
        start_time, thinking_time = self.start_time, self.thinking_time
        sch = self.scheduler
        try:
            if sch.is_prefetch_allowed(card_to_grade):
                self.show_new_question()
                self.last_interval = sch.grade_answer(card_to_grade, grade, start_time,
                                                      thinking_time)
                self.db.update_card_repetition(card_to_grade)
                self.db.commit()
            else:
                self.last_interval = sch.grade_answer(card_to_grade, grade, start_time,
                                                      thinking_time)
                self.db.update_card_repetition(card_to_grade)
                self.db.commit()
                self.show_new_question()
        except Exception:
            self.db.con.rollback()
            raise
        self.reload_counters()
        return card_to_grade

    # Notifications after cards were added, edited or deleted (default_controller).

    def cards_added(self):
        self.reload_counters()
        if self.learning_ahead or self.state in (EMPTY, SELECT_AHEAD):
            self.scheduler.reset()
            self.learning_ahead = False
            self.show_new_question()

    def cards_edited(self, card_ids):
        self.reload_counters()
        if self.card is not None and self.card._id in card_ids:
            state = self.state
            self.card = self.db.card(self.card._id)
            if not self.card.active:
                self.show_new_question()
            else:
                self.state = state
        for _id in card_ids:   # A card may have been deactivated by a tag change.
            card = self.db.card(_id)
            if card is not None and not card.active:
                self.scheduler.remove_from_queue_if_present(card)

    def reset_but_try_to_keep_current_card(self):
        """After activating cards: rebuild the queue, keep the current card if possible."""
        previous_state = self.state
        previous = self.db.card(self.card._id) if self.card is not None else None
        sch = self.scheduler
        sch.reset()
        sch.rebuild_queue()
        self.reload_counters()
        if previous is None or not previous.active or not sch.is_in_queue(previous):
            self.show_new_question()
        else:
            sch.remove_from_queue_if_present(previous)
            self.card = previous
            self.state = previous_state

    def cards_deleted(self, card_ids):
        for _id in card_ids:
            self.scheduler.remove_from_queue_if_present(_Ref(_id))
        self.reload_counters()
        if self.card is not None and self.card._id in card_ids:
            self.card = None
            self.show_new_question()


class _Ref:
    def __init__(self, _id):
        self._id = _id
