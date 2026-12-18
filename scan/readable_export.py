"""Grouped, read-only export for a decrypted Last Z database.

Newer client databases keep mail in two tables, ``mail_header`` (time, type,
title) and ``mail_detail`` (JSON contents), instead of the old ``MailData``.
This module reads that layout and writes everything into tidy folders::

    <output>/
        podsumowanie.txt        counts and date ranges of every export
        czat/                   sojusz.csv, kraj.csv, prywatne.csv
        raporty/                zwiad.csv, bitwy.csv, raporty.jsonl
        poczta/                 zbieranie.csv, ciezarowki.csv, straty.csv,
                                rankingi.csv, wszystkie_maile.csv
        gracze/                 gracze.csv

CSV files use ``;`` as separator and UTF-8 with BOM, so Excel opens them
with Polish characters and emoji intact.  Nothing in the database is changed.
"""
from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any, Iterable

from . import game_texts
from . import sandbox_reports as base

CHAT_GROUPS = {"alliance": "sojusz", "country": "kraj", "custom": "prywatne"}
_COLOR_TAG = re.compile(r"</?color[^>]*>")

# Names confirmed against in-game screenshots (scout report of [yldr]kskst,
# gather reports of 2026-12-12).  Unknown ids stay as "zasob_<id>".
RESOURCE_NAMES = {
    1: "zywnosc",
    2: "drewno",
    12: "elektrycznosc",  # lightning icon
    14: "zent",           # gold "Z" coin, "Zent" in game texts
    9001: "punkty_oblezenia_zombie",  # Zombie Siege "Points Earned"
    15: "diamenty",       # "Diamond" in the game's resource table (Diamond mine)
}
# Item ids matched against truck/trade-truck screenshots.  The game's own
# item names are unknown, so these describe the icon.
ITEM_NAMES = {
    # Official names, read from in-game tooltips (screenshots 2026-12-13/14).
    "200363": "50 Diamonds",
    "200201": "5-min Speedup",
    "200231": "5-min Training Speedup",
    "200241": "5-min Healing Speedup",
    "200394": "Hero EXP",
    "210130": "1,000 Food",
    "210141": "1,000 Wood",
    "230102": "Purple Skill Book",
    "230103": "Blue Skill Book",
    "230104": "Enhancement Alloy",
    "240039": "Treasure Hunt Chest",
    "253102": "Lv.3 Random Module Chest",
    # Matched by icon and amount (reward lists keep the on-screen order);
    # the game's own names were not seen, so these describe the icon.
    "200360": "5 Diamonds",
    "200361": "10 Diamonds",
    "252016": "medal areny (zloty)",
    "200364": "100 Diamonds",
    "200211": "5-min Speedup (mlotek)",
    "200221": "5-min Speedup (kolba)",
    "200034": "zlota odznaka szeryfa",
    "210319": "fioletowy element A",
    "210454": "zloty zeton S",
    "210921": "skrzynia EXP",
    "210931": "skrzynia drewna",
    "210941": "skrzynia zywnosci",
    "210951": "zlota skrzynia",
    "210961": "skrzynia Zent",
    "211314": "koperta sojuszu",
    "230100": "koperta z gwiazda",
    "230111": "plany (niebieski rysunek)",
    "243400": "zlota skrzynia z gwiazda",
    "252004": "szara skrzynia",
    "252005": "zolty bilet WANTED",
    "252007": "niebieska skrzynka",
    "252014": "srebrna moneta 500",
}
# Truck grade shown on the card ("quality" field).  5 = S and 3 = B are
# confirmed by screenshots (2026-12-12 13:04:34, 2026-12-11 12:34:55); the
# others follow the same order.
TRUCK_GRADES = {1: "D", 2: "C", 3: "B", 4: "A", 5: "S"}
# Truck cargo uses its own resource ids (confirmed 2026-12-12 13:04:34:
# Food 2.7M = type 1, Wood 2.7M = type 31, Zent 1.7M = type 20).
# Mail rewards (Tyrant, Battle Reward Claimed) use the same ids, plus 21 =
# Electricity (Tyrant 2026-12-11 02:47:08).
# 5 = Diamonds (Alliance Duel weekly reward 2026-12-06 03:02:05, "200").
TRUCK_RESOURCES = {1: "zywnosc", 31: "drewno", 20: "zent", 21: "elektrycznosc",
                   5: "diamenty"}


