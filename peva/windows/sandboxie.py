"""Read-only Sandboxie process->box lookup using official SbieDll API.

SbieApi_QueryProcess(HANDLE pid, WCHAR *box, WCHAR *image, WCHAR *sid, ULONG *session)
Result 0 => success. Nonzero => no trusted box information, never guess.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path


class SandboxieUnavailable(RuntimeError):
    pass


def find_sandboxie_dll(manual: str = "") -> Path:
    if manual:
        p = Path(os.path.expandvars(manual)).expanduser()
        if p.is_file() and p.name.casefold() == "sbiedll.dll":
            return p
        raise SandboxieUnavailable(f"Nie znaleziono SbieDll.dll pod ścieżką: {p}")

    candidates: list[Path] = []
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 r"C:\Program Files", r"D:\Sandboxie-Plus", r"C:\Sandboxie-Plus"):
        if base:
            for sub in ("Sandboxie-Plus", "Sandboxie", ""):
                candidates.append(Path(base) / sub / "SbieDll.dll")

    if os.name == "nt":
        try:
            import winreg
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                for keyname in (r"SOFTWARE\Sandboxie-Plus", r"SOFTWARE\Sandboxie"):
                    try:
                        with winreg.OpenKey(hive, keyname) as key:
                            for val in ("InstallDir", "InstallPath", "Path"):
                                try:
                                    folder, _ = winreg.QueryValueEx(key, val)
                                    candidates.append(Path(folder) / "SbieDll.dll")
                                except OSError:
                                    pass
                    except OSError:
                        pass
        except ImportError:
            pass

    for p in candidates:
        if p.is_file():
            return p
    raise SandboxieUnavailable(
        "Nie znalazłem SbieDll.dll. W config.json ustaw sandboxie_dll_path "
        "na pełną ścieżkę DLL z katalogu Sandboxie Plus. Bez tego PEva "
        "nie wybierze żadnego okna."
    )


class SandboxieReader:
    def __init__(self, manual_path: str = "") -> None:
        if os.name != "nt":
            raise SandboxieUnavailable("Wymagany Windows 10/11")
        path = find_sandboxie_dll(manual_path)
        try:
            self.dll = ctypes.WinDLL(str(path))
            self.query = self.dll.SbieApi_QueryProcess
            self.query.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
            self.query.restype = ctypes.c_long
        except (OSError, AttributeError) as e:
            raise SandboxieUnavailable(f"Nie można użyć Sandboxie API ({path}): {e}") from e
        self.path = path

    def box_for_pid(self, pid: int) -> str | None:
        if pid <= 0:
            return None
        box = ctypes.create_unicode_buffer(40)
        image = ctypes.create_unicode_buffer(260)
        sid = ctypes.create_unicode_buffer(260)
        session_id = ctypes.c_ulong(0)
        status = self.query(ctypes.c_void_p(pid), ctypes.cast(box, ctypes.c_void_p),
                            ctypes.cast(image, ctypes.c_void_p),
                            ctypes.cast(sid, ctypes.c_void_p), ctypes.byref(session_id))
        if status != 0 or not box.value:
            return None
        return box.value
