"""Eyes pipeline without any GUI or Windows calls (testable offline).

frame source (capture.py)  ->  freshness gate  ->  scene  ->  ROI change/badge
                                     |                         |
                                 EyeState  <-------------------+
The Tk panel only displays EyeSnapshot and runs the OCR worker thread when
the pipeline says so. Nothing here can send input to the game.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from PIL import Image

from peva.eyes.scroll import ScrollTracker
from peva.eyes.bubbles import ChatLayout, detect_bubbles
from peva.eyes.change import ChangePhase, ChangeReport, RegionChangeTracker
from peva.eyes.metrics import LatencyStats, RateMeter
from peva.eyes.processing import frame_is_usable
from peva.eyes.state import EyeInputs, EyeStatus, LinkStatus, evaluate_eye_state
from peva.eyes.vision import (BadgeResult, ChatLocation, EyeCalibration, Rect, SceneResult,
                              detect_active_tab, detect_chat_location, detect_red_badge, detect_scene)

#: chat views that consist of message bubbles (others: post feed, lists)
BUBBLE_VIEWS = {("World", None), ("World", "World"), ("World", "Polski Chat"),
                ("Alliance", None), ("Alliance", "Chat"), ("Alliance", "Notice"),
                ("Duel", None), ("Private Chat", None)}


@dataclass(frozen=True)
class FrameView:
    """What the pipeline needs from a captured frame (decoupled from WGC)."""
    image: Image.Image          # full-res content, RAM only
    sampled_at: float
    session: int
    crop_verified: bool         # client-area crop confirmed by window geometry
    client_size: tuple[int, int] | None = None


@dataclass(frozen=True)
class EyeSnapshot:
    status: EyeStatus
    scene: SceneResult | None
    badge: BadgeResult | None
    badge_note: str
    text_change: ChangeReport | None
    text_note: str
    frame_age: float | None
    analysed: bool                          # True if this tick ran analysis
    ocr_wanted: bool = False
    metrics: dict[str, str] = field(default_factory=dict)
    size_adopted: bool = False      # calibration size lock was just set -> GUI saves it
    chat_location: ChatLocation | None = None   # only on a recognised CZAT screen
    chat_layout: ChatLayout | None = None       # bubbles (pixel coords of layout_rect crop)
    layout_rect: Rect | None = None             # normalised area the layout was computed on
    scroll_pos: tuple[int, float] | None = None  # (epoch, scroll) of the chat list; + = further up


class EyePipeline:
    def __init__(self, calibration: EyeCalibration, *, stale_after: float = 3.0,
                 analysis_interval: float = 0.6) -> None:
        self.calibration = calibration
        self.calibration_ok, self.calibration_reason = False, ""
        self.stale_after = stale_after
        self.analysis_interval = analysis_interval
        self.text_tracker = RegionChangeTracker()
        self.scene: SceneResult | None = None
        self.badge: BadgeResult | None = None
        self.badge_note = ""
        self.text_change: ChangeReport | None = None
        self.text_note = ""
        self.last_frame_time: float | None = None
        self.last_analysis_at = -1e9
        self.analysis_rate = RateMeter()
        self.accepted_rate = RateMeter()
        self.scene_latency = LatencyStats()
        self.analysis_latency = LatencyStats()
        self.ocr_events = 0
        self.chat_location: ChatLocation | None = None
        self.chat_layout: ChatLayout | None = None
        self.layout_rect: Rect | None = None
        self.scroll = ScrollTracker()
        self.scroll_pos: tuple[int, float] | None = None
        self.generation = 0
        self.last_image: Image.Image | None = None
        self.last_image_time: float | None = None
        self.layout_image: Image.Image | None = None
        self.layout_time: float | None = None
        self.location_since: float = 0.0
        self.last_client_size: tuple[int, int] | None = None
        self.size_ok, self.size_reason = True, ""

    # -- lifecycle -------------------------------------------------------
    def reset(self, generation: int) -> None:
        """New binding / reconnect / pause: forget everything visual."""
        self.generation = generation
        self.text_tracker.reset()
        self.scene = None
        self.badge = None
        self.text_change = None
        self.chat_location = None
        self.chat_layout = None
        self.scroll.reset()
        self.scroll_pos = None
        self.badge_note = self.text_note = ""
        self.last_frame_time = None
        self.last_analysis_at = -1e9
        self.last_image = None
        self.last_image_time = None

    def calibration_changed(self) -> None:
        self.text_tracker.reset()
        self.scene = None
        self.last_analysis_at = -1e9

    # -- main tick -------------------------------------------------------
    def tick(self, *, now: float, link: LinkStatus, binding_verified: bool,
             capture_running: bool, capture_error: str, minimized: bool,
             frame: FrameView | None) -> EyeSnapshot:
        usable = bool(frame and frame_is_usable(
            preview_session=frame.session, generation=self.generation,
            preview_time=frame.sampled_at, now=now, window_minimized=minimized,
            binding_verified=binding_verified, max_age_seconds=self.stale_after))
        frame_age = (now - frame.sampled_at) if (frame and frame.session == self.generation) else None
        # Fixed screen rule: a frame of a different size than the calibration
        # is never analysed (coordinates/templates would not be trustworthy).
        self.size_ok, self.size_reason = self._check_size(frame)
        self.calibration_ok, self.calibration_reason = (
            self.calibration.compatible_with(frame.image.size) if frame is not None
            else (self.calibration.ready, ""))
        if not usable:
            # Forget pixels the moment they stop being trustworthy.
            self.last_image = None
            self.last_image_time = None
            self.scene = None
            self.badge = None
            self.text_change = None
            self.chat_location = None
            self.chat_layout = None
        analysed = False
        ocr_wanted = False
        pre = self._status(link, binding_verified, capture_running, capture_error,
                           minimized, frame_age)
        if usable and not pre.analysis_allowed:
            self.last_image = None
            self.last_image_time = None
            self.scene = self.badge = self.text_change = None
            self.chat_location = None
            self.chat_layout = None
        if usable and pre.analysis_allowed:
            self.last_image = frame.image
            self.last_image_time = frame.sampled_at
            self.last_client_size = frame.client_size
            new_frame = frame.sampled_at != self.last_frame_time
            if new_frame:
                self.accepted_rate.tick(now)
                self.last_frame_time = frame.sampled_at
            if new_frame and now - self.last_analysis_at >= self.analysis_interval:
                self.last_analysis_at = now
                ocr_wanted = self._analyse(frame, now)
                analysed = True
        size_adopted = False
        if (analysed and self.calibration.content_size is None and self.scene is not None
                and self.scene.label in ("BAZA", "MAPA", "CZAT") and frame.crop_verified):
            size_adopted = self.calibration.adopt_size_if_consistent(frame.image.size, frame.client_size)
        status = self._status(link, binding_verified, capture_running, capture_error,
                              minimized, frame_age)
        if not status.ready:
            ocr_wanted = False
        return EyeSnapshot(status, self.scene, self.badge, self.badge_note, self.text_change,
                           self.text_note, frame_age, analysed, ocr_wanted, self.metrics(now),
                           size_adopted,
                           self.chat_location if status.ready else None,
                           self.chat_layout if status.ready else None,
                           self.layout_rect if (status.ready and self.chat_layout) else None,
                           self.scroll_pos if (status.ready and self.chat_layout) else None)

    def _check_size(self, frame: FrameView | None) -> tuple[bool, str]:
        if frame is None:
            return True, ""
        return self.calibration.size_matches(frame.image.size)

    def _status(self, link, binding_verified, capture_running, capture_error, minimized,
                frame_age) -> EyeStatus:
        # frame_is_usable() and evaluate_eye_state() apply the same rules
        # (verified binding, not minimised, matching session, 0<=age<=limit).
        return evaluate_eye_state(EyeInputs(
            link=link, binding_verified=binding_verified, capture_running=capture_running,
            capture_error=capture_error, window_minimized=minimized,
            frame_age=frame_age,
            stale_after=self.stale_after,
            calibration_ready=self.calibration.ready and self.calibration_ok,
            calibration_reason=self.calibration_reason,
            scene_label=self.scene.label if self.scene else None,
            size_ok=self.size_ok, size_reason=self.size_reason))

    def _analyse(self, frame: FrameView, now: float) -> bool:
        t0 = time.perf_counter()
        img = frame.image
        if self.calibration.ready and self.calibration_ok:
            t1 = time.perf_counter()
            self.scene = detect_scene(img, self.calibration)
            self.scene_latency.add((time.perf_counter() - t1) * 1000)
            # A back-arrow style CZAT landmark also exists on other menus
            # (found in the user's 46 frames). If the chat tab row is
            # calibrated, CZAT additionally requires a highlighted tab.
            if self.scene.label == "CZAT" and self.calibration.chat_tabs is not None:
                ok, _ = self.calibration.chat_tabs.region.usable(img.size, "CZAT")
                if not ok or detect_active_tab(img, self.calibration.chat_tabs).label is None:
                    self.scene = SceneResult("NIEZNANY", self.scene.score,
                                             "wzorzec CZAT pasuje, ale brak paska zakładek czatu",
                                             self.scene.scores)
        else:
            self.scene = None
        scene_label = self.scene.label if self.scene and self.scene.label in ("BAZA", "MAPA", "CZAT") else None
        ocr_wanted = False
        # Where in the chat is PEva? Only on a confidently recognised chat
        # screen with a verified crop; otherwise unknown (None).
        new_location = (detect_chat_location(img, self.calibration)
                        if scene_label == "CZAT" and frame.crop_verified else None)
        new_key = new_location.text() if new_location else None
        if new_key != (self.chat_location.text() if self.chat_location else None):
            self.location_since = frame.sampled_at      # tab/conversation just changed
        self.chat_location = new_location
        # ROIs are evaluated only on a confidently recognised scene and only
        # when the client crop is verified (otherwise coordinates may be off).
        if self.calibration.badge:
            ok, why = self.calibration.badge.usable(img.size, scene_label)
            if scene_label is None:
                ok, why = False, "ekran nierozpoznany"
            if not frame.crop_verified:
                ok, why = False, "kadr okna niezweryfikowany"
            self.badge = detect_red_badge(img, self.calibration.badge.rect) if ok else None
            self.badge_note = "" if ok else why
        else:
            self.badge, self.badge_note = None, "brak kalibracji kropki"
        if self.calibration.chat_text:
            ok, why = self.calibration.chat_text.usable(img.size, scene_label)
            if scene_label is None:
                ok, why = False, "ekran nierozpoznany"
            if not frame.crop_verified:
                ok, why = False, "kadr okna niezweryfikowany"
            if ok:
                loc = self.chat_location
                view_ok = (self.calibration.chat_tabs is None or
                           (loc is not None and (loc.tab, loc.subtab) in BUBBLE_VIEWS))
                if scene_label == "CZAT" and view_ok:
                    self.layout_rect = self.layout_area()
                    crop = self.layout_rect.crop(img)
                    self.chat_layout = detect_bubbles(crop)
                    # the layout, the location and the picture they were read
                    # from must stay together: OCR crops come from THIS image
                    self.layout_image, self.layout_time = img, frame.sampled_at
                    self.scroll.update(crop, loc.text() if loc else "?")
                    self.scroll_pos = self.scroll.stamp
                else:
                    self.chat_layout = None
                    self.scroll_pos = None
                self.text_change = self.text_tracker.update(img, self.calibration.chat_text.rect)
                self.text_note = ""
                if self.text_change.phase is ChangePhase.SETTLED:
                    self.ocr_events += 1
                    ocr_wanted = True
            else:
                self.text_change = None
                self.chat_layout = None
                self.text_note = why
                self.text_tracker.reset()
        else:
            self.text_change, self.text_note = None, "brak obszaru TEKSTU"
        self.analysis_rate.tick(now)
        self.analysis_latency.add((time.perf_counter() - t0) * 1000)
        return ocr_wanted

    # -- helpers for the GUI ----------------------------------------------
    def text_crop_for_ocr(self, now: float) -> tuple[Image.Image | None, str]:
        """Crop for manual/auto OCR, only from a fresh verified image."""
        if self.last_image is None or self.last_image_time is None:
            return None, "brak świeżej, zweryfikowanej klatki PEvy"
        if not 0 <= now - self.last_image_time <= self.stale_after:
            return None, "klatka nieaktualna"
        region = self.calibration.chat_text
        if region is None:
            return None, "najpierw zaznacz obszar TEKSTU czatu"
        scene_label = self.scene.label if self.scene else None
        ok, why = region.usable(self.last_image.size,
                                scene_label if scene_label in ("BAZA", "MAPA", "CZAT") else None)
        if not ok:
            return None, why
        crop = region.rect.crop(self.last_image)
        if crop.width < 24 or crop.height < 14:
            return None, "zbyt mały obszar OCR"
        return crop, ""

    def layout_area(self) -> Rect:
        """Bubble search area: rows of the TEXT region, but the full chat
        panel width taken from the tab row (avatars sit outside a narrow
        TEXT region, and they tell who wrote a message)."""
        r = self.calibration.chat_text.rect
        t = self.calibration.chat_tabs.region.rect if self.calibration.chat_tabs else None
        if t is None or t.w <= r.w:
            return r
        return Rect(t.x, r.y, t.w, r.h)

    def bubble_crops(self, now: float) -> list[tuple[str, Image.Image | None, Image.Image]]:
        """(side, name_crop, bubble_crop) top->bottom from the CURRENT fresh
        frame, for structured OCR. Empty if anything is not trustworthy."""
        text_crop, _ = self.text_crop_for_ocr(now)
        lay = self.chat_layout
        if text_crop is None or lay is None or self.layout_image is None or self.layout_time is None:
            return []
        if not 0 <= now - self.layout_time <= self.stale_after:
            return []
        crop = self.layout_rect.crop(self.layout_image)
        if lay.size != crop.size:
            return []
        out = []
        for b in lay.bubbles:
            bb = b.box
            bubble = crop.crop((bb.x, bb.y, bb.x + bb.w, bb.bottom))
            name = None
            if b.name_box is not None:
                n = b.name_box
                # whole nick row: icons split it, and the "L" of "LV" sits right
                # next to the coloured VIP badge -> widen to the bubble span
                pad = max(4, n.h // 2)
                x0 = max(0, min(n.x, bb.x) - pad)
                x1 = min(crop.width, max(n.x + n.w, bb.x + bb.w) + pad)
                name = crop.crop((x0, max(0, n.y - 2), x1, min(crop.height, n.bottom + 2)))
            token = ("system" if b.kind == "system"
                     else f"{b.side}#image" if b.kind == "image" else b.side)
            out.append((token + (f"~{b.cut}" if b.cut else ""), name, bubble))
        return out

    def location_stable(self, now: float, seconds: float = 1.0) -> bool:
        """The chat tab / conversation has not changed for `seconds`."""
        return self.chat_location is not None and now - self.location_since >= seconds

    def metrics(self, now: float) -> dict[str, str]:
        return {
            "analysis_fps": f"{self.analysis_rate.rate(now):.1f}",
            "accepted_fps": f"{self.accepted_rate.rate(now):.1f}",
            "scene_ms": self.scene_latency.text(),
            "analysis_ms": self.analysis_latency.text(),
            "ocr_events": str(self.ocr_events),
        }
