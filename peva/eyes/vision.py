"""Offline, read-only computer vision. Never calls game input or private APIs.

All rectangles refer to the game CONTENT (client area of the verified WGC
window, without title bar and black bars), never the monitor.
Saved scene descriptors are small grayscale icon templates (<=200x200 px at
540 px analysis height), NOT screenshots of the game, chats or players.
This is operator-calibrated, not a pre-trained Last Z screen recognizer.
"""
from __future__ import annotations

import base64
import json
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

LABELS = ("BAZA", "MAPA", "CZAT")
# Last Z chat window (PC client, Nov 2026): top tab row and the sub-row that
# appears under "Private Chat". Order = left to right on screen.
CHAT_TABS = ("Duel", "World", "Alliance", "Friend Post", "Private Chat")
CHAT_SUBTABS = ("Private Chat", "Group Chat")
# Channel switch directly under the tab row (World / Alliance). Its place is
# fixed relative to the tab row, so it needs no extra calibration.
CHANNEL_SUBTABS = {"World": ("World", "Polski Chat"), "Alliance": ("Chat", "Notice")}
CHANNEL_GAP = 0.022       # of content height, below the tab row (measured 16 px @720p)
CHANNEL_HEIGHT = 0.036
TAB_MIN_DISTINCT = 0.08      # highlighted tab must stand out this much ...
TAB_MIN_MARGIN = 0.05        # ... and more than any other tab
CALIBRATION_VERSION = 2
FINGERPRINT_SIDE = 48


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    def validate(self, min_size: float = 0.008) -> "Rect":
        values = (self.x, self.y, self.w, self.h)
        if not all(np.isfinite(v) for v in values):
            raise ValueError("Niepoprawny prostokąt: wartości niefinitywne")
        if self.x < 0 or self.y < 0 or self.w < min_size or self.h < min_size:
            raise ValueError("Niepoprawny prostokąt: za mały lub poza oknem")
        if self.x + self.w > 1.000001 or self.y + self.h > 1.000001:
            raise ValueError("Prostokąt poza granicami okna")
        return self

    def bounds(self, width: int, height: int) -> tuple[int, int, int, int]:
        self.validate()
        x0 = max(0, min(width - 1, round(self.x * width)))
        y0 = max(0, min(height - 1, round(self.y * height)))
        x1 = max(x0 + 1, min(width, round((self.x + self.w) * width)))
        y1 = max(y0 + 1, min(height, round((self.y + self.h) * height)))
        return x0, y0, x1, y1

    def crop(self, image: Image.Image) -> Image.Image:
        return image.crop(self.bounds(*image.size))

    def to_json(self) -> list[float]:
        return [round(self.x, 6), round(self.y, 6), round(self.w, 6), round(self.h, 6)]

    @classmethod
    def from_json(cls, data: object) -> "Rect":
        if not isinstance(data, list) or len(data) != 4:
            raise ValueError("Niepoprawne współrzędne kalibracji")
        return cls(*(float(v) for v in data)).validate()


# --------------------------------------------------------------------------
# Calibration v2: landmarks are small grayscale templates searched around the
# expected place at a few scales. Coordinates are normalised to the game's
# CONTENT area (client area without title bar / black bars), not the window.
# --------------------------------------------------------------------------

WORK_HEIGHT = 540            # analysis resolution (height); width follows aspect
MAX_TEMPLATE_SIDE = 200      # px at WORK_HEIGHT; landmarks must be small icons
MAX_LANDMARK_FRACTION = 0.35  # of content width/height
SCENE_MIN_SCORE = 0.80
SCENE_MIN_MARGIN = 0.08
ROI_ASPECT_TOLERANCE = 0.03
ASPECT_TOLERANCE = 0.015     # fixed-shape rule: content aspect must match calibration
MIN_CONTENT_HEIGHT = 270     # smaller windows make icons/text too small to trust


