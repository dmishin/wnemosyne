"""App settings, stored as JSON in the app data folder.

Scheduler keys and defaults follow libmnemosyne/configuration.py.
"""
import json
import os
import shutil
import sqlite3
import uuid

# The desktop Mnemosyne database (it is only copied, never opened).
DEFAULT_SOURCE_DB = "C:/Users/dim/Dropbox/Lang/mnemosyne.db"

DEFAULTS = {
    # Database the app works on. Relative paths are relative to the data folder.
    "db_path": "mnemosyne.db",
    # Copied to db_path (with its _media folder) on first run if db_path does not exist.
    "source_db": DEFAULT_SOURCE_DB,
    # Scheduler (Mnemosyne defaults).
    "day_starts_at": 3,
    "non_memorised_cards_in_hand": 10,
    "randomise_new_cards": False,
    "randomise_scheduled_cards": False,
    "max_scheduled_interval_days": None,
    "max_ret_reps_since_lapse": 999999,
    # Written as object_id in LOADED_DATABASE log rows, like Mnemosyne's machine id.
    "machine_id": None,
}


def data_dir():
    d = os.environ.get("APP_DATA_DIR") or os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "data")
    os.makedirs(d, exist_ok=True)
    return d


class Settings(dict):

    def __init__(self, folder=None):
        super().__init__(DEFAULTS)
        self.folder = folder or data_dir()
        self.path = os.path.join(self.folder, "settings.json")
        if os.path.exists(self.path):
            with open(self.path, encoding="utf-8") as f:
                self.update(json.load(f))
        if not self.get("machine_id"):
            self["machine_id"] = "wnemosyne-" + uuid.uuid4().hex[:12]
            self.save()

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(self), f, indent=2)
        os.replace(tmp, self.path)

    def db_path(self):
        p = self["db_path"]
        return p if os.path.isabs(p) else os.path.join(self.folder, p)

    def ensure_db(self):
        """Copy source_db to db_path on first run. Returns the db path."""
        dst = self.db_path()
        if os.path.exists(dst):
            return dst
        src = self.get("source_db")
        if not src or not os.path.exists(src):
            raise FileNotFoundError(
                f"No database at {dst} and source_db {src!r} does not exist. "
                f"Edit {self.path}.")
        # Media folder first, so a half-done copy is retried on the next start.
        src_media, dst_media = src + "_media", dst + "_media"
        if os.path.isdir(src_media) and not os.path.exists(dst_media):
            shutil.copytree(src_media, dst_media + ".copying")
            os.replace(dst_media + ".copying", dst_media)
        # The desktop app may have the source open, inside a transaction (it then has a
        # -journal). Copy the db with its journal: opening the copy rolls the journal
        # back, which leaves the last state the desktop app committed. Retry if the copy
        # was torn by a write during copying.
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
            raise RuntimeError(f"Could not make an intact copy of {src}; close Mnemosyne "
                               "and start again.")
        os.replace(tmp, dst)
        return dst


def _is_intact(path):
    """Open (and so recover) a copied database and check it."""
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