def reward_text(contents: Any) -> str:
    """'Purple Skill Book x30, zywnosc 176000' from a mail's reward list."""

    info = base._get_path(contents, "b", "reward", "rewardInfo", default=None)
    parts = []
    for item in info if isinstance(info, list) else []:
        if not isinstance(item, dict):
            continue
        kind = base._as_int(item.get("type"), -1)
        if kind == 7:
            parts.append(f"{item_name(item.get('id'))} x{item.get('num')}")
        else:
            name = TRUCK_RESOURCES.get(kind, f"zasob_typ{kind}")
            parts.append(f"{name} {item.get('num')}")
    return ", ".join(parts)
# Mail type -> in-game mail tab.  CONFIRMED types were seen on screenshots of
# each tab (2026-12-13); the others are assigned by what the mail is.
MAIL_TABS = {
    "Report": [8, 141, 72, 40091, 9, 126, 129, 167, 20109],
    "Jungle": [109, 73],
    "Alliance": [111, 114, 115, 78, 125, 75],
    "System": [66, 45, 2, 3, 110, 104, 113, 180, 162, 117, 118, 56, 88, 77, 13],
}
MAIL_TAB_CONFIRMED = {8, 141, 109, 73, 66, 45, 2, 3, 110, 104}
TAB_OF_TYPE = {t: tab for tab, types in MAIL_TABS.items() for t in types}

# Mail type of a battle report -> kind of battle.
BATTLE_TYPES = {
    72: "baza",
    109: "druzynowa",
    20109: "oblezenie zombie",
    126: "ciezarowka handlowa",
}
# Unit ids: 107 + type digit + tier, e.g. 107207 = Rider VII.  Confirmed by
# the in-game "Recent Deaths" screen (6461 = 1568 + 402 + 4491).
ARMY_TYPES = {"0": "Shooter", "1": "Assaulter", "2": "Rider"}
ROMAN = ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X",
         "XI", "XII"]
# Game text ids used as mail titles -> English text from the game.
DIALOG_TEXTS = {
    "300617": "Scout Report",
    "913000": "Battle Reward Claimed",
    "312062": "Furylord Reward",
    "441093": "Full Preparedness Ranking Reward",
    "208509": "Peace Shield Deactivated",
    "208510": "Peace Shield has expired.",
}


def resource_name(resource_id: Any) -> str:
    rid = base._as_int(resource_id, -1)
    return RESOURCE_NAMES.get(rid, f"zasob_{resource_id}")


# Names confirmed by tooltips that beat the goods table (hero fragments whose
# table entry only holds a hero number).  Nagi's Survivor Quiz 2026-12-09.
ITEM_OVERRIDES = {
    "210301": "Isabella Fragment",
}


def item_name(item_id: Any) -> str:
    """Tooltip override, game name, our own list, then the id."""

    key = str(item_id)
    return (ITEM_OVERRIDES.get(key)
            or game_texts.items().get(key)
            or ITEM_NAMES.get(key, f"przedmiot {item_id}"))


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def army_name(army_id: Any) -> str:
    """107207 -> 'Charge Knight (Rider VIII)'.

    Unit ids are 107 + type digit (0 Shooter, 1 Assaulter, 2 Rider) + tier
    counted from 0.  The game text of a unit is 100110 + 10 * type + tier,
    e.g. 107207 -> text 100137 "Charge Knight".  Confirmed by the in-game
    "Records" screens of 2026-12-10 and 2026-12-12.
    """

    text = str(army_id)
    if len(text) == 6 and text.startswith("107") and text[3] in ARMY_TYPES:
        tier0 = int(text[4:])
        roman = ROMAN[tier0 + 1] if tier0 + 1 < len(ROMAN) else str(tier0 + 1)
        kind = ARMY_TYPES[text[3]]
        name = game_texts.text(100110 + 10 * int(text[3]) + tier0)
        return f"{name} ({kind} {roman})" if name else f"{kind} {roman}"
    return text


