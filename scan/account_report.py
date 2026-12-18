"""Account summary and "what's new" report built from a grouped export.

Runs after ``readable_export.export_all`` and reads its CSV files plus the
database (read-only).  Writes into the export folder:

    konto.txt     everything known about the database owner's account
    nowosci.txt   what appeared since the previous run (state in .stan.json)
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from . import sandbox_reports as base

STATE_FILE = ".stan.json"
# Own accounts (the main and friends): their attacks are not alarms.
FRIENDS_FILE = Path(__file__).with_name("swoi.txt")


def friends() -> set[str]:
    """Nicks from scan/swoi.txt (one per line, without [TAG]), lower case."""

    try:
        lines = FRIENDS_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {re.sub(r"^\[[^\]]*\]", "", l).strip().lower()
            for l in lines if l.strip() and not l.lstrip().startswith("#")}


def is_friend(name: str, own: set[str]) -> bool:
    return re.sub(r"^\[[^\]]*\]", "", name or "").strip().lower() in own


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _rows(output: Path, rel: str) -> list[dict[str, str]]:
    path = output / rel
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter=";"))


def _int(value: Any) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _fmt(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _short(value: int) -> str:
    for limit, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if abs(value) >= limit:
            return f"{value / limit:.1f}{suffix}"
    return str(value)


def _connect(database: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{Path(database).as_posix()}?mode=ro", uri=True, timeout=10
    )
    connection.row_factory = sqlite3.Row
    return connection


def owner_uid(connection: sqlite3.Connection) -> str:
    """The account the database belongs to: the receiver of its mail."""

    try:
        row = connection.execute(
            "SELECT to_user, COUNT(*) AS n FROM mail_header "
            "GROUP BY to_user ORDER BY n DESC LIMIT 1"
        ).fetchone()
        return str(row["to_user"]) if row and row["to_user"] else ""
    except sqlite3.DatabaseError:
        return ""


def _scouted_by(subtitle: str) -> str:
    match = re.match(r"(.*) scouted your ", subtitle or "")
    return match.group(1).strip() if match else ""


# --------------------------------------------------------------------------
# konto.txt
# --------------------------------------------------------------------------
def account_report(database: Path, output: Path, uid: str | None = None) -> Path | None:
    connection = _connect(database)
    try:
        uid = uid or owner_uid(connection)
        if not uid:
            return None
        profile = connection.execute(
            "SELECT * FROM UserInfoData WHERE uid = ?", (uid,)
        ).fetchone()
        names = [
            r[0] for r in connection.execute(
                'SELECT senderName FROM ChatData WHERE senderUid = ? '
                'GROUP BY senderName ORDER BY MIN(serverTime)', (uid,)
            ) if r[0]
        ]
        chat_counts = dict(connection.execute(
            'SELECT "group", COUNT(*) FROM ChatData WHERE senderUid = ? GROUP BY 1',
            (uid,),
        ).fetchall())
        partners = Counter()
        for room, count in connection.execute(
            'SELECT roomId, COUNT(*) FROM ChatData WHERE "group" = \'custom\' '
            'AND roomId LIKE ? GROUP BY roomId', (f"%{uid}%",)
        ):
            others = [p for p in str(room).split("_")[1:3] if p.isdigit() and p != uid]
            if others:
                partners[others[0]] += count
        user_names = dict(connection.execute("SELECT uid, userName FROM UserInfoData"))
    finally:
        connection.close()

    battles = [b for b in _rows(output, "raporty/bitwy.csv") if b.get("nasz_uid") == uid]
    scouts = _rows(output, "raporty/zwiad.csv")
    gathers = _rows(output, "poczta/zbieranie.csv")
    trucks = [t for t in _rows(output, "poczta/ciezarowki.csv")
              if t.get("uid_wlasciciela") in ("", uid)]
    losses = _rows(output, "poczta/straty.csv")
    mails = _rows(output, "poczta/wszystkie_maile.csv")

    lines: list[str] = []
    add = lines.append
    name = profile["userName"] if profile else (names[-1] if names else uid)
    add(f"LAST Z — KONTO {name} ({uid})")
    add(f"Utworzono: {base.dt.datetime.now().astimezone():%Y-%m-%d %H:%M}")
    add("Dane pochodzą z lokalnej bazy gry; to historia z maili i czatu, nie aktualny stan zasobów.")
    add("")

    # --- profile
    add("PROFIL")
    if profile:
        add(f"  Nick: {profile['userName']}   serwer: {profile['serverId']}   "
            f"sojusz: {profile['allianceSimpleName'] or '-'}")
        add(f"  Kwatera główna: poziom {profile['mainBuildingLevel']}   VIP {profile['vipLevel']}"
            f"   kraj: {profile['nation'] or '-'}")
        seen = base._format_time(_int(profile["lastUpdateTime"]) * 1000)
        add(f"  Profil zaktualizowany: {seen}")
        if _int(profile["monthCardEndTime"]):
            end = base._format_time(_int(profile["monthCardEndTime"]) * 1000)
            add(f"  Karta miesięczna do: {end}")
    if len(names) > 1:
        add(f"  Wcześniejsze nazwy: {', '.join(n for n in names if n != name)}")
    bases = [(b["czas_bitwy"], b["cel_x"], b["cel_y"]) for b in battles
             if b["strona"] == "obrona" and b["cel_x"] not in ("", "-1")]
    if bases:
        when, x, y = max(bases)
        add(f"  Baza (z ostatniej obrony, {when[:10]}): X:{x} Y:{y}")
    add("")

    # --- battles
    add("BITWY")
    summary = Counter((b["strona"], b["wynik"]) for b in battles)
    add(f"  Ataki:  {summary[('atak', 'wygrana')]} wygranych, "
        f"{summary[('atak', 'przegrana')]} przegranych")
    add(f"  Obrony: {summary[('obrona', 'wygrana')]} wygranych, "
        f"{summary[('obrona', 'przegrana')]} przegranych")
    kinds = Counter(b["rodzaj"] for b in battles)
    add("  Rodzaje: " + ", ".join(f"{k} {v}" for k, v in kinds.most_common()))
    if battles:
        add(f"  Okres: {min(b['czas_bitwy'] for b in battles)[:10]} – "
            f"{max(b['czas_bitwy'] for b in battles)[:10]}")
    loot = Counter()
    for b in battles:
        for key, value in b.items():
            if key.startswith("zrabowano_"):
                loot[key[10:]] += _int(value)
    if loot:
        add("  Łup z ataków: " + ", ".join(
            f"{k} {_short(v)}" for k, v in loot.most_common() if v))
    perished = Counter()
    for b in battles:
        for part in (b.get("polegle_jednostki") or "").split(", "):
            m = re.match(r"(.*) x(\d+)$", part)
            if m:
                perished[m.group(1)] += int(m.group(2))
    hospital = Counter()
    for row in losses:
        for part in (row.get("jednostki") or "").split(", "):
            m = re.match(r"(.*) x(\d+)$", part)
            if m:
                hospital[m.group(1)] += int(m.group(2))
    add(f"  Polegli w bitwach: {_fmt(sum(perished.values()))}"
        + (" (" + ", ".join(f"{k} {v}" for k, v in perished.most_common()) + ")"
           if perished else ""))
    if hospital:
        add(f"  Polegli przez brak miejsca w szpitalu: {_fmt(sum(hospital.values()))} ("
            + ", ".join(f"{k} {v}" for k, v in hospital.most_common()) + ")")
    add("")

    # --- who attacks / scouts me
    attackers = defaultdict(list)
    for b in battles:
        if b["strona"] == "obrona" and b["przeciwnik"] != "(nie gracz)":
            tag = f"[{b['sojusz_przeciwnika']}]" if b["sojusz_przeciwnika"] else ""
            attackers[f"{tag}{b['przeciwnik']} (#{b['serwer_przeciwnika']})"].append(b)
    if attackers:
        add("KTO MNIE ATAKOWAŁ")
        for who, items in sorted(attackers.items(), key=lambda kv: -len(kv[1]))[:10]:
            lost = sum(1 for b in items if b["wynik"] == "przegrana")
            last = max(b["czas_bitwy"] for b in items)
            add(f"  {who:<38} {len(items):>3} razy, przegranych {lost:>3}, ostatnio {last}")
        add("")
    scouters = defaultdict(list)
    for m in mails:
        who = _scouted_by(m.get("podtytul", ""))
        if m.get("tytul") == "You were scouted." and who:
            scouters[who].append(m["czas"])
    if scouters:
        add("KTO MNIE ZWIADOWAŁ")
        for who, times in sorted(scouters.items(), key=lambda kv: -len(kv[1]))[:10]:
            add(f"  {who:<38} {len(times):>3} razy, ostatnio {max(times)}")
        add("")

    # --- my targets
    targets = Counter()
    for b in battles:
        if b["strona"] == "atak" and b["przeciwnik"] != "(nie gracz)":
            tag = f"[{b['sojusz_przeciwnika']}]" if b["sojusz_przeciwnika"] else ""
            targets[f"{tag}{b['przeciwnik']} (#{b['serwer_przeciwnika']})"] += 1
    if targets:
        add("KOGO ATAKOWAŁEM NAJCZĘŚCIEJ")
        for who, count in targets.most_common(10):
            add(f"  {who:<38} {count:>3} razy")
        add("")
    scouted = Counter(
        f"[{s['sojusz']}]{s['gracz']} (#{s['serwer']})" for s in scouts if s.get("gracz")
    )
    if scouted:
        add("KOGO ZWIADOWAŁEM NAJCZĘŚCIEJ")
        for who, count in scouted.most_common(10):
            add(f"  {who:<38} {count:>3} razy")
        add("")

    # --- economy
    add("GOSPODARKA (z raportów)")
    gathered = Counter()
    for g in gathers:
        gathered[g["typ_zasobu"]] += _int(g["ilosc"])
    if gathered:
        add(f"  Zebrano ({len(gathers)} raportów): " + ", ".join(
            f"{k} {_short(v)}" for k, v in gathered.most_common()))
    if trucks:
        grades = Counter(t["jakosc"] for t in trucks)
        add(f"  Ciężarówki: {len(trucks)} (" + ", ".join(
            f"jakość {k}: {v}" for k, v in sorted(grades.items())) + ")")
    add("")

    # --- events
    event_titles = ("Arena Daily Reward", "Furylord Reward", "Alliance Duel",
                    "Full Preparedness Ranking Reward", "Alliance Contribution Daily Ranking",
                    "Zombie Siege Reward", "Headquarters Destroyed", "Peace Shield Deactivated")
    events = [m for m in mails if m.get("tytul") in event_titles]
    if events:
        add("OSTATNIE WYDARZENIA")
        for m in sorted(events, key=lambda m: m["czas"])[-12:]:
            detail = m.get("tresc") or m.get("podtytul") or ""
            add(f"  {m['czas']}  {m['tytul']}" + (f": {detail[:110]}" if detail else ""))
        add("")

    # --- chat
    add("CZAT")
    labels = {"alliance": "sojusz", "country": "kraj", "custom": "prywatne/grupowe"}
    add("  Wiadomości: " + ", ".join(
        f"{labels.get(k, k)} {v}" for k, v in sorted(chat_counts.items(), key=lambda kv: -kv[1])))
    if partners:
        add("  Najczęstsze rozmowy prywatne: " + ", ".join(
            f"{user_names.get(p, p)} ({n})" for p, n in partners.most_common(8)))

    path = output / "konto.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# nowosci.txt
# --------------------------------------------------------------------------
def news_report(output: Path, uid: str = "") -> tuple[Path, list[str]]:
    """Compare this export with the previous run and list what is new."""

    state_path = output / STATE_FILE
    try:
        previous = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}

    mails = _rows(output, "poczta/wszystkie_maile.csv")
    battles = _rows(output, "raporty/bitwy.csv")
    chats = {
        name: _rows(output, f"czat/{name}.csv")
        for name in ("sojusz", "kraj", "prywatne")
    }

    known = set(previous.get("mail_uids", []))
    last_battle = previous.get("last_battle", "")
    last_chat = previous.get("last_chat", {})
    first_run = not previous

    lines = ["LAST Z — NOWOŚCI",
             f"Sprawdzono: {base.dt.datetime.now().astimezone():%Y-%m-%d %H:%M:%S}"]
    highlights: list[str] = []
    if first_run:
        lines.append("Pierwsze uruchomienie: zapamiętano obecny stan, "
                     "następny raport pokaże, co przybyło.")
    else:
        lines.append(f"Od poprzedniego sprawdzenia ({previous.get('checked', '?')}):")
        lines.append("")

        new_battles = [b for b in battles if b["czas_bitwy"] > last_battle]
        defences = [b for b in new_battles if b["strona"] == "obrona"
                    and (not uid or b.get("nasz_uid") == uid)]
        own = friends()
        for b in sorted(defences, key=lambda b: b["czas_bitwy"]):
            tag = f"[{b['sojusz_przeciwnika']}]" if b["sojusz_przeciwnika"] else ""
            mine = is_friend(b["przeciwnik"], own)
            text = (f"{'i ' if mine else '!!'} {b['czas_bitwy']} OBRONA {b['wynik'].upper()}"
                    f"{' (swój)' if mine else ''}: "
                    f"{tag}{b['przeciwnik']} (#{b['serwer_przeciwnika']}), "
                    f"polegli {b.get('polegli') or 0}")
            highlights.append(text)

        new_mails = [m for m in mails if m["uid"] not in known]
        for m in sorted(new_mails, key=lambda m: m["czas"]):
            who = _scouted_by(m.get("podtytul", ""))
            if m.get("tytul") == "You were scouted." and who:
                mark = "i " if is_friend(who, own) else "! "
                highlights.append(f"{mark} {m['czas']} ZWIAD: {who} zwiadował Twoją bazę")
        highlights.sort(key=lambda text: text[3:22])
        lines += highlights or ["Brak ataków ani zwiadów na Twoją bazę."]
        lines.append("")

        attacks = [b for b in new_battles if b["strona"] == "atak"]
        if attacks:
            won = sum(1 for b in attacks if b["wynik"] == "wygrana")
            lines.append(f"Twoje ataki: {len(attacks)} (wygranych {won})")
        if new_mails:
            lines.append(f"Nowe maile: {len(new_mails)}")
            by_title = Counter(m["tytul"] or m["kategoria"] for m in new_mails)
            for title, count in by_title.most_common():
                lines.append(f"  {count:>4} x {title}")
            lines.append("")
            lines.append("Ostatnie maile:")
            for m in sorted(new_mails, key=lambda m: m["czas"])[-15:]:
                extra = m.get("podtytul") or m.get("tresc") or ""
                tab = (m.get("zakladka") or "?").split(" ")[0]
                lines.append(f"  {m['czas']}  [{tab}] {m['tytul'] or m['kategoria']}"
                             + (f" — {extra[:90]}" if extra else ""))
            lines.append("")
        for name, rows in chats.items():
            fresh = [r for r in rows if r["czas"] > last_chat.get(name, "")]
            if fresh:
                lines.append(f"Czat {name}: {len(fresh)} nowych wiadomości "
                             f"(ostatnia {fresh[-1]['czas']} od {fresh[-1]['nadawca'] or 'system'})")

    state = {
        "checked": f"{base.dt.datetime.now().astimezone():%Y-%m-%d %H:%M:%S}",
        "mail_uids": sorted({m["uid"] for m in mails} | known),
        "last_battle": max([b["czas_bitwy"] for b in battles] + [last_battle]),
        "last_chat": {
            name: max([r["czas"] for r in rows] + [last_chat.get(name, "")])
            for name, rows in chats.items()
        },
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    path = output / "nowosci.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path, highlights
