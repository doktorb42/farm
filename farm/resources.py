"""Resources: the stocks in the top bar, written down every hour (diagnostics/zasoby.csv),
the change over a day for the panel, and the reserve the bot does not spend below
(training and healing wait while a stock is under it -- the resources are for the main).

The top bar (base and map alike): Zent, food, wood, electricity -- "948.1M 185.3M 204.6M 408.8M".
Only read, never a tap.
"""
from __future__ import annotations

import csv
import re
import time
from pathlib import Path

from peva.hands.routines import fmt_stock, stock_value

KINDS = ("Zent", "Food", "Wood", "Electricity")
PL = {"Zent": "Zent", "Food": "jedzenie", "Wood": "drewno", "Electricity": "prąd", "Fuel": "paliwo", "EXP": "EXP"}
ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "diagnostics" / "zasoby.csv"
EVERY_S = 3600


def parse_bar(text: str) -> dict:
    """ "948.1M 185.3M 204.6M 408.8M" -> {"Zent": 948.1e6, ...}; {} unless exactly four."""
    vals = [stock_value(a + b) for a, b in re.findall(r"(\d+(?:[.,]\d+)?)\s*([KMB])(?![A-Za-z])", text or "")]
    vals = [v for v in vals if v is not None]
    return dict(zip(KINDS, vals)) if len(vals) == 4 else {}


ICON_MIN = 0.7


