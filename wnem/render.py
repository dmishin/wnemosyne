"""Render a card's question and answer as HTML fragments.

Ported from libmnemosyne/renderers/html_css.py (body) and the filters escape_to_html.py
and expand_paths.py. Fact view definitions come from the built-in card types, or from
the fact_views table for user-defined (M-sided) types. Unknown views fall back to the
pregenerated plain-text question/answer columns.
"""
import ast
import html
import re

from .cardtypes import VIEWS


def fact_view_keys(db, fact_view_id):
    """(question keys, answer keys) of a fact view, or None if unknown."""
    if fact_view_id in VIEWS:
        v = VIEWS[fact_view_id]
        return list(v.q_keys), list(v.a_keys)
    # Cloned card types ('1::mine') reuse the parent's fact view ids. User-defined
    # M-sided types store their views in the fact_views table.
    row = db.con.execute("select q_fact_keys, a_fact_keys from fact_views where id=?",
                         (fact_view_id,)).fetchone()
    if row:
        try:
            return ast.literal_eval(row[0]), ast.literal_eval(row[1])
        except (ValueError, SyntaxError):
            pass
    return None


_NO_BREAK_TAGS = ("ul", "table", "latex", "script", "textarea")


def escape_to_html(text):
    """Newline -> <br> (except inside ul/table/latex/script/textarea); escape hanging <."""
    out = []
    lower = text.lower()
    escape_breaks = True
    for i, ch in enumerate(text):
        if ch == "<":
            for tag in _NO_BREAK_TAGS:
                if lower.startswith("<" + tag, i):
                    escape_breaks = False
                if lower.startswith("</" + tag, i):
                    escape_breaks = True
        if ch in "\r\n" and escape_breaks:
            out.append("<br>")
        else:
            out.append(ch)
    text = "".join(out)
    # Escape '<' that never gets closed by '>' before the next '<'.
    hanging, opened, pending = set(), 0, 0
    for i, ch in enumerate(text):
        if ch == "<":
            if opened:
                hanging.add(pending)
                pending = i
                continue
            opened, pending = 1, i
        elif ch == ">" and opened:
            opened = 0
    if opened:
        hanging.add(pending)
    return "".join("&lt;" if i in hanging else ch for i, ch in enumerate(text))


_SRC_RE = re.compile(r'''(\b(?:src|data)\s*=\s*")([^"]*)(")''', re.IGNORECASE)


def expand_paths(text):
    """Point relative media paths at /media/."""
    def fix(m):
        path = m.group(2)
        if re.match(r"^[a-z][a-z0-9+.-]*:", path, re.IGNORECASE) or path.startswith("/"):
            return m.group(0)
        return m.group(1) + "/media/" + path.replace("\\", "/").replace("#", "%23") + m.group(3)
    text = _SRC_RE.sub(fix, text)
    return text.replace("db_media:///", "/media/")


_TAG_RE = re.compile(r"<[^>]*>")


def one_line(text):
    """One-line plain text for the card list: pregenerated columns may hold HTML."""
    return html.unescape(_TAG_RE.sub(" ", text or "")).replace("\n", " ").strip()


def body(fact_data, keys):
    parts = []
    for key in keys:
        value = fact_data.get(key)
        if value:
            value = expand_paths(escape_to_html(value))
            parts.append(f'<div class="fk fk-{html.escape(key)}">{value}</div>')
    return "".join(parts)


def render_card(db, card):
    """Return {'question': html, 'answer': html} for a Card."""
    views = fact_view_keys(db, card.fact_view_id)
    if views is None:
        return {"question": escape_to_html(html.escape(card.question or "")),
                "answer": escape_to_html(html.escape(card.answer or ""))}
    data = db.fact_data(card._fact_id)
    q_keys, a_keys = views
    return {"question": body(data, q_keys), "answer": body(data, a_keys)}
