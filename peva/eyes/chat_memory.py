"""Session memory of what PEva has SEEN in chat (Stage 2B). RAM only.

Two small things, both about DISPLAYED text, never about people:

* NickMemory - the same on-screen nick is OCR'd slightly differently
  ("ZAZAKHAN" / "7A7AKHAN"). Spellings that differ ONLY by classic OCR
  glyph confusions (7/Z, 0/O, 1/l/I, 5/S, 8/B ...) are shown with the most
  frequent spelling. No edit-distance guessing: "Vic-ua" and "Vic-uo" stay
  two different nicks. It also remembers which OCR language worked for a
  nick's messages (a Turkish writer's "varmı?" has no Turkish letters).

* ChatTimeline - ordered list of messages per chat channel. Each OCR pass
  is a top->bottom window onto the list; it is ALIGNED with what we already
  have (so a message seen on 5 frames is stored once, repeated identical
  messages stay separate, scrolled-up history is prepended, cut bubbles are
  completed when they become fully visible).

Nothing here is written to disk, sent anywhere, or linked to a profile.
"""
from __future__ import annotations

import difflib
import re
import threading
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

# classic OCR confusions -> one representative per class
_CONFUSABLE = str.maketrans({
    "7": "Z", "2": "Z", "z": "Z",
    "0": "O", "o": "O", "Q": "O",
    "1": "I", "l": "I", "|": "I", "i": "I", "!": "I", "L": "I",
    "5": "S", "s": "S", "$": "S",
    "8": "B",
    "6": "G",
})


def fold(text: str) -> str:
    """Drop diacritics an OCR pack may add or lose ("hołyyy", "DOKȚORB")."""
    text = text.replace("ł", "l").replace("Ł", "L").replace("ı", "i").replace("İ", "I")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def canon(text: str) -> str:
    """Spelling key that is equal for OCR-confusable variants of one string."""
    return " ".join(fold(text).translate(_CONFUSABLE).upper().split())


_NICK_HEAD = re.compile(r"^\s*(?:\S*?\d+\s+)?(?:\[[^\]]*\]\s*)?")


def nick_name(nick: str) -> str:
    """Name part of a displayed nick, without "LV.28 " / "[TAG]"."""
    return canon(_NICK_HEAD.sub("", nick, count=1)) or canon(nick)


def _norm_body(text: str) -> str:
    return re.sub(r"[^\w]+", " ", fold(text).lower()).strip()


@dataclass(frozen=True)
class BubbleRead:
    """One bubble as read by OCR (raw, unverified)."""
    side: str                    # self | other | center | system
    nick: str = ""
    body: str = ""
    reply_to: str | None = None
    quote: str | None = None
    cut: str = ""                # "" | top | bottom | both
    kind: str = "message"        # message | system | image
    language: str = ""


class NickMemory:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._spellings: dict[str, Counter] = {}
        self._language: dict[str, Counter] = {}

    def observe(self, nick: str) -> str:
        """Record one reading; return the spelling to DISPLAY."""
        if not nick:
            return nick
        key = canon(nick)
        with self._lock:
            c = self._spellings.setdefault(key, Counter())
            c[nick] += 1
            best, n = c.most_common(1)[0]
            # ties keep the current reading (no flip-flopping on 1:1)
            return best if n > c[nick] else nick

    def remember_language(self, nick: str, language: str) -> None:
        if nick and language:
            with self._lock:
                self._language.setdefault(canon(nick), Counter())[language] += 1

    def language_for(self, nick: str) -> str | None:
        if not nick:
            return None
        with self._lock:
            c = self._language.get(canon(nick))
            return c.most_common(1)[0][0] if c else None

    def __len__(self) -> int:
        return len(self._spellings)


@dataclass
class TimelineEntry:
    read: BubbleRead
    first_seen: float
    last_seen: float
    seen: int = 1
    after_gap: bool = False      # we may have missed messages right before this one
    pos: tuple[int, float] | None = None   # (epoch, scroll) when last seen; + = further up = older

    def text(self) -> str:
        r = self.read
        who = r.nick or {"self": "PEva", "system": "ogłoszenie"}.get(r.side, "?")
        side = {"self": "PEva", "other": "rozmówca", "system": "ogłoszenie"}.get(r.side, "?")
        reply = f" (odp. do {r.reply_to})" if r.reply_to else ""
        body = r.body or ("(obrazek)" if r.kind == "image" else "(emoji/obrazek)")
        cut = f" [ucięty: {r.cut}]" if r.cut else ""
        gap = "… (możliwa luka)\n" if self.after_gap else ""
        return f"{gap}[{side}] {who}{reply}: {body}{cut}  ×{self.seen}"


