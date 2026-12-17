import os
import sqlite3
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from wnem.db import Database  # noqa: E402

SCHEMA = open(os.path.join(ROOT, "tests", "schema.sql"), encoding="utf-8").read()
SAMPLE_DB = "C:/Users/dim/Prog/mnemosyne-2.9/mnemosyne.db"

CONFIG = {
    "day_starts_at": 3,
    "non_memorised_cards_in_hand": 10,
    "randomise_new_cards": False,
    "randomise_scheduled_cards": False,
    "max_scheduled_interval_days": None,
    "max_ret_reps_since_lapse": 999999,
}


class FakeRng:
    """Deterministic: choice -> first element, uniform -> 0, shuffle -> no-op."""

    def choice(self, seq):
        return seq[0]

    def uniform(self, a, b):
        return 0.0

    def shuffle(self, seq):
        pass


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


class Builder:
    """Creates an empty Mnemosyne database and adds facts and cards to it."""

    def __init__(self, path):
        self.path = str(path)
        con = sqlite3.connect(self.path)
        con.executescript(SCHEMA)
        con.execute("insert into global_variables(key, value) values('version', '4')")
        con.commit()
        self.con = con
        self.n = 0

    def fact(self, **data):
        self.n += 1
        cur = self.con.execute("insert into facts(id) values(?)", (f"fact{self.n}",))
        fid = cur.lastrowid
        for k, v in data.items():
            self.con.execute("insert into data_for_fact(_fact_id, key, value) values(?,?,?)",
                             (fid, k, v))
        return fid

    def card(self, fact_id, fact_view_id="1.1", grade=-1, next_rep=-1, last_rep=-1,
             easiness=2.5, acq_reps=0, ret_reps=0, lapses=0, acq_reps_since_lapse=0,
             ret_reps_since_lapse=0, active=1, tags="", question="q", answer="a"):
        self.n += 1
        cur = self.con.execute(
            """insert into cards(id, card_type_id, _fact_id, fact_view_id, question, answer,
            tags, grade, next_rep, last_rep, easiness, acq_reps, ret_reps, lapses,
            acq_reps_since_lapse, ret_reps_since_lapse, creation_time, modification_time,
            active) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (f"card{self.n}", fact_view_id.split(".")[0], fact_id, fact_view_id, question,
             answer, tags, grade, next_rep, last_rep, easiness, acq_reps, ret_reps, lapses,
             acq_reps_since_lapse, ret_reps_since_lapse, 0, 0, active))
        return cur.lastrowid

    def done(self):
        self.con.commit()
        self.con.close()
        return Database(self.path)


@pytest.fixture
def builder(tmp_path):
    return Builder(tmp_path / "test.db")
