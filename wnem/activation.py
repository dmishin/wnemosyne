"""Activating cards and saved sets ("Activate cards" dialog).

Ported from libmnemosyne/criteria/default_criterion.py, databases/SQLite.py
(add/update/delete_criterion, set_current_criterion), databases/SQLite_criterion_applier.py
and pyqt_ui/activate_cards_dlg.py, criterion_wdgt_default.py.

A criterion is (deactivated {(card_type_id, fact_view_id)}, active {tag _id},
forbidden {tag _id}). Row _id=1 ('__DEFAULT__') is the current one; the other rows are
saved sets. The UI uses either active tags, or forbidden tags with all tags active.
"""
from . import db as ev
from .cardtypes import BUILTIN
from .edit import DEFAULT_CRITERION, Editor, EditError, rand_uuid

ADDED_CRITERION = 25
DELETED_CRITERION = 27


def to_json(data):
    deactivated, active, forbidden = data
    return {"deactivated": sorted([list(x) for x in deactivated]),
            "active": sorted(active), "forbidden": sorted(forbidden)}


def from_json(obj):
    try:
        return [{(str(a), str(b)) for a, b in obj.get("deactivated", [])},
                {int(t) for t in obj.get("active", [])},
                {int(t) for t in obj.get("forbidden", [])}]
    except (TypeError, ValueError, AttributeError) as e:
        raise EditError(f"Invalid set: {e}")


