"""Parse raw OCR of one chat bubble + its nick line (Last Z, Nov 2026).

Nick line on screen:   "[V8] LV.27 ♂ [GURD]GrimAim"   (VIP badge, level, gender
                       icon, alliance tag in brackets, name)
Reply quote in bubble: "Reply WarJolly: that wa…  <actual message>"

OCR is noisy ("V.27", ".30", "[CURDI", "[UA01VVarJ011y"), so everything here
is best-effort and marked as unverified. Nothing here links a nick to a
person/profile: it only structures what is DISPLAYED.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# "LV.27" first; then OCR damage like "V.27", "v .25", "-v.26", ".30". The
# VIP badge in front ("V8", "Y 1") has no dot, so it never matches here.
_LEVELS = (
    re.compile(r"[LI1l]\s*[VY]\s*\.?\s*(\d{1,2})\b", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z0-9])[VY]\s*\.\s*(\d{1,2})\b", re.IGNORECASE),
    re.compile(r"^\W*\.(\d{1,2})\b"),
)
# alliance tag: '[' + 1..6 chars + a closing bracket that OCR often reads as ] I 1 l | J
_TAG = re.compile(r"\[\s*([A-Za-z0-9]{1,6}?)\s*[\]I1l|J](?=\S)")
_GENDER = re.compile(r"^[9Qqo0OdD6&%♀♂]\s+(?=\S)")
_REPLY = re.compile(r"^\s*Reply\s+([^:]{1,40}?)\s*:\s*", re.IGNORECASE)
_ELLIPSIS = re.compile(r"(\.\.\.|…|•••|··)")


@dataclass(frozen=True)
class NickLine:
    raw: str
    level: int | None
    tag: str | None
    name: str | None

    def display(self) -> str:
        if not self.name and not self.tag:
            return self.raw.strip()
        lvl = f"LV.{self.level} " if self.level is not None else ""
        tag = f"[{self.tag}]" if self.tag else ""
        return f"{lvl}{tag}{self.name or ''}".strip()


@dataclass(frozen=True)
class BubbleText:
    body: str
    reply_to: str | None = None       # name quoted after "Reply"
    quote: str | None = None          # truncated quoted text


def parse_nick(raw: str) -> NickLine:
    text = " ".join(raw.replace("♂", " ").replace("♀", " ").split())
    level = None
    m = None
    for pattern in _LEVELS:
        m = pattern.search(text)
        if m:
            level = int(m.group(1))
            if not 1 <= level <= 60:
                level = None
            break
    tag = name = None
    t = _TAG.search(text)
    if t:
        tag = t.group(1).upper()
        name = text[t.end():].strip(" &@#:-.") or None
    elif m:
        name = text[m.end():].strip(" &@#:-.") or None
        # the gender sign between level and name is read as a lone "9", "Q",
        # "o", "d"... ("LV.26 ♀ NatK" -> "9 NatK"): drop that one token
        if name:
            g = _GENDER.match(name)
            if g:
                name = name[g.end():] or None
    return NickLine(raw, level, tag, name)


def parse_bubble(raw: str, lines: tuple[str, ...] | list[str] = ()) -> BubbleText:
    """`lines` = OCR lines of the same bubble, if known. The quote is always
    ONE line ("Reply X: text…"); when OCR drops the "…" the line break is the
    only reliable end of the quote."""
    text = " ".join(raw.split())
    r = _REPLY.match(text)
    if not r:
        return BubbleText(text)
    rest = text[r.end():]
    e = _ELLIPSIS.search(rest)
    if e:
        return BubbleText(rest[e.end():].strip(), r.group(1).strip(), rest[:e.start()].strip())
    clean = [" ".join(ln.split()) for ln in lines if ln and ln.strip()]
    if len(clean) >= 2:
        first = _REPLY.match(clean[0])
        if first:
            quote = clean[0][first.end():].strip() or None
            return BubbleText(" ".join(clean[1:]).strip(), first.group(1).strip(), quote)
    return BubbleText(rest.strip(), r.group(1).strip(), None)