def fingerprint(crop: Image.Image) -> np.ndarray:
    """48x48 grayscale signature of a small crop (used for ROI change checks)."""
    gray = np.asarray(crop.convert("L"))
    return cv2.resize(gray, (FINGERPRINT_SIDE, FINGERPRINT_SIDE), interpolation=cv2.INTER_AREA)


def work_gray(image: Image.Image) -> np.ndarray:
    """Content image -> grayscale at WORK_HEIGHT (aspect preserved)."""
    gray = np.asarray(image.convert("L"))
    h, w = gray.shape
    if h == WORK_HEIGHT:
        return gray
    new_w = max(1, round(w * WORK_HEIGHT / h))
    interp = cv2.INTER_AREA if h > WORK_HEIGHT else cv2.INTER_LINEAR
    return cv2.resize(gray, (new_w, WORK_HEIGHT), interpolation=interp)


def _encode_array(data: np.ndarray) -> dict:
    data = np.ascontiguousarray(data.astype(np.uint8))
    return {"w": int(data.shape[1]), "h": int(data.shape[0]),
            "data": base64.b64encode(zlib.compress(data.tobytes(), 9)).decode("ascii")}


def _decode_array(entry: object) -> np.ndarray:
    if not isinstance(entry, dict):
        raise ValueError("Niepoprawny wzorzec")
    w, h = int(entry["w"]), int(entry["h"])
    if not (4 <= w <= MAX_TEMPLATE_SIDE and 4 <= h <= MAX_TEMPLATE_SIDE):
        raise ValueError("Niepoprawny rozmiar wzorca")
    packed = base64.b64decode(str(entry["data"]), validate=True)
    raw = zlib.decompress(packed, bufsize=w * h + 16)
    if len(raw) != w * h:
        raise ValueError("Uszkodzony wzorzec")
    return np.frombuffer(raw, dtype=np.uint8).reshape((h, w)).copy()


@dataclass(frozen=True)
class Landmark:
    rect: Rect                       # normalised, content space, at calibration
    ref_size: tuple[int, int]        # work-image (w, h) at calibration
    template: np.ndarray             # grayscale, work resolution

    def to_json(self) -> dict:
        return {"rect": self.rect.to_json(), "ref_size": list(self.ref_size),
                "template": _encode_array(self.template)}

    @classmethod
    def from_json(cls, data: object) -> "Landmark":
        if not isinstance(data, dict):
            raise ValueError("Niepoprawny wzorzec")
        ref = data.get("ref_size")
        if not isinstance(ref, list) or len(ref) != 2:
            raise ValueError("Brak rozmiaru odniesienia wzorca")
        ref_size = (int(ref[0]), int(ref[1]))
        if not (50 <= ref_size[0] <= 5000 and 50 <= ref_size[1] <= 5000):
            raise ValueError("Niepoprawny rozmiar odniesienia")
        return cls(Rect.from_json(data["rect"]), ref_size, _decode_array(data["template"]))


@dataclass(frozen=True)
class Region:
    """Operator-selected ROI. Valid only for the window aspect it was drawn on
    (Unity UI moves with aspect ratio) and, if known, only on its scene."""
    rect: Rect
    ref_aspect: float
    scene: str | None = None

    def usable(self, image_size: tuple[int, int], scene: str | None) -> tuple[bool, str]:
        w, h = image_size
        if h <= 0:
            return False, "brak obrazu"
        aspect = w / h
        if abs(aspect - self.ref_aspect) / self.ref_aspect > ROI_ASPECT_TOLERANCE:
            return False, (f"proporcje okna zmienione ({aspect:.3f} vs {self.ref_aspect:.3f}) "
                           "— zaznacz obszar ponownie")
        if self.scene is not None and scene != self.scene:
            return False, f"obszar dotyczy ekranu {self.scene}"
        return True, ""

    def to_json(self) -> dict:
        return {"rect": self.rect.to_json(), "ref_aspect": round(self.ref_aspect, 6),
                "scene": self.scene}

    @classmethod
    def from_json(cls, data: object) -> "Region":
        if not isinstance(data, dict):
            raise ValueError("Niepoprawny region")
        aspect = float(data["ref_aspect"])
        if not (0.2 <= aspect <= 6.0):
            raise ValueError("Niepoprawne proporcje regionu")
        scene = data.get("scene")
        if scene is not None and scene not in LABELS:
            raise ValueError("Nieznany ekran regionu")
        return cls(Rect.from_json(data["rect"]), aspect, scene)


