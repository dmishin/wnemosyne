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
    # Custom CSS per tag for the card text: {tag name: css}. A tag's style also applies to
    # its subtags (lang::ja gets the style of lang).
    "tag_styles": {},
    # Web search for a word selected in a card: [{name, url with %s, tags}]. Empty tags: all
    # cards; a tag also covers its subtags. The order is the order in the menu.
    "search_engines": [
        {"name": "Google", "url": "https://www.google.com/search?q=%s", "tags": []},
        {"name": "Wikipedia", "url": "https://en.wikipedia.org/w/index.php?search=%s", "tags": []},
        {"name": "Wiktionary", "url": "https://en.wiktionary.org/wiki/Special:Search?search=%s",
         "tags": []},
        {"name": "Jisho", "url": "https://jisho.org/search/%s", "tags": ["日本語"]},
        {"name": "Kakijun (stroke order)",
         "url": "https://kakijun.jp/main/u_kensaku.php?kjonesearchtext=%s", "tags": ["日本語"]},
        {"name": "Weblio", "url": "https://www.weblio.jp/content/%s", "tags": ["日本語"]},
        {"name": "Google Translate", "url": "https://translate.google.com/?sl=ka&tl=en&text=%s",
         "tags": ["ge"]},
        {"name": "Glosbe", "url": "https://glosbe.com/ka/en/%s", "tags": ["ge"]},
    ],
}

# Scheduler settings the settings page may change: (type, minimum, maximum).
EDITABLE = {
    "day_starts_at": (int, 0, 23),
    "non_memorised_cards_in_hand": (int, 1, 1000),
    "randomise_new_cards": (bool, None, None),
    "randomise_scheduled_cards": (bool, None, None),
    "max_scheduled_interval_days": (int, 1, 100000),     # None: no limit
}


def validate_scheduler(values):
    """Checked copy of the editable scheduler settings in values. Raises ValueError."""
    out = {}
    for key, value in values.items():
        if key not in EDITABLE:
            raise ValueError(f"Unknown setting {key!r}")
        kind, lo, hi = EDITABLE[key]
        if kind is bool:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false")
        elif value is None and key == "max_scheduled_interval_days":
            pass
        else:
            if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
                raise ValueError(f"{key} must be a whole number from {lo} to {hi}")
        out[key] = value
    return out


def validate_tag_styles(styles):
    """{tag: css} without empty entries. The CSS goes inside one nested rule block, so its
    braces must balance (it cannot close the block and style the whole page)."""
    if not isinstance(styles, dict):
        raise ValueError("tag_styles must be an object")
    out = {}
    for tag, css in styles.items():
        tag, css = str(tag).strip(), str(css or "").strip()
        if not tag or not css:
            continue
        depth = 0
        for ch in css:
            depth += (ch == "{") - (ch == "}")
            if depth < 0:
                break
        if depth != 0:
            raise ValueError(f"The style for tag '{tag}' has unbalanced braces")
        if "</" in css:
            raise ValueError(f"The style for tag '{tag}' contains '</'")
        out[tag] = css
    return out


def validate_search_engines(engines):
    """Checked copy of [{name, url, tags}]. Raises ValueError."""
    if not isinstance(engines, list):
        raise ValueError("search_engines must be a list")
    out = []
    for e in engines:
        if not isinstance(e, dict):
            raise ValueError("Each search engine must be an object")
        name = str(e.get("name") or "").strip()
        url = str(e.get("url") or "").strip()
        if not name:
            raise ValueError("A search engine has no name")
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError(f"The URL of '{name}' must start with http:// or https://")
        if "%s" not in url:
            raise ValueError(f"The URL of '{name}' must contain %s for the searched word")
        tags = e.get("tags") or []
        if isinstance(tags, str):
            tags = tags.split(",")
        if not isinstance(tags, list):
            raise ValueError(f"The tags of '{name}' must be a list")
        tags = [t for t in (str(t).strip() for t in tags) if t and t != "__UNTAGGED__"]
        out.append({"name": name, "url": url, "tags": list(dict.fromkeys(tags))})
    return out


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
            json.dump(dict(self), f, indent=2, ensure_ascii=False)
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
