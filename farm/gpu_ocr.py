"""A second reader on the graphics card: RapidOCR (the PaddleOCR models) on ONNX Runtime with
DirectML (any DX12 card -- the operator's RTX 3050). It only READS the screen; every click
still goes through the verifier's rules.

Used where Windows OCR gives nothing (10.12: the Heal button's time, a lone "0" in a box,
"48" in a small crop) -- and first for the Heal button. Optional: without the packages the
bot works as before.

Install (once, in the bot's Python):
    python -m pip install rapidocr_onnxruntime
    python -m pip uninstall -y onnxruntime
    python -m pip install onnxruntime-directml
"""
from __future__ import annotations

import threading

_lock = threading.Lock()
_engine = None
STATE = {"state": "not loaded", "gpu": False, "error": ""}
ENABLED = {"on": True}            # the panel's switch
MIN_SCORE = 0.5


def engine():
    """The RapidOCR engine (loaded once), or None when it is not installed / failed."""
    global _engine
    if _engine is not None:
        return _engine
    if STATE["state"] in ("missing", "error"):
        return None
    with _lock:
        if _engine is not None:
            return _engine
        try:
            from rapidocr_onnxruntime import RapidOCR
        except Exception:  # noqa: BLE001 -- not installed
            STATE["state"] = "missing"
            return None
        try:
            import onnxruntime as ort
            gpu = "DmlExecutionProvider" in ort.get_available_providers()
            kw = dict(det_use_dml=True, cls_use_dml=True, rec_use_dml=True) if gpu else {}
            _engine = RapidOCR(**kw)
            STATE.update(state="ok", gpu=gpu)
        except Exception as exc:  # noqa: BLE001
            STATE.update(state="error", error=f"{type(exc).__name__}: {exc}")
            return None
    return _engine


def status_text() -> str:
    s = STATE["state"]
    if s == "ok":
        return "działa na karcie graficznej (DirectML)" if STATE["gpu"] else "działa na procesorze (brak DirectML)"
    if s == "missing":
        return "nie zainstalowany (rapidocr_onnxruntime)"
    if s == "error":
        return "błąd: " + STATE["error"][:80]
    return "jeszcze nie wczytany"


def lines(image) -> list[tuple[str, tuple[float, float, float, float]]]:
    """(text, (x0, y0, x1, y1)) per text line found in `image` (a PIL image)."""
    if not ENABLED["on"]:
        return []
    eng = engine()
    if eng is None:
        return []
    import numpy as np
    try:
        with _lock:
            result, _ = eng(np.asarray(image.convert("RGB")))
    except Exception as exc:  # noqa: BLE001
        STATE["error"] = f"{type(exc).__name__}: {exc}"
        return []
    out = []
    for item in result or []:
        try:
            box, text, score = item[0], str(item[1]), float(item[2])
        except (IndexError, TypeError, ValueError):
            continue
        if score < MIN_SCORE or not text.strip():
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        out.append((text, (min(xs), min(ys), max(xs), max(ys))))
    return out


def words(image) -> list:
    """Like the Windows OCR: Words (one per space-separated token) with boxes in `image`
    pixels. A line's width is shared out by the length of its tokens."""
    return words_from_lines(lines(image))


SHORT_OK = frozenset("to of in on at by an my up is it me we as or if be do go so".split())


def split_glued(token: str) -> list[str]:
    """RapidOCR glues words ("claimbonusreward", "Dangerlurks", "missions,assist"): cut a token
    only when it is made entirely of known words (farm/ocr_vocab.py) -- names, numbers and
    anything unknown stay as read."""
    import re
    from farm.ocr_vocab import WORDS
    pieces = [p for p in re.split(r"[,;|]+", token) if p]
    if len(pieces) > 1:
        return [q for p in pieces for q in split_glued(p)]
    m = re.fullmatch(r"([^A-Za-z']*)([A-Za-z']+)([^A-Za-z']*)", token)
    if not m:
        return [token]
    lead, core, tail = m.groups()
    low = core.lower()
    if len(core) < 5 or low in WORDS:
        return [token]
    n = len(low)
    best: list = [None] * (n + 1)          # best[i] = fewest pieces covering low[:i]
    best[0] = []
    for i in range(n):
        if best[i] is None:
            continue
        for j in range(n, i + 1, -1):       # longest piece first
            w = low[i:j]
            if w in WORDS and (len(w) >= 3 or w in SHORT_OK):
                if best[j] is None or len(best[j]) > len(best[i]) + 1:
                    best[j] = best[i] + [(i, j)]
    cut = best[n]
    if not cut or len(cut) < 2:
        return [token]
    out = [core[i:j] for i, j in cut]
    out[0] = lead + out[0]
    out[-1] = out[-1] + tail
    return out


def words_from_lines(found) -> list:
    """Words from lines() already read (the shadow reader reuses its own read). Glued words
    are cut apart (split_glued) so the bot's exact-word checks find "Claim" in "Claimbonus"."""
    from peva.hands.verify import Word
    out = []
    for text, (x0, y0, x1, y1) in found:
        parts = [q for p in text.split() for q in split_glued(p)]
        n = sum(len(p) for p in parts) + max(0, len(parts) - 1)
        per = (x1 - x0) / max(1, n)
        x = x0
        for p in parts:
            w = len(p) * per
            out.append(Word(p, x, y0, w, y1 - y0))
            x += w + per
    return out


def hybrid(windows_ocr):
    """The Windows OCR first; when it finds nothing at all, the card reads the same image."""
    def ocr(image, *a, **k):
        got = windows_ocr(image, *a, **k)
        if got or not ENABLED["on"]:
            return got
        return words(image)
    return ocr


def warm_up() -> None:
    """Load the models in the background at the start (the first read is not slow then)."""
    threading.Thread(target=engine, daemon=True).start()
