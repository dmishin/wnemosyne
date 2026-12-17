import os
import sqlite3

from wnem.settings import Settings


def make_source(path):
    con = sqlite3.connect(path)
    con.execute("create table cards (_id integer primary key, q text)")
    con.executemany("insert into cards (q) values (?)", [("x" * 500,)] * 2000)
    con.commit()
    return con


def test_copy_while_desktop_app_is_in_a_transaction(tmp_path):
    src = str(tmp_path / "src" / "mnemosyne.db")
    os.makedirs(os.path.dirname(src))
    os.makedirs(src + "_media")
    open(os.path.join(src + "_media", "a.png"), "wb").write(b"png")
    con = make_source(src)
    # Like Mnemosyne: a long open transaction, with pages spilled to the file.
    con.execute("pragma cache_size=1")
    con.execute("delete from cards where _id > 10")
    con.execute("update cards set q='changed'")
    assert os.path.exists(src + "-journal")

    data = tmp_path / "data"
    data.mkdir()
    s = Settings(str(data))
    s["source_db"] = src
    dst = s.ensure_db()

    copy = sqlite3.connect(dst)
    assert copy.execute("select count(), min(q) from cards").fetchone() == (2000, "x" * 500)
    copy.close()
    assert not os.path.exists(dst + "-journal")
    assert not os.path.exists(dst + ".copying")
    assert os.path.exists(os.path.join(dst + "_media", "a.png"))
    con.rollback()
    con.close()
    # The source is untouched.
    assert sqlite3.connect(src).execute("select count() from cards").fetchone()[0] == 2000


def test_existing_copy_is_kept(tmp_path):
    s = Settings(str(tmp_path))
    open(s.db_path(), "wb").write(b"mine")
    s["source_db"] = str(tmp_path / "missing.db")
    assert open(s.ensure_db(), "rb").read() == b"mine"
