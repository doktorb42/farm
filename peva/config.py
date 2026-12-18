"""Local, read-only settings. No credentials or game paths stored here."""
import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Config:
    sandbox_name: str = "PEva"
    sandboxie_dll_path: str = ""
    preview_width: int = 950
    preview_height: int = 570
    preview_interval_ms: int = 300
    minimum_capture_interval_ms: int = 250
    discovery_interval_ms: int = 800
    # Stage 2A
    stale_after_ms: int = 3000          # older frame => STALE, no analysis/OCR
    analysis_interval_ms: int = 600     # scene/ROI analysis cadence
    ocr_language: str = "en"            # Windows OCR language tag, e.g. "pl", "en-US"
    ocr_min_interval_ms: int = 1500     # minimum gap between AUTO OCR runs (OCR itself ~70 ms;
                                        # a longer gap skips screens while scrolling -> timeline gaps)
    # Extra OCR languages tried ONLY when the main-language read looks broken.
    # ["auto"] = every Windows OCR pack installed on this PC; [] = never.
    ocr_fallback_languages: tuple[str, ...] = ("auto",)
    # Main OCR language per chat channel (used only if that pack is installed).
    ocr_channel_languages: dict = field(default_factory=lambda: {"Polski Chat": "pl"})
    settle_after_change_ms: int = 1000  # wait after restore/resize before trusting frames
    # Size used by the "Zmniejsz okno PEvy" button (game area without title
    # bar). NOT enforced: the Eyes only require the same SHAPE (aspect) as at
    # calibration. If a calibration exists, its aspect is kept at this width.
    fixed_client_size: tuple[int, int] | None = (1280, 720)


def load_config(path: Path) -> Config:
    if not path.exists():
        raise FileNotFoundError(f"Brak pliku konfiguracji: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("config.json musi zawierać obiekt JSON")
    known = set(Config.__dataclass_fields__)
    extras = set(data) - known
    if extras:
        raise ValueError("Nieznane opcje: " + ", ".join(sorted(extras)))
    if "fixed_client_size" in data and data["fixed_client_size"] is not None:
        v = data["fixed_client_size"]
        if (not isinstance(v, list) or len(v) != 2 or not all(isinstance(x, int) for x in v)
                or not (640 <= v[0] <= 7680 and 360 <= v[1] <= 4320)):
            raise ValueError("fixed_client_size musi mieć postać [szerokość, wysokość], np. [1280, 720]")
        data = {**data, "fixed_client_size": (v[0], v[1])}
    if "ocr_fallback_languages" in data:
        v = data["ocr_fallback_languages"]
        if (not isinstance(v, list) or len(v) > 12 or
                not all(isinstance(x, str) and 0 < len(x) <= 20 and all(c.isalnum() or c == "-" for c in x)
                        for x in v)):
            raise ValueError("ocr_fallback_languages: lista tagów, np. [\"auto\"] albo [\"pl\", \"tr\"]")
        data = {**data, "ocr_fallback_languages": tuple(v)}
    if "ocr_channel_languages" in data:
        v = data["ocr_channel_languages"]
        if (not isinstance(v, dict) or len(v) > 12 or not all(
                isinstance(k, str) and isinstance(x, str) and 0 < len(k) <= 40 and 0 < len(x) <= 20
                and all(c.isalnum() or c == "-" for c in x) for k, x in v.items())):
            raise ValueError('ocr_channel_languages: np. {"Polski Chat": "pl"}')
    settings = Config(**data)
    if not settings.sandbox_name.strip():
        raise ValueError("sandbox_name nie może być puste")
    if not 100 <= settings.preview_width <= 3200 or not 100 <= settings.preview_height <= 3200:
        raise ValueError("Niepoprawny rozmiar podglądu")
    if settings.preview_interval_ms < 100 or settings.discovery_interval_ms < 200:
        raise ValueError("Za krótki odstęp odświeżania")
    if settings.minimum_capture_interval_ms < 100:
        raise ValueError("Zbyt szybkie przechwytywanie")
    if not 500 <= settings.stale_after_ms <= 30000:
        raise ValueError("stale_after_ms musi być w zakresie 500–30000")
    if settings.stale_after_ms <= settings.minimum_capture_interval_ms * 2:
        raise ValueError("stale_after_ms musi być co najmniej 2x większe niż odstęp przechwytywania")
    if not 200 <= settings.analysis_interval_ms <= 10000:
        raise ValueError("analysis_interval_ms musi być w zakresie 200–10000")
    if not 0 <= settings.settle_after_change_ms <= 10000:
        raise ValueError("settle_after_change_ms musi być w zakresie 0–10000")
    if settings.ocr_min_interval_ms < 1000:
        raise ValueError("ocr_min_interval_ms nie może być mniejsze niż 1000")
    lang = settings.ocr_language.strip()
    if not lang or len(lang) > 20 or not all(c.isalnum() or c == "-" for c in lang):
        raise ValueError("Niepoprawny ocr_language (np. 'pl' albo 'en-US')")
    return settings