class Activation(Editor):

    def tag_ids(self):
        return {r[0] for r in self.con.execute("select _id from tags")}

    def card_types(self):
        """Card types with their fact views and card counts (card type tree)."""
        counts = {(ct, fv): n for ct, fv, n in self.con.execute(
            "select card_type_id, fact_view_id, count() from cards group by 1, 2")}
        names = {i: n for i, n in self.con.execute("select id, name from card_types")}
        type_ids = list(BUILTIN) + sorted({ct for ct, _ in counts} - set(BUILTIN))
        result = []
        for ct in type_ids:
            if ct in BUILTIN:
                views = [(v.id, v.name) for v in BUILTIN[ct].views]
                name = BUILTIN[ct].name
            else:
                base = BUILTIN.get(ct.split("::")[0])
                views = [(v.id, v.name) for v in base.views] if base else \
                    sorted((fv, fv) for c, fv in counts if c == ct)
                name = names.get(ct) or ct.split("::")[-1]
            result.append({"id": ct, "name": name, "views": [
                {"id": fv, "name": vname, "count": counts.get((ct, fv), 0)}
                for fv, vname in views]})
        return result

    def tags(self):
        return [{"id": i, "name": n, "count": c} for i, n, c in self.con.execute(
            """select tags._id, tags.name, count(tags_for_card._card_id) from tags
            left join tags_for_card on tags._id = tags_for_card._tag_id
            group by tags._id order by tags.name""")]

    def state(self):
        criteria = self.con.execute(
            "select _id, id, name, type, data from criteria order by _id").fetchall()
        current = next((c for c in criteria if c[0] == 1), None)
        cur_data = self._parse(current[4]) if current and current[3] == "default" else None
        sets = []
        for _id, id_, name, type_, data in criteria:
            if _id == 1 or type_ != "default":
                continue
            d = self._parse(data)
            sets.append({"id": _id, "name": name, "data": to_json(d),
                         "is_current": d == cur_data})
        sets.sort(key=lambda s: s["name"].lower())
        return {"current": to_json(cur_data) if cur_data else None,
                "current_name": current[2] if current else "",
                "sets": sets, "card_types": self.card_types(), "tags": self.tags(),
                "active_count": self.db.active_count(),
                "card_count": self.con.execute("select count() from cards").fetchone()[0]}

    @staticmethod
    def _parse(data):
        return list(eval(data, {"__builtins__": {}, "set": set}))

    # Criterion rules.

    def is_empty(self, data):
        """DefaultCriterion.is_empty: this set can never contain any cards."""
        deactivated, active, forbidden = data
        all_views = {(t["id"], v["id"]) for t in self.card_types() for v in t["views"]}
        if all_views and all_views <= deactivated:
            return True
        if not active:
            return True
        if self.tag_ids() and self.tag_ids() <= forbidden:
            return True
        return False

    def _where(self, data):
        """SQL condition for 'card is active under data' (the applier's logic)."""
        deactivated, active, forbidden = data
        cond, args = [], []
        if active >= self.tag_ids():
            cond.append("1")
        else:
            # Not correlated: SQLite builds the set of card ids once. A correlated
            # `exists (...)` was planned per card through i_tags_for_card_2 (O(cards²)).
            cond.append(f"""cards._id in (select _card_id from tags_for_card
                where _tag_id in ({",".join("?" * len(active)) or "null"}))""")
            args += sorted(active)
        for ct, fv in sorted(deactivated):
            cond.append("not (cards.card_type_id = ? and cards.fact_view_id = ?)")
            args += [ct, fv]
        if forbidden:
            cond.append(f"""cards._id not in (select _card_id from tags_for_card
                where _tag_id in ({",".join("?" * len(forbidden))}))""")
            args += sorted(forbidden)
        return " and ".join(cond), args

    def count(self, data):
        where, args = self._where(data)
        return self.con.execute(f"select count() from cards where {where}", args).fetchone()[0]

    def apply(self, data, name=""):
        """set_current_criterion + DefaultCriterionApplier.apply_to_database."""
        if self.is_empty(data):
            raise EditError("This set can never contain any cards!")
        if self.con.execute("select 1 from criteria where _id=1").fetchone() is None:
            self.con.execute("insert into criteria(_id, id, name, type, data) "
                             "values(1, ?, '', 'default', '')", (DEFAULT_CRITERION,))
        self.con.execute("update criteria set name=?, type='default', data=? where _id=1",
                         (name, repr(tuple(data))))
        self._log(ev.EDITED_CRITERION, DEFAULT_CRITERION)
        where, args = self._where(data)
        self.con.execute(f"update cards set active = case when {where} then 1 else 0 end", args)

    # Saved sets.

    def save_set(self, name, data):
        """Add a saved set, or update the one with this name. Returns its _id."""
        name = name.strip()
        if not name:
            raise EditError("A saved set needs a name.")
        if self.is_empty(data):
            raise EditError("This set can never contain any cards!")
        row = self.con.execute("select _id, id from criteria where name=? and _id<>1",
                               (name,)).fetchone()
        if row:
            self.con.execute("update criteria set type='default', data=? where _id=?",
                             (repr(tuple(data)), row[0]))
            self._log(ev.EDITED_CRITERION, row[1])
            return row[0]
        id_ = rand_uuid()
        _id = self.con.execute("insert into criteria(id, name, type, data) values(?,?,?,?)",
                               (id_, name, "default", repr(tuple(data)))).lastrowid
        self._log(ADDED_CRITERION, id_)
        return _id

    def rename_set(self, _id, name):
        name = name.strip()
        row = self._set_row(_id)
        if not name:
            raise EditError("A saved set needs a name.")
        if self.con.execute("select 1 from criteria where name=? and _id not in (1, ?)",
                            (name, _id)).fetchone():
            raise EditError(f"There is already a set called '{name}'.")
        self.con.execute("update criteria set name=? where _id=?", (name, _id))
        self._log(ev.EDITED_CRITERION, row[1])

    def delete_set(self, _id):
        row = self._set_row(_id)
        self.con.execute("delete from criteria where _id=?", (_id,))
        self._log(DELETED_CRITERION, row[1])

    def _set_row(self, _id):
        if _id == 1:
            raise EditError("The current selection is not a saved set.")
        row = self.con.execute("select _id, id from criteria where _id=?", (_id,)).fetchone()
        if row is None:
            raise EditError("No such saved set.")
        return row
