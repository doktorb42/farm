"""Single source of truth for 'can the Eyes be trusted right now?'.

Pure logic, no Windows calls. Every state except READY means:
no scene claims, no badge claims, no OCR, and (later) no Hands.
Order of checks is deliberate: the most fundamental failure wins.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class EyeState(str, Enum):
    SANDBOX_ERROR = "SANDBOX_ERROR"          # SbieDll unavailable / API error
    NO_WINDOW = "NO_WINDOW"                  # no Survival.exe window in the PEva box
    AMBIGUOUS = "AMBIGUOUS"                  # >1 candidate window in the PEva box
    CAPTURE_FAILED = "CAPTURE_FAILED"        # WGC failed to start / stopped / errored
    MINIMIZED = "MINIMIZED"                  # WGC delivers no new frames when minimized
    STALE = "STALE"                          # no fresh frame within the time limit
    WRONG_SIZE = "WRONG_SIZE"                # window size differs from the locked calibration size
    CALIBRATION_REQUIRED = "CALIBRATION_REQUIRED"
    UNRECOGNIZED = "UNRECOGNIZED"            # fresh frame, but scene not confidently known
    READY = "READY"                          # fresh, verified frame + confident scene
    PAUSED = "PAUSED"                        # operator stopped observation


#: Polish short descriptions for the UI.
STATE_TEXT = {
    EyeState.SANDBOX_ERROR: "Błąd Sandboxie — brak weryfikacji konta",
    EyeState.NO_WINDOW: "Brak okna gry w piaskownicy PEvy",
    EyeState.AMBIGUOUS: "Kilka okien w piaskownicy PEvy — odmowa wyboru",
    EyeState.CAPTURE_FAILED: "Przechwytywanie WGC nie działa",
    EyeState.MINIMIZED: "Okno PEvy zminimalizowane — brak nowych klatek",
    EyeState.STALE: "Obraz nieaktualny — analiza zatrzymana",
    EyeState.WRONG_SIZE: "Rozmiar okna PEvy inny niż przy kalibracji — analiza zatrzymana",
    EyeState.CALIBRATION_REQUIRED: "Wymagana kalibracja ekranów",
    EyeState.UNRECOGNIZED: "Ekran nierozpoznany",
    EyeState.READY: "Gotowe — świeży, zweryfikowany obraz",
    EyeState.PAUSED: "Obserwacja zatrzymana (SAFE)",
}


class LinkStatus(str, Enum):
    """Result of the last discovery/verification attempt."""
    OK = "OK"
    SANDBOX_ERROR = "SANDBOX_ERROR"
    NO_WINDOW = "NO_WINDOW"
    AMBIGUOUS = "AMBIGUOUS"
    LOST = "LOST"            # binding existed but failed live re-verification
    PAUSED = "PAUSED"


@dataclass(frozen=True)
class EyeInputs:
    link: LinkStatus
    binding_verified: bool
    capture_running: bool
    capture_error: str
    window_minimized: bool
    frame_age: float | None          # seconds since last accepted frame; None = never
    stale_after: float
    calibration_ready: bool
    scene_label: str | None          # None when no analysis yet
    size_ok: bool = True             # window/content size == required size
    size_reason: str = ""
    calibration_reason: str = ""


@dataclass(frozen=True)
class EyeStatus:
    state: EyeState
    reason: str

    @property
    def analysis_allowed(self) -> bool:
        """May we analyse pixels at all (scene detection, calibration)?"""
        return self.state in (EyeState.READY, EyeState.UNRECOGNIZED,
                              EyeState.CALIBRATION_REQUIRED)

    @property
    def ready(self) -> bool:
        return self.state is EyeState.READY


def evaluate_eye_state(i: EyeInputs) -> EyeStatus:
    if i.link is LinkStatus.PAUSED:
        return EyeStatus(EyeState.PAUSED, "Zatrzymane przez operatora")
    if i.link is LinkStatus.SANDBOX_ERROR:
        return EyeStatus(EyeState.SANDBOX_ERROR, "Nie można potwierdzić piaskownicy procesu")
    if i.link is LinkStatus.AMBIGUOUS:
        return EyeStatus(EyeState.AMBIGUOUS, "Więcej niż jedno pasujące okno")
    if i.link in (LinkStatus.NO_WINDOW, LinkStatus.LOST) or not i.binding_verified:
        return EyeStatus(EyeState.NO_WINDOW, "Brak zweryfikowanego okna PEvy")
    if i.capture_error or not i.capture_running:
        return EyeStatus(EyeState.CAPTURE_FAILED, i.capture_error or "WGC nie działa")
    if i.window_minimized:
        return EyeStatus(EyeState.MINIMIZED, "Przywróć okno PEvy (może być zasłonięte)")
    if i.frame_age is None or i.frame_age < 0 or i.frame_age > i.stale_after:
        age = "brak klatki" if i.frame_age is None else f"wiek klatki {i.frame_age:.1f}s"
        return EyeStatus(EyeState.STALE, age)
    if not i.size_ok:
        return EyeStatus(EyeState.WRONG_SIZE, i.size_reason or "zmieniony rozmiar okna")
    if not i.calibration_ready:
        return EyeStatus(EyeState.CALIBRATION_REQUIRED, i.calibration_reason or "Brak ważnych wzorców ekranów")
    if i.scene_label in (None, "NIEZNANY"):
        return EyeStatus(EyeState.UNRECOGNIZED, "Żaden wzorzec nie pasuje pewnie")
    return EyeStatus(EyeState.READY, f"Ekran: {i.scene_label}")