@dataclass(frozen=True)
class TabBar:
    """A row of equal-width tabs; the active one is highlighted (lighter or
    more saturated than the rest). Only the bar rectangle is calibrated; tab
    boundaries follow from the number of labels, so no per-tab coordinates."""
    region: Region
    labels: tuple[str, ...]

    def to_json(self) -> dict:
        return {"region": self.region.to_json(), "labels": list(self.labels)}

    @classmethod
    def from_json(cls, data: object, allowed: tuple[str, ...]) -> "TabBar":
        if not isinstance(data, dict):
            raise ValueError("Niepoprawny pasek zakładek")
        labels = tuple(str(x) for x in data.get("labels", []))
        if labels != allowed:
            raise ValueError("Nieoczekiwane zakładki w kalibracji")
        return cls(Region.from_json(data["region"]), labels)


@dataclass(frozen=True)
class TabResult:
    label: str | None            # None = no confident highlighted tab
    distinct: float
    margin: float
    scores: dict[str, float] = field(default_factory=dict)


def detect_active_tab(image: Image.Image, bar: TabBar) -> TabResult:
    arr = np.asarray(bar.region.rect.crop(image).convert("RGB"))
    h, w = arr.shape[:2]
    n = len(bar.labels)
    if h < 4 or w < 4 * n:
        return TabResult(None, 0.0, 0.0)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV).astype(np.float32)
    feats = []
    seg_w = w / n
    for i in range(n):
        # inner 70% of each tab: skip borders, separators and edge badges
        x0, x1 = int(i * seg_w + 0.15 * seg_w), int((i + 1) * seg_w - 0.15 * seg_w)
        y0, y1 = int(0.15 * h), max(int(0.15 * h) + 1, int(0.85 * h))
        seg = hsv[y0:y1, x0:max(x0 + 1, x1)]
        feats.append((float(np.median(seg[..., 2])), float(np.median(seg[..., 1]))))
    distinct = []
    if n == 2:
        # Two tabs: "stands out from the others" is symmetric, so use which
        # one is more highlight-like (brighter and/or more colourful).
        sal = [(v + s_) / 255.0 for v, s_ in feats]
        hi = 0 if sal[0] >= sal[1] else 1
        diff = abs(sal[0] - sal[1])
        scores = {bar.labels[i]: round(sal[i], 3) for i in range(2)}
        if diff < TAB_MIN_DISTINCT:
            return TabResult(None, diff, diff, scores)
        return TabResult(bar.labels[hi], diff, diff, scores)
    for i, (v, s_) in enumerate(feats):
        others = [f for j, f in enumerate(feats) if j != i]
        mv = float(np.median([f[0] for f in others]))
        ms = float(np.median([f[1] for f in others]))
        distinct.append(abs(v - mv) / 255.0 + abs(s_ - ms) / 255.0)
    order = sorted(range(n), key=lambda i: distinct[i], reverse=True)
    best, second = distinct[order[0]], distinct[order[1]]
    scores = {bar.labels[i]: round(distinct[i], 3) for i in range(n)}
    if best < TAB_MIN_DISTINCT or best - second < TAB_MIN_MARGIN:
        return TabResult(None, best, best - second, scores)
    return TabResult(bar.labels[order[0]], best, best - second, scores)


