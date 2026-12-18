"""Tryb cienia (plan farmy, sesja 3, krok W1): dwa czytniki na tym samym obrazie.

Bot decyduje DOKŁADNIE jak dotąd (Windows OCR, a gdy ten nic nie zwróci -- karta graficzna,
jak gpu_ocr.hybrid). Dodatkowo każdy obraz przeczytany przez Windows OCR czyta w tle
RapidOCR (karta), a porównanie trafia do diagnostics/ocr_cien_RRRR-MM-DD.jsonl.

Nic nie klika i niczego nie zmienia w decyzjach. Ścieżka tarczy go nie używa (app._verifier
z top=True), żeby karta nigdy nie opóźniła tarczy. Gdy tło nie nadąża, odczyt jest pomijany
(liczony), a nie kolejkowany w nieskończoność.

Podsumowanie dnia:  venv\\Scripts\\python.exe -m farm.ocr_shadow [plik.jsonl]
"""
from __future__ import annotations

import json
import queue
import re
import threading
import time
from collections import Counter
from pathlib import Path

from farm import gpu_ocr

MAX_QUEUE = 2            # obrazy czekające na kartę; więcej = pomijamy (bot ważniejszy niż log)
MIN_TOKEN = 3            # krótsze kawałki tekstu nie liczą się do różnic (szum)
KEEP_TEXT = 400          # tyle znaków tekstu każdego czytnika trafia do logu przy różnicy
FRAME_MIN_W = 900        # szerszy obraz = cała klatka gry, węższy = wycinek


def tokens(texts) -> list[str]:
    """Kawałki tekstu do porównania: małe litery/cyfry, bez znaków między nimi.
    "Owner#773[R4ZE]Chick-" -> owner, 773, r4ze, chick."""
    out: list[str] = []
    for t in texts:
        for part in re.split(r"[^0-9a-ząćęłńóśźż]+", str(t).lower()):
            if len(part) >= MIN_TOKEN and part not in out:
                out.append(part)
    return out


def blob(texts) -> str:
    """Cały tekst sklejony bez odstępów: RapidOCR skleja słowa ("ExploreTreasure"),
    Windows je dzieli -- porównujemy więc kawałek z całością drugiego czytnika."""
    return re.sub(r"[^0-9a-ząćęłńóśźż]+", "", " ".join(str(t) for t in texts).lower())


def compare(win_texts, rapid_texts) -> dict:
    w_blob, r_blob = blob(win_texts), blob(rapid_texts)
    only_rapid = [t for t in tokens(rapid_texts) if t not in w_blob]
    only_win = [t for t in tokens(win_texts) if t not in r_blob]
    return {"tylko_rapid": only_rapid, "tylko_win": only_win,
            "zgodne": not only_rapid and not only_win}


