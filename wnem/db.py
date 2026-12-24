"""Access to a Mnemosyne 2.x SQLite database.

Queries are ported from libmnemosyne/databases/SQLite.py, SQLite_statistics.py and
SQLite_logging.py. The schema is never changed. Callers serialise access (one lock in
app.py) and commit.
"""
import random
import sqlite3
from dataclasses import asdict, dataclass, fields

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
ADDED_CRITERION = 25
EDITED_CRITERION = 26
DELETED_CRITERION = 27
WARNED_TOO_MANY_CARDS = 29

UNTAGGED = "__UNTAGGED__"
ALPHABET = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXZY0123456789"  # as in utils.py


def rand_uuid():
    """Id of a new fact, card, tag or criterion (utils.rand_uuid)."""
    return "".join(random.choice(ALPHABET) for _ in range(22))


class EditError(Exception):
    """A change the user asked for that cannot be made (shown to the user, HTTP 400)."""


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
        return asdict(self)


CARD_COLUMNS = ", ".join(f.name for f in fields(Card))

# Sort keys of the card browser.
LIST_SORTS = {"question": "question", "answer": "answer", "tags": "tags", "grade": "grade",
              "next_rep": "next_rep", "last_rep": "last_rep", "easiness": "easiness",
              "lapses": "lapses", "reps": "acq_reps + ret_reps", "created": "creation_time",
              "id": "_id"}
LIST_COLUMNS = {"id": "_id", "question": "question", "answer": "answer", "tags": "tags",
                "grade": "grade", "next_rep": "next_rep", "last_rep": "last_rep",
                "easiness": "easiness", "reps": "acq_reps + ret_reps", "lapses": "lapses",
                "active": "active"}
HISTORY_COLUMNS = ["timestamp", "grade", "easiness", "scheduled_interval", "actual_interval",
                   "thinking_time", "next_rep"]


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

    def sister_count(self, _fact_id):
        return self._count("select count() from cards where _fact_id=?", (_fact_id,))

    def tag_names_for_card(self, _card_id):
        return [n for (n,) in self.con.execute(
            """select name from tags join tags_for_card on tags._id = tags_for_card._tag_id
            where _card_id=? and name != ? order by name""", (_card_id, UNTAGGED))]

    def card_history(self, card):
        return [dict(zip(HISTORY_COLUMNS, r)) for r in self.con.execute(
            f"""select {", ".join(HISTORY_COLUMNS)} from log where event_type=? and object_id=?
            order by timestamp""", (REPETITION, card.id))]

    def thinking_time(self, card):
        """{average, total} seconds over the card's repetitions (SQLite_statistics:
        average_thinking_time, total_thinking_time; 0 without any)."""
        avg, total = self.con.execute(
            """select avg(thinking_time), sum(thinking_time) from log where object_id=?
            and event_type=?""", (card.id, REPETITION)).fetchone()
        return {"average": avg or 0, "total": total or 0}

    def card_list(self, q="", tag="", active=None, sort="id", desc=False, offset=0, limit=100):
        """(total, [row dict]) of the card browser, from the pregenerated columns."""
        where, args = [], []
        for word in q.split():
            where.append("(question like ? or answer like ? or tags like ?)")
            args += [f"%{word}%"] * 3
        if tag:
            where.append("""_id in (select _card_id from tags_for_card join tags
                            on tags._id = tags_for_card._tag_id where tags.name = ?)""")
            args.append(tag)
        if active is not None:
            where.append("active = ?")
            args.append(int(active))
        sql_where = ("where " + " and ".join(where)) if where else ""
        order = LIST_SORTS.get(sort, "_id") + (" desc" if desc else "")
        total = self._count(f"select count() from cards {sql_where}", args)
        rows = self.con.execute(
            f"""select {", ".join(LIST_COLUMNS.values())} from cards {sql_where}
            order by {order}, _id limit ? offset ?""", args + [limit, offset])
        return total, [dict(zip(LIST_COLUMNS, r)) for r in rows]

    # Tags.

    def tags_with_counts(self, include_untagged=False):
        """[{id, name, count, active}] of all tags, by name; count = cards with the tag,
        active = active cards with the tag."""
        return [{"id": i, "name": n, "count": c, "active": a} for i, n, c, a in self.con.execute(
            """select tags._id, tags.name, count(tags_for_card._card_id),
            count(case when cards.active=1 then 1 end) from tags
            left join tags_for_card on tags._id = tags_for_card._tag_id
            left join cards on cards._id = tags_for_card._card_id
            where ? or tags.name != ? group by tags._id order by tags.name""",
            (include_untagged, UNTAGGED))]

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

    def max_log_id(self):
        return self.con.execute("select coalesce(max(_id), 0) from log").fetchone()[0]

    def delete_log_rows(self, first_id, last_id):
        """Undo of a grade (not in Mnemosyne): drop the rows it wrote."""
        self.con.execute("delete from log where _id between ? and ?", (first_id, last_id))

    def log(self, event_type, timestamp, object_id=None):
        self.con.execute("insert into log(event_type, timestamp, object_id) values(?,?,?)",
                         (event_type, int(timestamp), object_id))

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
        self.log(WARNED_TOO_MANY_CARDS, timestamp)

    def log_loaded_database(self, timestamp, machine_id, scheduled_count,
                            non_memorised_count, active_count):
        self.con.execute(
            """insert into log(event_type, timestamp, object_id, acq_reps, ret_reps,
            lapses) values(?,?,?,?,?,?)""",
            (LOADED_DATABASE, int(timestamp), machine_id, scheduled_count,
             non_memorised_count, active_count))
