"""PL / EN for farmLastZ (operator 09.12: "dodaj angielski do wszystkiego").

The program speaks Polish inside; the English is put on at the edges, where text is
shown or written for a person: every Tk text (labels, buttons, menus, the plan's
rows, message boxes, dialogs, log windows), the day log and the day reports.
`tr()` knows each Polish text of the code -- with {} for the values in it, so
"rajd na Boomera wysłany (3/5)" becomes "Boomer rally sent (3/5)" -- and splits
the bot's long result lines at " | " and "; " to put each piece into English.
Text it does not know stays as it is. The counters the bot reads from its own
lines are read before any of this, so the language never changes what it does.
"""
from __future__ import annotations

import functools
import re

LANG = "pl"
_installed = False


_GROUP = r"((?:(?! \| |; |\n).)*?)"         # a value never runs over into the next message


def _build():
    from farm.lang_en import EN
    items = dict(EN)
    for pl, en in EN.items():
        # pieces glued to a value in the code: "plądrowanie #{}: " + result, value + " (dziś {}/4)"
        if pl[:1].isspace() and "{}" + pl not in items:
            items["{}" + pl] = "{}" + en
        if (pl[-1:].isspace() or pl.endswith(("(", ":"))) and pl + "{}" not in items:
            items[pl + "{}"] = en + "{}"
    exact, pats = {}, []
    for pl, en in items.items():
        if "{}" in pl:
            parts = pl.split("{}")
            rx = re.compile("^" + _GROUP.join(re.escape(p) for p in parts) + "$", re.S)
            pats.append((sum(len(p.strip()) for p in parts), rx, en))
        else:
            exact[pl] = en
            if pl.upper() != pl:
                exact.setdefault(pl.upper(), en.upper())    # card and section titles are upper case
    pats.sort(key=lambda x: -x[0])
    phrases = sorted((k for k in exact if (k.isupper() and len(k.strip()) >= 4 and k.strip().isalpha()) or len(k.strip()) >= 5 and (" " in k.strip() or re.search(r"[ąćęłńóśźż]", k)
                                                                    or k[:1].isupper())),
                     key=len, reverse=True)
    return exact, pats, phrases


_EXACT, _PATS, _PHRASES = {}, [], []


def _fill(en: str, vals) -> str:
    parts = en.split("{}")
    out = [parts[0]]
    for v, p in zip(vals, parts[1:]):
        out += [v, p]
    return "".join(out)


def _template(text: str):
    for _, rx, en in _PATS:
        m = rx.match(text)
        if m:
            return _fill(en, [_tr(g) for g in m.groups()])
    return None


@functools.lru_cache(maxsize=16384)
def _tr(text: str) -> str:
    if not text or not text.strip():
        return text
    hit = _EXACT.get(text)
    if hit is not None:
        return hit
    hit = _template(text)
    if hit is not None:
        return hit
    for sep in ("\n", " | ", "; "):                     # the bot's result lines: piece by piece
        if sep in text:
            return sep.join(_tr(p) for p in text.split(sep))
    core = text.strip()
    if core != text:
        lead = text[:len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()):]
        return lead + _tr(core) + trail
    if ": " in text:                                       # "<what>: <what happened>"
        head, rest = text.split(": ", 1)
        a, b = _tr(head), _tr(rest)
        if a != head or b != rest:
            return f"{a}: {b}"
    if " — " in text:
        return " — ".join(_tr(p) for p in text.split(" — "))
    out = text
    for ph in _PHRASES:                      # a known label inside a longer line (plan lists etc.)
        if ph in out:
            if " " in ph.strip() or not ph.strip().isalpha():
                out = out.replace(ph, _EXACT[ph])
            else:                            # one word: only as a whole word
                out = re.sub(r"(?<!\w)" + re.escape(ph) + r"(?!\w)", _EXACT[ph], out)
    return out


def tr(text):
    """The text in the chosen language (Polish = as it is)."""
    if LANG != "en" or not isinstance(text, str):
        return text
    return _tr(text)


def install(lang: str) -> None:
    """Choose the language for this run; English puts the translation on every Tk text."""
    global LANG, _installed, _EXACT, _PATS, _PHRASES
    LANG = "en" if str(lang).lower().startswith("en") else "pl"
    _tr.cache_clear()
    if LANG != "en" or _installed:
        return                         # (installed hooks follow LANG: Polish = text as it is)
    _EXACT, _PATS, _PHRASES = _build()
    _installed = True
    import tkinter as tk
    from tkinter import messagebox, simpledialog, ttk

    def fix(d):
        if not isinstance(d, dict):
            return d
        d = dict(d)
        for k in ("text", "label", "title"):
            if isinstance(d.get(k), str):
                d[k] = tr(d[k])
        return d

    orig_options = tk.Misc._options

    def _options(self, cnf, kw=None):
        return orig_options(self, fix(cnf), fix(kw))
    tk.Misc._options = _options

    orig_fmt = ttk._format_optdict

    def _format_optdict(optdict, script=False, ignore=None):
        o = fix(optdict)
        if isinstance(o, dict) and isinstance(o.get("values"), (list, tuple)):
            o["values"] = tuple(tr(v) if isinstance(v, str) else v for v in o["values"])
        return orig_fmt(o, script, ignore)
    ttk._format_optdict = _format_optdict

    orig_text_insert = tk.Text.insert

    def text_insert(self, index, chars, *args):
        return orig_text_insert(self, index, tr(chars), *args)
    tk.Text.insert = text_insert

    orig_list_insert = tk.Listbox.insert

    def list_insert(self, index, *elements):
        return orig_list_insert(self, index, *(tr(e) for e in elements))
    tk.Listbox.insert = list_insert

    orig_title = tk.Wm.wm_title

    def wm_title(self, string=None):
        return orig_title(self, tr(string) if string else string)
    tk.Wm.wm_title = tk.Wm.title = wm_title

    orig_show = messagebox._show

    def _show(title=None, message=None, _icon=None, _type=None, **options):
        return orig_show(tr(title), tr(message), _icon, _type, **options)
    messagebox._show = _show

    # texts shown through a variable (the eyes window's status lines). A variable that a
    # list to choose from writes into is kept as it is (the code reads it back).
    orig_set = tk.Variable.set

    def var_set(self, value):
        if isinstance(value, str) and not getattr(self, "_raw", False):
            value = tr(value)
        return orig_set(self, value)
    tk.Variable.set = var_set
    tk.Variable.initialize = var_set

    orig_query = simpledialog._QueryDialog.__init__

    def query_init(self, title, prompt, *a, **k):
        return orig_query(self, tr(title), tr(prompt), *a, **k)
    simpledialog._QueryDialog.__init__ = query_init