def _our_units(match: Any, uid: str) -> list[dict[str, Any]]:
    """Our units after the battle: count, lightly/seriously injured, perished.

    The report keeps a troop snapshot whose header ("1") carries our uid in
    field "4" and whose units ("2" -> "1") list id "1", count "3",
    casualties "4", lightly injured "5", seriously injured "6", perished "7".
    """

    best: list[dict[str, Any]] = []
    best_losses = -1

    def visit(node: Any) -> None:
        nonlocal best, best_losses
        if isinstance(node, dict):
            head = node.get("1")
            body = node.get("2")
            if (isinstance(head, dict) and str(head.get("4", "")) == uid
                    and isinstance(body, dict)):
                units = [u for u in _as_list(body.get("1")) if isinstance(u, dict)]
                if units and all(re.fullmatch(r"107\d{3}", str(u.get("1", "")))
                                 for u in units):
                    losses = sum(base._as_int(u.get("4")) for u in units)
                    if losses > best_losses:
                        best, best_losses = units, losses
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(match)
    return [
        {
            "unit": army_name(u.get("1")),
            "count": base._as_int(u.get("3")),
            "lightly": base._as_int(u.get("5")),
            "seriously": base._as_int(u.get("6")),
            "perished": base._as_int(u.get("7")),
        }
        for u in best
    ]


def _battle_report(decoded: Any, mail_type: Any) -> dict[str, Any]:
    """Battle seen from this account's side.

    In every report side "2" is this account and side "3" the opponent;
    top-level field "1" = 1 marks a defence of our own base, and a match
    with field "7" = 1 was lost.  Rallies against our base hold one match
    per attacker, so field "5" can be a list.
    """

    matches = [m for m in _as_list(decoded.get("5")) if isinstance(m, dict)]
    first = matches[0] if matches else {}
    lost = [base._as_int(m.get("7")) == 1 for m in matches]
    if lost and all(lost):
        result = "przegrana"
    elif any(lost):
        result = "czesciowo"
    else:
        result = "wygrana"
    loot, load, items = _battle_loot(first)
    us = base._profile(first.get("2"))
    units: dict[str, dict[str, int]] = {}
    # Multi-match reports repeat the final state of the whole defence in
    # every match, so take the snapshot with the most losses once.
    for unit in _our_units(matches, us["uid"]) if us["uid"] else []:
        total = units.setdefault(unit["unit"], {"count": 0, "lightly": 0,
                                                "seriously": 0, "perished": 0})
        for key in total:
            total[key] += unit[key]
    return {
        "kind": "battle",
        "battleTime": _ms(decoded.get("2")),
        "side": "obrona" if base._as_int(decoded.get("1")) == 1 else "atak",
        "result": result,
        "battleType": BATTLE_TYPES.get(base._as_int(mail_type), f"typ {mail_type}"),
        "matches": len(matches),
        "us": us,
        "units": units,
        "opponent": base._profile(first.get("3")),
        "target": {
            "point": base._point(base._as_int(base._get_path(decoded, "4", "3"))),
            "headquartersLevel": base._as_int(base._get_path(first, "5", "4", "2")),
        },
        "loot": loot,
        "lootItems": items,
        "troopLoad": load,
    }


def _battle_loot(match: Any) -> tuple[dict[int, int], Any, str]:
    """Resources and items gained in an attack, plus troop load."""

    block = base._get_path(match, "10", "1", default=None)
    if not isinstance(block, dict):
        return {}, "", ""
    loot = {}
    for item in _as_list(block.get("4")):
        if isinstance(item, dict):
            loot[base._as_int(item.get("1"))] = base._as_int(item.get("2"))
    items = ", ".join(
        f"{item_name(base._text(i.get('1')) or i.get('1'))} x{base._as_int(i.get('2'))}"
        for i in _as_list(block.get("1"))
        if isinstance(i, dict)
    )
    return loot, block.get("8", ""), items