def _nicks_agree(a: str, b: str) -> bool:
    if not a or not b:
        return True
    x, y = nick_name(a), nick_name(b)
    # garbage glued in front of a misread level ("CVääCOG MotaX")
    if x == y or x.endswith(" " + y) or y.endswith(" " + x) or x.endswith(y) and len(y) >= 5 \
            or y.endswith(x) and len(x) >= 5:
        return True
    # one misread letter ("Kramcr boy"): for DE-DUPLICATING one bubble only;
    # NickMemory (what is displayed) never merges such spellings
    return min(len(x), len(y)) >= 5 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.8


def private_partner(reads) -> str | None:
    """The other person of an open Private Chat (the game shows one partner).
    Their nick is read on every bubble with OCR noise ("CDOKTORB" when the
    gender icon is read as a letter), so: the most frequent reading wins if
    every other reading agrees with it; any real disagreement -> None."""
    from collections import Counter
    nicks = [r.nick for r in reads if r.side == "other" and r.nick]
    if not nicks:
        return None
    counts = Counter(nick_name(n) for n in nicks)
    best = max(counts, key=lambda k: (counts[k], -len(k)))
    if not all(_nicks_agree(n, best) for n in counts):
        return None
    return next(n for n in nicks if nick_name(n) == best)


def similarity(a: BubbleRead, b: BubbleRead) -> float:
    """1 = surely the same on-screen message, 0.5 = compatible (emoji/very
    short noisy text from the same writer), 0 = different. Order is checked
    by the aligner, not here."""
    if (a.kind == "image") != (b.kind == "image"):
        return 0.0
    # a bubble cut at the top has no avatar in view: its side is a guess
    if a.side != b.side and not (a.cut or b.cut):
        return 0.0
    x, y = _norm_body(a.body), _norm_body(b.body)
    if a.kind == "image" and not x and not y:
        return 1.0 if _nicks_agree(a.nick, b.nick) else 0.5
    if not _nicks_agree(a.nick, b.nick):
        # a garbled nick ("agnettc zebra" / "agnetlc ze ra") over the SAME
        # long text is the same bubble read twice -- for de-duplication only,
        # never for deciding who someone is
        if (len(x) >= 12 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.9
                and difflib.SequenceMatcher(None, nick_name(a.nick), nick_name(b.nick)).ratio() >= 0.6):
            return 0.5
        return 0.0
    if not x or not y:
        if x == y:
            return 1.0
        other = x or y
        return 0.5 if len(other) <= 4 else 0.0          # emoji read as "20." etc.
    if x == y:
        return 1.0
    short, long_ = sorted((x, y), key=len)
    if a.cut or b.cut:
        sm = difflib.SequenceMatcher(None, short, long_)
        m = sm.find_longest_match(0, len(short), 0, len(long_))
        if m.size >= max(4, 0.8 * len(short)):
            return 1.0
        # a message taller than the chat: its START (cut at the bottom) and
        # its END (cut at the top) share a long middle part
        if m.size >= 40:
            return 1.0
        # the visible slice is the END (cut at top) or START (cut at bottom)
        # of the full text, with OCR noise ("Call m the" / "Call me the")
        if len(short) >= 12 and max(difflib.SequenceMatcher(None, short, long_[-len(short):]).ratio(),
                                    difflib.SequenceMatcher(None, short, long_[:len(short)]).ratio()) >= 0.85:
            return 1.0
        # the same slice read twice with a word dropped ("Call me the" / "Call the")
        return 1.0 if len(short) >= 12 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.85 else 0.0
    if len(long_) <= 12:
        # short replies: "omg" / "omg c", "holyyy" / "holyy y"
        if long_.replace(" ", "").startswith(short.replace(" ", "")) and len(long_) - len(short) <= 2:
            return 1.0
        return 0.5 if difflib.SequenceMatcher(None, x, y).ratio() >= 0.7 else 0.0
    return 1.0 if difflib.SequenceMatcher(None, x, y).ratio() >= 0.85 else 0.0


