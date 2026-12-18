"""Pure safety rules for using ONLY fresh, verified PEva frames."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class OcrJob:
    generation: int
    hwnd: int
    requested_at: float
    kind: str
    job_id: int = 0


def frame_is_usable(*, preview_session: int, generation: int, preview_time: float,
                    now: float, window_minimized: bool, binding_verified: bool,
                    max_age_seconds: float = 3.0) -> bool:
    return (binding_verified and not window_minimized and preview_session == generation and
            0 <= now - preview_time <= max_age_seconds)


def accept_ocr_result(job: OcrJob, *, generation: int, hwnd: int, active: bool,
                      binding_verified: bool, now: float, max_age: float = 15.0) -> bool:
    return (active and binding_verified and job.generation == generation and
            job.hwnd == hwnd and 0 <= now - job.requested_at <= max_age)


class OcrScheduler:
    """Owns the 'one OCR at a time' rule.

    Fixes a Stage 2 bug: a REJECTED result (stale/minimised/changed window)
    used to leave the in-flight flag set forever, silently disabling auto OCR
    until reconnect. Now every finished job releases the slot, accepted or not.
    """
    def __init__(self, min_interval: float = 8.0, timeout: float = 30.0) -> None:
        self.min_interval = min_interval
        self.timeout = timeout
        self.inflight: OcrJob | None = None
        self.last_started = -1e9
        self.next_id = 1
        self.runs = 0
        self.rejected = 0
        self.auto_disabled_reason = ""

    def can_start(self, now: float, kind: str) -> tuple[bool, str]:
        if self.inflight is not None:
            if now - self.inflight.requested_at > self.timeout:
                self.inflight = None          # worker hung: release, count as rejected
                self.rejected += 1
            else:
                return False, "OCR już pracuje"
        if kind == "auto":
            if self.auto_disabled_reason:
                return False, self.auto_disabled_reason
            if now - self.last_started < self.min_interval:
                return False, "limit częstotliwości OCR"
        return True, ""

    def start(self, generation: int, hwnd: int, now: float, kind: str) -> OcrJob:
        job = OcrJob(generation, hwnd, now, kind, self.next_id)
        self.next_id += 1
        self.inflight = job
        self.last_started = now
        self.runs += 1
        return job

    def finish(self, job: OcrJob, accepted: bool) -> None:
        if self.inflight is not None and self.inflight.job_id == job.job_id:
            self.inflight = None
        if not accepted:
            self.rejected += 1

    def reset(self) -> None:
        self.inflight = None
        self.last_started = -1e9
        self.auto_disabled_reason = ""
