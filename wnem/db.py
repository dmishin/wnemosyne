"""Access to a Mnemosyne 2.x SQLite database.

Queries are ported from libmnemosyne/databases/SQLite.py, SQLite_statistics.py and
SQLite_logging.py. The schema is never changed; only repetition columns of cards and
new log rows are written. Callers serialise access (one lock in app.py).
"""
import sqlite3
from dataclasses import dataclass, fields

# openSM2sync/log_entry.py EventTypes
STARTED_PROGRAM = 1
STOPPED_PROGRAM = 2
STARTED_SCHEDULER = 3
LOADED_DATABASE = 4
SAVED_DATABASE = 5
ADDED_CARD = 6
EDITED_CARD = 7
DELETED_CARD = 8
REPETITION = 9
ADDED_TAG = 10
DELETED_TAG = 12
ADDED_FACT = 16
EDITED_FACT = 17
DELETED_FACT = 18
EDITED_CRITERION = 26
WARNED_TOO_MANY_CARDS = 29


@dataclass
class Card:
    _id: int
    id: str
    card_type_id: str
    _fact_id: int
    fact_view_id: str
    question: str
    answer: str
    tags: str
    grade: int
    next_rep: int
    last_rep: int
    easiness: float
    acq_reps: int
    ret_reps: int
    lapses: int
    acq_reps_since_lapse: int
    ret_reps_since_lapse: int
    creation_time: int
    modification_time: int
    scheduler_data: int
    active: int

    def to_dict(self):
        return {f.name: getattr(self, f.name) for f in fields(self)}


CARD_COLUMNS = ", ".join(f.name for f in fields(Card))


def _sort_sql(sort_key):
    return {"": "_id", "random": "random()", "interval": "next_rep - last_rep",
            "-interval": "last_rep - next_rep", "next_rep": "next_rep"}[sort_key]


