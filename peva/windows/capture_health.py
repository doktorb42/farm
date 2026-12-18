"""Pure display-only diagnostics. No access to game input or screen capture."""
from __future__ import annotations

from dataclasses import dataclass

from peva.windows.capture import CaptureStatistics
from peva.windows.discovery import WindowActivity


@dataclass(frozen=True)
class CaptureHealth:
    state: str
    details: str
    has_recent_preview: bool
    frame_age: float | None = None
    callback_age: float | None = None
    unchanged_for: float | None = None


def describe_capture(stats: CaptureStatistics, window: WindowActivity, now: float,
                     stale_after_seconds: float = 3.0,
                     frozen_warn_seconds: float = 60.0) -> CaptureHealth:
    focus = "na pierwszym planie" if window.foreground else "w tle"
    if window.minimized:
        focus = "zminimalizowane"
    elif not window.visible:
        focus = "niewidoczne"

    since_start = max(0.0, now - stats.started_at)
    callback_age = (now - stats.last_callback_at) if stats.last_callback_at is not None else None
    preview_age = (now - stats.last_preview_at) if stats.last_preview_at is not None else None
    unchanged = ((now - stats.last_content_change_at)
                 if stats.last_content_change_at is not None else None)
    bits = [f"Okno: {focus}",
            f"WGC: {stats.callbacks} zdarzeń / {stats.preview_frames} obrazów",
            f"kadr: {stats.crop_mode}",
            {True: "kursor: ukryty", False: "kursor: WIDOCZNY (system nie pozwala ukryć)",
             None: "kursor: —"}[stats.cursor_hidden]]
    if callback_age is not None:
        bits.append(f"ostatnie zdarzenie {max(0.0, callback_age):.1f}s temu")
    if stats.convert_ms is not None:
        bits.append(f"konwersja {stats.convert_ms:.0f} ms")
    if stats.last_brightness is not None:
        bits.append(f"jasność ~{stats.last_brightness:.0f}/255")

    if stats.settling:
        state = "STABILIZACJA OBRAZU"
        bits.append("czekam ~1 s po przywróceniu/zmianie okna (Unity dorysowuje ekran)")
    elif stats.preview_frames == 0:
        state = "NIE MA KLATKI"
        bits.append(f"od uruchomienia {since_start:.1f}s")
    elif preview_age is None or preview_age < 0 or preview_age > stale_after_seconds:
        state = "BRAK NOWYCH KLATEK"
        bits.append(f"ostatni obraz {preview_age:.1f}s temu (statyczny, NIE bieżący)")
    elif stats.last_brightness is not None and stats.last_brightness < 5:
        state = "OBRAZ PRAWIE CZARNY"
    else:
        state = "OBRAZ ODEBRANY"
        if unchanged is not None and unchanged > frozen_warn_seconds:
            # Frames keep arriving but pixels are identical: could be a legit
            # static screen (chat) or a hung game. Informational only.
            state = "OBRAZ BEZ ZMIAN"
            bits.append(f"identyczny od {unchanged:.0f}s — sprawdź, czy gra nie zawiesiła się")
    if stats.settle_events:
        bits.append(f"stabilizacji: {stats.settle_events}")
    recent = (not stats.settling) and preview_age is not None and 0 <= preview_age <= stale_after_seconds
    return CaptureHealth(state, " | ".join(bits), recent, preview_age, callback_age, unchanged)
