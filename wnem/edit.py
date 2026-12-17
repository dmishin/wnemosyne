"""Add, edit and delete cards, as Mnemosyne 2.9 does it.

Ported from libmnemosyne/controllers/default_controller.py (create_new_cards,
edit_card_and_sisters, delete_facts_and_their_cards) and databases/SQLite.py (add_fact,
add_card, update_card, delete_card, tags). The same rows and log events are written, so
the database stays usable by the desktop app.

Not ported: merging duplicates, per-card tags when sister cards differ (tags always go to
all sister cards), media registration (only needed for sync), card type conversion.
"""
import re
import time

from . import activation
from . import db as ev
from .cardtypes import BUILTIN, VIEWS, editable_type
from .db import ALPHABET, UNTAGGED, EditError, rand_uuid  # noqa: F401 (re-exported)


def numeric_string_cmp_key(s):
    """'abc2' < 'abc10' (utils.numeric_string_cmp_key)."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def retain_only_child_tags(names):
    """['a', 'a::b'] -> ['a::b'] (default_controller._retain_only_child_tags)."""
    names = [n.strip() for n in names if n.strip()]
    parents = set()
    for name in names:
        parts = name.split("::")
        parents.update(p for p in ("::".join(parts[:k]) for k in range(1, len(parts)))
                       if p in names)
    return sorted(set(names) - parents)


def tag_string(tag_names):
    return ", ".join(sorted((n for n in tag_names if n != UNTAGGED), key=numeric_string_cmp_key))


def plain_text(data, keys):
    """PlainText renderer: non-empty values joined with newlines."""
    return "\n".join(data[k] for k in keys if data.get(k))


class Duplicates(Exception):
    def __init__(self, facts):
        super().__init__("Cards with the same data already exist.")
        self.facts = facts      # list of fact data dicts


class Editor:

    def __init__(self, db, clock=time.time):
        self.db = db
        self.con = db.con
        self.clock = clock

    def _log(self, event_type, object_id):
        self.db.log(event_type, self.clock(), object_id)

    # Tags.

    def get_or_create_tag(self, name):
        """Return the tag's _id (SQLite.get_or_create_tag_with_name and add_tag)."""
        name = name.strip()
        if name.startswith("::"):
            name = name[2:]
        row = self.con.execute("select _id from tags where name=?", (name,)).fetchone()
        if row:
            return row[0]
        name = name.replace(",", " - ")
        tag_id = UNTAGGED if name == UNTAGGED else rand_uuid()
        _id = self.con.execute("insert into tags(name, extra_data, id) values(?,?,?)",
                               (name, "", tag_id)).lastrowid
        if tag_id != UNTAGGED:
            self._log(ev.ADDED_TAG, tag_id)
            activation.tag_added(self.db, _id, name, self.clock())
        return _id

    def delete_tag_if_unused(self, _tag_id):
        row = self.con.execute("select id from tags where _id=?", (_tag_id,)).fetchone()
        if row is None or row[0] == UNTAGGED:
            return
        if self.con.execute("select 1 from tags_for_card where _tag_id=? limit 1",
                            (_tag_id,)).fetchone():
            return
        self.con.execute("delete from tags where _id=?", (_tag_id,))
        self._log(ev.DELETED_TAG, row[0])
        activation.tag_deleted(self.db, _tag_id, self.clock())

    def _tags_for_names(self, names):
        """Tag _ids (created if needed) for the names, and the cards.tags text."""
        ids = {}
        for name in retain_only_child_tags(names):
            ids[self.get_or_create_tag(name)] = None
        if not ids:
            ids[self.get_or_create_tag(UNTAGGED)] = None
        names = [self.con.execute("select name from tags where _id=?", (t,)).fetchone()[0]
                 for t in ids]
        return list(ids), tag_string(names)

    def _tags_of_cards(self, card_ids):
        return {r[0] for r in self.con.execute(
            f"select _tag_id from tags_for_card where _card_id in ({','.join('?' * len(card_ids))})",
            card_ids)}

    # Facts.

    def duplicates(self, card_type, data, exclude_fact_id=None):
        """Facts of the same card type with equal unique keys (duplicates_for_fact)."""
        fact_ids = set()
        for key in card_type.unique:
            for (fid,) in self.con.execute(
                    "select _fact_id from data_for_fact where key=? and value=?",
                    (key, data.get(key, ""))):
                if fid != exclude_fact_id:
                    fact_ids.add(fid)
        result = []
        for fid in sorted(fact_ids):
            row = self.con.execute("select card_type_id from cards where _fact_id=? limit 1",
                                   (fid,)).fetchone()
            if row and row[0] == card_type.id:
                result.append(self.db.fact_data(fid))
        return result

    def _write_fact_data(self, _fact_id, data):
        self.con.execute("delete from data_for_fact where _fact_id=?", (_fact_id,))
        self.con.executemany("insert into data_for_fact(_fact_id, key, value) values(?,?,?)",
                             ((_fact_id, k, v) for k, v in data.items() if v))

    @staticmethod
    def _checked(card_type, data):
        """The card type's non-empty fields from data; EditError if a required one is missing."""
        data = {k: data[k] for k, _ in card_type.fields
                if isinstance(data.get(k), str) and data[k].strip()}
        if not card_type.is_valid(data):
            raise EditError("Fill in: " + ", ".join(
                label for k, label in card_type.fields if k in card_type.required))
        return data

    def _write_card(self, _id, view, data, tags_text, tag_ids):
        """The pregenerated text columns and the tag rows of a card."""
        if view is not None:
            self.con.execute("update cards set question=?, answer=?, tags=? where _id=?",
                             (plain_text(data, view.q_keys), plain_text(data, view.a_keys),
                              tags_text, _id))
        self.con.execute("delete from tags_for_card where _card_id=?", (_id,))
        self.con.executemany("insert into tags_for_card(_tag_id, _card_id) values(?,?)",
                             ((t, _id) for t in tag_ids))

    # Operations. None of them commits.

    def add(self, card_type_id, data, tag_names, grade=-1, scheduler=None, force=False):
        """create_new_cards. Returns the new cards' _ids."""
        card_type = BUILTIN.get(card_type_id)
        if card_type is None:
            raise EditError(f"Cannot add cards of type {card_type_id}")
        if grade not in (-1, 2, 3, 4, 5):
            raise EditError("Initial grade must be -1 (yet to learn) or 2..5")
        data = self._checked(card_type, data)
        if not force:
            dups = self.duplicates(card_type, data)
            if dups:
                raise Duplicates(dups)
        tag_ids, tags_text = self._tags_for_names(tag_names)
        criterion = activation.current(self.db)
        fact_id = rand_uuid()
        _fact_id = self.con.execute("insert into facts(id) values(?)", (fact_id,)).lastrowid
        self._write_fact_data(_fact_id, data)
        self._log(ev.ADDED_FACT, fact_id)
        now = int(self.clock())
        card_ids = []
        for view in card_type.views:
            card_id = rand_uuid()
            active = activation.is_active(criterion, card_type.id, view.id, tag_ids)
            _id = self.con.execute(
                """insert into cards(id, card_type_id, _fact_id, fact_view_id, grade,
                next_rep, last_rep, easiness, acq_reps, ret_reps, lapses,
                acq_reps_since_lapse, ret_reps_since_lapse, creation_time,
                modification_time, extra_data, scheduler_data, active)
                values(?,?,?,?,-1,-1,-1,2.5,0,0,0,0,0,?,?,'',0,?)""",
                (card_id, card_type.id, _fact_id, view.id, now, now, int(active))).lastrowid
            self._write_card(_id, view, data, tags_text, tag_ids)
            self._log(ev.ADDED_CARD, card_id)
            card_ids.append(_id)
        if grade >= 2:
            cards = [self.db.card(i) for i in card_ids]
            scheduler.set_initial_grade(cards, grade)
            for c in cards:
                self.db.update_card_repetition(c)
        return card_ids

    def edit(self, _card_id, data, tag_names):
        """edit_card_and_sisters, without card type changes. Returns the sister _ids."""
        card = self.db.card(_card_id)
        if card is None:
            raise EditError("No such card")
        card_type = editable_type(card.card_type_id)
        if card_type is None:
            raise EditError(f"Cards of type {card.card_type_id} cannot be edited here")
        data = self._checked(card_type, data)
        fact_id = self.con.execute("select id from facts where _id=?",
                                   (card._fact_id,)).fetchone()[0]
        self._write_fact_data(card._fact_id, data)
        self._log(ev.EDITED_FACT, fact_id)
        sisters = [r[0] for r in self.con.execute("select _id from cards where _fact_id=?",
                                                  (card._fact_id,))]
        old_tags = self._tags_of_cards(sisters)
        tag_ids, tags_text = self._tags_for_names(tag_names)
        criterion = activation.current(self.db)
        now = int(self.clock())
        for _id in sisters:
            c = self.db.card(_id)
            active = activation.is_active(criterion, c.card_type_id, c.fact_view_id, tag_ids)
            self.con.execute("update cards set modification_time=?, active=? where _id=?",
                             (now, int(active), _id))
            self._write_card(_id, VIEWS.get(c.fact_view_id), data, tags_text, tag_ids)
            self._log(ev.EDITED_CARD, c.id)
        for t in old_tags:
            self.delete_tag_if_unused(t)
        return sisters

    def delete(self, _card_id):
        """Delete the card's fact and all its sister cards. Returns the deleted _ids."""
        card = self.db.card(_card_id)
        if card is None:
            raise EditError("No such card")
        cards = self.con.execute("select _id, id from cards where _fact_id=?",
                                 (card._fact_id,)).fetchall()
        old_tags = self._tags_of_cards([_id for _id, _ in cards])
        for _id, id_ in cards:
            self.con.execute("delete from cards where _id=?", (_id,))
            self.con.execute("delete from tags_for_card where _card_id=?", (_id,))
            self._log(ev.DELETED_CARD, id_)
        fact_id = self.con.execute("select id from facts where _id=?",
                                   (card._fact_id,)).fetchone()
        self.con.execute("delete from facts where _id=?", (card._fact_id,))
        self.con.execute("delete from data_for_fact where _fact_id=?", (card._fact_id,))
        if fact_id:
            self._log(ev.DELETED_FACT, fact_id[0])
        for t in sorted(old_tags):
            self.delete_tag_if_unused(t)
        return [_id for _id, _ in cards]