class Shadow:
    """Opakowanie czytnika Windows OCR: zwraca to samo co gpu_ocr.hybrid(windows_ocr),
    a porównanie z RapidOCR zapisuje w tle."""

    def __init__(self, folder: Path, tag: str = "", context=lambda: "", enabled=lambda: True,
                 lines=None, start: bool = True, hold=lambda: False):
        self.folder = Path(folder)
        self.tag = tag
        self.context = context
        self.enabled = enabled
        self.hold = hold                 # True while the shield (or an attack) needs the card: drop, don't read
        self._lines = lines or gpu_ocr.lines
        self.q: queue.Queue = queue.Queue(maxsize=MAX_QUEUE)
        self.stats = Counter()
        self._write_lock = threading.Lock()
        if start:
            threading.Thread(target=self._worker, daemon=True, name="ocr-cien").start()

    # -- the reader the verifier uses -------------------------------------------------
    def wrap(self, windows_ocr, primary=lambda: "windows"):
        """primary() == "rapid" (W2, 14.12): the card reads first, Windows only when it finds
        nothing (or is missing); the shadow log then keeps Windows' read beside it."""
        def ocr(image, *a, **k):
            try:
                rapid = str(primary() or "").lower() == "rapid"
            except Exception:  # noqa: BLE001
                rapid = False
            if rapid and image is not None and gpu_ocr.ENABLED["on"] and gpu_ocr.engine() is not None:
                return rapid_first(image, *a, **k)
            return windows_first(image, *a, **k)

        def rapid_first(image, *a, **k):
            t1 = time.perf_counter()
            found = self._lines(image)
            rapid_ms = (time.perf_counter() - t1) * 1000
            words = gpu_ocr.words_from_lines(found)
            log = False
            try:
                log = self._on() and not self._held()
            except Exception:  # noqa: BLE001
                pass
            if words and not log:
                return words
            t0 = time.perf_counter()
            got = windows_ocr(image, *a, **k)
            win_ms = (time.perf_counter() - t0) * 1000
            if log:
                try:
                    self._write(image.size, self._safe_context(), [w.text for w in got], win_ms, found,
                                rapid_ms, fallback=not words, primary="rapid")
                except Exception:  # noqa: BLE001
                    self.stats["błędy"] += 1
            return words or got

        def windows_first(image, *a, **k):
            t0 = time.perf_counter()
            got = windows_ocr(image, *a, **k)
            win_ms = (time.perf_counter() - t0) * 1000
            if got or not gpu_ocr.ENABLED["on"]:
                try:
                    if got and image is not None and self._on() and not self._held():
                        self._offer(image, [w.text for w in got], win_ms)
                except Exception:  # noqa: BLE001 -- the shadow must never break the bot's reading
                    self.stats["błędy"] += 1
                return got
            # Windows nic nie widzi: jak dotąd czyta karta -- teraz od razu i z wpisem do logu
            t1 = time.perf_counter()
            found = self._lines(image) if image is not None else []
            rapid_ms = (time.perf_counter() - t1) * 1000
            try:
                if image is not None and self._on():
                    self._write(image.size, self._safe_context(), [], win_ms, found, rapid_ms, fallback=True)
            except Exception:  # noqa: BLE001
                self.stats["błędy"] += 1
            return gpu_ocr.words_from_lines(found)
        return ocr

    # -- background ---------------------------------------------------------------------
    def _offer(self, image, win_texts, win_ms) -> None:
        try:
            self.q.put_nowait((image.copy(), win_texts, win_ms, self._safe_context(), time.time()))
        except queue.Full:
            self.stats["pominięte"] += 1

    def _worker(self) -> None:
        while True:
            item = self.q.get()
            try:
                if self._held():
                    self.stats["pominięte"] += 1
                    continue
                self.process(*item)
            except Exception:  # noqa: BLE001 -- the log must never break the bot
                self.stats["błędy"] += 1

    def process(self, image, win_texts, win_ms, ctx, when=None) -> None:
        t1 = time.perf_counter()
        found = self._lines(image)
        rapid_ms = (time.perf_counter() - t1) * 1000
        self._write(image.size, ctx, win_texts, win_ms, found, rapid_ms, when=when)

    def _on(self) -> bool:
        """A broken switch means 'off', never an error in the bot's own reading (14.12: it stopped the bot)."""
        try:
            return bool(self.enabled())
        except Exception:  # noqa: BLE001
            self.stats["błędy"] += 1
            return False

    def _held(self) -> bool:
        try:
            return bool(self.hold())
        except Exception:  # noqa: BLE001
            return False

    def _safe_context(self) -> str:
        try:
            return str(self.context() or "")[:120]
        except Exception:  # noqa: BLE001
            return ""

    def _write(self, size, ctx, win_texts, win_ms, found, rapid_ms, fallback=False, when=None,
               primary="windows") -> None:
        rapid_texts = [t for t, _ in found]
        diff = compare(win_texts, rapid_texts)
        rec = {"t": time.strftime("%H:%M:%S", time.localtime(when or time.time())),
               "co": ctx,
               "obraz": "klatka" if size[0] >= FRAME_MIN_W else "wycinek",
               "wh": list(size),
               "win_ms": round(win_ms), "rapid_ms": round(rapid_ms),
               "win_n": len(win_texts), "rapid_n": len(rapid_texts),
               "awaryjnie": fallback,
               "glowny": primary,
               "zgodne": diff["zgodne"],
               "tylko_rapid": diff["tylko_rapid"][:30], "tylko_win": diff["tylko_win"][:30]}
        if not diff["zgodne"]:
            rec["win"] = " ".join(win_texts)[:KEEP_TEXT]
            rec["rapid"] = " | ".join(rapid_texts)[:KEEP_TEXT]
        self.stats["zapisane"] += 1
        path = self.folder / f"ocr_cien{self.tag}_{time.strftime('%Y-%m-%d')}.jsonl"
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with self._write_lock, open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            self.stats["błędy"] += 1


# -- daily summary (for the session analysis) ---------------------------------------------

def summary(path: Path) -> list[str]:
    recs = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            recs.append(json.loads(line))
        except ValueError:
            continue
    if not recs:
        return [f"{path}: brak wpisów"]
    n = len(recs)
    fb = [r for r in recs if r.get("awaryjnie")]
    only_r = [r for r in recs if r.get("tylko_rapid")]
    only_w = [r for r in recs if r.get("tylko_win")]
    blind = [r for r in recs if r.get("win_n", 0) <= 2 and r.get("rapid_n", 0) >= 5]

    def avg(key, rs):
        v = [r.get(key, 0) for r in rs if r.get(key) is not None]
        return round(sum(v) / len(v)) if v else 0

    out = [f"Tryb cienia — {Path(path).name}",
           f"odczytów: {n} (klatki {sum(r['obraz'] == 'klatka' for r in recs)}, wycinki {sum(r['obraz'] == 'wycinek' for r in recs)})",
           f"zgodne: {n - len([r for r in recs if not r.get('zgodne')])} ({100 * (n - len([r for r in recs if not r.get('zgodne')])) // n}%)",
           f"RapidOCR widział coś, czego Windows nie: {len(only_r)} ({100 * len(only_r) // n}%)",
           f"Windows widział coś, czego RapidOCR nie: {len(only_w)} ({100 * len(only_w) // n}%)",
           f"Windows prawie ślepy (≤2 słowa), RapidOCR ≥5 linii: {len(blind)}",
           f"Windows nic, czytała karta (jak dotąd): {len(fb)}",
           f"średni czas: Windows {avg('win_ms', recs)} ms · RapidOCR {avg('rapid_ms', recs)} ms "
           f"(klatka: {avg('rapid_ms', [r for r in recs if r['obraz'] == 'klatka'])} ms)"]
    by_ctx = Counter(re.sub(r"\d+", "#", r.get("co", ""))[:60] for r in only_r)
    if by_ctx:
        out.append("gdzie RapidOCR widział więcej (najczęściej):")
        out += [f"   {k} — {v}" for k, v in by_ctx.most_common(12)]
    words = Counter(t for r in only_r for t in r.get("tylko_rapid", []))
    if words:
        out.append("słowa widziane tylko przez RapidOCR: " + ", ".join(f"{w}×{c}" for w, c in words.most_common(25)))
    return out


if __name__ == "__main__":
    import sys
    root = Path(__file__).resolve().parents[1] / "diagnostics"
    files = [Path(p) for p in sys.argv[1:]] or sorted(root.glob("ocr_cien*_*.jsonl"))[-1:]
    for p in files:
        print("\n".join(summary(p)))
