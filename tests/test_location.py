"""Data location: new empty database, copy, move and import (wnem/location.py)."""
import os
import sqlite3

import pytest

from conftest import Clock
from test_scheduler import NOW
from wnem import activation
from wnem import location as loc
from wnem.db import Database
from wnem.edit import Editor


def make_source(path):
    """A Mnemosyne 2 database with 2000 cards (and a media file)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    loc.create_empty(path)
    open(os.path.join(path + "_media", "a.png"), "wb").write(b"png")
    con = sqlite3.connect(path)
    con.executemany("insert into cards (question) values (?)", [("x" * 500,)] * 2000)
    con.commit()
    return con


def test_create_empty_is_like_mnemosyne_new(tmp_path):
    path = str(tmp_path / "new" / "mnemosyne.db")
    loc.create_empty(path)
    assert os.path.isdir(path + "_media")
    db = Database(path)
    assert db.con.execute("select count() from cards").fetchone()[0] == 0
    assert db.con.execute("select count() from log").fetchone()[0] == 0
    assert db.con.execute("select partner, _last_log_id from partnerships").fetchall() == \
        [("log.txt", 0)]
    (tid,) = db.con.execute("select _id from tags where id='__UNTAGGED__'").fetchone()
    assert activation.current(db) == [set(), {tid}, set()]
    assert db.con.execute("select data from criteria where _id=1").fetchone()[0] == \
        f"(set(), {{{tid}}}, set())"
    # Cards added to it, with a new tag, are active.
    ed = Editor(db, clock=Clock(NOW))
    ed.add("1", {"f": "a", "b": "A"}, ["lang"])
    ed.add("1", {"f": "b", "b": "B"}, [])
    assert db.con.execute("select count() from cards where active=1").fetchone()[0] == 2
    db.close()


def test_copy_while_desktop_app_is_in_a_transaction(tmp_path):
    src = str(tmp_path / "src" / "mnemosyne.db")
    con = make_source(src)
    # Like Mnemosyne: a long open transaction, with pages spilled to the file.
    con.execute("pragma cache_size=1")
    con.execute("delete from cards where _id > 10")
    con.execute("update cards set question='changed'")
    assert os.path.exists(src + "-journal")

    dst = str(tmp_path / "data" / "mnemosyne.db")
    os.makedirs(os.path.dirname(dst))
    loc.copy_database(src, dst)
    copy = sqlite3.connect(dst)
    assert copy.execute("select count(), min(question) from cards").fetchone() == (2000, "x" * 500)
    copy.close()
    assert not os.path.exists(dst + "-journal") and not os.path.exists(dst + ".copying")
    assert os.path.exists(os.path.join(dst + "_media", "a.png"))
    con.rollback()
    con.close()
    assert sqlite3.connect(src).execute("select count() from cards").fetchone()[0] == 2000


def test_move(tmp_path):
    db = str(tmp_path / "a" / "mnemosyne.db")
    make_source(db).close()
    new = loc.move_data(db, str(tmp_path / "b"))
    assert new == str(tmp_path / "b" / "mnemosyne.db")
    assert loc.card_count(new) == 2000 and os.path.exists(os.path.join(new + "_media", "a.png"))
    assert not os.path.exists(db) and not os.path.exists(db + "_media")
    # Refused: the same folder, or a folder that already has data. Nothing is touched.
    with pytest.raises(ValueError):
        loc.move_data(new, str(tmp_path / "b"))
    make_source(db).close()
    with pytest.raises(ValueError):
        loc.move_data(db, str(tmp_path / "b"))
    assert loc.card_count(db) == 2000 and loc.card_count(new) == 2000


def test_import_keeps_a_backup(tmp_path):
    src = str(tmp_path / "src" / "mnemosyne.db")
    make_source(src).close()
    db = str(tmp_path / "data" / "mnemosyne.db")
    loc.create_empty(db)
    open(os.path.join(db + "_media", "mine.png"), "wb").write(b"mine")
    loc.import_db(src, db)
    assert loc.card_count(db) == 2000 and os.path.exists(os.path.join(db + "_media", "a.png"))
    assert loc.card_count(db + ".bak") == 0
    # The backup itself can be imported (restored): back to the empty database.
    loc.import_db(db + ".bak", db)
    assert loc.card_count(db) == 0 and loc.card_count(db + ".bak") == 2000
    assert os.path.exists(os.path.join(db + "_media", "mine.png"))
    loc.import_db(src, db)
    # A stale (not hot) journal next to the source is not left behind.
    open(src + "-journal", "wb").write(b"\0" * 1024)
    loc.import_db(src, db)
    os.remove(src + "-journal")
    assert not [f for f in os.listdir(os.path.dirname(db)) if "journal" in f or "importing" in f]
    # Each import replaces the backup.
    loc.import_db(src, db)
    assert loc.card_count(db + ".bak") == 2000
    with pytest.raises(ValueError):
        loc.import_db(db, db)
    # Not a Mnemosyne database: nothing changes.
    open(tmp_path / "junk.db", "wb").write(b"not a database")
    with pytest.raises(ValueError):
        loc.import_db(str(tmp_path / "junk.db"), db)
    other = sqlite3.connect(tmp_path / "other.db")
    other.execute("create table cards(_id integer primary key)")
    other.commit()
    other.close()
    with pytest.raises(ValueError):
        loc.import_db(str(tmp_path / "other.db"), db)
    assert loc.card_count(db) == 2000 and loc.card_count(db + ".bak") == 2000
    assert not [f for f in os.listdir(os.path.dirname(db)) if "importing" in f]


def test_import_while_desktop_app_is_in_a_transaction(tmp_path):
    src = str(tmp_path / "src" / "mnemosyne.db")
    con = make_source(src)
    con.execute("pragma cache_size=1")
    con.execute("delete from cards where _id > 10")      # hot journal, uncommitted
    db = str(tmp_path / "data" / "mnemosyne.db")
    loc.create_empty(db)
    loc.import_db(src, db)
    assert loc.card_count(db) == 2000
    con.rollback()
    con.close()
