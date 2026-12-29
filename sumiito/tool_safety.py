"""Shared local approval, display and subprocess boundaries."""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path

Approve = Callable[[str, str], bool]
Check = Callable[[], None]
Event = Callable[[str, str, str], None]

_CONTROL = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]"
)
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [^\r\n-]*PRIVATE KEY-----.*?(?:-----END [^\r\n-]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)
_LABELED = re.compile(
    r"""(?ix)(\b[\w.-]{0,64}(?:password|passphrase|passwd|pwd|secret(?:[_-]?access[_-]?key)?|token|
    api[_-]?key|access[_-]?key(?:[_-]?id)?|private[_-]?key|signature|credential)
    ["']?\s*[:=]\s*)(?:\[非表示\]|"[^"\r\n]*"|'[^'\r\n]*'|[^\s&,;}\]]+)"""
)
_CREDENTIAL = re.compile(
    r"\b(?:(?:AKIA|ASIA)[A-Z0-9]{16}|(?:gh[pousr]_|github_pat_|sk-|xox[baprs]-)"
    r"[\w-]{10,}|eyJ[\w-]{7,}\.[\w-]+\.[\w-]+)\b"
)
_HEADER = re.compile(r"(?im)(\b(?:authorization|cookie|set-cookie)\s*:\s*)[^\r\n]+")
_BEARER = re.compile(r"(?i)\b(Bearer\s+)[^\s\"',]+")
_URL_PASSWORD = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]{0,31}://)[^/\s@:]+:[^/\s@]+@")
_MASK = "[非表示]"


def redact(text: str) -> str:
    """Best effort filtering for display and persistence, never a secret detector."""
    text = _CONTROL.sub("", text)
    text = _PRIVATE_KEY.sub(_MASK, text)
    text = _HEADER.sub(r"\1" + _MASK, text)
    text = _BEARER.sub(r"\1" + _MASK, text)
    text = _URL_PASSWORD.sub(r"\1" + _MASK + "@", text)
    text = _LABELED.sub(r"\1" + _MASK, text)
    return _CREDENTIAL.sub(_MASK, text)


def require(approve: Approve, check: Check, kind: str, detail: str) -> None:
    check()
    if approve(kind, detail) is not True:
        raise PermissionError("許可されなかったため実行していません。")
    check()


def display(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def validate_argv(argv: list[str]) -> None:
    if (
        not isinstance(argv, list)
        or not argv
        or len(argv) > 256
        or not all(isinstance(s, str) and len(s) <= 16384 for s in argv)
        or not argv[0].strip()
        or any("\0" in s or redact(s) != s for s in argv)
        or any(
            re.fullmatch(r"(?i)--?[\w.-]*(password|secret|token|api[-_]?key|authorization)", s)
            for s in argv
        )
    ):
        raise ValueError(
            "実行プログラムと引数を文字列の配列で指定してください。認証情報は指定できません。"
        )
    if os.name == "nt" and Path(argv[0]).suffix.lower() in {".cmd", ".bat"}:
        raise ValueError("バッチの直接起動には対応していません。実行ファイルを指定してください。")


def command_details(argv: list[str], cwd: Path) -> str:
    return (
        f"場所  {cwd}\nプログラム  {display(argv[0])}\n引数  {display(argv[1:])}\n"
        "現在の OS ユーザー権限で実行します。作業場所の外へのアクセス、"
        "ファイル変更、外部通信などが可能です。隔離はされません。"
    )


@contextmanager
def process(argv: list[str], cwd: Path, *, mcp: bool = False):
    """Run without a shell or inherited API keys. Ensure child cleanup on stop."""
    validate_argv(argv)
    names = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "TEMP",
        "TMP",
        "TMPDIR",
        "HOME",
        "USERPROFILE",
        "LANG",
        "LC_CTYPE",
        "LC_ALL",
        "TZ",
    }
    env = {k: v for k, v in os.environ.items() if k.upper() in names}
    env.update(PYTHONUTF8="1", NO_COLOR="1")
    try:
        child = subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            shell=False,
            stdin=subprocess.PIPE if mcp else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL if mcp else subprocess.PIPE,
            start_new_session=os.name != "nt",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError as exc:
        raise RuntimeError(
            f"起動できません。プログラムと作業場所を確認してください ({exc.errno})。"
        ) from None
    try:
        yield child
    finally:
        if child.stdin:
            try:
                child.stdin.close()
                child.wait(timeout=0.4)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if child.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(
                        [
                            str(Path(env["SYSTEMROOT"]) / "System32" / "taskkill.exe"),
                            "/PID",
                            str(child.pid),
                            "/T",
                            "/F",
                        ],
                        check=False,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=3,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                else:
                    os.killpg(child.pid, signal.SIGKILL)
            except (OSError, KeyError, subprocess.TimeoutExpired):
                pass
            if child.poll() is None:
                child.kill()
            child.wait(timeout=3)