@dataclass(frozen=True)
class ChatLocation:
    """Where PEva is inside the chat window (None parts = unknown)."""
    tab: str | None
    subtab: str | None

    def text(self) -> str:
        if self.tab is None:
            return "czat: zakładka nieznana"
        return self.tab + (f" → {self.subtab}" if self.subtab else "")


def channel_bar(calibration: "EyeCalibration", tab: str) -> "TabBar | None":
    labels = CHANNEL_SUBTABS.get(tab)
    if labels is None or calibration.chat_tabs is None:
        return None
    t = calibration.chat_tabs.region
    r = t.rect
    rect = Rect(r.x, min(0.95, r.y + r.h + CHANNEL_GAP), r.w, CHANNEL_HEIGHT)
    return TabBar(Region(rect, t.ref_aspect, "CZAT"), labels)


def toggle_fill(image: Image.Image, bar: TabBar) -> list[float]:
    """Share of each tab's inner area painted in the game's orange 'selected'
    colour. The Private/Group Chat switch is only on screen when one half is
    almost entirely orange and the other is not; inside an open conversation
    the same area holds messages (e.g. a green bubble), which must not be
    mistaken for a highlighted 'Group Chat'."""
    arr = np.asarray(bar.region.rect.crop(image).convert("RGB"))
    h, w = arr.shape[:2]
    n = len(bar.labels)
    if h < 4 or w < 4 * n:
        return [0.0] * n
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
    out = []
    seg_w = w / n
    for i in range(n):
        x0, x1 = int(i * seg_w + 0.15 * seg_w), int((i + 1) * seg_w - 0.15 * seg_w)
        seg = hsv[int(0.15 * h):max(int(0.15 * h) + 1, int(0.85 * h)), x0:max(x0 + 1, x1)]
        m = ((seg[..., 0] >= 10) & (seg[..., 0] <= 28) & (seg[..., 1] > 90) & (seg[..., 2] > 170))
        out.append(float(m.mean()))
    return out


TOGGLE_ON = 0.5    # selected half: at least this much orange
TOGGLE_OFF = 0.3   # the other half: at most this much


def detect_chat_location(image: Image.Image, calibration: "EyeCalibration") -> ChatLocation:
    tab = sub = None
    if calibration.chat_tabs is not None:
        ok, _ = calibration.chat_tabs.region.usable(image.size, "CZAT")
        if ok:
            tab = detect_active_tab(image, calibration.chat_tabs).label
    if tab in CHANNEL_SUBTABS:
        bar = channel_bar(calibration, tab)
        if bar is not None:
            sub = detect_active_tab(image, bar).label
        return ChatLocation(tab, sub)
    if tab == "Private Chat" and calibration.chat_subtabs is not None:
        ok, _ = calibration.chat_subtabs.region.usable(image.size, "CZAT")
        if ok:
            sub = detect_active_tab(image, calibration.chat_subtabs).label
            if sub is not None:
                fill = toggle_fill(image, calibration.chat_subtabs)
                i = calibration.chat_subtabs.labels.index(sub)
                if fill[i] < TOGGLE_ON or max(f for j, f in enumerate(fill) if j != i) > TOGGLE_OFF:
                    sub = None        # no switch on screen = an open conversation
    return ChatLocation(tab, sub)