def same_message(a: BubbleRead, b: BubbleRead) -> bool:
    return similarity(a, b) >= 1.0


_LEVELLED = re.compile(r"^LV\.\d+\s")


def _stitch(start: BubbleRead, end: BubbleRead) -> BubbleRead | None:
    """Join the START slice (cut at the bottom) and the END slice (cut at the
    top) of one long message over their common middle part."""
    m = difflib.SequenceMatcher(None, start.body, end.body, autojunk=False).find_longest_match(
        0, len(start.body), 0, len(end.body))
    if m.size < 20:
        return None
    body = start.body[:m.a + m.size] + end.body[m.b + m.size:]
    cut = {"bottom": "", "both": "top"}.get(start.cut, start.cut)
    if end.cut == "both":
        cut = "bottom" if not cut else "both"
    return BubbleRead(start.side if not start.cut.startswith("t") else end.side, start.nick or end.nick,
                      body, start.reply_to, start.quote, cut, start.kind, start.language)


def _better(old: BubbleRead, new: BubbleRead) -> BubbleRead:
    """Keep the most complete reading of one message."""
    pair = {old.cut: old, new.cut: new}
    if "bottom" in pair and "top" in pair and old.cut != new.cut:
        stitched = _stitch(pair["bottom"], pair["top"])
        if stitched is not None:
            return stitched
    if new.nick and _LEVELLED.match(new.nick) and not _LEVELLED.match(old.nick or ""):
        # a properly read nick row beats a garbled one ("1 'ruck S103.44M")
        old = BubbleRead(old.side if not old.cut else new.side, new.nick, old.body, old.reply_to,
                         old.quote, old.cut, old.kind, old.language)
    if old.cut and not new.cut:
        return new
    if new.cut and not old.cut:
        return BubbleRead(old.side, old.nick or new.nick, old.body, old.reply_to or new.reply_to,
                          old.quote or new.quote, old.cut, old.kind, old.language)
    if len(new.body) > len(old.body) + 2:       # 1-2 extra chars are usually OCR noise ("omg C")
        return new
    if not old.nick and new.nick:
        return BubbleRead(old.side, new.nick, old.body, old.reply_to, old.quote, old.cut, old.kind, old.language)
    return old


