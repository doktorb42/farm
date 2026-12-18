"""Copy the shareable part of the project into a NEW folder, for a fresh git repository.

    venv\\Scripts\\python.exe tools\\export_public.py D:\\projekty\\farmLastZ_public

Why a new folder: this project's own .git has an early "state before clean-up" commit and the
editor's checkpoint refs, which may hold logs, screenshots and the game-database exports
(private chats, other players' data). A fresh repository from this copy has none of that.

Only what is listed in KEEP is copied (a whitelist), then every copied file is checked against
BLOCK once more. Nothing in the project is changed.
"""
from __future__ import annotations

import fnmatch
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

KEEP = [
    "main.py", "requirements.txt", "config.json", "README.md", "README_EN.md", ".gitignore",
    "farm/**", "peva/**", "tech/**", "tests/**", "docs/**",
    "tools/*.py",
    "scan/__init__.py", "scan/account_report.py", "scan/cele.py", "scan/create_playground_db.py",
    "scan/game_texts.py", "scan/live.py", "scan/readable_export.py", "scan/sandbox_reports.py",
    "scan/README.md", "scan/nap.txt", "scan/swoi.txt",
    "yolo/README.md", "yolo/classes.txt", "yolo/templates_real/**",
]

BLOCK = [
    "*/__pycache__/*", "*.pyc", "*.db", "*.db-wal", "*.db-shm", "*.csv", "*.jsonl", "*.log",
    "*.pt", "*.onnx", "*.bundle", "*.luac", "*.jar", "*.zip", "*.ps1",
    "diagnostics/*", "badania/*", "venv/*", ".git/*", ".github/*", "runs/*",
    "scan/test_copy/*", "scan/test_output/*", "scan/phone_live/*", "scan/output/*",
    "scan/live_output/*", "scan/playground/*", "scan/game_texts_en.json",
    "farm_settings.json", "farm_state*.json", "peva_identity.json", "peva_rules.json",
    "eye_calibration.json", "yolo/dataset_*", "yolo/assets/*", "yolo/backgrounds/*",
]

# the eyes' calibration is shared as a default: only these fields (icon pictures of the
# base/map/chat buttons and screen-area fractions), nothing about the account
CALIBRATION_FIELDS = ("version", "work_height", "landmarks", "badge", "chat_text",
                      "content_size", "client_size", "chat_tabs", "chat_subtabs")


def write_default_calibration(target: Path) -> bool:
    import json
    src = ROOT / "eye_calibration.json"
    if not src.exists():
        return False
    data = json.loads(src.read_text(encoding="utf-8"))
    keep = {k: data[k] for k in CALIBRATION_FIELDS if k in data}
    (target / "eye_calibration.default.json").write_text(
        json.dumps(keep, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


# words that must never leave the machine (tokens, account ids)
SECRETS = ("SeToken", "GAME_ACCOUNT", "eyJhbGci", "Bearer ")


def blocked(rel: str) -> bool:
    return any(fnmatch.fnmatch(rel, b) or fnmatch.fnmatch(rel, b.rstrip("/*") + "/*") for b in BLOCK)


def wanted(rel: str) -> bool:
    for k in KEEP:
        if k.endswith("/**"):
            if rel.startswith(k[:-2]):
                return True
        elif fnmatch.fnmatch(rel, k):
            return True
    return False


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    out = Path(argv[0]).resolve()
    if out == ROOT or ROOT in out.parents:
        print("The target must be OUTSIDE the project folder.")
        return 2
    if out.exists() and any(out.iterdir()):
        print(f"{out} is not empty -- choose a new folder.")
        return 2
    copied, skipped, flagged = 0, 0, []
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT).as_posix()
        if rel.startswith((".git/", "venv/", "diagnostics/", "badania/")):
            continue
        if not wanted(rel) or blocked(rel):
            skipped += 1
            continue
        if p.suffix in (".py", ".md", ".json", ".txt"):
            text = p.read_text(encoding="utf-8", errors="ignore")
            hit = [s for s in SECRETS if s in text and p.name != "export_public.py"]
            if hit:
                flagged.append(f"{rel}: {', '.join(hit)}")
                continue
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst)
        copied += 1
    if write_default_calibration(out):
        copied += 1
        print("eye_calibration.default.json written (the eyes' icons and screen areas)")
    print(f"copied {copied} files to {out} (left out {skipped})")
    for f in flagged:
        print("NOT copied (looks like a secret):", f)
    print("Next: cd", out, "&& git init && git add . && git commit -m \"farmLastZ\"")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