class Database:

    def __init__(self, path, max_ret_reps_since_lapse=999999):
        self.path = path
        self.max_ret_reps_since_lapse = max_ret_reps_since_lapse
        self.con = sqlite3.connect(path, check_same_thread=False)
        version = self.con.execute(
            "select value from global_variables where key='version'").fetchone()
        if version is None or version[0] != "4":
            raise RuntimeError(f"{path}: unsupported Mnemosyne database version {version}")

    def close(self):
        self.con.close()

    def commit(self):
        self.con.commit()

    def media_dir(self):
        return self.path + "_media"

    # Cards.

    def card(self, _card_id):
        row = self.con.execute(f"select {CARD_COLUMNS} from cards where _id=?",
                               (_card_id,)).fetchone()
        return Card(*row) if row else None

    def fact_data(self, _fact_id):
        return dict(self.con.execute(
            "select key, value from data_for_fact where _fact_id=?", (_fact_id,)))

    def update_card_repetition(self, card):
        """Like SQLite.update_card(card, repetition_only=True)."""
        self.con.execute(
            """update cards set grade=?, next_rep=?, last_rep=?, easiness=?, acq_reps=?,
            ret_reps=?, lapses=?, acq_reps_since_lapse=?, ret_reps_since_lapse=?,
            scheduler_data=?, active=? where _id=?""",
            (card.grade, card.next_rep, card.last_rep, card.easiness, card.acq_reps,
             card.ret_reps, card.lapses, card.acq_reps_since_lapse,
             card.ret_reps_since_lapse, card.scheduler_data, card.active, card._id))

    # Queue queries used by the scheduler.

    def _ids(self, sql, args):
        return [(r[0], r[1]) for r in self.con.execute(sql, args)]

    def cards_due_for_ret_rep(self, timestamp, sort_key="", limit=-1):
        return self._ids(f"""select _id, _fact_id from cards where active=1 and grade>=2
            and ?>=next_rep and ret_reps_since_lapse<=? order by {_sort_sql(sort_key)}
            limit ?""", (timestamp, self.max_ret_reps_since_lapse, limit))

    def cards_to_relearn(self, grade, sort_key="", limit=-1):
        return self._ids(f"""select _id, _fact_id from cards where active=1 and grade=?
            and lapses>0 order by {_sort_sql(sort_key)} limit ?""", (grade, limit))

    def cards_new_memorising(self, grade, sort_key="", limit=-1):
        return self._ids(f"""select _id, _fact_id from cards where active=1 and grade=?
            and lapses=0 order by {_sort_sql(sort_key)} limit ?""", (grade, limit))

    def cards_unseen(self, sort_key="", limit=-1):
        return self._ids(f"""select _id, _fact_id from cards where active=1 and grade=-1
            order by {_sort_sql(sort_key)} limit ?""", (limit,))

    def cards_learn_ahead(self, timestamp, sort_key="", limit=-1):
        return self._ids(f"""select _id, _fact_id from cards where active=1 and grade>=2
            and ?<next_rep and ret_reps_since_lapse<=? order by {_sort_sql(sort_key)}
            limit ?""", (timestamp, self.max_ret_reps_since_lapse, limit))

    # Counters.

    def _count(self, sql, args=()):
        return self.con.execute(sql, args).fetchone()[0]

    def active_count(self):
        return self._count("select count() from cards where active=1")

    def non_memorised_count(self):
        return self._count("select count() from cards where active=1 and grade<2")

    def scheduled_count(self, timestamp):
        return self._count("""select count() from cards where active=1 and grade>=2
            and ?>=next_rep and ret_reps_since_lapse<=?""",
                           (timestamp, self.max_ret_reps_since_lapse))

    def card_count_scheduled_between(self, start, stop):
        return self._count("""select count() from cards where grade>=2 and ?<=next_rep
            and next_rep<? and ret_reps_since_lapse<=? and active=1""",
                           (start, stop, self.max_ret_reps_since_lapse))

    def sister_card_count_scheduled_between(self, card, start, stop):
        return self._count("""select count() from cards where _fact_id=? and _id<>?
            and active=1 and grade>=2 and ?<=next_rep and next_rep<?""",
                           (card._fact_id, card._id, start, stop))

    # Log based queries.

    def fact_ids_forgotten_and_learned_today(self, start_of_day, end_of_day):
        return [r[0] for r in self.con.execute(
            """select cards._fact_id from log inner join cards where
            log.object_id = cards.id and log.timestamp >= :s and log.timestamp < :e
            and log.event_type = :t and log.grade >= 2 and log.object_id in (
              select object_id from log where timestamp >= :s and timestamp < :e
              and event_type = :t and grade < 2 and ret_reps > 0 group by object_id)
            group by log.object_id""",
            {"s": start_of_day, "e": end_of_day, "t": REPETITION})]

    def fact_ids_newly_learned_today(self, start_of_day, end_of_day):
        return [r[0] for r in self.con.execute(
            """select cards._fact_id from log inner join cards where
            log.object_id = cards.id and ?<=log.timestamp and log.timestamp<?
            and log.event_type=? and log.grade>=2 and log.ret_reps==0""",
            (start_of_day, end_of_day, REPETITION))]

    def has_already_warned_today(self, start_of_day, end_of_day):
        return self.con.execute(
            """select 1 from log where ?<=timestamp and timestamp<? and event_type=?
            limit 1""", (start_of_day, end_of_day, WARNED_TOO_MANY_CARDS)).fetchone() \
            is not None

    # Log writes.

    def log_repetition(self, timestamp, card, scheduled_interval, actual_interval,
                       thinking_time):
        self.con.execute(
            """insert into log(event_type, timestamp, object_id, grade, easiness,
            acq_reps, ret_reps, lapses, acq_reps_since_lapse, ret_reps_since_lapse,
            scheduled_interval, actual_interval, thinking_time, next_rep, scheduler_data)
            values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (REPETITION, int(timestamp), card.id, card.grade, card.easiness,
             card.acq_reps, card.ret_reps, card.lapses, card.acq_reps_since_lapse,
             card.ret_reps_since_lapse, scheduled_interval, actual_interval,
             int(thinking_time), card.next_rep, card.scheduler_data))

    def log_warn_about_too_many_cards(self, timestamp):
        self.con.execute("insert into log(event_type, timestamp) values(?,?)",
                         (WARNED_TOO_MANY_CARDS, int(timestamp)))

    def log_loaded_database(self, timestamp, machine_id, scheduled_count,
                            non_memorised_count, active_count):
        self.con.execute(
            """insert into log(event_type, timestamp, object_id, acq_reps, ret_reps,
            lapses) values(?,?,?,?,?,?)""",
            (LOADED_DATABASE, int(timestamp), machine_id, scheduled_count,
             non_memorised_count, active_count))