@dataclass
class EyeCalibration:
    landmarks: dict[str, Landmark] = field(default_factory=dict)
    badge: Region | None = None
    chat_text: Region | None = None
    notice: str = ""                 # e.g. "old v1 calibration ignored"
    # Fixed screen: everything is calibrated at ONE window size. content_size
    # is the game image (client minus black bars), client_size the window
    # client area used to restore the size on request.
    content_size: tuple[int, int] | None = None
    client_size: tuple[int, int] | None = None
    chat_tabs: TabBar | None = None
    chat_subtabs: TabBar | None = None

    def set_tab_bar(self, kind: str, rect: Rect, image: Image.Image,
                    client_size: tuple[int, int] | None = None) -> TabResult:
        """Learn the tab row; prove a highlighted tab is detectable right now."""
        rect.validate(min_size=0.015)
        self.lock_size(image.size, client_size)
        labels = {"TABS": CHAT_TABS, "SUBTABS": CHAT_SUBTABS}.get(kind)
        if labels is None:
            raise ValueError("Nieznany pasek zakładek")
        w, h = image.size
        bar = TabBar(Region(rect, w / h, "CZAT"), labels)
        result = detect_active_tab(image, bar)
        if result.label is None:
            raise ValueError("Nie widzę wyróżnionej zakładki w zaznaczeniu "
                             f"({result.scores}). Zaznacz dokładnie cały pasek, od lewej do prawej krawędzi.")
        if kind == "TABS":
            self.chat_tabs = bar
        else:
            self.chat_subtabs = bar
        return result

    @property
    def ready(self) -> bool:
        return bool(self.landmarks)

    def size_matches(self, size: tuple[int, int]) -> tuple[bool, str]:
        """Fixed SHAPE, not fixed pixels: everything is analysed at a
        normalised 540 px height, so only the aspect ratio must stay the same.
        (Exact-pixel locking broke on 1-2 px border changes after restore.)"""
        w, h = size
        if h < MIN_CONTENT_HEIGHT:
            return False, f"okno za małe ({w}x{h}); minimum wysokości obrazu gry: {MIN_CONTENT_HEIGHT}"
        if self.content_size is None:
            return True, ""
        rw, rh = self.content_size
        ref, cur = rw / rh, w / h
        if abs(cur - ref) / ref <= ASPECT_TOLERANCE:
            return True, ""
        return False, (f"proporcje okna {w}x{h} ({cur:.3f}) inne niż przy kalibracji "
                       f"{rw}x{rh} ({ref:.3f})")

    def lock_size(self, content_size: tuple[int, int], client_size: tuple[int, int] | None) -> None:
        """First calibration fixes the screen size; later ones must match it."""
        ok, why = self.size_matches(content_size)
        if not ok:
            raise ValueError("Kalibracja jest zablokowana na innym rozmiarze okna (" + why +
                             "). Przywróć rozmiar okna albo wyczyść kalibrację.")
        if self.content_size is None:
            self.content_size = (int(content_size[0]), int(content_size[1]))
            if client_size is not None:
                self.client_size = (int(client_size[0]), int(client_size[1]))

    def compatible_with(self, content_size: tuple[int, int],
                        tolerance: float = 0.01) -> tuple[bool, str]:
        """Can these landmarks be trusted on a frame of this size?"""
        if not self.landmarks:
            return False, "brak wzorców"
        if self.content_size is not None:
            ok, why = self.size_matches(content_size)
            return ok, ("" if ok else why + " — przywróć kształt okna albo wyczyść kalibrację")
        w, h = content_size
        for lm in self.landmarks.values():
            ref = lm.ref_size[0] / lm.ref_size[1]
            if h <= 0 or abs(w / h - ref) / ref > tolerance:
                return False, ("kalibracja wykonana przy innych proporcjach okna — "
                               "wyczyść kalibrację i zaznacz wzorce ponownie")
        return True, ""

    def adopt_size_if_consistent(self, content_size: tuple[int, int],
                                 client_size: tuple[int, int] | None,
                                 tolerance: float = 0.01) -> bool:
        """Migration for v2 files saved before the fixed-size rule: lock the
        current size only if its aspect matches the size the landmarks were
        learned at (so we never lock an accidental, different window size)."""
        if self.content_size is not None or not self.landmarks:
            return False
        w, h = content_size
        if h <= 0:
            return False
        aspect = w / h
        for lm in self.landmarks.values():
            ref = lm.ref_size[0] / lm.ref_size[1]
            if abs(aspect - ref) / ref > tolerance:
                return False
        self.lock_size(content_size, client_size)
        return True

    def clear(self) -> None:
        self.landmarks.clear()
        self.badge = self.chat_text = None
        self.chat_tabs = self.chat_subtabs = None
        self.content_size = self.client_size = None
        self.notice = ""

    def set_landmark(self, label: str, rect: Rect, image: Image.Image,
                     client_size: tuple[int, int] | None = None) -> SceneResult:
        """Learn a landmark AND prove on this very frame that it is distinguishable."""
        if label not in LABELS:
            raise ValueError("Nieznany typ ekranu")
        ok, why = self.size_matches(image.size)
        if not ok:
            raise ValueError("Kalibracja jest zablokowana na innym rozmiarze okna (" + why + ").")
        rect.validate()
        if rect.w > MAX_LANDMARK_FRACTION or rect.h > MAX_LANDMARK_FRACTION:
            raise ValueError("Za duży obszar. Zaznacz małą, stałą ikonę, nie cały fragment ekranu.")
        gray = work_gray(image)
        h, w = gray.shape
        template = rect.crop(Image.fromarray(gray))
        template = np.asarray(template)
        if template.shape[0] < 8 or template.shape[1] < 8:
            raise ValueError("Za mały obszar wzorca")
        if template.shape[0] > MAX_TEMPLATE_SIDE or template.shape[1] > MAX_TEMPLATE_SIDE:
            raise ValueError("Za duży wzorzec")
        if float(np.std(template)) < 12.0:
            raise ValueError("Ten wzorzec jest zbyt jednolity. Wybierz charakterystyczną ikonę.")
        candidate = Landmark(rect, (w, h), template.copy())
        trial = EyeCalibration({**self.landmarks, label: candidate},
                               content_size=self.content_size)
        result = detect_scene(image, trial)
        if result.label != label:
            others = ", ".join(f"{k}={v:.2f}" for k, v in result.scores.items())
            raise ValueError("Wzorzec nie odróżnia tego ekranu od pozostałych "
                             f"({others}). Wybierz inną, bardziej charakterystyczną ikonę.")
        self.lock_size(image.size, client_size)
        self.landmarks[label] = candidate
        return result

    def set_region(self, label: str, rect: Rect, image_size: tuple[int, int],
                   scene: str | None, client_size: tuple[int, int] | None = None) -> None:
        rect.validate(min_size=0.015)
        if label not in ("BADGE", "TEXT"):
            raise ValueError("Nieznany region")
        self.lock_size(image_size, client_size)
        w, h = image_size
        region = Region(rect, w / h, scene if scene in LABELS else None)
        if label == "BADGE":
            self.badge = region
        elif label == "TEXT":
            self.chat_text = region
        else:
            raise ValueError("Nieznany region")

    def to_json(self) -> dict:
        return {
            "version": CALIBRATION_VERSION,
            "work_height": WORK_HEIGHT,
            "landmarks": {k: v.to_json() for k, v in self.landmarks.items()},
            "badge": self.badge.to_json() if self.badge else None,
            "chat_text": self.chat_text.to_json() if self.chat_text else None,
            "content_size": list(self.content_size) if self.content_size else None,
            "client_size": list(self.client_size) if self.client_size else None,
            "chat_tabs": self.chat_tabs.to_json() if self.chat_tabs else None,
            "chat_subtabs": self.chat_subtabs.to_json() if self.chat_subtabs else None,
        }

    @classmethod
    def from_json(cls, data: dict) -> "EyeCalibration":
        if not isinstance(data, dict):
            raise ValueError("Niepoprawny plik kalibracji")
        version = data.get("version")
        if version == 1:
            # v1 was measured on the WHOLE window (with title bar) using squashed
            # 48x48 fingerprints. Re-using it in content space would be silently
            # misaligned -> fail closed and ask for a quick re-calibration.
            return cls(notice="Stara kalibracja v1 (z paskiem tytułu) została pominięta — "
                              "zaznacz wzorce ponownie.")
        if version != CALIBRATION_VERSION:
            raise ValueError("Nieobsługiwana wersja kalibracji")
        if data.get("work_height") != WORK_HEIGHT:
            raise ValueError("Kalibracja z inną rozdzielczością analizy")
        input_landmarks = data.get("landmarks", {})
        if not isinstance(input_landmarks, dict) or len(input_landmarks) > len(LABELS):
            raise ValueError("Niepoprawna kalibracja wzorców")
        landmarks = {}
        for label, entry in input_landmarks.items():
            if label not in LABELS:
                raise ValueError("Nieznany wzorzec")
            landmarks[label] = Landmark.from_json(entry)
        badge = Region.from_json(data["badge"]) if data.get("badge") is not None else None
        text = Region.from_json(data["chat_text"]) if data.get("chat_text") is not None else None

        def size(key):
            v = data.get(key)
            if v is None:
                return None
            if not isinstance(v, list) or len(v) != 2 or not all(50 <= int(x) <= 10000 for x in v):
                raise ValueError("Niepoprawny rozmiar w kalibracji")
            return (int(v[0]), int(v[1]))
        tabs = TabBar.from_json(data["chat_tabs"], CHAT_TABS) if data.get("chat_tabs") else None
        subtabs = (TabBar.from_json(data["chat_subtabs"], CHAT_SUBTABS)
                   if data.get("chat_subtabs") else None)
        return cls(landmarks, badge, text, content_size=size("content_size"),
                   client_size=size("client_size"), chat_tabs=tabs, chat_subtabs=subtabs)