def bar_icons(img) -> list[tuple[str, float]]:
    """[(kind, x of its icon)] left to right. The game changes the bar's order (10.12: Zent, food,
    wood, electricity -- and later electricity first): every number goes by the icon left of it."""
    import cv2
    import numpy as np
    from farm.heal import TEMPLATES
    W, H = img.size
    s = W / 1280
    x0, y0, x1, y1 = int(0.10 * W), 0, int(0.70 * W), int(0.075 * H)
    area = cv2.cvtColor(np.asarray(img.convert("RGB"))[y0:y1, x0:x1], cv2.COLOR_RGB2BGR)
    out = []
    for k in KINDS:
        t = cv2.imread(str(TEMPLATES / f"bar_{k.lower()}.png"))
        if t is None:
            return []
        best = None
        for sc in (0.9, 1.0, 1.1):
            tt = cv2.resize(t, (max(6, int(t.shape[1] * s * sc)), max(6, int(t.shape[0] * s * sc))))
            if tt.shape[0] >= area.shape[0] or tt.shape[1] >= area.shape[1]:
                continue
            res = cv2.matchTemplate(area, tt, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(res)
            if best is None or mx > best[0]:
                best = (mx, x0 + loc[0] + tt.shape[1] / 2)
        if best is None or best[0] < ICON_MIN:
            return []
        out.append((k, best[1]))
    out.sort(key=lambda x: x[1])
    if any(b[1] - a[1] < 30 * s for a, b in zip(out, out[1:])):
        return []                                   # two kinds on one icon: not the bar
    return out


def read_bar(r, img) -> dict:
    """The four stocks from a frame, each number read alone right of its icon; {} unless
    all four are sure."""
    icons = bar_icons(img)
    if len(icons) != 4:
        return {}
    W, H = img.size
    s = W / 1280
    out = {}
    for i, (k, x) in enumerate(icons):
        # the last box ends with its number (17.12: up to +75 px it took in the season map's
        # snow right of the bar and read "F48.1Mmm3" -- every read failed on electricity)
        right = icons[i + 1][1] - 12 * s if i + 1 < len(icons) else x + 66 * s
        crop = img.crop((int(x + 11 * s), 0, int(min(W, right)), int(0.05 * H)))
        crop = crop.resize((crop.width * 3, crop.height * 3))
        texts = _reads(r, crop)
        v = bar_value(texts)
        if v is None:
            _keep_failure(img, k, texts)
            return {}
        out[k] = v
    return out


FAIL_EVERY_S = 3600
_failed_at = 0.0


def _keep_failure(img, kind: str, texts: list[str]) -> None:
    """An unread bar: its picture and what the engines saw, at most once an hour
    (diagnostics/pasek_nieodczytany_*.png/.txt) -- so the next miss is seen, not guessed."""
    global _failed_at
    if time.time() - _failed_at < FAIL_EVERY_S:
        return
    _failed_at = time.time()
    try:
        p = ROOT / "diagnostics" / time.strftime("pasek_nieodczytany_%Y%m%d_%H%M%S")
        W, H = img.size
        img.crop((0, 0, int(0.75 * W), int(0.09 * H))).save(p.with_suffix(".png"))
        p.with_suffix(".txt").write_text(f"{kind}: " + " | ".join(repr(t) for t in texts), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def _reads(r, crop) -> list[str]:
    """The box read by both engines (Windows first, then the graphics card)."""
    out = []
    try:
        out.append(" ".join(w.text for w in r.v.ocr_words(crop)))
    except Exception:  # noqa: BLE001
        pass
    try:
        from farm import gpu_ocr
        out.append(" ".join(t for t, _ in gpu_ocr.lines(crop)))
    except Exception:  # noqa: BLE001
        pass
    return out


SURE = re.compile(r"\d+[.,]\d\s*[KMBG]")
BAR_NUM = re.compile(r"(\d+(?:[.,]\d+)?)\s*([KMBG])")


def bar_value(texts: list[str]) -> float | None:
    """One stock from the reads of its box. The bar always shows one decimal ("48.1M"):
    a read with it is sure; one without it lost its dot (17.12: "48.1M" read as "481M")
    and counts only when both engines say exactly the same."""
    sure, loose = [], []
    for t in texts:
        # the box holds one number: letters stuck to it ("F48.1Mmm3": the icon's edge and
        # the snow next to the bar) do not matter
        found = BAR_NUM.findall((t or "").replace(" ", ""))
        vals = [v for v in (stock_value(a + ("B" if b == "G" else b)) for a, b in found) if v is not None]
        if len(vals) != 1:
            continue
        (sure if SURE.search(t.replace(" ", "")) else loose).append(vals[0])
    if sure:
        return sure[0] if all(abs(v - sure[0]) <= 0.002 * sure[0] for v in sure) else None
    if len(loose) >= 2 and all(v == loose[0] for v in loose):
        return loose[0]
    return None


def _values(text: str) -> list[float]:
    text = re.sub(r"(\d)\s*G(?![A-Za-z])", r"\1B", text or "")          # 1.1G = 1.1B
    vals = [stock_value(a + b) for a, b in re.findall(r"(\d+(?:[.,]\d+)?)\s*([KMB])(?![A-Za-z])", text or "")]
    return [v for v in vals if v is not None]


_pending: dict = {}


def _close(a: dict, b: dict, lo: float, hi: float) -> bool:
    return all(not a.get(k) or (b.get(k, 0) and lo < b[k] / a[k] < hi) for k in KINDS)


def append(stock: dict, path: Path = LOG, now: float | None = None) -> bool:
    """Writes the read down; False when it was held back."""
    global _pending
    if not stock:
        return False
    # one digit misread (10.12 19:04: food 188.1M -> "488.1M"): a jump of more than half
    # within 3 h of the last entry is not written down -- unless the next read says the same
    # (17.12: electricity really went 88.8M -> 48.1M on healing and the panel kept 88.8M)
    last = history(path, days=0.125, now=now)
    if last and not _close(last[-1][1], stock, 0.6, 1.6):
        if not (_pending and _close(_pending, stock, 0.9, 1.1)):
            _pending = dict(stock)
            return False
    _pending = {}
    path.parent.mkdir(exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(("time", *KINDS))
        w.writerow((time.strftime("%Y-%m-%d %H:%M", time.localtime(now or time.time())),
                    *(int(stock.get(k, 0)) for k in KINDS)))
    return True


def history(path: Path = LOG, days: float = 7.0, now: float | None = None) -> list[tuple[float, dict]]:
    """[(unix time, {kind: value})] of the last `days`, oldest first."""
    now = now or time.time()
    out = []
    try:
        with open(path, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    t = time.mktime(time.strptime(row["time"], "%Y-%m-%d %H:%M"))
                    vals = {k: float(row[k]) for k in KINDS}
                except (KeyError, ValueError, TypeError):
                    continue
                if now - t <= days * 86400:
                    out.append((t, vals))
    except OSError:
        return []
    return sorted(out, key=lambda x: x[0])


def day_change(hist: list[tuple[float, dict]], now: float | None = None) -> dict:
    """The change of each stock over about the last 24 h (the oldest point 20-28 h ago)."""
    if not hist:
        return {}
    now = now or hist[-1][0]
    old = [h for h in hist if 20 * 3600 <= now - h[0] <= 28 * 3600]
    if not old:
        return {}
    a, b = old[0][1], hist[-1][1]
    return {k: b[k] - a[k] for k in KINDS}


def summary(hist: list[tuple[float, dict]]) -> str:
    if not hist:
        return "jeszcze nic nie zapisane"
    last = hist[-1][1]
    ch = day_change(hist)
    parts = []
    for k in KINDS:
        s = f"{PL[k]} {fmt_stock(last[k])}"
        if k in ch:
            d = ch[k]
            s += f" ({'+' if d >= 0 else '−'}{fmt_stock(abs(d))}/24 h)"
        parts.append(s)
    return " · ".join(parts)


def below_reserve(stock: dict, reserve: float) -> list[str]:
    """The kinds a training / a heal would eat into: Food, Wood, Electricity, Zent under the reserve."""
    if reserve <= 0 or not stock:
        return []
    # 15.12: electricity 88M (main plunders take it, the farm gathers only food/wood) held
    # healing and training from 19:31 on -- the main needs food and wood; electricity and
    # Zent only must not run dry: a quarter of the reserve
    return [k for k in KINDS if k in stock and stock[k] < reserve * SIDE_RESERVE.get(k, 1.0)]


SIDE_RESERVE = {"Electricity": 0.25, "Zent": 0.25}


# The warehouse's "Resources & Speedups" -> Resources: per row "Total Items" (in boxes, not
# opened) and "Total RSS" (boxes + what is in the base). Operator 10.12: total - items = now.
TABLE_ROWS = {"exp": "EXP", "wood": "Wood", "food": "Food", "electricity": "Electricity",
              "zent": "Zent", "fuel": "Fuel"}


def parse_table(words) -> dict:
    """{kind: (in_boxes, total)} from the table's words; a row is the kind's name and the
    two amounts right of it on the same line ("1.2G", "932.3M", "13.1K")."""
    from peva.hands.verify import _norm
    out = {}
    for w in words:
        kind = TABLE_ROWS.get(_norm(w.text))
        if kind is None:
            continue
        row = sorted((o for o in words if o.cx > w.cx + w.w and abs(o.cy - w.cy) < max(8, w.h)), key=lambda o: o.cx)
        # one value per column: Windows' and the graphics card's reads of the same cell are
        # both in `words` (15.12: "1.3G 1.3G 1.4G 1.4G" -> base 1.3G - 1.3G = 0 for every kind)
        vals, xs = [], []
        for o in row:
            v = amount(o.text)
            if v is None or any(abs(o.cx - x) < 30 for x in xs):
                continue
            vals.append(v)
            xs.append(o.cx)
        if len(vals) >= 2:
            out[kind] = (vals[0], vals[1])
    return out


def amount(text: str) -> float | None:
    """ "1.2G" / "932.3M" / "13.1K" / "418" -> a number (G = B = 10^9)."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*([KMGBkmgb])?\s*", text or "")
    if not m:
        return None
    mult = {"k": 1e3, "m": 1e6, "g": 1e9, "b": 1e9}.get((m.group(2) or "").lower(), 1)
    return float(m.group(1).replace(",", ".")) * mult


def table_summary(table: dict, bar: dict | None = None) -> str:
    """ "Wood: base 0.2B + boxes 1.2B" ... for the panel and the log. bar: the top bar's
    stocks (exact, "150.4M"); the table rounds to 0.1G, so total - items is only a rough
    base (operator 15.12: 150.4M in the bar, 1.4G - 1.3G = 100M in the table)."""
    parts = []
    for k in ("Food", "Wood", "Electricity", "Zent", "Fuel", "EXP"):
        if k in table:
            items, total = table[k]
            base = (bar or {}).get(k)
            base = max(0.0, total - items) if base is None else float(base)
            parts.append(f"{PL.get(k, k)}: baza {fmt_stock(base)} + skrzynki {fmt_stock(items)}")
    return " · ".join(parts)


def fuel_in(words) -> int | None:
    """My Profile's fuel: "3,673/150" (the stock / what refills by itself) -> 3673.
    17.12: "4,345/150" came as 345 -- OCR split it at the comma ("4," + "345/150"), so words on
    one line that touch are joined first; of several reads the largest wins (a cut read only
    loses leading digits)."""
    ws = [w for w in words if (w.text or "").strip()]
    texts = [(w.text or "").replace(" ", "") for w in ws]
    for w in ws:                                   # the word left of "…/150" on its line, glued on
        if "/150" not in (w.text or "").replace(" ", ""):
            continue
        h = max(getattr(w, "h", 0) or 0, 1)
        left = [v for v in ws if v is not w and abs(getattr(v, "cy", 0) - getattr(w, "cy", 0)) < h
                and 0 <= getattr(w, "x", 0) - (getattr(v, "x", 0) + getattr(v, "w", 0)) < 1.5 * h
                and re.fullmatch(r"\d[\d,.]*", (v.text or "").replace(" ", ""))]
        if left:
            v = max(left, key=lambda v: v.x)
            texts.append(v.text.replace(" ", "") + w.text.replace(" ", ""))
    best = None
    for t in texts:
        m = re.search(r"(\d[\d,.]*)\s*/\s*150\b", t)
        if m:
            try:
                n = int(m.group(1).replace(",", "").replace(".", ""))
            except ValueError:
                continue
            best = n if best is None else max(best, n)
    return best


def boxes_summary(table: dict) -> str:
    """ "jedzenie 1.1B · drewno 1.2B ..." -- what waits in boxes, from the warehouse table."""
    parts = []
    for k in ("Food", "Wood", "Electricity", "Zent", "Fuel"):
        v = table.get(k)
        if v:
            parts.append(f"{PL.get(k, k)} {fmt_stock(float(v[0]))}")
    return " · ".join(parts)


SPEEDUPS = {"universal": "ogólne", "training": "szkolenie", "construction": "budowa",
            "research": "badania", "healing": "leczenie"}


def duration_h(text: str) -> float | None:
    """ "2d10h40m" / "4d9h0m" / "5h" / "40m" -> hours."""
    t = (text or "").replace(" ", "").lower().replace("o", "0")
    m = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?", t)
    if not m or not any(m.groups()):
        return None
    d, h, mi = (int(x or 0) for x in m.groups())
    return d * 24 + h + mi / 60


def parse_speedups(words) -> dict:
    """{"universal": hours, ...} from the Speed Up table: a row's name and the time right of it."""
    from peva.hands.verify import _norm
    out = {}
    for w in words:
        k = _norm(w.text)
        if k not in SPEEDUPS:
            continue
        row = sorted((o for o in words if o.cx > w.cx + 60 and abs(o.cy - w.cy) < max(8, w.h)), key=lambda o: -o.cx)
        for o in row:
            h = duration_h(o.text)
            if h is not None:
                out[k] = round(h, 2)
                break
    return out


def speedups_summary(sp: dict) -> str:
    def f(h):
        return f"{int(h // 24)}d {int(h % 24)}h" if h >= 24 else f"{h:.0f}h"
    return " · ".join(f"{SPEEDUPS[k]} {f(v)}" for k, v in sp.items() if k in SPEEDUPS)
