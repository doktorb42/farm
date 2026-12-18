"""Who PEva is in the game right now: nick, alliance, state.

One small file, `peva_identity.json` in the project folder, edited by the
operator when PEva changes alliance or nick. The reply prompt uses
{nick}, {alliance} and {state}; the panel header shows them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IDENTITY_PATH = ROOT / "peva_identity.json"
PROMPT_PATH = Path(__file__).resolve().parent / "prompt_reply.txt"


@dataclass(frozen=True)
class Identity:
    nick: str = "PEva"
    alliance: str = "HVAU"
    state: str = "772"


def load_identity(path: Path = IDENTITY_PATH) -> Identity:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Identity()
    d = Identity()
    return Identity(str(raw.get("nick") or d.nick).strip(), str(raw.get("alliance") or d.alliance).strip(),
                    str(raw.get("state") or d.state).strip())


def reply_prompt(identity: Identity | None = None, path: Path = PROMPT_PATH) -> str:
    who = identity or load_identity()
    text = path.read_text(encoding="utf-8")
    for key, value in (("{nick}", who.nick), ("{alliance}", who.alliance), ("{state}", who.state)):
        text = text.replace(key, value)
    return text