def load_calibration(path: Path) -> EyeCalibration:
    if not path.exists():
        return EyeCalibration()
    return EyeCalibration.from_json(json.loads(path.read_text(encoding="utf-8")))


def save_calibration(path: Path, calibration: EyeCalibration) -> None:
    # Only explicit operator-triggered calibration writes to disk. No chat logs.
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(old, dict) and old.get("version") == 1:
                backup = path.with_name(path.stem + ".v1.bak.json")
                if not backup.exists():
                    backup.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        except (OSError, ValueError):
            pass
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(calibration.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)     # atomic: never leave a half-written calibration


@dataclass(frozen=True)
class SceneResult:
    label: str
    score: float
    details: str
    scores: dict[str, float] = field(default_factory=dict)
    location: tuple[int, int] | None = None     # work-px top-left of best match


@dataclass(frozen=True)
class LandmarkMatch:
    score: float
    location: tuple[int, int] | None
    scale: float


SCALE_STEPS = (0.92, 1.0, 1.08)


def match_landmark(gray: np.ndarray, landmark: Landmark) -> LandmarkMatch:
    """Search the template near every plausible anchor (left/right/centre,
    top/bottom/centre) for a few scales. Handles resize, aspect change and
    Unity CanvasScaler matching either width or height."""
    H, Wc = gray.shape
    Wr, Hr = landmark.ref_size
    th0, tw0 = landmark.template.shape
    x0r, y0r = landmark.rect.x * Wr, landmark.rect.y * Hr
    base_scales = {1.0}
    if abs(Wc - Wr) > 2:
        base_scales.add(Wc / Wr)       # CanvasScaler 'match width'
    best = LandmarkMatch(0.0, None, 1.0)
    for base in sorted(base_scales):
        for step in SCALE_STEPS:
            s = base * step
            tw, th = max(6, round(tw0 * s)), max(6, round(th0 * s))
            if tw >= Wc or th >= H:
                continue
            xs = (x0r * Wc / Wr,                                        # proportional
                  x0r * s,                                              # left anchored
                  Wc - (Wr - x0r) * s,                                  # right anchored
                  Wc / 2 + (x0r - Wr / 2) * s)                          # centre anchored
            ys = (y0r * H / Hr, y0r * s, H - (Hr - y0r) * s, H / 2 + (y0r - Hr / 2) * s)
            margin = max(12, round(0.35 * max(tw, th)))
            left = int(max(0, min(xs) - margin))
            top = int(max(0, min(ys) - margin))
            right = int(min(Wc, max(xs) + tw + margin))
            bottom = int(min(H, max(ys) + th + margin))
            if right - left <= tw or bottom - top <= th:
                continue
            window = gray[top:bottom, left:right]
            tpl = landmark.template if (tw, th) == (tw0, th0) else cv2.resize(
                landmark.template, (tw, th), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
            res = cv2.matchTemplate(window, tpl, cv2.TM_CCOEFF_NORMED)
            _, score, _, loc = cv2.minMaxLoc(res)
            if not np.isfinite(score):
                continue
            px, py = left + loc[0], top + loc[1]
            patch = gray[py:py + th, px:px + tw]
            if patch.size == 0 or float(np.std(patch)) < 6.0:
                continue        # flat area can't confirm an icon
            if score > best.score:
                best = LandmarkMatch(float(score), (int(px), int(py)), float(s))
    return best


def detect_scene(image: Image.Image, calibration: EyeCalibration,
                 min_score: float = SCENE_MIN_SCORE,
                 min_margin: float = SCENE_MIN_MARGIN) -> SceneResult:
    if not calibration.landmarks:
        return SceneResult("NIESKALIBROWANY", 0.0, "Ustaw wzorce BAZA / MAPA / CZAT")
    gray = work_gray(image)
    matches = {label: match_landmark(gray, lm) for label, lm in calibration.landmarks.items()}
    scores = {k: round(v.score, 3) for k, v in matches.items()}
    ranked = sorted(matches.items(), key=lambda kv: kv[1].score, reverse=True)
    best_label, best = ranked[0]
    second = ranked[1][1].score if len(ranked) > 1 else 0.0
    if best.score < min_score:
        return SceneResult("NIEZNANY", best.score, "Żaden wzorzec nie pasuje pewnie", scores)
    if best.score - second < min_margin:
        return SceneResult("NIEZNANY", best.score,
                           f"Dwa wzorce zbyt podobne ({best.score:.2f} vs {second:.2f})", scores)
    return SceneResult(best_label, best.score, f"skala {best.scale:.2f}", scores, best.location)


class ChangeDetector:
    """Very small CPU-only frame difference, no OCR and no database."""
    def __init__(self):
        self.previous: np.ndarray | None = None

    def reset(self) -> None:
        self.previous = None

    def measure(self, image: Image.Image) -> float | None:
        gray = np.asarray(image.convert("L").resize((96, 54), Image.Resampling.BILINEAR), dtype=np.int16)
        if self.previous is None:
            self.previous = gray
            return None
        diff = float(np.mean(np.abs(gray - self.previous)))
        self.previous = gray
        return diff


def region_difference(first: Image.Image, second: Image.Image, rect: Rect) -> float:
    a = fingerprint(rect.crop(first)).astype(np.int16)
    b = fingerprint(rect.crop(second)).astype(np.int16)
    return float(np.abs(a - b).mean())


@dataclass(frozen=True)
class BadgeResult:
    potential_red_signal: bool
    red_fraction: float


def detect_red_badge(image: Image.Image, rect: Rect) -> BadgeResult:
    arr = np.asarray(rect.crop(image).convert("RGB"))
    if arr.shape[0] < 4 or arr.shape[1] < 4:
        return BadgeResult(False, 0.0)
    hsv = cv2.cvtColor(arr, cv2.COLOR_RGB2HSV)
    red = (((hsv[:, :, 0] < 11) | (hsv[:, :, 0] > 169)) &
           (hsv[:, :, 1] > 130) & (hsv[:, :, 2] > 100)).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(red, 8)
    area = int(max(stats[1:, cv2.CC_STAT_AREA])) if count > 1 else 0
    fraction = float(red.mean())
    return BadgeResult(area >= max(3, int(red.size * 0.007)) and fraction >= 0.012, fraction)
