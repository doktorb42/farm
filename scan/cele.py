"""Plunder targets for the operator to check BY HAND (operator 15.12) -- the bot attacks nobody.

From the readable export (scan/test_output, made by scan.sandbox_reports / scan.live):
the latest scout report of each player (their food, wood and how much of it can be
taken), our past battles with them, and two lists that are never targets:

  scan/nap.txt  -- alliances in a non-aggression pact (+ our own), one tag a line
  scan/swoi.txt -- own accounts and trusted players, one nick a line

Food and wood come first: the main needs them (HQ 28 -> 29: 1.188G each). The operator's
procedure before any attack: copy the nick -> their profile -> the alliance matches ->
scout again -> check again -> only then attack.

    venv\\Scripts\\python.exe -m scan.cele                 (writes scan/test_output/cele.txt)
    venv\\Scripts\\python.exe -m scan.cele --wszystkie     (also NAP / own, marked)
"""
from __future__ import annotations

import argparse
import csv
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "test_output"


def _list(path: Path) -> set[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {ln.strip().strip("[]").lower() for ln in lines if ln.strip() and not ln.lstrip().startswith("#")}


def _rows(path: Path) -> list[dict]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f, delimiter=";"))
    except OSError:
        return []


def _num(x) -> float:
    try:
        return float(str(x).replace(",", ".") or 0)
    except ValueError:
        return 0.0


def _m(x: float) -> str:
    return f"{x / 1e9:.2f}G" if x >= 1e9 else f"{x / 1e6:.1f}M" if x >= 1e5 else f"{x / 1e3:.0f}K"


def targets(folder: Path = OUT, nap: set[str] | None = None, own: set[str] | None = None,
            now: float | None = None) -> list[dict]:
    """One line per scouted player (their latest scout), best food + wood first."""
    nap = _list(HERE / "nap.txt") if nap is None else nap
    own = _list(HERE / "swoi.txt") if own is None else own
    now = time.time() if now is None else now
    latest: dict[str, dict] = {}
    for r in _rows(folder / "raporty" / "zwiad.csv"):
        key = r.get("uid") or r.get("gracz")
        if key and (key not in latest or r["czas"] > latest[key]["czas"]):
            latest[key] = r
    fights: dict[str, list[str]] = {}
    for b in _rows(folder / "raporty" / "bitwy.csv"):
        uid = b.get("uid_przeciwnika")
        if uid:
            side = "my atak" if b.get("strona") == "atak" else "ich atak"
            fights.setdefault(uid, []).append(f"{b.get('czas_bitwy', '')[:10]} {side}: {b.get('wynik', '')}")
    out = []
    for uid, r in latest.items():
        pct = _num(r.get("procent_do_zrabowania")) / 100
        food, wood = _num(r.get("zywnosc")), _num(r.get("drewno"))
        try:
            age_h = (now - time.mktime(time.strptime(r["czas"], "%Y-%m-%d %H:%M:%S"))) / 3600
        except (KeyError, ValueError):
            age_h = 1e9
        tag = (r.get("sojusz") or "").strip()
        flags = []
        if tag.lower() in nap:
            flags.append("NAP")
        if (r.get("gracz") or "").strip().lower() in own:
            flags.append("SWÓJ")
        past = fights.get(uid, [])
        if any("ich atak" in p for p in past):
            flags.append("atakował nas")
        if age_h > 24:
            flags.append(f"stary zwiad ({age_h / 24:.0f} dni)")
        out.append({
            "gracz": r.get("gracz", ""), "sojusz": tag, "serwer": r.get("serwer", ""),
            "x": r.get("x", ""), "y": r.get("y", ""), "hq": r.get("poziom_HQ", ""),
            "jedzenie": food, "drewno": wood, "procent": pct,
            "lup_jw": (food + wood) * pct, "zwiad": r.get("czas", ""), "wiek_h": age_h,
            "flagi": flags, "historia": past[-3:], "uid": uid,
        })
    out.sort(key=lambda t: -t["lup_jw"])
    return out


def report(rows: list[dict], show_all: bool = False, top: int = 30) -> str:
    safe = [t for t in rows if "NAP" not in t["flagi"] and "SWÓJ" not in t["flagi"]]
    skipped = len(rows) - len(safe)
    lines = [
        "CELE DO SPRAWDZENIA RĘCZNIE — bot nikogo nie atakuje",
        "Kolejność: nick → profil → czy sojusz się zgadza → zwiad jeszcze raz → sprawdź jeszcze raz → dopiero atak.",
        f"Pominięte (NAP / swoi): {skipped}.  Liczby z OSTATNIEGO zwiadu — mogły się zmienić.",
        "",
        f"{'#':>3}  {'łup jedz.+drewno':>16}  {'gracz':<22} {'sojusz':<6} {'serw':>4} {'X:Y':>9} {'HQ':>3}  "
        f"{'jedzenie':>8} {'drewno':>8} {'%':>4}  zwiad             uwagi",
    ]
    for i, t in enumerate((rows if show_all else safe)[:top], 1):
        lines.append(
            f"{i:>3}  {_m(t['lup_jw']):>16}  {t['gracz'][:22]:<22} {t['sojusz'][:6]:<6} {t['serwer']:>4} "
            f"{t['x'] + ':' + t['y']:>9} {t['hq']:>3}  {_m(t['jedzenie']):>8} {_m(t['drewno']):>8} "
            f"{t['procent']:>4.0%}  {t['zwiad'][:16]}  {', '.join(t['flagi'])}"
            + (f"  | {'; '.join(t['historia'])}" if t["historia"] else ""))
    if not safe:
        lines.append("(brak — zwiadów jest za mało albo wszystkie to NAP / swoi)")
    lines += ["", "Brakuje w zwiadzie: siły wojsk obrońcy. Przed atakiem sprawdź jego moc w profilu i porównaj z farmą."]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--folder", type=Path, default=OUT)
    ap.add_argument("--wszystkie", action="store_true", help="also NAP / own players, marked")
    ap.add_argument("--ile", type=int, default=30)
    a = ap.parse_args(argv)
    text = report(targets(a.folder), a.wszystkie, a.ile)
    (a.folder / "cele.txt").write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
