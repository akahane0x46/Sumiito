"""Test per-user registrations without touching the user's login settings."""

import os
import plistlib
import sys
from types import SimpleNamespace

import pytest

from sumiito import startup


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_login_file(platform, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "Sumiito 100% $"))
    assert not startup.enabled()
    assert startup.set_enabled(True)
    path, _ = startup.entry()
    assert path.is_relative_to(tmp_path)
    if platform == "darwin":
        data = plistlib.loads(path.read_bytes())
        assert data["ProgramArguments"] == [sys.executable, "gui"] and data["RunAtLoad"]
    else:
        text = path.read_text(encoding="utf-8")
        assert '100%% \\\\$" "gui"' in text
    assert not startup.set_enabled(False) and not path.exists()


def test_windows_user_run_key(monkeypatch):
    from contextlib import nullcontext

    store = {}

    def query(key, name):
        if name not in store:
            raise FileNotFoundError
        return store[name], 1

    fake = SimpleNamespace(
        HKEY_CURRENT_USER=5,
        REG_SZ=1,
        OpenKey=lambda *_: nullcontext(5),
        CreateKey=lambda *_: nullcontext(5),
        QueryValueEx=query,
        SetValueEx=lambda key, name, reserved, kind, value: store.update({name: value}),
        DeleteValue=lambda key, name: store.pop(name),
    )
    monkeypatch.setitem(sys.modules, "winreg", fake)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", os.path.abspath("test files/Sumiito.exe"))
    assert not startup.enabled()
    assert startup.set_enabled(True)
    assert store["Sumiito"] == f'"{sys.executable}" gui'
    assert not startup.set_enabled(False)
    assert not store
    with pytest.raises(ValueError):
        startup.set_enabled(1)
