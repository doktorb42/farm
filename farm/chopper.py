"""Explore Treasure -- the alliance's chopper (operator 09.12).

An alliance member posts an orange "Explore Treasure" card in the Alliance chat with a
green link "State 772 X:338 Y:344". The bot:
  1. finds the card (the chat ticker at the bottom of the map shows "Explore Treasure"
     first; besides that the Alliance chat is looked at every few minutes),
  2. taps the link -> the map centres on the chopper, taps the chopper: its popup tells
     how long the exploration runs ("00:29:30"), and its "Explore" sends a FREE squad
     (never one that is out, never squad 1 while today's rallies / Furylord are left),
  3. comes back a little before the end and, from ~5 s before it, taps the chopper fast
     for a few seconds -- that gives the reward (the operator: "jak będzie koło 5 sekund
     to szybko klikać przez te kilka sekund").
Only the own alliance's chat (the Alliance tab) and only our state; nothing paid is
ever pressed.
"""
from __future__ import annotations

import re
import time

HOME_STATE = 772                     # the alliance's (and the farm's) state
CENTER = (0.4995, 0.489)            # the chopper after the link (operator's taps: 639,352)
EXPLORE = (0.5, 0.573)              # the magnifier "Explore" under the chopper (640,412)
COME_BACK_S = 120                   # be at the chopper this long before its end and wait there
                                    # (operator 11.12: "2 minutes left -> it waits till the end")
TAP_FROM_S = 5.5                    # start tapping this long before the end ...
TAP_UNTIL_S = 3.0                   # ... until this long after it
TAP_EVERY_S = 0.15
ALLIANCE_TAB = (0.5, 0.083)       # the chat's Alliance tab (1280x720: 640, 60)
CHAT_BAR = (0.5, 0.965)            # base / map: the chat bar at the bottom, its middle
# "State 772 X:338 Y:344" -- OCR also gives "Stale 772", "#772", "772X:338", "X338", "Y.344"
LINK = re.compile(r"(?:St\w{1,3}\s*[:#]?|#)\s*(\d{3,4})\s*[\]\[(),]*\s*[XxK]\s*[:;.]?\s*(\d{1,4})[\s,]*[Yy]\s*[:;.]?\s*(\d{1,4})")
TIMER = re.compile(r"(\d{1,2})\s*:\s*(\d{2})\s*:\s*(\d{2})")


def _norm(t: str) -> str:
    return re.sub(r"[^0-9a-z]", "", (t or "").lower())


