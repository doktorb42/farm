"""Cheap ROI change tracking that ignores timers/animations.

Idea: split the ROI into a grid of cells. Cells that change on most frames
(clock, counters, animated sprites) are learned as DYNAMIC and excluded.
A change event is only emitted when *static* cells differ from the last
settled reference AND the ROI has then stopped moving for a few frames
(text finished appearing / scrolling). That is the moment to OCR once.

No OCR, no disk, no network. ~10k pixels per call.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import cv2
import numpy as np
from PIL import Image

from peva.eyes.vision import Rect


class ChangePhase(str, Enum):
    WARMUP = "WARMUP"          # learning dynamic cells, no events
    STABLE = "STABLE"          # nothing new
    CHANGING = "CHANGING"      # static cells differ, still moving
    SETTLED = "SETTLED"        # one-shot: changed and now still -> OCR now
    UNSTABLE = "UNSTABLE"      # too much of ROI is dynamic (scroll/animation)


@dataclass(frozen=True)
class ChangeReport:
    phase: ChangePhase
    changed_fraction: float     # of static cells vs settled reference
    motion_fraction: float      # of static cells vs previous frame
    dynamic_fraction: float     # of all cells learned as dynamic

    @property
    def event(self) -> bool:
        return self.phase is ChangePhase.SETTLED


class RegionChangeTracker:
    def __init__(self, cols: int = 16, rows: int = 8, cell_px: int = 8,
                 pixel_threshold: float = 10.0, alpha: float = 0.15,
                 dynamic_level: float = 0.45, changed_min_fraction: float = 0.03,
                 settle_frames: int = 2, warmup_frames: int = 6,
                 unstable_fraction: float = 0.6) -> None:
        self.cols, self.rows, self.cell_px = cols, rows, cell_px
        self.pixel_threshold = pixel_threshold
        self.alpha = alpha
        self.dynamic_level = dynamic_level
        self.changed_min_fraction = changed_min_fraction
        self.settle_frames = settle_frames
        self.warmup_frames = warmup_frames
        self.unstable_fraction = unstable_fraction
        self.reset()

    def reset(self) -> None:
        self.previous: np.ndarray | None = None
        self.reference: np.ndarray | None = None
        self.activity = np.zeros((self.rows, self.cols), np.float32)
        self.frames = 0
        self.quiet = 0
        self.pending = False

    def _cells(self, image: Image.Image, rect: Rect | None) -> np.ndarray:
        crop = rect.crop(image) if rect is not None else image
        gray = np.asarray(crop.convert("L"))
        size = (self.cols * self.cell_px, self.rows * self.cell_px)
        small = cv2.resize(gray, size, interpolation=cv2.INTER_AREA).astype(np.float32)
        return small

    def _cell_diff(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        d = np.abs(a - b).reshape(self.rows, self.cell_px, self.cols, self.cell_px)
        return d.mean(axis=(1, 3))

    def update(self, image: Image.Image, rect: Rect | None = None) -> ChangeReport:
        cur = self._cells(image, rect)
        self.frames += 1
        if self.previous is None:
            self.previous = cur
            self.reference = cur
            return ChangeReport(ChangePhase.WARMUP, 0.0, 0.0, 0.0)
        moving = self._cell_diff(cur, self.previous) > self.pixel_threshold
        self.activity = (1 - self.alpha) * self.activity + self.alpha * moving.astype(np.float32)
        self.previous = cur
        dynamic = self.activity >= self.dynamic_level
        static = ~dynamic
        n_static = int(static.sum())
        dyn_frac = float(dynamic.mean())
        if self.frames <= self.warmup_frames:
            self.reference = cur
            return ChangeReport(ChangePhase.WARMUP, 0.0, float(moving.mean()), dyn_frac)
        if n_static == 0 or dyn_frac >= self.unstable_fraction:
            self.pending = False
            self.quiet = 0
            return ChangeReport(ChangePhase.UNSTABLE, 0.0, float(moving.mean()), dyn_frac)
        changed = (self._cell_diff(cur, self.reference) > self.pixel_threshold) & static
        changed_frac = float(changed.sum()) / n_static
        motion_frac = float((moving & static).sum()) / n_static
        if changed_frac >= self.changed_min_fraction:
            self.pending = True
        if self.pending:
            if motion_frac == 0.0:
                self.quiet += 1
            else:
                self.quiet = 0
            if self.quiet >= self.settle_frames:
                self.pending = False
                self.quiet = 0
                self.reference = cur
                return ChangeReport(ChangePhase.SETTLED, changed_frac, motion_frac, dyn_frac)
            return ChangeReport(ChangePhase.CHANGING, changed_frac, motion_frac, dyn_frac)
        # Slowly absorb sub-threshold drift (lighting/day-night) into reference.
        self.reference = self.reference * 0.9 + cur * 0.1
        return ChangeReport(ChangePhase.STABLE, changed_frac, motion_frac, dyn_frac)
