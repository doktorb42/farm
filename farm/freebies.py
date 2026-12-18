"""Free daily rewards, as the operator showed them (recording 10.12 04:06):

- the shop (the diamond counter top right): "Daily Sale" -> "Daily Freebies", "Super Supplies"
  -> "Free Supply" (once a day each);
- "Hot Events" (right column): "Warrior Pass" -> "Claim All", "Daily Treasure Hunt" -> the
  green "Claim" buttons (only the free row; the others unlock with bought points);
- VIP (the V badge under the avatar): the daily VIP points chest and "Daily Freebies";
- the Idle Reward: the gold chest bubble by the HQ -> "Area Exploration" -> "Claim".

Only these spots. Before every tap the words around it are checked: a price, "Buy",
"Purchase", "Worth US$", "Recharge", "Use", "Finish Now" near the spot -> no tap.
Nothing here spends diamonds or uses items.
"""
from __future__ import annotations

import re
import time

from farm.heal import TEMPLATES, _norm

BAD = ("purchase", "buy", "worth", "us$", "recharge", "finishnow", "delete", "detect", "support", "useitem")
BAD_EXACT = ("use", "speedup")
VIP_BADGE = (0.012, 0.118)        # the V badge under the avatar (map and base)
VIP_CHEST = (0.603, 0.206)        # the VIP panel: the daily VIP points chest under "Shop"
VIP_FREEBIES = (0.580, 0.685)     # the VIP panel: the "Daily Freebies" bar (its label is seldom read)
SALE_FREEBIES = (0.603, 0.165)    # "Daily Sale": the "Daily Freebies" icon top right of the panel
HOT_X = 0.983                     # the right icon column (Hot Events sits there, its label under it)
SHOP_FALLBACK = (0.958, 0.021)    # the diamond counter top right opens the shop
PANEL_BACK = (0.392, 0.955)       # the round back arrow of VIP / store / shop (12.12 frames: 500, 688)
WAREHOUSE = (0.980, 0.872)        # the right column's "Warehouse" (record_20261210_151500)
STATISTICS = (0.608, 0.949)       # the warehouse's "Statistics" -> "Resources & Speedups"
STATS_CLOSE = (0.604, 0.185)      # its X
WAREHOUSE_BACK = (0.392, 0.950)   # the warehouse's round back arrow
AVATAR = (0.026, 0.025)           # top left: My Profile (record_20261210_151619)
FUEL_PLUS = (0.595, 0.379)        # My Profile: the blue "+" right of the fuel bar -> Restore Fuel
FREE_FUEL_OK = ("free", "claim", "get", "collect", "restore", "receive")   # a ready "Free"/hero row button
TIMER = re.compile(r"\d{1,2}:\d{2}:\d{2}")
GOLD_PRICE = re.compile(r"^[Zz]?(\d+(?:[.,]\d+)?)\s*([KkMm])$")   # "80.0K" (the coin may be read as "Z" or a leading "2": then the cap counts more, never less)
GOLD_CAP = 2_000_000              # the VIP shop: at most this much gold (Zent) a day


def risky(words, spot, W: int, H: int) -> str | None:
    """A paid / item-using word right by the spot -> that word (no tap), else None."""
    x, y = spot
    for w in words:
        if abs(w.cx - x) > 0.08 * W or abs(w.cy - y) > 0.045 * H:
            continue
        k = _norm(w.text)
        timer = re.fullmatch(r"[\d:$Ss.]+", w.text or "") and ":" in w.text   # "21$1:35" = a timer misread
        if ("$" in w.text and not timer) or any(b in k for b in BAD) or k in BAD_EXACT:
            return w.text
    return None


def popup_x(img):
    """The close X of the window on top (top right), or None."""
    from peva.hands.recover import popup_close
    try:
        return popup_close(img)
    except Exception:  # noqa: BLE001
        return None


def green(img, spot, half: int = 10) -> bool:
    """The button under the spot is green (a "Claim" that can be pressed; grey = locked)."""
    import numpy as np
    x, y = int(spot[0]), int(spot[1])
    a = np.asarray(img.convert("RGB").crop((x - 3 * half, y - half, x + 3 * half, y + half))).reshape(-1, 3).astype(int)
    if not a.size:
        return False
    g = (a[:, 1] > a[:, 0] + 25) & (a[:, 1] > a[:, 2] + 25) & (a[:, 1] > 110)
    return g.mean() > 0.35


