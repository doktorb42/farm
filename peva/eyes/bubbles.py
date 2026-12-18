"""Chat bubble layout detection (Stage 2B groundwork). Read-only, no OCR here.

Last Z bubbles come in many cosmetic skins (plain white/green, beige with
gold corners, pink/purple, Halloween orange, Christmas red, icy blue ...),
so we never rely on one border colour or frame. What all skins share:

  * a SOLID, light, uniform fill (the bubble interior),
  * that fill differs from the chat background,
  * dark text sits inside it.

So: estimate the chat background, mark smooth light pixels that are NOT
background, close the holes left by glyphs, keep rectangular blobs that
contain text. Lines of text OUTSIDE bubbles are name lines ("LV.28 Nick")
or centred timestamps. Side of the bubble (left/right) tells who wrote it:
right = PEva's own message, left = someone else. No identity guessing.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from PIL import Image


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def norm(self, width: int, height: int) -> tuple[float, float, float, float]:
        return (self.x / width, self.y / height, self.w / width, self.h / height)


@dataclass(frozen=True)
class Bubble:
    box: Box
    side: str                   # "self" (right, PEva) | "other" (left) | "center"
    fill: tuple[int, int, int]  # median RGB of the interior (skin colour)
    name_box: Box | None = None # text line just above (nick), if any
    kind: str = "message"       # "message" | "system" (wide card without nick/avatar)
    cut: str = ""               # "" | "top" | "bottom" | "both": cut by the edge of the
                                # scrolled chat list (top -> scroll UP to see the rest,
                                # bottom -> scroll DOWN)

    @property
    def partial(self) -> bool:
        return bool(self.cut)


@dataclass(frozen=True)
class ChatLayout:
    bubbles: tuple[Bubble, ...]
    times: tuple[Box, ...]          # centred lines outside bubbles
    other_lines: tuple[Box, ...]    # text lines outside bubbles, not names/times
    background: tuple[int, int, int]
    size: tuple[int, int]
    notes: tuple[str, ...] = field(default_factory=tuple)
    more_below: bool = False        # the game's "newer messages below" arrow is shown


def _background(rgb: np.ndarray) -> np.ndarray:
    """Chat background = most common quantised colour on the region's outer
    ring (bubbles rarely touch the edges; in a tight crop the bubble may
    dominate the whole area, but not the border)."""
    h, w = rgb.shape[:2]
    t = max(2, min(h, w) // 40)
    ring = np.concatenate([rgb[:t].reshape(-1, 3), rgb[-t:].reshape(-1, 3),
                           rgb[:, :t].reshape(-1, 3), rgb[:, -t:].reshape(-1, 3)])
    q = (ring // 16).astype(np.int32)
    key = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    keys, counts = np.unique(key, return_counts=True)
    return np.median(ring[key == keys[np.argmax(counts)]], axis=0)


def _text_masks(gray: np.ndarray, block: int) -> tuple[np.ndarray, np.ndarray]:
    dark = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, block, 25)
    light = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, block, -25)
    return dark > 0, light > 0


def _lines(mask: np.ndarray, min_h: int, max_h: int, gap: int) -> list[Box]:
    """Group glyph pixels into horizontal text-line boxes."""
    m = mask.astype(np.uint8) * 255
    # long horizontal edges (top of a card/header bar) are never glyphs
    m[cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((1, int(2.5 * max_h)), np.uint8)) > 0] = 0
    # Drop tall raw pieces (avatar frame edges, decorations): a glyph is never
    # taller than a text line; otherwise they glue the nick into a tall block.
    rn, rlab, rst, _ = cv2.connectedComponentsWithStats(m, 8)
    # A nick glyph may touch a bubble-frame ornament ("]" + a curl going
    # down): first cut away the THIN rows of such a tall piece (the tail),
    # so the text part survives; whatever is still tall is not text.
    for i in range(1, rn):
        x, y, w, h = (int(v) for v in rst[i, :4])
        if h <= max_h:
            continue
        piece = rlab[y:y + h, x:x + w] == i
        thin = piece.sum(axis=1) < max(4, int(0.15 * w))
        sub = m[y:y + h, x:x + w]
        sub[piece & thin[:, None]] = 0
    rn, rlab, rst, _ = cv2.connectedComponentsWithStats(m, 8)
    tall = np.zeros(rn, bool)
    tall[1:] = rst[1:, cv2.CC_STAT_HEIGHT] > max_h
    m[tall[rlab]] = 0
    glyphs = m > 0
    m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_RECT, (gap, 3)))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        if h > max_h and w >= 3 * min_h:
            # a text line with an ornament/tail glued on: keep the dense
            # band of rows (the glyphs), drop the sparse rows (the tail)
            rows = (glyphs[y:y + h, x:x + w] & (lab[y:y + h, x:x + w] == i)).sum(axis=1)
            dense = np.flatnonzero(rows >= max(3, 0.3 * rows.max()))
            if dense.size:
                y, h = y + int(dense[0]), int(dense[-1] - dense[0] + 1)
        if min_h <= h <= max_h and w >= 2 * h // 3 and w >= 8:
            out.append(Box(x, y, w, h))
    return out


def _glyph_count(mask: np.ndarray, box: Box) -> int:
    """Number of separate glyph-sized pieces inside a line box."""
    sub = mask[box.y:box.bottom, box.x:box.x + box.w].astype(np.uint8)
    if sub.size == 0:
        return 0
    n, _, st, _ = cv2.connectedComponentsWithStats(sub, 8)
    return int(sum(1 for i in range(1, n) if st[i, cv2.CC_STAT_HEIGHT] >= 3))


def detect_bubbles(image: Image.Image, *, scale_hint: float | None = None) -> ChatLayout:
    """Find bubbles in a chat-list crop (the calibrated TEXT region)."""
    rgb = np.asarray(image.convert("RGB"))
    H, W = rgb.shape[:2]
    notes: list[str] = []
    if H < 40 or W < 60:
        return ChatLayout((), (), (), (0, 0, 0), (W, H), ("obszar za mały",))
    # Typical text height ~ 1.6% of a 720p game height in a ~530 px tall ROI;
    # derive pixel scales from the ROI height unless the caller knows better.
    s = scale_hint or max(0.5, H / 530.0)
    min_bubble_h = int(24 * s)        # one text line + padding (~30 px at 720p)
    min_bubble_w = int(30 * s)
    glyph_gap = max(5, int(9 * s))
    block = max(15, int(25 * s)) | 1

    bg = _background(rgb)
    rgbf = rgb.astype(np.int16)
    diff_bg = np.abs(rgbf - bg.astype(np.int16)).sum(axis=2)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    lap = np.abs(cv2.Laplacian(gray, cv2.CV_16S, ksize=3))
    smooth = cv2.blur((lap < 40).astype(np.uint8), (3, 3)) > 0
    bright = gray > 140
    cand = (diff_bg > 36) & smooth & bright
    dark_text, light_text = _text_masks(gray, block)
    # Text in Last Z chat is (near) neutral; avatars, badges and stickers are
    # colourful. Dropping saturated pixels keeps name lines from merging
    # with the avatar next to them.
    hsv0 = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    colourful = ((hsv0[..., 1] >= 90) & (hsv0[..., 2] > 60)).astype(np.uint8)
    k = max(3, int(5 * s)) | 1          # small: must not bridge avatar -> badge -> text
    # avatars/stickers: fill their neutral highlights too, so they never
    # glue onto the neighbouring name line
    closed = cv2.morphologyEx(colourful, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8))
    # Only AVATAR-sized colourful blocks are blanked whole (their neutral
    # highlights would glue onto the nick). Small icons (level badge, gender
    # sign) only lose their own pixels, so "LV.27 DOKTORB" stays intact.
    cn, clab, cst, _ = cv2.connectedComponentsWithStats(closed, 8)
    big = np.zeros_like(colourful, dtype=bool)
    av = int(22 * s)
    for ci in range(1, cn):
        cx_, cy_, cw_, ch_ = (int(v) for v in cst[ci, :4])
        if cw_ >= av and ch_ >= av and cw_ <= 2.2 * ch_:      # square-ish avatar block
            big[cy_:cy_ + ch_, cx_:cx_ + cw_] = True

    colourful = cv2.dilate((colourful.astype(bool) | big).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    # (raw masks are still used for "is there text inside this bubble";
    # the filtered ones only for name/time lines outside bubbles)
    line_dark = dark_text & ~colourful
    line_light = light_text & ~colourful

    # Fill the glyph holes inside a bubble, then take rectangular blobs.
    m = (cand | (dark_text & cv2.dilate(cand.astype(np.uint8), np.ones((5, 5), np.uint8)).astype(bool)))
    m = cv2.morphologyEx(m.astype(np.uint8) * 255, cv2.MORPH_CLOSE,
                         cv2.getStructuringElement(cv2.MORPH_RECT, (int(7 * s) | 1, int(7 * s) | 1)))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(m, 8)
    bubbles: list[tuple[Box, tuple[int, int, int]]] = []
    for i in range(1, n):
        x, y, w, h, area = (int(v) for v in stats[i])
        at_edge = y <= int(20 * s) or y + h >= H - int(20 * s)   # cut by the top/bottom of the list
        if (h < (int(14 * s) if at_edge else min_bubble_h)) or w < min_bubble_w:
            continue
        if w < 40 * s and h >= 0.8 * w:
            continue                          # small square = icon (handshake, comment)
        if x > 0.83 * W and w < 60 * s:
            continue                          # side-button column (comment/share icons)
        if area / float(w * h) < 0.72:
            continue                          # not rectangular (art, avatars, map)
        if w > 0.97 * W and h > 0.6 * H:
            continue                          # whole panel, not a bubble
        inner = labels[y:y + h, x:x + w] == i
        # glyphs inside the bubble's box (thick strokes may fall outside the
        # filled-label mask, so use the whole box minus a thin border)
        text_px = dark_text[y:y + h, x:x + w].copy()
        text_px[:2, :] = text_px[-2:, :] = False
        text_px[:, :2] = text_px[:, -2:] = False
        if text_px.mean() < 0.02:
            continue                          # no text inside -> button/badge
        # Real text has glyphs of a readable height; icons ("..." comment
        # button, handshake) have only dots or outlines.
        gn, _, gst, _ = cv2.connectedComponentsWithStats(text_px.astype(np.uint8), 8)
        tall = [g for g in range(1, gn) if max(5, int(6 * s)) <= gst[g, cv2.CC_STAT_HEIGHT] < 0.8 * h]
        joined_word = any(gst[g, cv2.CC_STAT_WIDTH] >= 1.5 * gst[g, cv2.CC_STAT_HEIGHT] for g in tall)
        # one-glyph messages ("?", "k", "!") are real too, but only where
        # message bubbles start/end: next to the avatar column on the left or
        # ending at PEva's column on the right (icons sit elsewhere)
        msg_column = 0.17 * W <= x <= 0.27 * W or 0.76 * W <= x + w <= 0.85 * W
        if len(tall) < 2 and not joined_word and not (len(tall) == 1 and msg_column and h < 2.2 * min_bubble_h):
            continue
        fill_px = rgb[y:y + h, x:x + w][inner & ~dark_text[y:y + h, x:x + w]]
        fill = tuple(int(v) for v in np.median(fill_px, axis=0)) if fill_px.size else (0, 0, 0)
        bubbles.append((Box(x, y, w, h), fill))
    bubbles.sort(key=lambda b: (b[0].y, b[0].x))

    # Text lines outside bubbles: names and timestamps (dark OR light text).
    outside = np.ones((H, W), bool)
    pad = max(3, int(6 * s))       # frames/ornaments around the fill are not text lines
    for b, _ in bubbles:
        outside[max(0, b.y - pad):b.bottom + pad, max(0, b.x - pad):b.x + b.w + pad] = False
    line_mask = (line_dark | line_light) & outside
    lines = _lines(line_mask, int(6 * s), int(26 * s), glyph_gap)
    lines.sort(key=lambda b: b.y)

    avatar_like = diff_bg > 60
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    colour = (hsv[..., 1].astype(np.float32) / 255.0) * (hsv[..., 2].astype(np.float32) / 255.0)

    def strip_score(x0: int, x1: int, y0: int, y1: int) -> float:
        x0, x1 = max(0, x0), min(W, x1)
        y0, y1 = max(0, y0), min(H, y1)
        if x1 - x0 < 3 or y1 - y0 < 3:
            return 0.0
        return float(np.percentile(colour[y0:y1, x0:x1], 90))

    def decide_side(b: Box) -> str:
        """Who wrote it. Last Z layout: other players = avatar on the LEFT,
        nick starts right after it; PEva = avatar on the RIGHT."""
        side = None
        # 1) Avatar = a block that differs from the chat background (also
        #    grey default avatars), above-left or above-right of the bubble.
        #    (Nicks start at the same x for both sides, so they can't tell.)
        ytop, yb = max(0, b.y - int(45 * s)), b.y + int(6 * s)
        if yb > ytop:
            lf = float(avatar_like[ytop:yb, :int(0.16 * W)].mean())
            rf = float(avatar_like[ytop:yb, int(0.84 * W):].mean())
            if max(lf, rf) > 0.3 and abs(lf - rf) > 0.2:
                side = "self" if rf > lf else "other"
        # 2) geometry: others' bubbles start after the avatar column,
        #    PEva's end before it.
        if side is None:
            if 0.10 <= b.x / W <= 0.30 and (b.x + b.w) / W < 0.95:
                side = "other"
            elif 0.70 <= (b.x + b.w) / W <= 0.90 and b.x / W > 0.05:
                side = "self"
            else:
                side = "center"
        return side

    result: list[Bubble] = []
    used: set[int] = set()
    for b, fill in bubbles:
        # Who wrote it: the avatar (colourful square) sits LEFT of other
        # players' messages and RIGHT of PEva's own. Fall back to geometry.
        band = int(60 * s)
        # Name line ("V8 LV.26 [TAG]Nick"): the closest text piece just above
        # the bubble, extended along its row (icons like the gender sign
        # split it into pieces).
        cands = [(j, ln) for j, ln in enumerate(lines)
                 if j not in used and -2 <= b.y - ln.bottom <= int(30 * s) and ln.h >= int(8 * s)
                 and min(ln.x + ln.w, b.x + b.w + band) - max(ln.x, b.x - band) > 0]
        name = None
        if cands:
            # start from a real text piece, not a flag/badge crumb next to it
            # and not a piece of sticker art poking out above the bubble
            # (one solid blob): a text line consists of several glyphs
            wide = [c for c in cands if c[1].w >= int(25 * s)]
            texty = [c for c in wide if _glyph_count(line_mask, c[1]) >= 3]
            pool = texty or wide or cands
            # the lowest row wins, but a short label right on top of a card
            # ("Share") must not beat the long nick row just above it
            low = max(c[1].bottom for c in pool)
            near = [c for c in pool if low - c[1].bottom <= int(24 * s)]
            ref = max(near, key=lambda c: (c[1].w, c[1].bottom))[1]
            row = [(j, ln) for j, ln in enumerate(lines)
                   if j not in used and abs((ln.y + ln.h / 2) - (ref.y + ref.h / 2)) < 0.7 * ref.h
                   and (ln is ref or 0.18 * W <= ln.cx <= 0.82 * W)]   # not the avatar columns
            row.sort(key=lambda c: c[1].x)
            # grow left/right from ref while pieces are close (a nick row)
            chosen = [c for c in row if c[1] == ref]
            gap_max = int(28 * s)
            for direction in (1, -1):
                cur = ref
                seq = row if direction == 1 else row[::-1]
                for j, ln in seq:
                    if direction == 1 and ln.x > cur.x + cur.w and ln.x - (cur.x + cur.w) <= gap_max:
                        chosen.append((j, ln)); cur = ln
                    elif direction == -1 and ln.x + ln.w < cur.x and cur.x - (ln.x + ln.w) <= gap_max:
                        chosen.append((j, ln)); cur = ln
            x0 = min(ln.x for _, ln in chosen)
            y0 = min(ln.y for _, ln in chosen)
            x1 = max(ln.x + ln.w for _, ln in chosen)
            y1 = max(ln.bottom for _, ln in chosen)
            if x1 - x0 >= int(30 * s):
                name = Box(x0, y0, x1 - x0, y1 - y0)
                used.update(j for j, _ in chosen)
        # Who wrote it. Last Z layout: other players = avatar on the LEFT,
        # nick starts right after it; PEva = avatar on the RIGHT, nick ends
        # right before it.
        side = decide_side(b)
        kind = "system" if (name is None and b.w > 0.8 * W) else "message"
        # Cut by the scroll viewport: glyphs run into the bubble's top/bottom
        # edge (a whole bubble always has padding around its text).
        # Only the first/last bubble can be cut; a frame line along the
        # edge is not text, so long horizontal runs are ignored.
        def glyphs_at(y0: int, y1: int) -> bool:
            # inner part only: bubble skins draw borders/ornaments at the corners
            band = dark_text[y0:y1, b.x + max(4, int(0.1 * b.w)):b.x + b.w - max(4, int(0.15 * b.w))].astype(np.uint8)
            if band.size == 0:
                return False
            runs = cv2.morphologyEx(band, cv2.MORPH_OPEN, np.ones((1, max(8, int(0.3 * b.w))), np.uint8))
            band = band & (1 - runs)
            # a cut text line = many glyph pieces spread along the edge
            # (corner ornaments, hearts, sticker art are local)
            n, _, st, _ = cv2.connectedComponentsWithStats(band, 8)
            if n - 1 < 4:
                return False
            xs_ = st[1:, cv2.CC_STAT_LEFT]
            return int(xs_.max() - xs_.min()) >= 0.3 * band.shape[1]
        # too short for a whole bubble (one line + padding) next to an edge = cut
        stub = b.h < int(28 * s)
        cut_top = b.y <= 2 or (b.y <= int(12 * s) and glyphs_at(b.y, b.y + 3)) or (stub and b.y <= int(20 * s))
        cut_bottom = b.bottom >= H - 2 or (b.bottom >= H - int(16 * s) and glyphs_at(b.bottom - 3, b.bottom)) \
            or (stub and b.bottom >= H - int(20 * s))
        cut = "both" if (cut_top and cut_bottom) else "top" if cut_top else "bottom" if cut_bottom else ""
        if name is not None and (name.y <= 2 or dark_text[0:2, name.x:name.x + name.w].any()
                                 and name.y <= int(8 * s)):
            name = None            # nick row cut by the top edge: unreadable, don't guess
        result.append(Bubble(b, side, fill, name, kind, cut))
    # Shared images / cards (screenshot, "Headquarters" card...): a nick row
    # with a big non-background block under it, but no text bubble.
    taken = np.zeros((H, W), bool)
    for r in result:
        bb = r.box
        taken[bb.y:bb.bottom, bb.x:bb.x + bb.w] = True
    blockish = (diff_bg > 36).astype(np.uint8)
    for j, ln in enumerate(lines):
        if j in used or ln.w < int(40 * s) or _glyph_count(line_mask, ln) < 3:
            continue
        if not (0.18 * W <= ln.x and ln.x + ln.w <= 0.95 * W):
            continue
        if abs(ln.cx / W - 0.5) < 0.12 and ln.h <= int(16 * s) and ln.w < 0.5 * W:
            continue                                     # centred timestamp
        if float(gray[ln.y:ln.bottom, ln.x:ln.x + ln.w].mean()) < float(np.mean(bg)) - 60:
            continue                                     # light text on a dark card header ("Truck"), not a nick
        y0, y1 = ln.bottom + 1, min(H, ln.bottom + 1 + int(120 * s))
        x0, x1 = int(0.18 * W), int(0.95 * W)
        if y1 - y0 < int(40 * s):
            continue
        sub = blockish[y0:y1, x0:x1]
        n, lab, st, _ = cv2.connectedComponentsWithStats(sub, 8)
        best = None
        for c in range(1, n):
            cx_, cy_, cw_, ch_, ca_ = (int(v) for v in st[c])
            if cy_ > int(12 * s) or cw_ < int(50 * s) or ch_ < int(40 * s):
                continue                                 # must start right under the nick
            if ca_ / float(cw_ * ch_) < 0.6:
                continue
            ov = min(cx_ + x0 + cw_, ln.x + ln.w) - max(cx_ + x0, ln.x)
            if ov < 0.3 * min(cw_, ln.w):
                continue                                 # not under this nick
            if best is None or ca_ > best[4]:
                best = (cx_ + x0, cy_ + y0, cw_, ch_, ca_)
        if best is None:
            continue
        box = Box(best[0], best[1], best[2], best[3])
        if taken[box.y:box.bottom, box.x:box.x + box.w].mean() > 0.2:
            continue
        taken[box.y:box.bottom, box.x:box.x + box.w] = True
        used.add(j)
        side = decide_side(box)
        cut = "top" if box.y <= 2 else ("bottom" if box.bottom >= H - 2 else "")
        px = rgb[box.y:box.bottom, box.x:box.x + box.w].reshape(-1, 3)
        result.append(Bubble(box, side, tuple(int(v) for v in np.median(px, axis=0)), ln, "image", cut))
    result.sort(key=lambda r: (r.box.y, r.box.x))

    times, others = [], []
    for j, ln in enumerate(lines):
        if j in used:
            continue
        is_time = (abs(ln.cx / W - 0.5) < 0.12 and ln.w < 0.5 * W
                   and ln.w >= 3 * ln.h and ln.h <= int(16 * s))   # "11-04 00:35", not an icon
        (times if is_time else others).append(ln)
    if not result:
        notes.append("brak dymków w obszarze")
    return ChatLayout(tuple(result), tuple(times), tuple(others),
                      tuple(int(v) for v in bg), (W, H), tuple(notes),
                      more_below_arrow(rgb, s) or time_after_last(result, times))


def time_after_last(bubbles, times) -> bool:
    """A time line ("09:25") under the last bubble opens a NEWER message that
    is still below the visible part of the list (only its nick row or less
    shows) - same meaning as the game's down arrow, which may be hidden
    behind an avatar."""
    if not bubbles or not times:
        return False
    last = max(b.box.y + b.box.h for b in bubbles)
    return any(t.y > last for t in times)


def more_below_arrow(rgb: np.ndarray, s: float = 1.0) -> bool:
    """The grey-blue down chevron at the bottom right of the message list:
    the list is not at its newest message (there is more to scroll down to),
    even when the last visible bubble looks complete."""
    H, W = rgb.shape[:2]
    sub = rgb[int(0.75 * H):, int(0.86 * W):].astype(np.int32)
    if sub.size == 0:
        return False
    r, b = sub[..., 0], sub[..., 2]
    m = (((b - r) >= 16) & (r >= 150) & (r <= 205) & (b >= 185)).astype(np.uint8)
    n, _, st, _ = cv2.connectedComponentsWithStats(m, 8)
    for i in range(1, n):
        w, h, area = st[i, 2], st[i, 3], st[i, 4]
        if 10 * s <= w <= 26 * s and 7 * s <= h <= 19 * s and w > h and area >= 55 * s * s \
                and 0.3 <= area / float(w * h) <= 0.75:
            return True
    return False