class ChatTimeline:
    """Messages per channel, in screen order. Each OCR pass is a top->bottom
    window onto the chat; it is ALIGNED (ordered, like a diff) with a block
    of what we already have:
      * matched pairs = the same message seen again (OCR noise tolerated),
      * screen items with no partner = new messages, inserted at their place
        (scrolled-up history in front, new messages at the end, a bubble the
        detector missed last time in between),
      * known messages missing on this screen are simply not touched.
    Blocks are separated by a "possible gap" when a screen shares nothing
    with what we know; later screens that bridge two blocks merge them."""

    MAX_PER_CHANNEL = 500
    SKIP_SCREEN = 0.3      # a new/unmatched item on screen
    SKIP_KNOWN = 0.6       # a known message inside the window not seen now

    def __init__(self) -> None:
        self.channels: dict[str, list[TimelineEntry]] = {}
        self._last: dict[str, int] = {}

    def entries(self, channel: str) -> list[TimelineEntry]:
        return self.channels.get(channel, [])

    def total(self) -> int:
        return sum(len(v) for v in self.channels.values())

    def ingest(self, channel: str, reads, now: float | None = None,
               pos: tuple[int, float] | None = None) -> tuple[int, int]:
        """Merge one top->bottom screen of readings. Returns (new, updated).
        `pos` = scroll position of this screen (ScrollTracker), if known: it
        decides where a block that shares nothing with the rest goes."""
        now = time.time() if now is None else now
        screen = [r for r in reads if r is not None]
        if not channel or not screen:
            return 0, 0
        line = self.channels.setdefault(channel, [])
        if not line:
            line.extend(TimelineEntry(r, now, now, pos=pos) for r in screen)
            return len(screen), 0
        best = None
        for a, b in self._windows(line, channel):
            pairs, score = self.align([e.read for e in line[a:b]], screen)
            if pairs and (best is None or score > best[2]):
                best = (a, b, score, pairs)
        if best is None:
            # nothing in common (jumped far / chat moved a lot): a new block,
            # placed by scroll position (older = further up) when known
            block = [TimelineEntry(r, now, now, after_gap=True, pos=pos) for r in screen]
            for e in block[1:]:
                e.after_gap = False
            at = len(line)
            if pos is not None:
                for a, b in self._segments(line):
                    seg_pos = self._segment_pos(line[a:b], pos[0])
                    if seg_pos is not None and seg_pos < pos[1] - 1:
                        at = a                   # first block that is NEWER than this screen
                        break
            if at < len(line):
                line[at].after_gap = True        # we don't know what lies between
            line[at:at] = block
            self._trim(line)
            return len(screen), 0
        a, b, _, pairs = best
        segment = line[a:b]
        gap = segment[0].after_gap
        segment[0].after_gap = False
        merged, new, updated = self._merge(segment, [TimelineEntry(r, now, now, pos=pos) for r in screen], pairs)
        merged[0].after_gap = gap
        line[a:b] = merged
        self._last[channel] = a + pairs[-1][1] + new
        self._compact(line)
        self._trim(line)
        return new, updated

    WINDOW = 60

    def _windows(self, line: list[TimelineEntry], channel: str) -> list[tuple[int, int]]:
        """Where a screen may belong: each block, but long blocks only near
        their ends and near the last place we matched (keeps it ~ms)."""
        out = []
        w = self.WINDOW
        last = self._last.get(channel, len(line))
        for a, b in self._segments(line):
            if b - a <= 3 * w:
                out.append((a, b))
                continue
            spans = {(a, a + w), (b - w, b)}
            if a <= last < b:
                spans.add((max(a, last - w), min(b, last + w)))
            out.extend(sorted(spans))
        return out

    @classmethod
    def align(cls, known: list[BubbleRead], screen: list[BubbleRead]) -> tuple[list[tuple[int, int]], float]:
        """Ordered matching screen[i] <-> known[j] (a weighted diff).
        Known messages before/after the window are free to skip; inside it a
        skipped known message costs, so a window can't stretch over a lot of
        unrelated history. Returns ([] , 0) when there is no real overlap."""
        n, m = len(known), len(screen)
        NEG = float("-inf")
        sim = [[similarity(known[j], screen[i]) for j in range(n)] for i in range(m)]
        H = [[0.0] * (n + 1) for _ in range(m + 1)]
        T = [[0] * (n + 1) for _ in range(m + 1)]        # 1 diag, 2 up (screen skip), 3 left (known skip)
        for i in range(1, m + 1):
            H[i][0] = H[i - 1][0] - cls.SKIP_SCREEN
            T[i][0] = 2
        for i in range(1, m + 1):
            for j in range(1, n + 1):
                s_ = sim[i - 1][j - 1]
                diag = H[i - 1][j - 1] + s_ if s_ >= 0.5 else NEG
                up = H[i - 1][j] - cls.SKIP_SCREEN
                left = H[i][j - 1] - (0.0 if i == m else cls.SKIP_KNOWN)
                H[i][j], T[i][j] = max((diag, 1), (up, 2), (left, 3))
        # free skipping of known messages before the window: H[0][j] = 0
        j_end = max(range(n + 1), key=lambda j: H[m][j])
        score = H[m][j_end]
        pairs, i, j = [], m, j_end
        while i > 0 and j > 0:
            t = T[i][j]
            if t == 1:
                pairs.append((i - 1, j - 1)); i -= 1; j -= 1
            elif t == 2:
                i -= 1
            else:
                j -= 1
        pairs.reverse()
        sure = sum(1 for i_, j_ in pairs if sim[i_][j_] >= 1.0)
        need = 1 if min(n, m) <= 2 else 2
        if sure == 1 and need == 2 and len(pairs) == 1:
            # scrolled almost a whole screen: only ONE message is on both
            # screens, at the edges (last of screen = first known, or the
            # other way round). Accept it only for a distinctive text.
            i_, j_ = pairs[0]
            edge = (i_ == m - 1 and j_ == 0) or (i_ == 0 and j_ == n - 1)
            if edge and len(_norm_body(screen[i_].body)) >= 8 and screen[i_].nick:
                need = 1
        if sure < need or score <= 0:
            return [], 0.0
        return pairs, score

    @staticmethod
    def _merge(known: list[TimelineEntry], screen: list[TimelineEntry],
               pairs: list[tuple[int, int]]) -> tuple[list[TimelineEntry], int, int]:
        """Weave matched/unmatched items into one ordered list."""
        by_known = {j: i for i, j in pairs}
        by_screen = {i: j for i, j in pairs}
        out: list[TimelineEntry] = []
        new = updated = 0
        i = 0
        # A bubble cut by the TOP edge is the first thing on screen: if the
        # detector missed one known message right below it (fast scroll,
        # fade), it still goes above that message, not below.
        lead_before = None
        if pairs and pairs[0][0] > 0 and screen[0].read.cut in ("top", "both"):
            first_j = pairs[0][1]
            if first_j >= 1 and (first_j - 1) not in by_known:
                lead_before = first_j - 1
        for j, e in enumerate(known):
            if j == lead_before:
                while i < pairs[0][0]:
                    out.append(screen[i]); new += 1; i += 1
            if j in by_known:
                target = by_known[j]
                while i < target:                 # unmatched screen items before this match
                    out.append(screen[i]); new += 1; i += 1
                s_ = screen[i]
                e.read = _better(e.read, s_.read)
                if s_.pos is not None:
                    e.pos = s_.pos
                e.seen += s_.seen
                e.first_seen = min(e.first_seen, s_.first_seen)
                e.last_seen = max(e.last_seen, s_.last_seen)
                updated += 1
                i += 1
            out.append(e)
        while i < len(screen):
            if i not in by_screen:
                out.append(screen[i]); new += 1
            i += 1
        return out, new, updated

    @staticmethod
    def _segment_pos(seg: list[TimelineEntry], epoch: int) -> float | None:
        vals = sorted(e.pos[1] for e in seg if e.pos is not None and e.pos[0] == epoch)
        return vals[len(vals) // 2] if vals else None

    @staticmethod
    def _segments(line: list[TimelineEntry]) -> list[tuple[int, int]]:
        starts = [0] + [i for i, e in enumerate(line) if e.after_gap and i > 0]
        return [(s_, (starts[n + 1] if n + 1 < len(starts) else len(line))) for n, s_ in enumerate(starts)]

    def _compact(self, line: list[TimelineEntry]) -> None:
        """A block appended after a "possible gap" may later turn out to
        overlap the block before it (a later screen bridged them): merge."""
        changed = True
        while changed:
            changed = False
            segs = self._segments(line)
            for (a, b), (c, d) in zip(segs, segs[1:]):
                lim = 3 * self.WINDOW
                head_all, block_all = line[a:b], line[c:d]
                cut = max(0, len(head_all) - lim)
                head, block = head_all[cut:], block_all[:lim]
                pairs, _ = self.align([e.read for e in head], [e.read for e in block])
                if not pairs:
                    continue
                gap = head[0].after_gap
                head[0].after_gap = False
                block[0].after_gap = False
                merged, _, _ = self._merge(head, block, pairs)
                merged[0].after_gap = gap
                line[a:d] = head_all[:cut] + merged + block_all[lim:]
                changed = True
                break

    def _trim(self, line: list[TimelineEntry]) -> None:
        if len(line) > self.MAX_PER_CHANNEL:
            del line[:len(line) - self.MAX_PER_CHANNEL]
        if line:
            line[0].after_gap = False

    def tail_text(self, channel: str, count: int = 30) -> str:
        return "\n".join(e.text() for e in self.entries(channel)[-count:])


def collapse_repeats(entries: list) -> list:
    """Timeline entries for SHOWING / summarizing: the same message from the
    same side twice in a row (one message filed twice after a misaligned
    read) is shown once."""
    import difflib
    out: list = []
    for e in entries:
        if out:
            p = out[-1].read
            r = e.read
            a, b = " ".join(p.body.lower().split()), " ".join(r.body.lower().split())
            if p.side == r.side and a and b and (a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.9):
                continue
        out.append(e)
    return out
