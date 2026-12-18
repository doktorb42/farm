"""farmLastZ — bot for the farm account (the Last Z game in the Sandboxie box "PEva").

    python main.py              the panel + the mail export beside it (scan.live): everything
    python main.py --bez-skanu  the panel only (no mail export: no battle reports for the Saga,
                                no "shield expired" mail)
    python main.py --oczy       only the eyes window (preview, calibration)
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def main() -> int:
    if os.name != "nt":
        print("farmLastZ działa wyłącznie na Windows 10/11.")
        return 2
    # before any window (Tk) exists, otherwise the client-area coordinates are DPI-virtualised
    from peva.windows.dpi import enable_dpi_awareness
    dpi_mode = enable_dpi_awareness()
    from peva.config import load_config
    root = Path(__file__).resolve().parent
    cfg = load_config(root / "config.json")
    if "--oczy" in sys.argv[1:]:
        from peva.ui import PlayerWindow
        PlayerWindow(cfg, dpi_mode=dpi_mode).run()
    else:
        from farm.app import FarmPanel
        scan = None if "--bez-skanu" in sys.argv[1:] else start_scan(root)
        try:
            while True:                     # the language switch closes the panel and opens it again
                panel = FarmPanel(cfg, dpi_mode=dpi_mode)
                panel.run()
                if not panel.restart:
                    break
        finally:
            if scan is not None and scan.poll() is None:
                scan.terminate()            # the export ends with the panel
    return 0


def start_scan(root: Path):
    """The mail export (python -m scan.live) as its own quiet process next to the panel: the
    Saga reads its battle reports, the shield its "Peace Shield Deactivated" mail. It only
    reads a COPY of the game's database; its log is diagnostics\\scan_live_DATE.log."""
    try:
        import os
        env = dict(os.environ, PYTHONIOENCODING="utf-8")   # 17.12: "√" in a mail title broke every export
        return subprocess.Popen([sys.executable, "-m", "scan.live"], cwd=str(root), env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as error:
        print("Eksport poczty (scan.live) nie wystartował:", error)
        return None


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ImportError, FileNotFoundError, ValueError) as error:
        print("Nie udało się uruchomić farmLastZ:", error)
        print("Uruchom: python -m pip install -r requirements.txt")
        sys.exit(1)
