"""How far the chat list has been scrolled (observation only).

Between two analysed frames of the SAME chat view the list moves vertically;
phase correlation of the two (small, grey) crops gives that shift. Summed up
it is a scroll position: larger = further UP the history (older messages).
The timeline uses it only to put a block of messages that shares nothing
with what we know in the right ORDER (older above, newer below).

Nothing is stored except one tiny grey image of the previous frame.
"""
from __future__ import annotations

import cv2
import numpy as np
from PIL import Image

WORK_W = 200


class ScrollTracker:
    def __init__(self) -> None:
        self.key: str | None = None
        self.prev: np.ndarray | None = None
        self.scale = 1.0
        self.pos = 0.0               # in pixels of the analysed crop; + = scrolled up (older)
        self.jumps = 0               # moves too big to measure (pos is less exact after these)
        self.epoch = 0               # a new count starts each time the view changes
        self._window: np.ndarray | None = None

    def reset(self) -> None:
        self.key, self.prev, self.pos, self.jumps = None, None, 0.0, 0
        self.epoch += 1

    @property
    def stamp(self) -> tuple[int, float]:
        """(epoch, pos): positions are comparable only within one epoch."""
        return self.epoch, self.pos

    def update(self, crop: Image.Image, key: str) -> float:
        w, h = crop.size
        if w < 20 or h < 20:
            return self.pos
        self.scale = w / float(WORK_W)
        small = np.asarray(crop.convert("L").resize((WORK_W, max(8, round(h / self.scale))),
                                                    Image.BILINEAR), np.float32)
        if key != self.key or self.prev is None or self.prev.shape != small.shape:
            self.key, self.prev, self.pos, self.jumps = key, small, 0.0, 0
            self.epoch += 1
            self._window = cv2.createHanningWindow(small.shape[::-1], cv2.CV_32F)
            return self.pos
        (dx, dy), response = cv2.phaseCorrelate(self.prev, small, self._window)
        hh = small.shape[0]
        if float(np.abs(small - self.prev).mean()) < 0.5:
            pass                                         # nothing moved
        elif response >= 0.15 and abs(dx) <= 2.0 and abs(dy) < 0.45 * hh:
            self.pos += dy * self.scale
        else:
            self.jumps += 1
        self.prev = small
        return self.pos