def gold_price(text: str) -> float | None:
    """ "80.0K" -> 80000; a plain number (a diamond price: "100", "400") -> None."""
    m = GOLD_PRICE.match((text or "").strip())
    if not m:
        return None
    return float(m.group(1).replace(",", ".")) * (1e3 if m.group(2).lower() == "k" else 1e6)


def bluish(img, word) -> bool:
    """A diamond icon (white-blue) left of / at the start of a price -> True."""
    import numpy as np
    W = img.width
    x0, x1 = int(max(0, word.x - 0.03 * W)), int(word.x + 0.3 * word.w)
    a = np.asarray(img.convert("RGB").crop((x0, int(word.y), max(x0 + 1, x1), int(word.y + word.h)))).reshape(-1, 3).astype(int)
    if not a.size:
        return False
    return ((a[:, 2] > 180) & (a[:, 2] > a[:, 0] + 25)).mean() > 0.04


def find_template(img, name: str, min_score: float = 0.75, area=(0.15, 0.12, 0.85, 0.88)):
    """A template in `area` (shares of the screen; default its middle, for the idle chest
    bubble): centre or None."""
    import cv2
    import numpy as np
    tpl = cv2.imread(str(TEMPLATES / name))
    if tpl is None:
        return None
    W, H = img.size
    s = W / 1280
    x0, y0, x1, y1 = int(area[0] * W), int(area[1] * H), int(area[2] * W), int(area[3] * H)
    area = cv2.cvtColor(np.asarray(img.convert("RGB")), cv2.COLOR_RGB2BGR)[y0:y1, x0:x1]
    best = None
    for k in (0.9, 1.0, 1.1):
        t = cv2.resize(tpl, (max(8, int(tpl.shape[1] * s * k)), max(8, int(tpl.shape[0] * s * k))))
        if t.shape[0] >= area.shape[0] or t.shape[1] >= area.shape[1]:
            continue
        res = cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(res)
        if best is None or mx > best[0]:
            best = (mx, x0 + loc[0] + t.shape[1] / 2, y0 + loc[1] + t.shape[0] / 2)
    if best is None or best[0] < min_score:
        return None
    return float(best[1]), float(best[2])


