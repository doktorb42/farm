"""Optional local Windows OCR on explicit chat ROI, never on full desktop.

No network, file writes, screenshots, or identity attribution. Raw OCR is untrusted.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from PIL import Image

#: Windows OCR is noticeably worse on small glyphs; upscale so a typical
#: chat line is >= ~2x larger, but cap the work to keep CPU low.
MIN_OCR_HEIGHT = 120
MAX_OCR_PIXELS = 2_000_000


@dataclass(frozen=True)
class OcrOutput:
    text: str
    error: str = ""
    lines: tuple[str, ...] = field(default_factory=tuple)
    duration_ms: float = 0.0
    language: str = ""
    messages: tuple = ()          # BubbleRead per bubble (structured), if read per bubble


def prepare_for_ocr(image: Image.Image) -> Image.Image:
    img = image.convert("RGB")
    scale = 1.0
    if img.height < MIN_OCR_HEIGHT:
        scale = min(4.0, MIN_OCR_HEIGHT / max(1, img.height))
    scale = max(scale, 2.0) if img.height < 400 else scale
    if img.width * img.height * scale * scale > MAX_OCR_PIXELS:
        scale = max(1.0, (MAX_OCR_PIXELS / (img.width * img.height)) ** 0.5)
    if scale > 1.01:
        img = img.resize((round(img.width * scale), round(img.height * scale)),
                         Image.Resampling.LANCZOS)
    return img


def ocr_region(image: Image.Image, language: str = "en") -> OcrOutput:
    t0 = time.perf_counter()
    try:
        import winocr
    except (ImportError, OSError):
        return OcrOutput("", "Brak lokalnego OCR. Zainstaluj: python -m pip install winocr",
                         language=language)
    try:
        # winocr 0.0.15 exposes recognize_pil_sync for unpackaged Win10 Python.
        result = winocr.recognize_pil_sync(prepare_for_ocr(image), language)
        lines: list[str] = []
        if isinstance(result, dict):
            text = result.get("text", "")
            for line in result.get("lines", []) or []:
                if isinstance(line, dict) and line.get("text"):
                    lines.append(str(line["text"])[:500])
        else:
            text = getattr(result, "text", "")
        return OcrOutput(str(text).strip()[:3000], "", tuple(lines[:60]),
                         (time.perf_counter() - t0) * 1000.0, language)
    except AssertionError:
        # winocr asserts when the Windows OCR language pack is missing.
        return OcrOutput("", f"Brak pakietu OCR Windows dla języka '{language}'. "
                             "Ustawienia > Czas i język > Język > dodaj język z funkcją OCR, "
                             "albo zmień ocr_language w config.json.",
                         duration_ms=(time.perf_counter() - t0) * 1000.0, language=language)
    except Exception as exc:  # noqa: BLE001 - surface, never crash the panel
        return OcrOutput("", f"OCR niedostępny: {type(exc).__name__}: {str(exc)[:160]}",
                         duration_ms=(time.perf_counter() - t0) * 1000.0, language=language)


def ocr_words(image: Image.Image, language: str = "en") -> list:
    """Words with their boxes in `image` pixels (for aiming clicks at buttons
    the eyes can read). Empty list when OCR is unavailable."""
    from peva.hands.verify import Word
    try:
        import winocr
        prepared = prepare_for_ocr(image)
        result = winocr.recognize_pil_sync(prepared, language)
    except Exception:  # noqa: BLE001 - no OCR = nothing to aim at
        return []
    sx = image.width / max(1, prepared.width)
    sy = image.height / max(1, prepared.height)
    out = []
    for line in (result.get("lines", []) if isinstance(result, dict) else []) or []:
        for w in (line.get("words", []) if isinstance(line, dict) else []) or []:
            r = w.get("bounding_rect") or {}
            try:
                out.append(Word(str(w.get("text", "")), float(r["x"]) * sx, float(r["y"]) * sy,
                                float(r["width"]) * sx, float(r["height"]) * sy))
            except (KeyError, TypeError, ValueError):
                continue
    return out


#: where the rest of a cut bubble is: which way the list must scroll to see it
CUT_TEXT = {"top": " (ucięty u góry — reszta wyżej)",
            "bottom": " (ucięty u dołu — reszta niżej)",
            "both": " (ucięty z obu stron)"}
SIDE_TEXT = {"self": "PEva", "other": "rozmówca", "center": "?", "system": "ogłoszenie"}

# Letters that only some Latin-script languages use. If the main pack (often
# "en") returns them, the text is probably another language -> try its pack,
# and prefer a pack whose own special letters appear in its result.
LANG_LETTERS = {
    "tr": "ıİşŞğĞçÇöÖüÜ", "pl": "ąĄęĘłŁńŃśŚźŹżŻćĆóÓ", "de": "äÄöÖüÜß",
    "es": "ñÑáéíóúÁÉÍÓÚ¿¡", "pt": "ãÃõÕçÇâêôáéíóú", "fr": "çÇéèêëàâîïôûù",
    "cs": "ěĚščřžýáíéůú", "ro": "ăâîșțşţ", "hu": "őűáéíóöüú", "vi": "ăâđêôơư",
}
_FOREIGN = set("".join(LANG_LETTERS.values()))


def _lang_key(tag: str) -> str:
    return tag.split("-")[0].lower()


def has_foreign_letters(text: str, language: str) -> bool:
    own = set(LANG_LETTERS.get(_lang_key(language), ""))
    return any(ch in _FOREIGN and ch not in own for ch in text)


def has_own_letters(text: str, language: str) -> bool:
    """Text contains letters typical for `language` (ç ş ğ ı for tr...)."""
    own = set(LANG_LETTERS.get(_lang_key(language), ""))
    return any(ch in own for ch in text)


def available_languages() -> list[str]:
    """Language tags with an installed Windows OCR pack (e.g. 'en-US', 'pl').
    Empty list when Windows OCR is not available (or not on Windows)."""
    try:
        from winrt.windows.media.ocr import OcrEngine
    except Exception:  # noqa: BLE001
        return []
    langs = None
    for attr in ("available_recognizer_languages", "get_available_recognizer_languages"):
        value = getattr(OcrEngine, attr, None)
        if value is None:
            continue
        try:
            langs = value() if callable(value) else value
            break
        except Exception:  # noqa: BLE001
            continue
    out = []
    try:
        for lang in langs or []:
            tag = getattr(lang, "language_tag", None)
            if tag:
                out.append(str(tag))
    except Exception:  # noqa: BLE001
        return []
    return out


_COMMON_PUNCT = set(" .,!?'\"-:;()[]/&%+*#@<>=_~…·•")


def text_quality(text: str) -> float:
    """0..1 heuristic: how much an OCR result looks like real text (no model,
    no dictionary). Penalises garbage symbols, letter/digit soup and
    one-letter fragments; a non-Latin script read by a Latin pack usually
    collapses into exactly that."""
    t = text.strip()
    if not t:
        return 0.0
    letters = sum(ch.isalpha() for ch in t)
    odd = sum(1 for ch in t if not (ch.isalnum() or ch.isspace() or ch in _COMMON_PUNCT)) + t.count("•")
    words = [w for w in t.split() if any(c.isalnum() for c in w)]
    if not words:
        return 0.0
    mixed = sum(1 for w in words if any(c.isdigit() for c in w) and any(c.isalpha() for c in w))
    tiny = sum(1 for w in words if len(w) == 1 and w.isalpha() and w.lower() not in ("a", "i", "o", "y"))
    score = letters / max(1, len(t))
    score -= 2.0 * odd / max(1, len(t))
    score -= 0.5 * mixed / len(words) + 0.5 * tiny / len(words)
    return max(0.0, min(1.0, score))


def needs_other_language(text: str, threshold: float = 0.55) -> bool:
    return text_quality(text) < threshold


def ocr_best(image: Image.Image, language: str, fallbacks: tuple[str, ...] = ()) -> OcrOutput:
    """Read with the main language; only if the result looks broken, try the
    other installed packs and keep the best one (costs extra time only then)."""
    first = ocr_region(image, language)
    if first.error or not fallbacks:
        return first
    if not (needs_other_language(first.text) or has_foreign_letters(first.text, language)):
        return first

    def score(out: OcrOutput) -> float:
        own = LANG_LETTERS.get(_lang_key(out.language or ""), "")
        return text_quality(out.text) + 0.03 * sum(out.text.count(ch) for ch in own)

    best, best_q = first, score(first)
    spent = first.duration_ms
    for lang in fallbacks:
        if _lang_key(lang) == _lang_key(language):
            continue                      # same language, other region (en vs en-GB)
        out = ocr_region(image, lang)
        spent += out.duration_ms
        if out.error:
            continue
        q = score(out)
        if q > best_q + 0.05:
            best, best_q = out, q
    return OcrOutput(best.text, best.error, best.lines, spent, best.language)


def pick_language(location: str | None, main: str, channel_languages: dict, installed: list[str]) -> str:
    """Channel-specific main language (e.g. 'Polski Chat' -> 'pl'), only when
    that Windows OCR pack is actually installed."""
    if not location:
        return main
    for channel, lang in channel_languages.items():
        if channel.lower() in location.lower():
            if any(_lang_key(i) == _lang_key(lang) for i in installed):
                match = next(i for i in installed if _lang_key(i) == _lang_key(lang))
                return match
    return main


def split_token(token: str) -> tuple[str, str, str]:
    """"other#image~top" -> ("other", "image", "top")."""
    head, _, cut = token.partition("~")
    side, _, kind = head.partition("#")
    return side, kind or "message", cut


def ocr_bubbles(items, language: str = "en", fallbacks: tuple[str, ...] = (), nicks=None) -> OcrOutput:
    """OCR each bubble (and its name line) separately, top->bottom.
    Output is raw, unverified text; the name is what is DISPLAYED on screen,
    never matched to a profile here. `nicks` (NickMemory, optional) unifies
    OCR-confusable spellings and remembers which language a writer uses."""
    from peva.eyes.chat_memory import BubbleRead
    from peva.eyes.chat_parse import parse_bubble, parse_nick
    t0 = time.perf_counter()
    lines, reads = [], []
    main_key = _lang_key(language)
    for token, name_img, bubble_img in items:
        side, kind, cut_edge = split_token(token)
        raw_name = ""
        if name_img is not None:
            name_out = ocr_region(name_img, language)
            if name_out.error:
                return OcrOutput("", name_out.error, duration_ms=(time.perf_counter() - t0) * 1000.0,
                                 language=language)
            raw_name = name_out.text
        nick = parse_nick(raw_name).display() if raw_name else ""
        if nicks is not None and nick:
            nick = nicks.observe(nick)
        cut = CUT_TEXT.get(cut_edge, " (ucięty)") if cut_edge else ""
        if kind == "image":
            who = f"{nick}: " if nick else ""
            lines.append(f"[{SIDE_TEXT.get(side, '?')}] {who}(obrazek / udostępniony zrzut){cut}")
            reads.append(BubbleRead(side, nick, "", None, None, cut_edge, "image", ""))
            continue
        # a writer known to use another language: read with that pack first
        hint = nicks.language_for(nick) if nicks is not None else None
        if hint and _lang_key(hint) != main_key and any(_lang_key(f) == _lang_key(hint) for f in fallbacks):
            body = ocr_best(bubble_img, hint, ())
            if body.error or text_quality(body.text) < 0.55:
                body = ocr_best(bubble_img, language, fallbacks)
        else:
            body = ocr_best(bubble_img, language, fallbacks)
        if body.error:
            return OcrOutput("", body.error, duration_ms=(time.perf_counter() - t0) * 1000.0,
                             language=language)
        if (nicks is not None and nick and body.language and _lang_key(body.language) != main_key
                and has_own_letters(body.text, body.language)):
            nicks.remember_language(nick, body.language)
        msg = parse_bubble(body.text, body.lines)
        if msg.reply_to:
            quote = f' „{msg.quote}…"' if msg.quote else ""
            reply = f" (odp. do {msg.reply_to}{quote})"
        else:
            reply = ""
        who = f"{nick}{reply}: " if (nick or reply) else ""
        lang_note = f" {{{body.language}}}" if body.language and body.language.lower() != language.lower() else ""
        body_text = msg.body or "(brak tekstu: emoji lub obrazek)"
        lines.append(f"[{SIDE_TEXT.get(side, '?')}] {who}{body_text}{lang_note}{cut}")
        reads.append(BubbleRead(side, nick, msg.body, msg.reply_to, msg.quote, cut_edge,
                                "system" if side == "system" else "message", body.language or language))
    return OcrOutput("\n".join(lines), "", tuple(lines), (time.perf_counter() - t0) * 1000.0, language,
                     tuple(reads))