def links_in(words) -> list[dict]:
    """The "State 772 X:338 Y:344" links of Explore Treasure cards on a chat screen
    (the words of one line joined; each with the spot of its first word)."""
    out = []
    lines: dict[int, list] = {}
    for w in words:
        lines.setdefault(int(w.cy // 8), []).append(w)
    for _, ws in sorted(lines.items()):
        ws = sorted(ws, key=lambda w: w.cx)
        text = " ".join(w.text for w in ws)
        for m in LINK.finditer(text):
            out.append(dict(state=int(m.group(1)), x=int(m.group(2)), y=int(m.group(3)),
                            spot=(ws[0].cx + 30, ws[0].cy)))
    return out


def ticker_says(words) -> bool:
    """The chat line at the bottom of the map/base: "...: Explore Treasure [State 7…"."""
    t = " ".join(_norm(w.text) for w in words)
    return "explore" in t and "treasure" in t


def seconds(text: str) -> int | None:
    m = TIMER.search(text or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None


RETRY_S = 180                       # a chopper not joined yet: looked at again this often ...
TRIES = 8                           # ... this many times at most (a fresh one: until somebody explores)
MIN_LEFT_S = 10 * 60                # joining makes sense only with this much exploration left
CLAIM_TRIES = 4                     # a chest left unclaimed: looked at again this many times ...
CLAIM_AGAIN_S = 120                 # ... this often


def fresh(words) -> bool:
    """The popup of a chopper nobody explores yet ("Send troops to explore and share ...")."""
    t = _norm(" ".join(w.text for w in words))
    return "sendtroops" in t or "toexplore" in t


def retry_due(rec: dict, now: float | None = None) -> bool:
    """A known chopper to look at again: not joined, tries left, its time not nearly over."""
    now = time.time() if now is None else now
    if rec.get("unclaimed") and not rec.get("over"):
        # its end was missed (15.12 12:50: the mouse moved, 0 taps) -- the chest ("6/10") still
        # holds our reward: back to it until a tap gives "Congratulations" (operator 15.12)
        return int(rec.get("claim_tries") or 0) < CLAIM_TRIES and now >= float(rec.get("retry_at") or 0)
    if rec.get("joined") or rec.get("tapped") or rec.get("over") or int(rec.get("tries") or 0) >= TRIES:
        return False
    if rec.get("end") and (rec.get("nojoin") or rec["end"] - now < MIN_LEFT_S):
        return False
    return now >= float(rec.get("retry_at") or 0)


def merge_cards(win: list, gpu: list) -> list:
    """Windows' and the graphics card's reads of the same chat: one card per place (state, X,
    nearly the same height); the longer Y wins (a cut "Y:56" vs "Y:564")."""
    out = list(gpu)
    for c in win:
        twin = next((g for g in out if g["state"] == c["state"] and g["x"] == c["x"]
                     and abs(g["spot"][1] - c["spot"][1]) < 25), None)
        if twin is None:
            out.append(c)
        elif len(str(c["y"])) > len(str(twin["y"])):
            out[out.index(twin)] = c
    return sorted(out, key=lambda c: c["spot"][1])


OVER = re.compile(r"\[\s*(\d{1,4})\s*[,.]\s*(\d{1,4})\s*[\])]")


def key(c: dict) -> str:
    return f"{c['state']}:{c['x']}:{c['y']}"


class Chopper:
    def __init__(self, routines, state, fights_left: bool = False, join_on: bool = True, abort=None) -> None:
        self.r = routines
        self.abort = abort                    # threading.Event: the shield wants the hands
        self.st = state                       # EventState: d["choppers"] = {key: {...}}
        self.fights_left = fights_left        # squad 1 stays for today's rallies / Furylord
        self.join_on = join_on                # False: no squad goes (operator 11.12), only the end taps

    # -- the list kept between runs -------------------------------------------------
    def known(self) -> dict:
        d = self.st.d.setdefault("choppers", {})
        now = time.time()
        for k in [k for k, v in d.items() if v.get("end", 0) and now - v["end"] > 3600]:
            del d[k]                          # long over: forget
        return d

    def due(self, now: float | None = None) -> dict | None:
        """The chopper whose end is near (to come back and tap), if any."""
        now = time.time() if now is None else now
        for k, v in self.known().items():
            if v.get("end") and not v.get("tapped") and v["end"] - COME_BACK_S <= now <= v["end"] + TAP_UNTIL_S:
                return dict(v, key=k)
        return None

    # -- reading ----------------------------------------------------------------------
    def _box(self, img, box, scale=2):
        from peva.hands.verify import Word
        x0, y0, x1, y1 = (int(v) for v in box)
        crop = img.crop((x0, y0, x1, y1)).resize(((x1 - x0) * scale, (y1 - y0) * scale))
        return [Word(w.text, x0 + w.x / scale, y0 + w.y / scale, w.w / scale, w.h / scale)
                for w in self.r.v.ocr_words(crop)]

    def open_alliance_chat(self):
        r = self.r
        if not r.back_to_chat():
            r.log.append("chopper: nie otworzyłam czatu")
            return None
        time.sleep(0.8)
        # a farm has no chat at hand: its "back to chat" ends on the base (09.12: "no Alliance
        # tab" every time) -- open the chat from the preview strip at the bottom left first
        if r.scene() in ("BAZA", "MAPA"):
            img = r.frame()
            if img is None:
                return None
            # the middle of the chat bar at the bottom (operator 09.12: that opens the chat);
            # clear of Hero (left) and Headquarters (right)
            r._click(img, (CHAT_BAR[0] * img.width, CHAT_BAR[1] * img.height), what="czat (pasek na dole)")
            for _ in range(4):                         # the chat slides in
                time.sleep(0.8)
                if r.scene() not in ("BAZA", "MAPA"):
                    break
            if r.scene() in ("BAZA", "MAPA"):
                r.log.append("chopper: czat się nie otworzył po kliknięciu paska na dole")
                shot = r.frame()
                if shot is not None:
                    r.failure = (shot, [], "chopper — czat")
                return None
        if not self._alliance_tab():
            return None
        time.sleep(1.0)
        r._tab("Chat", 0.12, 0.2)             # the sub-tab (not Notice / R4 & R5)
        time.sleep(1.0)
        img = r.frame()
        if img is None:
            return None
        W, H = img.size
        return img, self._box(img, (0.37 * W, 0.15 * H, 0.63 * W, 0.92 * H))

    def _alliance_tab(self) -> bool:
        """The chat's Alliance tab. The SELECTED tab has white text on a light tab (OCR misses
        it, 09.12 23:31): its sub-tabs "Chat" / "Notice" say we are there already. Else the
        tab by its label, else its place next to "World"."""
        r = self.r
        img = r.frame()
        if img is None:
            return False
        W, H = img.size
        words = r.v.ocr_words(img)
        top = [w for w in words if w.cy < 0.2 * H and 0.35 * W < w.cx < 0.65 * W]
        if any(_norm(w.text) == "notice" for w in top):
            return True
        hit = [w for w in top if _norm(w.text).startswith("allian") and w.cy < 0.12 * H]
        # the grey tabs on the dark bar are seldom read (10.12 00:03): the tab row is fixed --
        # Duel, World, Alliance (the middle one), Friend Post, Private Chat
        spot = (hit[0].cx, hit[0].cy) if hit else (ALLIANCE_TAB[0] * W, ALLIANCE_TAB[1] * H)
        r._click(img, spot, what="zakładka Alliance")
        time.sleep(1.0)
        img = r.frame()
        if img is None:
            return False
        if not any(_norm(w.text) == "notice" for w in r.v.ocr_words(img) if w.cy < 0.2 * H):
            r.log.append("chopper: po kliknięciu nie widzę zakładki Alliance (brak „Notice”)")
            return False
        return True

    # -- one visit: find, go, look, join ---------------------------------------------
    def scan(self) -> str:
        r = self.r
        got = self.open_alliance_chat()
        if got is None:
            return "chopper: czat Alliance się nie otworzył"
        img, words = got
        cards = [c for c in links_in(words) if c["state"] == HOME_STATE]
        if any("treasure" in _norm(w.text) or "explore" in _norm(w.text) for w in words):
            # the graphics card reads whole lines: a split link (10.12 06:37) and a cut number
            # (11.12 14:51-16:11: Windows "Y:56" for "Y:564" -- five trips to an empty place)
            try:
                from farm import gpu_ocr
                from peva.hands.verify import Word
                W, H = img.size
                x0 = int(0.36 * W)
                lines = gpu_ocr.lines(img.crop((x0, 0, int(0.64 * W), H)))
                more = [c for c in links_in([Word(t, b[0] + x0, b[1], b[2] - b[0], b[3] - b[1]) for t, b in lines])
                        if c["state"] == HOME_STATE]
                cards = merge_cards(cards, more)
            except Exception:  # noqa: BLE001
                pass
        self.mark_over(words)
        known = self.known()
        new = [c for c in cards if key(c) not in known]
        again = [c for c in cards if key(c) in known and retry_due(known[key(c)])]
        if not new and again:
            c = again[-1]
            r._click(img, c["spot"], what=f"link choppera #{c['state']} X:{c['x']} Y:{c['y']} (znowu)")
            time.sleep(3.0)
            return f"chopper #{c['state']} X:{c['x']} Y:{c['y']}: {self.look_and_join(key(c))}"
        if not new:
            if not cards and fresh(words):
                # "Explore Treasure" on the screen, but no "State 772 X: Y:" link read: a picture
                # to see why (10.12 06:37: the ticker said so, the scan saw 0)
                r.failure = (img, words, "chopper — karta bez odczytanego linku")
            r.to_base()
            return f"chopper: nic nowego w czacie sojuszu (widzę {len(cards)})"
        c = new[-1]                            # the newest card is the lowest one
        known[key(c)] = dict(state=c["state"], x=c["x"], y=c["y"], seen=time.time(), end=0)
        self.st.save()
        r._click(img, c["spot"], what=f"link choppera #{c['state']} X:{c['x']} Y:{c['y']}")
        time.sleep(3.0)
        line = self.look_and_join(key(c))
        return f"chopper #{c['state']} X:{c['x']} Y:{c['y']}: {line}"

    def mark_over(self, words) -> None:
        """ "...'s treasure at [534,553] has been fully explored!": that chopper is over."""
        text = " ".join(w.text for w in words)
        if "explored" not in text.lower():
            return
        known = self.known()
        for m in OVER.finditer(text):
            k = f"{HOME_STATE}:{int(m.group(1))}:{int(m.group(2))}"
            if k in known and not known[k].get("over"):
                known[k]["over"] = True
                self.st.save()

    def _popup(self):
        """Tap the chopper; read its popup ("Explore Treasure", the time left)."""
        r = self.r
        img = r.frame()
        if img is None:
            return None, [], None
        W, H = img.size
        r._click(img, (CENTER[0] * W, CENTER[1] * H), what="chopper")
        time.sleep(1.2)
        img = r.frame()
        if img is None:
            return None, [], None
        words = self._box(img, (0.38 * W, 0.0, 0.62 * W, 0.5 * H))
        left = seconds(" ".join(w.text for w in words))
        if left is None:
            # white digits on a grey pill ("01:57:02"): Windows OCR misses them, the card reads
            # them (11.12 01:17 / 03:13 / 05:25 / 06:13: "chopper time not read" every time)
            try:
                from farm import gpu_ocr
                from peva.hands.verify import Word
                x0 = int(0.38 * W)
                more = [Word(t, x0 + b[0], b[1], b[2] - b[0], b[3] - b[1])
                        for t, b in gpu_ocr.lines(img.crop((x0, 0, int(0.62 * W), int(0.5 * H))))]
                words = words + more
                left = seconds(" ".join(w.text for w in more))
            except Exception:  # noqa: BLE001
                pass
        return img, words, left

    def look_and_join(self, k: str) -> str:
        r = self.r
        rec = self.known()[k]
        img, words, left = self._popup()
        if img is None:
            return "brak obrazu"
        rec["tries"] = int(rec.get("tries") or 0) + 1
        rec["retry_at"] = time.time() + RETRY_S
        self.st.save()
        if rec.get("unclaimed"):
            rec["claim_tries"] = int(rec.get("claim_tries") or 0) + 1
            rec["retry_at"] = time.time() + CLAIM_AGAIN_S
            self.st.save()
        if any(_norm(w.text).startswith("congrat") for w in words):
            # the chopper had just ended: the tap on it claimed the reward (15.12 01:43,
            # 4x 5-min speedups) - not a failure; close the reward and mark it done
            rec["tapped"] = True
            rec["unclaimed"] = False
            self.st.d["chopper_taps"] = int(self.st.d.get("chopper_taps") or 0) + 1
            self.st.save()
            r._dismiss_rewards()
            r.to_base()
            return "chopper odebrany (Congratulations po dotknięciu)"
        if not ("explore" in " ".join(_norm(w.text) for w in words)):
            # after its end the chopper is a treasure chest ("3/10") and has no Explore popup;
            # the link stays in the chat, so the bot came back every 3 min and tapped the chest
            # again (15.12 01:43-01:50): no popup = over, never looked at again
            rec["over"] = True
            self.st.save()
            r.failure = (img, words, "chopper — okienko")
            r.to_base()
            return "nie widzę okienka Explore Treasure — chopper skończony, więcej nie wracam"
        if left is None and fresh(words) and not self.join_on:
            rec["retry_at"] = time.time() + RETRY_S
            self.st.save()
            r.to_base()
            return "nowy chopper — nikt jeszcze nie eksploruje; oddziału nie wysyłam, sprawdzę czas później"
        if left is None and fresh(words):
            # nobody explores it yet ("Send troops to explore ..."): no timer until a squad goes
            joined = self.join(img)
            rec["joined"] = joined
            if joined:
                time.sleep(2.0)
                img2, _, left = self._popup()
                if left is not None:
                    rec["end"] = time.time() + left
            else:
                rec["retry_at"] = time.time() + RETRY_S
            self.st.save()
            r.to_base()
            if joined:
                return "nowy chopper — wysłany wolny oddział" + (
                    f", koniec za {left // 60} min {left % 60} s" if left is not None else "")
            return "nowy chopper — bez oddziału (żaden wolny), spróbuję znowu"
        if left is None:
            rec["retry_at"] = time.time() + RETRY_S
            self.st.save()
            r.failure = (img, words, "chopper — czas")
            r.to_base()
            return "czasu choppera nie odczytałam — spróbuję znowu"
        rec["end"] = time.time() + left
        self.st.save()
        if left <= COME_BACK_S:
            return f"zostało {left} s — zaraz klikanie"
        if not self.join_on:
            rec["nojoin"] = True
            self.st.save()
            r.to_base()
            return f"koniec za {left // 60} min {left % 60} s — oddziału nie wysyłam, wrócę na końcówkę"
        joined = self.join(img)
        r.to_base()
        rec["joined"] = joined
        if not joined:
            rec["retry_at"] = time.time() + RETRY_S
        self.st.save()
        return f"koniec za {left // 60} min {left % 60} s" + ("; wysłany wolny oddział" if joined else
                                                             "; bez oddziału (żaden wolny)")

    def join(self, img) -> bool:
        """"Explore" (the magnifier under the chopper) with a free squad only."""
        from peva.hands.routines import Gatherer, _near_danger, march_button, selected_squad
        r = self.r
        g = Gatherer(r)
        W, H = img.size
        free = g.idle_squads(img)
        if self.fights_left:
            free = [s for s in free if s != 1]
        if not free:
            return False
        r._click(img, (EXPLORE[0] * W, EXPLORE[1] * H), what="Explore (chopper)")
        time.sleep(1.5)
        img = r.frame()
        m = g._march_word(img) if img is not None else None
        if m is None:
            r.log.append("chopper: po Explore nie ma okna marszu")
            return False
        sel = selected_squad(img, march_button(img) or m)
        window = self._box(img, (0.35 * W, 0.25 * H, 0.65 * W, 0.85 * H))
        if sel not in free:
            r.log.append(f"chopper: zaznaczony oddział {sel} nie jest wolny — nie wysyłam")
            g._cancel_march(img)
            return False
        if _near_danger(window, (m.cx, m.cy), 120):
            r.log.append("chopper: przy March jest coś płatnego — nie klikam")
            g._cancel_march(img)
            return False
        r._click(img, (m.cx, m.cy), what=f"March (chopper, oddział {sel})")
        time.sleep(1.2)
        return True

    # -- the end: tap fast --------------------------------------------------------------
    def finish(self, rec: dict) -> str:
        """Back at the chopper before its end; from ~5 s before it, fast taps on it."""
        r = self.r
        k = rec["key"]
        if not self.goto(rec):
            self.known()[k]["tapped"] = True       # (one try: no endless returns)
            self.st.save()
            return "chopper: nie dojechałam na końcówkę"
        img, words, left = self._popup()          # the time read once more, on the spot
        if left is not None and left < 3600:
            rec["end"] = time.time() + left
        end = rec["end"]
        while time.time() < end - TAP_FROM_S:
            if self.abort is not None and self.abort.is_set():
                return "chopper: czekanie przerwane — tarcza ma pierwszeństwo"
            time.sleep(0.2)
        img = r.frame()
        if img is None:
            return "chopper: brak obrazu"
        W, H = img.size
        spot = (CENTER[0] * W, CENTER[1] * H)
        taps = 0
        while time.time() < end + TAP_UNTIL_S:
            if not r.v.drag(img, spot, spot, steps=1, hold=0.03):
                r.log.append("chopper: przerwane (ruszyłeś myszą)")
                break
            taps += 1
            time.sleep(TAP_EVERY_S)
        time.sleep(1.0)
        shot = r.frame()
        got = shot is not None and any(_norm(w.text).startswith("congrat") for w in r.v.ocr_words(shot))
        kr = self.known()[k]
        kr["tapped"] = True
        if not got:
            # no reward seen: the chest keeps it ("6/10" over the chopper) -- come back to it
            kr["unclaimed"] = True
            kr["retry_at"] = time.time() + 30
        self.st.d["chopper_taps"] = int(self.st.d.get("chopper_taps") or 0) + 1
        self.st.save()
        r._dismiss_rewards()
        r.to_base()
        return (f"chopper #{rec['state']} X:{rec['x']} Y:{rec['y']}: końcówka — {taps} kliknięć"
                + ("" if got else "; nagrody nie widzę — wrócę do skrzyni"))

    def goto(self, rec: dict) -> bool:
        """Back to the chopper: its link in the Alliance chat (or the coordinates typed)."""
        got = self.open_alliance_chat()
        if got is not None:
            img, words = got
            hit = next((c for c in links_in(words) if key(c) == rec["key"]), None)
            if hit is not None:
                self.r._click(img, hit["spot"], what="link choppera (końcówka)")
                time.sleep(2.5)
                return True
        from peva.hands.bounty import BountyPlunder
        from peva.hands.events import Events
        bp = BountyPlunder.__new__(BountyPlunder)
        bp.r, bp.ev = self.r, Events(self.r, self.st)
        return bp.goto(rec["state"], rec["x"], rec["y"])