class Freebies:
    def __init__(self, routines, state) -> None:
        self.r = routines
        self.st = state
        self.got: list[str] = []

    # -- helpers ------------------------------------------------------------------------
    def look(self):
        img = self.r.frame()
        return (img, self.r.v.ocr_words(img)) if img is not None else (None, [])

    @staticmethod
    def gpu(img) -> list:
        """The graphics card's read of the same frame: Windows OCR breaks the shop's tab
        labels ("Heroes Rally" → "Heroe", "Daily Sale" → "Dany S." — 10.12 12:33/13:33)."""
        try:
            from farm import gpu_ocr
            return gpu_ocr.words(img)
        except Exception:  # noqa: BLE001
            return []

    def look2(self):
        img, words = self.look()
        return (img, words + self.gpu(img)) if img is not None else (None, [])

    def tap(self, img, words, spot, what: str) -> bool:
        bad = risky(words, spot, *img.size)
        if bad:
            self.r.log.append(f"darmowe: przy „{what}” widzę „{bad}” — nie klikam")
            return False
        return self.r._click(img, spot, what=what)

    def bottom_word(self, words, H, *keys):
        """A tab label in the bottom bar: the first word that starts with one of `keys`."""
        return next((w for w in words if w.cy > 0.88 * H and any(_norm(w.text).startswith(k) for k in keys)), None)

    def opened(self, *keys, wait: float = 2.0, where: str = "") -> tuple:
        """The window is open when one of `keys` is IN a word ("DailySale" holds "sale")."""
        time.sleep(wait)
        img, words = None, []
        for _ in range(3):
            img, words = self.look()
            if img is not None and any(any(k in _norm(w.text) for k in keys) for w in words):
                return img, words
            more = self.gpu(img) if img is not None else []
            if any(any(k in _norm(w.text) for k in keys) for w in more):
                return img, words + more
            time.sleep(1.0)
        if img is not None and where:
            self.r.failure = (img, words, f"darmowe — {where}")       # to see what was there
        return None, []

    # -- the shop ---------------------------------------------------------------------
    def shop(self) -> None:
        r = self.r
        if self.st.get("free_sale") and self.st.get("free_supply"):
            return
        if not r.to_base():
            return
        img, words = self.look()
        if img is None:
            return
        W, H = img.size
        counter = next((w for w in words if w.cx > 0.85 * W and w.cy < 0.06 * H
                        and re.fullmatch(r"[\d,.]+[KkMm]?", w.text or "")), None)
        spot = (counter.cx, counter.cy) if counter else (SHOP_FALLBACK[0] * W, SHOP_FALLBACK[1] * H)
        if not r._click(img, spot, what="sklep (licznik diamentów)"):
            return
        img, words = self.opened("sale", "supplies", "weekly", "mustbuy", "heroes", "construction",
                                 "freebies", "bundle", "exclusive", where="sklep")
        if img is None:
            r.log.append("darmowe: sklep się nie otworzył")
            return
        for key, tab, label, name in (("free_sale", ("sale",), ("freebies",), "Daily Freebies"),
                                      ("free_supply", ("supplies",), ("supply",), "Free Supply")):
            if self.st.get(key):
                continue
            img, words = self.look2()
            if img is None:
                return
            W, H = img.size
            t = self.bottom_word(words, H, *tab)
            for a_, b_ in ((0.55, 0.40), (0.40, 0.60), (0.40, 0.60)):   # the tab bar scrolls: left, then right
                if t is not None or img is None:
                    break
                r.v.drag(img, (a_ * W, 0.955 * H), (b_ * W, 0.955 * H))
                time.sleep(1.0)
                img, words = self.look2()
                t = self.bottom_word(words, H, *tab) if img is not None else None
            if t is None and img is not None and key == "free_supply":
                # "Super Supplies" (the WEEK CARD tab) carries a red badge while its Free Supply
                # waits (12.12: its label was not read at 03:16 / 06:15): the tab under the badge
                from farm import reddots
                from peva.hands.verify import Word
                sx = W / 1280
                badge = next(((x, y) for x, y in reddots.dots(img, fill=0.5, biggest=30)
                              if y > 0.85 * H and 0.40 * W < x < 0.66 * W), None)
                if badge is not None:
                    t = Word("Supplies", badge[0] - 29 * sx - 15, badge[1] + 48 * sx - 6, 30, 12)
            if t is None:
                r.log.append(f"darmowe: nie widzę zakładki dla „{name}”")
                if img is not None:
                    r.failure = (img, words, f"darmowe — sklep, zakładka {name}")
                continue
            if not self.tap(img, words, (t.cx, t.cy), f"zakładka sklepu ({t.text})"):
                continue
            time.sleep(1.5)
            img, words = self.look2()
            if img is None:
                continue
            lab = next((w for w in words if w.cy < 0.35 * H and any(_norm(w.text).startswith(k) for k in label)), None)
            if lab is None and key == "free_sale" and any("sale" in _norm(w.text) for w in words if w.cy < 0.08 * H):
                # the small "Daily Freebies" label is seldom read: its icon has a fixed place
                from peva.hands.verify import Word
                lab = Word("Freebies", SALE_FREEBIES[0] * W - 15, SALE_FREEBIES[1] * H + 0.035 * H - 6, 30, 12)
            if lab is None:
                r.log.append(f"darmowe: nie widzę „{name}”")
                r.failure = (img, words, f"darmowe — sklep, {name}")
                continue
            if any(_norm(w.text) in ("claimed", "sold") and abs(w.cx - lab.cx) < 0.08 * W and abs(w.cy - lab.cy) < 0.08 * H
                   for w in words):
                self.st.set(key, True)
                continue
            if self.tap(img, words, (lab.cx, lab.cy - 0.035 * H), name):
                time.sleep(1.5)
                r._dismiss_rewards()
                self.st.set(key, True)
                self.got.append(name)
        if self.st.get("free_sale") and self.st.get("free_supply"):
            self.st.set("shop_done", True)   # the day plan's "Shop: free chests" row
        self.close_panels()
        r.to_base()

    # -- Hot Events: Warrior Pass, Daily Treasure Hunt --------------------------------
    def hot_events(self) -> None:
        r = self.r
        if not r.to_base():
            return
        img, words = self.look()
        if img is None:
            return
        W, H = img.size
        # the label "Hot Events" under its icon (read as "Hot", "StateRulerHotE"...): the
        # icon sits in the right column just above it
        def hot(ws):
            return next((w for w in ws if w.cx > 0.86 * W and w.cy < 0.3 * H and "hot" in _norm(w.text)), None)
        lab = hot(words)
        if lab is None:
            from peva.hands.routines import Gatherer
            Gatherer(r).to_map()
            img, words = self.look()
            if img is None:
                return
            lab = hot(words)
        spot = (HOT_X * W, lab.cy - 0.027 * H) if lab is not None else \
            find_template(img, "hot_events.png", 0.8, area=(0.9, 0.05, 1.0, 0.4))
        if spot is None:
            r.log.append("darmowe: nie widzę „Hot Events”")
            return
        if not self.tap(img, words, spot, "Hot Events"):
            return
        img, words = self.opened("warrior", "treasure", "honorary", "lucky", "discount", "apoca", where="Hot Events")
        if img is None:
            r.log.append("darmowe: Hot Events się nie otworzyły")
            r.to_base()
            return
        # Warrior Pass: "Claim All"
        t = self.bottom_word(words, H, "warrior")
        if t is not None and self.tap(img, words, (t.cx, t.cy), "Warrior Pass"):
            time.sleep(1.5)
            img, words = self.look()
            c = next((w for w in words if w.cy > 0.8 * H and _norm(w.text).startswith("claim")), None) if img else None
            if c is not None and green(img, (c.cx, c.cy)) and self.tap(img, words, (c.cx, c.cy), "Warrior Pass: Claim All"):
                time.sleep(1.5)
                r._dismiss_rewards()
                self.got.append("Warrior Pass")
        # Daily Treasure Hunt: only the green "Claim" (the free row)
        if not self.st.get("free_treasure"):
            img, words = self.look()
            if img is not None:
                def daily_treasure(w):          # "Daily Treasure Hunt" (read "DallyT" + "asure"), not "Treasure Hunt"
                    k = _norm(w.text)
                    return w.cy > 0.88 * H and k.startswith(("dail", "dall")) and (
                        "treas" in k or any(("asure" in _norm(v.text) or "treas" in _norm(v.text))
                                            and 0 <= v.cx - w.cx < 0.06 * W and abs(v.cy - w.cy) < 0.02 * H
                                            for v in words))
                t = next((w for w in words if daily_treasure(w)), None)
                if t is not None and self.tap(img, words, (t.cx, t.cy), "Daily Treasure Hunt"):
                    time.sleep(1.5)
                    n = 0
                    for _ in range(4):
                        img, words = self.look()
                        if img is None:
                            break
                        c = next((w for w in words if _norm(w.text) == "claim" and 0.15 * H < w.cy < 0.85 * H
                                  and green(img, (w.cx, w.cy))), None)
                        if c is None or not self.tap(img, words, (c.cx, c.cy), "Daily Treasure Hunt: Claim"):
                            break
                        n += 1
                        time.sleep(1.5)
                        r._dismiss_rewards()
                    if n:
                        self.got.append(f"Daily Treasure Hunt {n}×")
                    self.st.set("free_treasure", True)
        r.to_base()

    # -- VIP: the daily points chest + Daily Freebies ---------------------------------
    def vip(self) -> None:
        r = self.r
        if self.st.get("free_vip_claimed"):
            return
        if not r.to_base():
            return
        img = r.frame()
        if img is None:
            return
        W, H = img.size
        if not r._click(img, (VIP_BADGE[0] * W, VIP_BADGE[1] * H), what="VIP (odznaka)"):
            return
        img, words = self.opened("login", "streak", "vippoints", "exclusive", "freebies", where="VIP")
        if img is None:
            r.log.append("darmowe: okno VIP się nie otworzyło")
            r.to_base()
            return
        got = 0
        if self.tap(img, words, (VIP_CHEST[0] * W, VIP_CHEST[1] * H), "VIP: dzienne punkty"):
            time.sleep(1.5)
            r._dismiss_rewards()
            got += 1
        img, words = self.look()
        if img is None:
            return
        f = next((w for w in words if _norm(w.text).startswith("freebies") and w.cy > 0.5 * H), None)
        # its green "Claim" on the right of the row, not the label (11.12 03:16: the label was
        # tapped, the log said "Daily Freebies", at 06:25 the operator still saw "Claim")
        both = words + self.gpu(img)
        claim = next((w for w in both if _norm(w.text) == "claim" and w.cy > 0.5 * H and
                      (f is None or (abs(w.cy - f.cy) < 0.12 * H and w.cx > f.cx))), None)
        spot = (claim.cx, claim.cy) if claim is not None else (VIP_FREEBIES[0] * W, VIP_FREEBIES[1] * H)
        left = False
        if self.tap(img, words, spot, "VIP: Daily Freebies (Claim)"):
            time.sleep(1.5)
            r._dismiss_rewards()
            img, words = self.look2()
            if img is not None and any(_norm(w.text) == "claim" and abs(w.cx - spot[0]) < 0.06 * W
                                       and abs(w.cy - spot[1]) < 0.05 * H for w in words):
                left = True                  # still "Claim": not taken -- again on the next round
                r.log.append("darmowe: VIP Daily Freebies dalej „Claim” — spróbuję w następnej rundzie")
                r.failure = r.failure or (img, words, "darmowe — VIP Daily Freebies")
            else:
                got += 1
        if got:
            self.got.append("VIP")
        if not left:
            self.st.set("free_vip_claimed", True)
            self.st.set("vip_ok", True)      # the day plan's "VIP: Claim + Daily Freebies" row
        self.close_panels()
        r.to_base()

    def vip_store(self) -> None:
        """VIP badge -> its "Shop": a part of its own (12.12: the shop hung on the claim -- once
        the claim was done at 03:16, the store was never looked at again; the plan said "to do")."""
        r = self.r
        if self.st.get("vip_shop_ok"):
            return
        if not r.to_base():
            return
        img = r.frame()
        if img is None:
            return
        W, H = img.size
        if not r._click(img, (VIP_BADGE[0] * W, VIP_BADGE[1] * H), what="VIP (odznaka) — sklep"):
            return
        img, words = self.opened("login", "streak", "vippoints", "exclusive", "freebies", where="VIP")
        if img is not None:
            self.vip_shop()
        self.close_panels()
        r.to_base()

    def close_panels(self) -> None:
        """VIP / its store / the shop are drawn over the base: the eyes still say BASE, so
        to_base() thinks it is home (12.12 03:16: the shop step tapped inside the VIP panel).
        Their round back arrow, while one of them is on."""
        r = self.r
        keys = ("loginstreak", "vippoints", "exclusivebuffs", "refreshes", "timelimited", "dailysale",
                "supplies", "mustbuy", "weeklydeal", "limit")
        for _ in range(3):
            img, words = self.look()
            if img is None:
                return
            blob = _norm(" ".join(w.text for w in words if 0.36 * img.width < w.cx < 0.64 * img.width))
            if not any(k in blob for k in keys):
                return
            r._click(img, (PANEL_BACK[0] * img.width, PANEL_BACK[1] * img.height), what="wstecz (okno nad bazą)")
            time.sleep(1.2)

    def vip_shop(self) -> None:
        """The VIP panel's "Shop" (Time-Limited): only "Free" and gold (Zent, "80.0K") prices,
        never a diamond price (a plain number with the white-blue gem); the free refresh once.
        Operator 10.12: "gold may be, and fuel"."""
        r = self.r
        img, words = self.look()
        if img is None:
            return
        W, H = img.size
        shop = next((w for w in words if _norm(w.text) == "shop" and w.cy < 0.25 * H), None)
        if shop is None or not self.tap(img, words, (shop.cx, shop.cy - 0.04 * H), "VIP: Shop"):
            return
        img, words = self.opened("refreshes", "timelimited", "exchanged")
        if img is None:
            return
        spent = float(self.st.get("free_gold") or 0)
        bought = 0
        refreshes = 0
        # its tabs (12.12): Time-Limited (a "Free" fuel can, 5 free refreshes, Zent prices) and
        # VIP ("Limit: 1 / Free" chest, the rest for diamonds). Free first, gold only in Time-Limited.
        for tab in ("time", "vip"):
            img, words = self.look2()
            if img is None:
                break
            t = self.bottom_word(words, H, tab)
            if t is not None and not self.tap(img, words, (t.cx, t.cy), f"VIP Shop: zakładka {t.text}"):
                continue
            if t is not None:
                time.sleep(1.5)
            for _ in range(12):
                img, words = self.look2()
                if img is None:
                    break
                pick = None
                for w in words:
                    if not (0.25 * H < w.cy < 0.93 * H and 0.36 * W < w.cx < 0.64 * W):
                        continue
                    if _norm(w.text) == "free" and not green(img, (w.cx, w.cy)):
                        pick = (w, 0.0)                         # an item's "Free" (on its gold bar)
                        break
                    g = gold_price(w.text)
                    if tab == "time" and g is not None and not bluish(img, w) and spent + g <= GOLD_CAP:
                        pick = (w, g)
                        break
                if pick is None:
                    ref = next((w for w in words if _norm(w.text) == "free" and w.cy < 0.40 * H
                                and green(img, (w.cx, w.cy))), None)
                    if tab == "time" and ref is not None and refreshes < 5 and \
                            self.tap(img, words, (ref.cx, ref.cy), "VIP Shop: darmowe odświeżenie"):
                        refreshes += 1
                        time.sleep(1.5)
                        continue
                    break
                w, g = pick
                from peva.hands.events import fuel_can
                can = fuel_can(img, w)
                if not self.tap(img, words, (w.cx, w.cy), f"VIP Shop: {'paliwo ' if can else ''}{w.text}"):
                    break
                time.sleep(1.2)
                r._dismiss_rewards()
                spent += g
                bought += 1
                if can:
                    self.st.add("fuel")      # the day plan's "fuel x/2"
        self.st.set("free_gold", spent)
        self.st.set("vip_shop_ok", True)     # the day plan's "VIP shop" row
        if bought:
            self.got.append(f"VIP Shop {bought}× (złoto {spent / 1e3:.0f}K)")

    # -- Idle Reward (Area Exploration) ------------------------------------------------
    def idle(self) -> None:
        r = self.r
        img = self.base_frame()
        spot = None
        if img is not None:                 # the chest half full, or full ("08:00:00", 10.12 12:00)
            spot = find_template(img, "idle_chest_full.png", 0.7) or find_template(img, "idle_chest.png")
        if spot is None:
            return                                          # no bubble = nothing to claim yet
        if not r._click(img, spot, what="Idle Reward (skrzynka przy HQ)"):
            return
        img, words = self.opened("exploration", "explore", "idlereward", where="Idle Reward")
        if img is None:
            r.to_base()
            return
        W, H = img.size
        # the "Idle Reward" popup: a green "Collect" (operator 10.12 12:00); older: "Claim"
        c = next((w for w in words if _norm(w.text) in ("collect", "claim") and 0.4 * W < w.cx < 0.65 * W), None)
        if c is not None and green(img, (c.cx, c.cy)) and self.tap(img, words, (c.cx, c.cy), f"Idle Reward: {c.text}"):
            time.sleep(1.5)
            r._dismiss_rewards()
            self.got.append("Idle Reward")
        r.to_base()

    def base_frame(self):
        """A frame of the own BASE, or None. The idle chest and the fuel bubble live only
        there: on the map a bounty's "0/3" chest looks like the idle chest (10.12 14:43:
        the tap opened a bounty "Distress Signal" with Plunder -- never again)."""
        from peva.hands.bounty import to_home_base
        r = self.r
        if not to_home_base(r) or r.scene() != "BAZA":
            return None
        img = r.frame()
        return img if (img is not None and r.scene() == "BAZA") else None

    def fuel(self) -> None:
        """The red jerrycan bubble ("100") over a base building: free fuel, a tap takes it
        (operator 10.12 12:00)."""
        r = self.r
        img = self.base_frame()
        spot = find_template(img, "fuel_bubble.png", 0.7) if img is not None else None
        if spot is not None and r._click(img, spot, what="paliwo z bazy"):
            time.sleep(1.2)
            r._dismiss_rewards()
            self.got.append("paliwo")

    # -- the warehouse's statistics: what is in boxes (read only) -------------------------
    def warehouse(self) -> None:
        """Warehouse -> Statistics -> "Resources & Speedups": per resource the amount in boxes
        ("Total Items") and with the base ("Total RSS"). Only read; closed again."""
        from farm import resources
        r = self.r
        if not r.to_base():
            return
        img, words = self.look()
        if img is None:
            return
        W, H = img.size
        b = next((w for w in words if _norm(w.text) == "warehouse" and w.cx > 0.9 * W and w.cy > 0.75 * H), None)
        spot = (b.cx, b.cy - 0.03 * H) if b else (WAREHOUSE[0] * W, WAREHOUSE[1] * H)
        if not r._click(img, spot, what="Warehouse"):
            return
        img, words = self.opened("warehouse", "equipment", "statistics", where="magazyn")
        if img is None:
            r.to_base()
            return
        W, H = img.size
        self.shields(img)
        st = next((w for w in words if _norm(w.text) == "statistics" and w.cy > 0.85 * H), None)
        spot = (st.cx, st.cy - 0.03 * H) if st else (STATISTICS[0] * W, STATISTICS[1] * H)
        if self.tap(img, words, spot, "Warehouse: Statistics"):
            img, words = self.opened("totalrss", "totalitems", "speedups", where="magazyn — statystyki")
            if img is not None:
                more = self.gpu(img)
                try:                          # once a day the Statistics table and its read (15.12: "baza 0K"
                    from pathlib import Path   # for every kind while the top bar says 244M -- to see why)
                    p = Path(__file__).resolve().parents[1] / "diagnostics" / time.strftime("magazyn_stat_%Y%m%d")
                    if not p.with_suffix(".png").exists():
                        img.save(p.with_suffix(".png"))
                        p.with_suffix(".txt").write_text("\n".join(
                            f"{w.text}\t{int(w.x)},{int(w.y)} {int(w.w)}x{int(w.h)}" for w in words + more),
                            encoding="utf-8")
                except Exception:  # noqa: BLE001
                    pass
                table = resources.parse_table(words + more)
                if table:
                    self.st.set("warehouse", {k: list(v) for k, v in table.items()})
                    self.st.set("warehouse_at", time.time())
                    last = resources.history(days=2 / 24)       # the top bar, written within 2 h
                    self.got.append("magazyn: " + resources.table_summary(table, last[-1][1] if last else None))
                self.speedups(img, words)
                img = r.frame() or img
                x = popup_x(img)
                r._click(img, x or (STATS_CLOSE[0] * W, STATS_CLOSE[1] * H), what="zamknięcie statystyk")
                time.sleep(1.0)
        img = r.frame()
        if img is not None and r.scene() not in ("BAZA", "MAPA"):
            r._click(img, (WAREHOUSE_BACK[0] * img.width, WAREHOUSE_BACK[1] * img.height), what="wyjście z magazynu")
            time.sleep(1.0)
        r.to_base()

    def shields(self, img) -> None:
        """The warehouse's Items tab (open first): the 8h and 24h Peace Shields by their
        pictures, the number in the cell's corner. Not found = none left (the warning)."""
        try:                                  # once a day a picture of the Items tab, to check the reads
            from pathlib import Path
            p = Path(__file__).resolve().parents[1] / "diagnostics" / time.strftime("magazyn_%Y%m%d.png")
            if not p.exists():
                img.save(p)
        except Exception:  # noqa: BLE001
            pass
        got = {}
        for key, tpl in (("8h", "shield8_item.png"), ("24h", "shield24_item.png")):
            spot = find_template(img, tpl, 0.8, area=(0.37, 0.1, 0.63, 0.9))
            if spot is None:
                got[key] = 0
                continue
            got[key] = self.cell_count(img, spot)
        self.st.set("shields", got)
        self.st.set("shields_at", time.time())
        try:
            self.st.d["shields_last"] = got          # kept over the day's reset (the panel)
            self.st.save()
        except Exception:  # noqa: BLE001
            pass
        if got.get("8h") is not None and got["8h"] <= 2:
            self.r.log.append(f"UWAGA: tarcz 8h w magazynie zostało {got['8h']} — dokup/zdobądź, bo ochrona przed atakiem stanie")
        self.got.append("tarcze w magazynie: " + ", ".join(f"{k} ×{'?' if v is None else v}" for k, v in got.items()))

    def cell_count(self, img, spot) -> int | None:
        """The white number in an item cell's bottom-right corner (None = unread, at least 1)."""
        cx, cy = spot
        s = img.width / 1280
        crop = img.crop((int(cx - 26 * s), int(cy + 14 * s), int(cx + 40 * s), int(cy + 42 * s)))
        crop = crop.resize((crop.width * 4, crop.height * 4))
        win = [w.text for w in self.r.v.ocr_words(crop)]
        gpu = []
        try:
            from farm import gpu_ocr
            gpu = [t for t, _ in gpu_ocr.lines(crop)]
        except Exception:  # noqa: BLE001
            pass

        def num(texts):
            for t in texts:
                m = re.fullmatch(r"\s*(\d[\d,]*)\s*", t or "")
                if m:
                    return int(m.group(1).replace(",", ""))
            return None
        a, b = num(win), num(gpu)
        if a is not None and b is not None and a != b:
            return None          # 11.12: "6" read where the operator has 9 -- two readers disagree: unknown
        return a if a is not None else b

    def speedups(self, img, words) -> None:
        """Resources & Speedups -> its "Speed Up" tab: hours of each speed-up (read only)."""
        from farm import resources
        r = self.r
        W, H = img.size
        tab = next((w for w in words if _norm(w.text) in ("speedup", "speed") and w.cy < 0.3 * H and w.cx > 0.5 * W), None)
        spot = (tab.cx, tab.cy) if tab else (0.555 * W, 0.240 * H)
        if not r._click(img, spot, what="statystyki: Speed Up"):
            return
        time.sleep(1.2)
        img2, words2 = self.look2()
        if img2 is None:
            return
        sp = resources.parse_speedups(words2)
        if sp:
            self.st.set("speedups", sp)
            self.got.append("przyspieszenia: " + resources.speedups_summary(sp))

    # -- My Profile: the fuel, and the free restores in "Restore Fuel" ---------------------
    def profile_fuel(self) -> None:
        """Avatar -> My Profile: the fuel ("3,673/150") is written down; its "+" -> Restore
        Fuel: the "Free" row and the hero row (Exploration Expert, x100) are taken when their
        button is no longer a timer. "Use Item" and "Purchase" are never pressed."""
        from farm import resources
        r = self.r
        if not r.to_base():
            return
        img = r.frame()
        if img is None or not r._click(img, (AVATAR[0] * img.width, AVATAR[1] * img.height), what="profil (awatar)"):
            return
        img, words = self.opened("myprofile", "profile", "alliance", where="profil")
        if img is None:
            r.to_base()
            return
        W, H = img.size
        words = words + self.gpu(img)
        fuel = resources.fuel_in(words)
        if fuel is None:                    # small white digits on the green bar: enlarged, on the card
            try:
                from farm import gpu_ocr
                from peva.hands.verify import Word
                crop = img.crop((int(0.53 * W), int(0.36 * H), int(0.62 * W), int(0.40 * H)))
                crop = crop.resize((crop.width * 4, crop.height * 4))
                fuel = resources.fuel_in([Word(t, 0, 0, 1, 1) for t, _ in gpu_ocr.lines(crop)])
            except Exception:  # noqa: BLE001
                fuel = None
        if fuel is not None:
            self.st.set("fuel_now", fuel)
            self.st.set("fuel_at", time.time())
        fw = next((w for w in words if "/150" in (w.text or "").replace(" ", "")), None)
        plus = (fw.x + fw.w + 14 * W / 1280, fw.cy) if fw is not None else (FUEL_PLUS[0] * W, FUEL_PLUS[1] * H)
        if r._click(img, plus, what="paliwo: + (Restore Fuel)"):
            img, words = self.opened("restorefuel", "restore", "exploration", where="Restore Fuel")
            if img is not None:
                words = words + self.gpu(img)
                for row in ("free", "explorationexpert"):
                    lab = next((w for w in words if w.cx < 0.47 * W and (_norm(w.text) == row or
                                (row == "explorationexpert" and _norm(w.text) == "exploration"))), None)
                    if lab is None:
                        continue
                    btn = next((w for w in words if 0.52 * W < w.cx < 0.66 * W and 0 < w.cy - lab.cy < 0.09 * H
                                and _norm(w.text) in FREE_FUEL_OK), None)
                    if btn is not None and self.tap(img, words, (btn.cx, btn.cy), f"Restore Fuel: {btn.text} ({lab.text})"):
                        time.sleep(1.5)
                        r._dismiss_rewards()
                        self.got.append(f"darmowe paliwo ({lab.text})")
                        img, words = self.look2()
                        if img is None:
                            break
                if img is not None:
                    x = popup_x(img)
                    if x is not None:
                        r._click(img, x, what="zamknięcie Restore Fuel")
                        time.sleep(0.8)
        img = r.frame()
        if img is not None and r.scene() not in ("BAZA", "MAPA"):
            x = popup_x(img)
            if x is not None:
                r._click(img, x, what="zamknięcie profilu")
                time.sleep(0.8)
        r.to_base()

    def run(self) -> str:
        for part in (self.fuel, self.idle, self.vip, self.vip_store, self.shop, self.hot_events, self.warehouse,
                     self.profile_fuel):
            try:
                part()
            except Exception as exc:  # noqa: BLE001 -- one part failing must not stop the others
                self.r.log.append(f"darmowe: {part.__name__}: {type(exc).__name__}")
                try:
                    self.r.to_base()
                except Exception:  # noqa: BLE001
                    pass
        return "darmowe nagrody: " + (", ".join(self.got) if self.got else "nic nowego")
