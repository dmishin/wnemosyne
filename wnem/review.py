"""Review controller, ported from libmnemosyne/review_controllers/SM2_controller.py.

States: EMPTY (no active cards), SELECT SHOW (question shown), SELECT GRADE (answer
shown), SELECT AHEAD (nothing due; showing the answer means 'learn ahead').

Undo (not in Mnemosyne): every grade keeps a snapshot of the card, the queue and the
controller, so that the last grades can be taken back. Undo restores the card row, deletes
the log rows the grade wrote and shows the card again with its answer. Adding, editing,
deleting or activating cards, and changing the scheduler settings, forget the snapshots.
"""
import copy

UNDO_DEPTH = 20

EMPTY = "EMPTY"
SELECT_SHOW = "SELECT SHOW"
SELECT_GRADE = "SELECT GRADE"
SELECT_AHEAD = "SELECT AHEAD"


class StaleCard(Exception):
    """The client graded a card that is not the current one (e.g. a second tab)."""


class NothingToUndo(Exception):
    """No grade to take back, or the card changed since it was graded."""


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
        self.undo_stack = []        # snapshots of the last grades, newest last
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

    def grade_answer(self, grade, card_id=None, last_rep=None):
        """Grade the current card and pull in the next question. Commits.

        card_id is the card the client shows. If it is not the current card (the app was
        restarted and built a new queue, or another tab moved on), it is graded anyway when
        last_rep shows that nobody graded it since the client loaded it."""
        if not 0 <= grade <= 5:
            raise ValueError("grade must be 0..5")
        current = self.card if self.state in (SELECT_SHOW, SELECT_GRADE) else None
        if card_id is not None and (current is None or card_id != current._id):
            self._adopt(card_id, last_rep)
        elif current is None:
            raise StaleCard("no card to grade")
        if self.state == SELECT_SHOW:   # graded without showing the answer
            self.thinking_time = self.scheduler.clock() - self.start_time
        card_to_grade = self.card
        start_time, thinking_time = self.start_time, self.thinking_time
        snapshot = self._snapshot()
        # With enough cards in the queue, Mnemosyne fetches the next question first.
        prefetch = self.scheduler.is_prefetch_allowed(card_to_grade)
        try:
            if prefetch:
                self.show_new_question()
            self.last_interval = self.scheduler.grade_answer(card_to_grade, grade, start_time,
                                                             thinking_time)
            self.db.update_card_repetition(card_to_grade)
            self.db.commit()
        except Exception:
            self.db.con.rollback()
            self._restore(snapshot)
            raise
        snapshot["graded"] = (card_to_grade.grade, card_to_grade.last_rep)
        snapshot["last_log_id"] = self.db.max_log_id()
        self.undo_stack = self.undo_stack[-(UNDO_DEPTH - 1):] + [snapshot]
        if not prefetch:
            self.show_new_question()
        self.reload_counters()
        return card_to_grade

    # Undo.

    def _snapshot(self):
        s = self.scheduler
        return {
            "card": copy.copy(self.card),
            "controller": (self.state, self.learning_ahead, self.start_time,
                           self.thinking_time, self.last_interval),
            "scheduler": (list(s._card_ids_in_queue), list(s._fact_ids_in_queue),
                          list(s._fact_ids_memorised), s._card_id_last, s.stage,
                          s._warned_about_too_many_cards),
            "first_log_id": self.db.max_log_id() + 1,
        }

    def _restore(self, snap):
        s = self.scheduler
        (s._card_ids_in_queue, s._fact_ids_in_queue, s._fact_ids_memorised,
         s._card_id_last, s.stage, s._warned_about_too_many_cards) = \
            (list(snap["scheduler"][0]), list(snap["scheduler"][1]),
             list(snap["scheduler"][2]), *snap["scheduler"][3:])
        (self.state, self.learning_ahead, self.start_time, self.thinking_time,
         self.last_interval) = snap["controller"]
        self.card = copy.copy(snap["card"])

    def can_undo(self):
        return bool(self.undo_stack)

    def undo(self):
        """Take back the last grade: the card is current again, with its answer shown.
        Commits."""
        if not self.undo_stack:
            raise NothingToUndo("Nothing to undo.")
        snap = self.undo_stack.pop()
        old = snap["card"]
        now = self.db.card(old._id)
        if now is None or (now.grade, now.last_rep) != snap["graded"]:
            self.undo_stack.clear()
            raise NothingToUndo("The card has changed since it was graded.")
        try:
            self.db.update_card_repetition(old)
            self.db.delete_log_rows(snap["first_log_id"], snap["last_log_id"])
            self.db.commit()
        except Exception:
            self.db.con.rollback()
            raise
        self._restore(snap)
        self.state = SELECT_GRADE
        self.reload_counters()
        return old

    def forget_undo(self):
        self.undo_stack.clear()

    def _adopt(self, card_id, last_rep):
        """Make the client's card current, so that its grade is not lost."""
        card = self.db.card(card_id)
        if last_rep is None or card is None or not card.active or card.last_rep != last_rep:
            raise StaleCard(f"card {card_id} is not the current card")
        if self.card is not None and self.state in (SELECT_SHOW, SELECT_GRADE):
            self.scheduler.push_front(self.card._id)   # not shown yet: keep it for next
        self.scheduler.take_from_queue(card._id)
        self.card = card
        self.state = SELECT_GRADE
        self.start_time = self.scheduler.clock()
        self.thinking_time = 0      # unknown: the answer was shown by an earlier process

    # Notifications after cards were added, edited or deleted (default_controller).

    def cards_added(self):
        self.forget_undo()
        self.reload_counters()
        if self.learning_ahead or self.state in (EMPTY, SELECT_AHEAD):
            self.scheduler.reset()
            self.learning_ahead = False
            self.show_new_question()

    def cards_edited(self, card_ids):
        self.forget_undo()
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
                self.scheduler.remove_from_queue_if_present(_id)

    def reset_but_try_to_keep_current_card(self):
        """After activating cards: rebuild the queue, keep the current card if possible."""
        self.forget_undo()
        previous_state = self.state
        previous = self.db.card(self.card._id) if self.card is not None else None
        sch = self.scheduler
        sch.reset()
        sch.rebuild_queue()
        self.reload_counters()
        if previous is None or not previous.active or not sch.is_in_queue(previous):
            self.show_new_question()
        else:
            sch.remove_from_queue_if_present(previous._id)
            self.card = previous
            self.state = previous_state

    def cards_deleted(self, card_ids):
        self.forget_undo()
        for _id in card_ids:
            self.scheduler.remove_from_queue_if_present(_id)
        self.reload_counters()
        if self.card is not None and self.card._id in card_ids:
            self.card = None
            self.show_new_question()
