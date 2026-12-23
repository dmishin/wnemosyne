"""Where the data lives: the database file and its media folder (<db>_media), as Mnemosyne keeps
them. A new empty database, moving both to another folder, and importing a Mnemosyne database
(a copy: the desktop app may have the source open, it is never opened in place for writing).
"""
import os
import shutil
import sqlite3

from .activation import DEFAULT_CRITERION, serialise

DB_NAME = "mnemosyne.db"
SCHEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schema.sql")


def media_dir(db_path):
    return db_path + "_media"


def same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def create_empty(db_path):
    """SQLite.new(): the schema, version 4, the log.txt partnership, the __UNTAGGED__ tag and
    the default criterion with that tag active. Mnemosyne logs none of these."""
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    os.makedirs(media_dir(db_path), exist_ok=True)
    tmp = db_path + ".new"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    try:
        with open(SCHEMA, encoding="utf-8") as f:
            con.executescript(f.read())
        con.execute("insert into global_variables(key, value) values('version', '4')")
        con.execute("insert into partnerships(partner, _last_log_id) values('log.txt', 0)")
        tag_id = con.execute("""insert into tags(name, extra_data, id)
            values('__UNTAGGED__', '', '__UNTAGGED__')""").lastrowid
        con.execute("insert into criteria(_id, id, name, type, data) values(1, ?, ?, 'default', ?)",
                    (DEFAULT_CRITERION, DEFAULT_CRITERION, serialise([set(), {tag_id}, set()])))
        con.commit()
    finally:
        con.close()
    os.replace(tmp, db_path)


def card_count(db_path):
    con = sqlite3.connect(db_path)
    try:
        return con.execute("select count() from cards").fetchone()[0]
    finally:
        con.close()


def copy_database(src, dst):
    """Copy src (and its media folder, if any) to dst, which must not exist. The desktop app may
    have src open inside a transaction (it then has a -journal): the db is copied with its
    journal, and opening the copy rolls the journal back to the last committed state. A copy
    torn by a write during copying is retried."""
    src_media, dst_media = media_dir(src), media_dir(dst)
    if os.path.isdir(src_media):
        shutil.copytree(src_media, dst_media + ".copying", dirs_exist_ok=True)
        os.replace(dst_media + ".copying", dst_media)
    else:
        os.makedirs(dst_media, exist_ok=True)
    tmp = dst + ".copying"
    for attempt in range(5):
        for p in (tmp, tmp + "-journal"):
            if os.path.exists(p):
                os.remove(p)
        shutil.copyfile(src, tmp)
        if os.path.exists(src + "-journal"):
            shutil.copyfile(src + "-journal", tmp + "-journal")
        if _is_intact(tmp):
            break
    else:
        os.remove(tmp)
        raise RuntimeError(f"Could not make an intact copy of {src}; close Mnemosyne and try "
                           "again.")
    os.replace(tmp, dst)
    # Opening the copy deleted a hot journal after rolling it back; one SQLite left alone was
    # not hot (a stale journal) and belongs to nothing now.
    if os.path.exists(tmp + "-journal"):
        os.remove(tmp + "-journal")


def _is_intact(path):
    """Open (and so recover) a copied database and check that it is a Mnemosyne 2 one."""
    try:
        con = sqlite3.connect(path)
        try:
            ok = con.execute("pragma quick_check").fetchone()[0] == "ok"
            con.execute("select count() from cards").fetchone()
            return ok
        finally:
            con.close()
    except sqlite3.DatabaseError:
        return False


def check_sqlite_file(path):
    """Raise ValueError unless path is an SQLite file. The source itself is never opened: the
    desktop app may be inside a transaction, and only a copy can be rolled back."""
    try:
        with open(path, "rb") as f:
            ok = f.read(16) == b"SQLite format 3\0"
    except OSError as e:
        raise ValueError(f"Cannot read {path}: {e.strerror}")
    if not ok:
        raise ValueError(f"{path} is not a Mnemosyne database.")


def check_mnemosyne_db(path):
    """Raise ValueError unless path (a closed copy) is a Mnemosyne 2.x database (version 4)."""
    try:
        con = sqlite3.connect(path)
        try:
            v = con.execute("select value from global_variables where key='version'").fetchone()
        finally:
            con.close()
    except sqlite3.DatabaseError:
        v = None
    if v is None or v[0] != "4":
        raise ValueError(f"{path} is not a Mnemosyne 2 database.")


def move_data(db_path, folder):
    """Move the database and its media folder into folder. Returns the new db path.
    The database must be closed."""
    new = os.path.join(os.path.abspath(folder), DB_NAME)
    if same_path(os.path.dirname(os.path.abspath(db_path)), folder):
        raise ValueError("The data is already in this folder.")
    for p in (new, media_dir(new)):
        if os.path.exists(p):
            raise ValueError(f"{p} already exists.")
    os.makedirs(folder, exist_ok=True)
    moved = []
    try:
        for a, b in ((media_dir(db_path), media_dir(new)), (db_path, new)):
            if os.path.exists(a):
                shutil.move(a, b)
                moved.append((a, b))
    except BaseException:
        for a, b in reversed(moved):
            shutil.move(b, a)
        raise
    return new


def backup_path(db_path):
    return db_path + ".bak"


def _remove(path):
    if os.path.isdir(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)


def import_db(src, db_path):
    """Replace db_path (closed) with a copy of src and its media. The copy is made and checked
    beside the current files first; only then do they become the .bak files (replacing earlier
    ones). So a failed import changes nothing, and the backup itself can be imported."""
    if same_path(src, db_path):
        raise ValueError("This is the current database.")
    check_sqlite_file(src)
    stage = db_path + ".importing"
    for p in (stage, media_dir(stage)):
        _remove(p)
    try:
        copy_database(src, stage)
        check_mnemosyne_db(stage)
    except BaseException:
        for p in (stage, media_dir(stage)):
            _remove(p)
        raise
    bak = backup_path(db_path)
    for p in (bak, media_dir(bak)):
        _remove(p)
    for a, b in ((db_path, bak), (media_dir(db_path), media_dir(bak)),
                 (stage, db_path), (media_dir(stage), media_dir(db_path))):
        if os.path.exists(a):
            os.replace(a, b)
