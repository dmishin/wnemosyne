"""Built-in Mnemosyne card types (libmnemosyne/card_types/*.py).

Cloned types ('1::my type') share their parent's fields and fact view ids.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class FactView:
    id: str
    name: str
    q_keys: tuple
    a_keys: tuple


@dataclass(frozen=True)
class CardType:
    id: str
    name: str
    fields: tuple            # (key, label)
    views: tuple             # FactView
    required: tuple
    unique: tuple

    def is_valid(self, data):
        return all(data.get(k, "").strip() for k in self.required)

    def to_dict(self):
        return {"id": self.id, "name": self.name,
                "fields": [{"key": k, "label": l, "required": k in self.required}
                           for k, l in self.fields],
                "views": [{"id": v.id, "name": v.name} for v in self.views]}


FRONT_TO_BACK = CardType(
    "1", "Front-to-back only", (("f", "Front"), ("b", "Back")),
    (FactView("1.1", "Front-to-back", ("f",), ("b",)),),
    required=("f",), unique=("f",))

BOTH_WAYS = CardType(
    "2", "Front-to-back and back-to-front", (("f", "Front"), ("b", "Back")),
    (FactView("2.1", "Front-to-back", ("f",), ("b",)),
     FactView("2.2", "Back-to-front", ("b",), ("f",))),
    required=("f", "b"), unique=("f",))

VOCABULARY = CardType(
    "3", "Vocabulary",
    (("f", "Foreign word or phrase"), ("p_1", "Pronunciation"), ("m_1", "Meaning"),
     ("n", "Notes")),
    (FactView("3.1", "Recognition", ("f",), ("p_1", "m_1", "n")),
     FactView("3.2", "Production", ("m_1",), ("f", "p_1", "n"))),
    required=("f", "m_1"), unique=("f",))

BUILTIN = {t.id: t for t in (FRONT_TO_BACK, BOTH_WAYS, VOCABULARY)}
VIEWS = {v.id: v for t in BUILTIN.values() for v in t.views}


def editable_type(card_type_id):
    """The built-in type behind card_type_id (also for clones), or None."""
    return BUILTIN.get(card_type_id.split("::")[0])
