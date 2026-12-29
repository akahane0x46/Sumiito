"""Per-user desktop login registration. No elevation, service or background polling."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NAME = "Sumiito"
_LABEL = "io.github.akahane0x46.sumiito"


def command() -> list[str]:
    # Never point at the temporary extraction directory of a one-file build.
    exe = Path(sys.executable).absolute()
    if getattr(sys, "frozen", False):
        return [str(exe), "gui"]
    if sys.platform == "win32" and exe.with_name("pythonw.exe").is_file():
        exe = exe.with_name("pythonw.exe")
    return [str(exe), "-m", "sumiito", "gui"]


def entry() -> tuple[Path, bytes]:
    if sys.platform == "darwin":
        return (
            Path.home() / "Library/LaunchAgents" / f"{_LABEL}.plist",
            plistlib.dumps({"Label": _LABEL, "ProgramArguments": command(), "RunAtLoad": True}),
        )
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not root.is_absolute():
        root = Path.home() / ".config"

    def quote(arg):
        if any(c in arg for c in "\r\n\0"):
            raise ValueError("自動起動に使用できないパスです。")
        escaped = "".join("\\" + c if c in '"$\x60\\' else c for c in arg)
        return '"' + escaped.replace("\\", "\\\\").replace("%", "%%") + '"'

    line = " ".join(quote(arg) for arg in command())
    data = f"[Desktop Entry]\nType=Application\nName=Sumiito\nExec={line}\nTerminal=false\n"
    return root / "autostart" / "sumiito.desktop", data.encode()


def enabled() -> bool:
    try:
        if sys.platform == "win32":
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
                value, kind = winreg.QueryValueEx(key, _NAME)
            return kind == winreg.REG_SZ and value == subprocess.list2cmdline(command())
        path, data = entry()
        return not path.is_symlink() and path.read_bytes() == data
    except FileNotFoundError:
        return False


def set_enabled(active: bool) -> bool:
    if type(active) is not bool:
        raise ValueError("自動起動の設定が無効です。")
    if sys.platform == "win32":
        import winreg

        command_line = subprocess.list2cmdline(command())
        if active and len(command_line) > 260:
            raise ValueError("自動起動のパスが長すぎます。実行ファイルを短いパスに移動してください。")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
            if active:
                winreg.SetValueEx(key, _NAME, 0, winreg.REG_SZ, command_line)
            elif enabled():
                winreg.DeleteValue(key, _NAME)
    else:
        path, data = entry()
        if active:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as file:
                    file.write(data)
                os.replace(tmp, path)
            finally:
                Path(tmp).unlink(missing_ok=True)
        elif enabled():
            path.unlink()
    return enabled()