def has_grouped_schema(table_names: Iterable[str]) -> bool:
    names = set(table_names)
    return "mail_header" in names and "mail_detail" in names


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _connect(database: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(
        f"file:{Path(database).as_posix()}?mode=ro", uri=True, timeout=10
    )
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def _tables(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f'PRAGMA table_info("{table}")')}


def _write_csv(path: Path, header: list[str], rows: list[list[Any]]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(header)
        writer.writerows(rows)
    return len(rows)


def _ms(value: Any) -> str:
    """Millisecond unix time -> local 'YYYY-mm-dd HH:MM:SS'."""

    if value in (None, "", 0, "0"):
        return ""
    return base._format_time(value)


def _sec(value: Any) -> str:
    try:
        return _ms(float(value) * 1000)
    except (TypeError, ValueError):
        return ""


def _clean(message: Any) -> str:
    return _COLOR_TAG.sub("", str(message or ""))


def _xy(point_id: Any) -> tuple[Any, Any]:
    point = base._point(base._as_int(point_id))
    if not point["pointId"]:
        return "", ""
    return point["x"], point["y"]


def _title(raw: Any) -> str:
    """Mail titles are JSON: plain text, or only a dialog id from game texts."""

    data = base._load_json(raw)
    title = base._get_path(data, "h", "title", default=None)
    if isinstance(title, dict):
        if title.get("text"):
            return str(title["text"])
        dialog = base._get_path(title, "dialog", "id", default="")
        if dialog:
            return (game_texts.text(dialog)
                    or DIALOG_TEXTS.get(str(dialog), f"[tekst gry {dialog}]"))
    if isinstance(data, dict) and "h" in data:
        return ""  # no title stored: the game builds it from the contents
    return str(raw or "")



def _subtitle(raw: Any) -> str:
    sub = base._get_path(base._load_json(raw), "h", "subTitle", default=None)
    return game_texts.render(sub) if isinstance(sub, dict) else ""


CATEGORY_TITLES = {
    "zwiad": "(raport zwiadu)", "bitwa": "(raport bitwy)",
    "zbieranie": "(raport zbierania)", "ciezarowka": "(ciężarówka)",
    "straty": "(jednostki polegly - brak miejsca w szpitalu)",
    "ranking": "(ranking)", "wytrzymalosc": "Durability Damage Report",
}


def _range(times: list[str]) -> str:
    times = sorted(t for t in times if t)
    if not times:
        return ""
    return f"{times[0][:10]} – {times[-1][:10]}"


# --------------------------------------------------------------------------
# chat and players
# --------------------------------------------------------------------------
def export_chat(connection: sqlite3.Connection, output: Path) -> dict[str, Any]:
    if "ChatData" not in _tables(connection):
        return {}
    join_users = "UserInfoData" in _tables(connection)
    user_cols = (
        "u.allianceSimpleName, u.serverId"
        if join_users
        else "'' AS allianceSimpleName, '' AS serverId"
    )
    join = "LEFT JOIN UserInfoData u ON u.uid = c.senderUid" if join_users else ""
    rows = connection.execute(
        f"""
        SELECT c."group" AS grp, c.serverTime, c.senderName, {user_cols},
               c.msg, c.translateMsg, c.post, c.attachmentId, c.senderUid
        FROM ChatData c {join}
        ORDER BY c.serverTime
        """
    ).fetchall()

    grouped: dict[str, list[list[Any]]] = {}
    times: dict[str, list[str]] = {}
    for row in rows:
        name = CHAT_GROUPS.get(str(row["grp"]), _safe(str(row["grp"]) or "inne"))
        # System posts (post != 0) carry '?' as text; real data is the attachment.
        is_system = bool(row["post"]) and str(row["msg"] or "").strip("? ") == ""
        when = _ms(row["serverTime"])
        grouped.setdefault(name, []).append(
            [
                when,
                row["senderName"] or "",
                row["allianceSimpleName"] or "",
                row["serverId"] or "",
                "" if is_system else _clean(row["msg"]),
                row["translateMsg"] or "",
                row["post"] or "",
                row["attachmentId"] or "",
                row["senderUid"] or "",
            ]
        )
        times.setdefault(name, []).append(when)

    header = [
        "czas", "nadawca", "sojusz", "serwer", "wiadomosc", "tlumaczenie",
        "typ_posta", "zalacznik", "uid_nadawcy",
    ]
    summary = {}
    for name, items in grouped.items():
        _write_csv(output / "czat" / f"{name}.csv", header, items)
        summary[f"czat/{name}.csv"] = {"wiersze": len(items), "okres": _range(times[name])}
    return summary


def _safe(value: str) -> str:
    return base._safe_filename(value)


def export_players(connection: sqlite3.Connection, output: Path) -> dict[str, Any]:
    if "UserInfoData" not in _tables(connection):
        return {}
    cols = _columns(connection, "UserInfoData")
    wanted = [
        ("userName", "nick"), ("serverId", "serwer"),
        ("allianceSimpleName", "sojusz"), ("mainBuildingLevel", "poziom_HQ"),
        ("vipLevel", "vip"), ("svipLevel", "svip"), ("nation", "kraj"),
        ("lastUpdateTime", "ostatnio_widziany"), ("uid", "uid"),
    ]
    present = [(col, label) for col, label in wanted if col in cols]
    select = ", ".join(f'"{col}"' for col, _ in present)
    rows = connection.execute(f"SELECT {select} FROM UserInfoData").fetchall()
    table = []
    for row in rows:
        line = []
        for col, _ in present:
            value = row[col]
            line.append(_sec(value) if col == "lastUpdateTime" else (value if value is not None else ""))
        table.append(line)
    order = [label for _, label in present]

    def key(line: list[Any]) -> tuple:
        get = lambda label: line[order.index(label)] if label in order else ""
        return (base._as_int(get("serwer")), str(get("sojusz")).casefold(), str(get("nick")).casefold())

    table.sort(key=key)
    _write_csv(output / "gracze" / "gracze.csv", order, table)
    return {"gracze/gracze.csv": {"wiersze": len(table)}}


# --------------------------------------------------------------------------
# mail
# --------------------------------------------------------------------------
def _mail_rows(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        """
        SELECT h.uid, h.type, h.create_time, h.from_name, h.title, h.sub_title,
               h.save_flag,
               h.reward_status, d.contents
        FROM mail_header h
        LEFT JOIN mail_detail d ON d.uid = h.uid
        ORDER BY CAST(h.create_time AS INTEGER)
        """
    ).fetchall()


def export_mail(connection: sqlite3.Connection, output: Path) -> dict[str, Any]:
    scouts: list[dict[str, Any]] = []
    battles: list[dict[str, Any]] = []
    collects: list[list[Any]] = []
    trucks: list[list[Any]] = []
    losses: list[list[Any]] = []
    durability: list[list[Any]] = []
    rankings: list[list[Any]] = []
    all_mail: list[list[Any]] = []
    undecoded = Counter()
    times: dict[str, list[str]] = {}

    for row in _mail_rows(connection):
        when = _ms(row["create_time"])
        contents = base._load_json(row["contents"])
        obj = contents.get("obj") if isinstance(contents, dict) else None
        obj = obj if isinstance(obj, dict) else {}
        category = "inne" if row["contents"] else "bez_tresci"

        scout = base._first_value(contents, "scoutContent")
        battle = base._first_value(contents, "battleContent")
        if scout or battle:
            kind = "scout" if scout else "battle"
            category = "zwiad" if scout else "bitwa"
            try:
                _, decoded, _ = base._decode_payload(scout or battle)
                if scout:
                    report = base._readable_report(kind, decoded)
                else:
                    report = _battle_report(decoded, row["type"])
                report["created"] = when
                report["mailUid"] = str(row["uid"])
                (scouts if scout else battles).append(report)
            except Exception as error:  # keep going, count the failure
                undecoded[f"{type(error).__name__}: {error}"[:120]] += 1

        if base._as_int(row["type"]) == 40091 and isinstance(obj.get("content"), str):
            # Durability Damage Report: HQ durability lost in one hit.
            category = "wytrzymalosc"
            try:
                _, dur, _ = base._decode_payload(obj["content"])
                target = dur.get("4") if isinstance(dur.get("4"), dict) else {}
                hitter = dur.get("10") if isinstance(dur.get("10"), dict) else {}
                hq = dur.get("5") if isinstance(dur.get("5"), dict) else {}
                x, y = _xy(target.get("6") or dur.get("3"))
                durability.append([
                    _ms(dur.get("1")) or when,
                    base._text(hitter.get("2")),
                    base._text(base._get_path(hitter, "7", "2", default="")),
                    base._text(target.get("2")),
                    base._text(base._get_path(target, "7", "2", default="")),
                    target.get("5", ""), x, y, hq.get("6", ""),
                    hq.get("5", ""), hq.get("4", ""), hq.get("3", ""),
                ])
            except Exception as error:
                undecoded[f"wytrzymalosc {type(error).__name__}: {error}"[:120]] += 1

        if isinstance(obj.get("collectReport"), list):
            category = "zbieranie"
            for item in obj["collectReport"]:
                if not isinstance(item, dict):
                    continue
                x, y = _xy(item.get("pointId"))
                collects.append([
                    _ms(item.get("collectEndTime")) or when,
                    item.get("serverId", ""), x, y,
                    resource_name(item.get("resourceType", "")),
                    item.get("gatherResourceId", ""),
                    item.get("resourceValue", ""),
                    _ms(item.get("collectStartTime")), _ms(item.get("collectEndTime")),
                ])

        if isinstance(obj.get("marchInfo"), dict) or "stationList" in obj:
            category = "ciezarowka"
            goods = base._get_path(obj, "baseGoods", "cur", default=[]) or []
            extra = base._get_path(obj, "extraGoods", "cur", default=[]) or []
            def fmt(items: list[Any]) -> str:
                parts = []
                for g in items:
                    if not isinstance(g, dict):
                        continue
                    value = g.get("value")
                    if isinstance(value, dict):  # item: {"id": ..., "num": ...}
                        parts.append(f"{item_name(value.get('id'))} x{value.get('num')}")
                    else:
                        rid = base._as_int(g.get("type"), -1)
                        name = TRUCK_RESOURCES.get(rid) or resource_name(rid)
                        parts.append(f"{name}:{value}")
                return ", ".join(parts)
            march = obj.get("marchInfo") if isinstance(obj.get("marchInfo"), dict) else {}
            x, y = _xy(obj.get("startPos"))
            trucks.append([
                when, _ms(obj.get("sendTime")), _ms(obj.get("arriveTime")),
                obj.get("type", ""),
                TRUCK_GRADES.get(base._as_int(obj.get("quality")), obj.get("quality", "")),
                obj.get("completeness", ""),
                fmt(goods if isinstance(goods, list) else []),
                fmt(extra if isinstance(extra, list) else []),
                march.get("robTimes", ""), obj.get("scoutCount", ""),
                len(obj.get("stationList") or []), x, y,
                obj.get("serverId", ""), obj.get("ownerId", ""),
            ])

        if isinstance(obj.get("soldierArr"), list):
            category = "straty"
            units = ", ".join(
                f"{army_name(u.get('armyId'))} x{u.get('count')}"
                for u in obj["soldierArr"] if isinstance(u, dict)
            )
            losses.append([
                when, obj.get("deadTotal", ""), obj.get("injuredCure", ""), units,
            ])

        if isinstance(obj.get("rankList"), list):
            category = "ranking"
            title = _title(row["title"])
            for item in obj["rankList"]:
                if not isinstance(item, dict):
                    continue
                rankings.append([
                    when, title, item.get("rank", ""), item.get("name", ""),
                    item.get("abbr", ""), item.get("alName", ""),
                    item.get("serverId", ""), item.get("power", ""),
                    item.get("score", ""), item.get("country", ""),
                    item.get("uid", ""),
                ])

        body = base._get_path(contents, "b", "content", default=None)
        mail_type = base._as_int(row["type"])
        tab = TAB_OF_TYPE.get(mail_type, "?")
        if tab != "?" and mail_type not in MAIL_TAB_CONFIRMED:
            tab += " (przypuszczenie)"
        favourite = str(row["save_flag"] or "0") not in ("0", "")
        all_mail.append([
            when, tab, "tak" if favourite else "", category, row["type"],
            row["from_name"] or "",
            _title(row["title"]) or CATEGORY_TITLES.get(category, ""),
            _subtitle(row["title"]),
            _clean(game_texts.render(body)).replace("\n", " ").strip() if body else "",
            reward_text(contents),
            row["reward_status"], row["uid"],
        ])
        times.setdefault(category, []).append(when)

    summary: dict[str, Any] = {}

    def save(rel: str, header: list[str], rows: list[list[Any]], key: str | None = None):
        if not rows:
            return
        _write_csv(output / rel, header, rows)
        entry: dict[str, Any] = {"wiersze": len(rows)}
        if key:
            entry["okres"] = _range(times.get(key, []))
        summary[rel] = entry

    # scouts: one column per resource id seen
    resource_ids = sorted({
        r["resourceId"]
        for s in scouts
        for r in s["plunderableResources"]["resources"]
    })
    scout_rows = []
    for s in scouts:
        p, hq = s["player"], s["headquarters"]
        res = {r["resourceId"]: r["available"] for r in s["plunderableResources"]["resources"]}
        scout_rows.append(
            [s["created"], p["name"], p["alliance"], p["serverId"], p["x"], p["y"],
             hq["level"], hq["currentHp"], hq["maxHp"],
             s["plunderableResources"]["plunderRatioPercent"]]
            + [res.get(rid, "") for rid in resource_ids]
            + [p["uid"]]
        )
    save(
        "raporty/zwiad.csv",
        ["czas", "gracz", "sojusz", "serwer", "x", "y", "poziom_HQ", "HP_HQ",
         "max_HP_HQ", "procent_do_zrabowania"]
        + [resource_name(rid) for rid in resource_ids] + ["uid"],
        scout_rows, "zwiad",
    )

    loot_ids = sorted({rid for b in battles for rid in b.get("loot", {})})
    battle_rows = []
    for b in battles:
        us, op, t = b["us"], b["opponent"], b["target"]
        loot = b.get("loot", {})
        battle_rows.append(
            [b["battleTime"] or b["created"], b["side"], b["result"],
             b["battleType"], b["matches"],
             us["name"], us["allianceTag"], us["serverId"] or "",
             # An empty opponent is a non-player target (e.g. zombie/Boomer).
             op["name"] or "(nie gracz)", op["allianceTag"], op["serverId"] or "",
             t["point"]["x"], t["point"]["y"], t["headquartersLevel"] or ""]
            + [loot.get(rid, "") for rid in loot_ids]
            + [sum(u["count"] for u in b["units"].values()) or "",
               sum(u["lightly"] for u in b["units"].values()),
               sum(u["seriously"] for u in b["units"].values()),
               sum(u["perished"] for u in b["units"].values()),
               ", ".join(f"{name} x{u['perished']}" for name, u in b["units"].items()
                         if u["perished"])]
            + [b.get("lootItems", ""), b.get("troopLoad", ""), us["uid"], op["uid"]]
        )
    save(
        "raporty/bitwy.csv",
        ["czas_bitwy", "strona", "wynik", "rodzaj", "liczba_starc",
         "my", "nasz_sojusz", "nasz_serwer",
         "przeciwnik", "sojusz_przeciwnika", "serwer_przeciwnika",
         "cel_x", "cel_y", "poziom_HQ_celu"]
        + [f"zrabowano_{resource_name(rid)}" for rid in loot_ids]
        + ["nasze_jednostki", "lekko_ranni", "ciezko_ranni", "polegli",
           "polegle_jednostki"]
        + ["zrabowane_przedmioty", "ladownosc", "nasz_uid", "uid_przeciwnika"],
        battle_rows, "bitwa",
    )

    if scouts or battles:
        path = output / "raporty" / "raporty.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as handle:
            for report in scouts + battles:
                handle.write(json.dumps(report, ensure_ascii=False) + "\n")

    save("poczta/zbieranie.csv",
         ["czas", "serwer", "x", "y", "typ_zasobu", "id_punktu_zasobu", "ilosc",
          "start", "koniec"], collects, "zbieranie")
    save("poczta/ciezarowki.csv",
         ["czas_maila", "wyslano", "dotarla", "typ", "jakosc", "kompletnosc",
          "ladunek", "ladunek_dodatkowy", "obrabowana_razy", "zwiadow",
          "liczba_stacji", "start_x", "start_y", "serwer", "uid_wlasciciela"],
         trucks, "ciezarowka")
    save("raporty/wytrzymalosc.csv",
         ["czas", "atakujacy", "sojusz_atak", "cel", "sojusz_celu", "serwer_celu",
          "x", "y", "poziom_HQ", "obrazenia", "wytrzymalosc_po", "wytrzymalosc_max"],
         durability, "wytrzymalosc")
    save("poczta/straty.csv",
         ["czas", "zabici", "wyleczeni", "jednostki"], losses, "straty")
    save("poczta/rankingi.csv",
         ["czas_maila", "ranking", "miejsce", "gracz", "sojusz", "nazwa_sojuszu",
          "serwer", "sila", "wynik", "kraj", "uid"], rankings, "ranking")
    mail_header = ["czas", "zakladka", "ulubiony", "kategoria", "typ", "nadawca",
                   "tytul", "podtytul", "tresc", "nagrody", "status_nagrody", "uid"]
    save("poczta/wszystkie_maile.csv", mail_header, all_mail)
    # One file per in-game tab, newest first like the game's list.
    newest = sorted(all_mail, key=lambda r: r[0], reverse=True)
    for tab in list(MAIL_TABS) + ["?"]:
        rows = [r for r in newest if r[1].split(" ")[0] == tab]
        name = "nieznana" if tab == "?" else tab
        save(f"poczta/zakladki/{name}.csv", mail_header, rows)
    save("poczta/zakladki/Favorite.csv", mail_header,
         [r for r in newest if r[2] == "tak"])

    if undecoded:
        summary["raporty_nierozkodowane"] = dict(undecoded)
    return summary


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------
def export_all(database: Path, output: Path) -> dict[str, Any]:
    """Export chat, reports, mail and players into grouped folders."""

    output = Path(output)
    game_texts.load(base.DEFAULT_SANDBOX_ROOT)
    connection = _connect(database)
    try:
        summary: dict[str, Any] = {}
        summary.update(export_chat(connection, output))
        if has_grouped_schema(_tables(connection)):
            summary.update(export_mail(connection, output))
        summary.update(export_players(connection, output))
    finally:
        connection.close()
    _write_summary(output, summary)

    from . import account_report  # local import: it reads the files above

    try:
        connection = _connect(database)
        try:
            uid = account_report.owner_uid(connection)
        finally:
            connection.close()
        account_report.account_report(database, output, uid)
        _, highlights = account_report.news_report(output, uid)
        summary["_nowosci"] = highlights
    except Exception as error:  # reports are extras: never break the export
        print(f"konto/nowosci not written ({type(error).__name__}: {error})")
    return summary


def _write_summary(output: Path, summary: dict[str, Any]) -> None:
    lines = [
        "LAST Z — eksport bazy",
        f"Utworzono: {base.dt.datetime.now().astimezone():%Y-%m-%d %H:%M:%S}",
        "",
    ]
    for name, info in summary.items():
        if name.startswith("_") or name == "raporty_nierozkodowane":
            continue
        period = f"   ({info['okres']})" if info.get("okres") else ""
        lines.append(f"{name:<28} {info['wiersze']:>6} wierszy{period}")
    if "raporty_nierozkodowane" in summary:
        lines += ["", "Nie udało się rozkodować części raportów:"]
        for reason, count in summary["raporty_nierozkodowane"].items():
            lines.append(f"  {count} x {reason}")
        if base.blackboxprotobuf is None:
            lines.append("  Zainstaluj: venv\\Scripts\\python.exe -m pip install bbpb")
    output.mkdir(parents=True, exist_ok=True)
    (output / "podsumowanie.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
